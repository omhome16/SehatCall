"""Pluggable LLM Router: Gemini 2.5 Flash -> Groq Failover -> Deterministic Fallback."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from config import settings
from engine.normalizer import NormalizedTurn, mentions_clinical_topic
from engine.tools import ToolExecutor, get_scoped_tool_schemas


@dataclass
class LlmOutcome:
    reply_text: str
    next_state: str
    provider: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    fallback_used: bool = False
    errors: list[str] = field(default_factory=list)


def _compact_patient_context(patient: dict[str, Any] | None, memory_brief: str) -> str:
    if not patient:
        return "UNVERIFIED CALLER: Do NOT reveal any patient names, diagnoses, labs, or pills."
    meds = [
        {
            "name": m["generic_name"],
            "cue_hi": m["visual_cue_hi"],
            "cue_mr": m["visual_cue_mr"],
            "meal_hi": m["meal_anchor_hi"],
            "meal_mr": m["meal_anchor_mr"],
            "days_left": m["days_left"],
            "fasting_risk": m["fasting_hypoglycemia_risk"],
        }
        for m in patient.get("medicines", [])
    ]
    lab = patient.get("latest_lab") or {}
    compact = {
        "patient_id": patient["patient_id"],
        "name": patient["name"],
        "lang": patient["preferred_language"],
        "next_opd": patient.get("next_opd_date_display", ""),
        "jan_aushadhi": patient.get("nearest_jan_aushadhi", ""),
        "meds": meds,
        "lab": {
            "test": lab.get("test_name"),
            "prev": lab.get("previous_value"),
            "curr": lab.get("current_value"),
            "unit": lab.get("unit"),
            "plain_hi": lab.get("plain_hi"),
            "plain_mr": lab.get("plain_mr"),
        },
        "memory": memory_brief,
    }
    return json.dumps(compact, ensure_ascii=False)


def _build_system_prompt(state: dict[str, Any], patient: dict[str, Any] | None, memory_brief: str, norm_tags: list[str]) -> str:
    verified = bool(state.get("verified_patient_id"))
    lang = state.get("language", "hi-IN")
    cur_state = state.get("current_state", "S1_GREETING_LANG_LOCK")
    return (
        "You are SehatCall, a warm Indian post-OPD voice companion for seniors. "
        f"Current state: {cur_state}. Language: {lang}. Verified: {verified}. "
        f"Detected tags: {norm_tags}. "
        "Rules: <= 25 words per reply, one simple concept at a time, respectful 'ji' tone, "
        "use visual cues & meal anchors (never alter or prescribe doses; call flag_nurse_callback for side effects/fasting/dropout>=3/dosage asks). "
        "If relative answers on shared phone, call schedule_callback with Asia/Kolkata time and NEVER disclose patient data. "
        "If unverified patient states name/age, call verify_patient first. "
        f"Patient Context: {_compact_patient_context(patient, memory_brief)}"
    )


class LLMRouter:
    async def generate_turn(
        self,
        *,
        user_text: str,
        norm: NormalizedTurn,
        state: dict[str, Any],
        patient: dict[str, Any] | None,
        memory_brief: str,
        history: list[dict[str, str]],
        tools: ToolExecutor,
    ) -> LlmOutcome:
        started = time.perf_counter()
        errors: list[str] = []
        is_verified = bool(state.get("verified_patient_id"))
        tool_schemas = get_scoped_tool_schemas(is_verified)
        sys_prompt = _build_system_prompt(state, patient, memory_brief, norm.tags)

        # 1. Gemini 2.5 Flash (250k TPM free tier)
        if settings.gemini_api_key:
            try:
                reply, executed = await self._call_gemini(sys_prompt, history, user_text, tool_schemas, tools)
                next_state = self._infer_next_state(state, norm, executed)
                return LlmOutcome(
                    reply_text=reply,
                    next_state=next_state,
                    provider=f"gemini:{settings.gemini_model}",
                    tool_calls=executed,
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    fallback_used=False,
                    errors=errors,
                )
            except Exception as exc:
                errors.append(f"gemini:{type(exc).__name__}:{exc}")

        # 2. Groq Free Tier Failover (compact prompt keeps well under 8k TPM)
        if settings.groq_api_key:
            try:
                reply, executed = await self._call_groq(sys_prompt, history[-4:], user_text, tool_schemas, tools)
                next_state = self._infer_next_state(state, norm, executed)
                return LlmOutcome(
                    reply_text=reply,
                    next_state=next_state,
                    provider=f"groq:{settings.groq_llm_model}",
                    tool_calls=executed,
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    fallback_used=bool(errors),
                    errors=errors,
                )
            except Exception as exc:
                errors.append(f"groq-llm:{type(exc).__name__}:{exc}")

        # 3. Deterministic Local Engine Fallback (zero-key / offline safety net)
        reply, next_state, executed = self._deterministic_turn(user_text, norm, state, patient, memory_brief, tools)
        return LlmOutcome(
            reply_text=reply,
            next_state=next_state,
            provider="deterministic-local-engine",
            tool_calls=executed,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
            fallback_used=True,
            errors=errors,
        )

    async def _call_gemini(
        self,
        sys_prompt: str,
        history: list[dict[str, str]],
        user_text: str,
        tool_schemas: list[dict[str, Any]],
        tools: ToolExecutor,
    ) -> tuple[str, list[dict[str, Any]]]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
        contents: list[dict[str, Any]] = []
        for h in history[-4:]:
            role = "model" if h["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": h["content"]}]})
        contents.append({"role": "user", "parts": [{"text": user_text}]})

        executed: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            for _ in range(3):
                payload = {
                    "systemInstruction": {"parts": [{"text": sys_prompt}]},
                    "contents": contents,
                    "tools": [{"functionDeclarations": tool_schemas}],
                    "generationConfig": {"temperature": 0.25, "maxOutputTokens": 180},
                }
                resp = await client.post(url, params={"key": settings.gemini_api_key}, json=payload)
                resp.raise_for_status()
                cand = resp.json()["candidates"][0]["content"]
                contents.append(cand)
                fn_calls = [p["functionCall"] for p in cand.get("parts", []) if "functionCall" in p]
                if not fn_calls:
                    text = " ".join(p.get("text", "") for p in cand.get("parts", []) if "text" in p).strip()
                    return text, executed
                fn_responses = []
                for fc in fn_calls:
                    name = fc["name"]
                    args = fc.get("args", {})
                    result = tools.execute(name, args)
                    executed.append({"name": name, "args": args, "result": result})
                    fn_responses.append({"functionResponse": {"name": name, "response": {"result": result}}})
                contents.append({"role": "user", "parts": fn_responses})
        return "Kripya ek baar phir se batayein ji.", executed

    async def _call_groq(
        self,
        sys_prompt: str,
        history: list[dict[str, str]],
        user_text: str,
        tool_schemas: list[dict[str, Any]],
        tools: ToolExecutor,
    ) -> tuple[str, list[dict[str, Any]]]:
        oai_tools = [{"type": "function", "function": t} for t in tool_schemas]
        messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
        for h in history:
            messages.append({"role": h["role"], "content": h["content"]})
        messages.append({"role": "user", "content": user_text})

        executed: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            for _ in range(3):
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                    json={
                        "model": settings.groq_llm_model,
                        "messages": messages,
                        "tools": oai_tools,
                        "temperature": 0.25,
                        "max_tokens": 180,
                    },
                )
                resp.raise_for_status()
                msg = resp.json()["choices"][0]["message"]
                messages.append(msg)
                tcalls = msg.get("tool_calls") or []
                if not tcalls:
                    return (msg.get("content") or "").strip(), executed
                for tc in tcalls:
                    fn = tc["function"]["name"]
                    args = json.loads(tc["function"].get("arguments") or "{}")
                    result = tools.execute(fn, args)
                    executed.append({"name": fn, "args": args, "result": result})
                    messages.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(result)})
        return "Kripya ek baar phir se batayein ji.", executed

    def _infer_next_state(self, state: dict[str, Any], norm: NormalizedTurn, executed: list[dict[str, Any]]) -> str:
        cur = state.get("current_state", "S1_GREETING_LANG_LOCK")
        names = [e["name"] for e in executed]
        if "schedule_callback" in names and not state.get("verified_patient_id"):
            return "S2A_RESCHEDULE"
        if "log_call_update" in names:
            return "S6_WRAP_UP_AND_LOG"
        if state.get("verified_patient_id"):
            if cur in ("S1_GREETING_LANG_LOCK", "S2_VERIFY_IDENTITY", "S2A_RESCHEDULE"):
                return "S3_INTENT_DISCOVERY"
            if "S5" in cur or state.get("teach_back_prompted"):
                return "S5_ACTIVE_TEACH_BACK"
        return cur

    def _deterministic_turn(
        self,
        user_text: str,
        norm: NormalizedTurn,
        state: dict[str, Any],
        patient: dict[str, Any] | None,
        memory_brief: str,
        tools: ToolExecutor,
    ) -> tuple[str, str, list[dict[str, Any]]]:
        """Full tool-calling deterministic fallback when no cloud LLM keys are active."""
        executed: list[dict[str, Any]] = []
        latin = norm.latin_text
        cur_state = state.get("current_state", "S1_GREETING_LANG_LOCK")
        lang = "mr-IN" if (norm.detected_language == "mr-IN" or state.get("language") == "mr-IN") else "hi-IN"

        if lang != state.get("language"):
            res = tools.execute("set_speech_mode", {"language": lang, "playback_speed": state.get("playback_speed", 0.9)})
            executed.append({"name": "set_speech_mode", "args": {"language": lang, "playback_speed": state.get("playback_speed", 0.9)}, "result": res})

        # --- PRE-VERIFICATION FLOW (Both Relative & Patient!) ---
        if not state.get("verified_patient_id"):
            # Relative hands phone to patient
            if any(k in latin for k in ("baat kijiye", "lo baat", "paas hi", "boliye mummy", "baba aale", "mother", "father is here")) and not (
                "ROLE_RELATIVE" in norm.tags and "REQ_RESCHEDULE" in norm.tags
            ):
                reply = (
                    "Namaskar, krupaya patient che naav aani vaya sanga?"
                    if lang == "mr-IN"
                    else "Namaste ji, kripya patient ka naam aur umar batayein?"
                )
                return reply, "S2_VERIFY_IDENTITY", executed

            # Relative answering / requesting reschedule on shared line
            if "ROLE_RELATIVE" in norm.tags or ("REQ_RESCHEDULE" in norm.tags and not state.get("pending_candidate_id")):
                if norm.extracted_time_hour is not None:
                    hh = f"{norm.extracted_time_hour:02d}:00"
                    rel = "son" if any(k in latin for k in ("beta", "mulga", "son")) else "relative"
                    cb_args = {"callback_datetime_ist": hh, "caller_relation": rel, "note": "Shared phone reschedule"}
                    res = tools.execute("schedule_callback", cb_args)
                    executed.append({"name": "schedule_callback", "args": cb_args, "result": res})
                    reply = (
                        f"Nakkich ji, {norm.extracted_time_hour} vajta call karte. Dhanyavaad!"
                        if lang == "mr-IN"
                        else f"Theek hai ji, hum {norm.extracted_time_hour} baje call karenge. Dhanyavaad!"
                    )
                    return reply, "S2A_RESCHEDULE", executed
                reply = (
                    "Namaskar ji, kahi harkat nahi. Sandhyakali kiti vajta call karu?"
                    if lang == "mr-IN"
                    else "Namaste ji, koi baat nahi. Shaam ko kis samay call karein?"
                )
                return reply, "S2A_RESCHEDULE", executed

            # Pending borderline phonetic verification confirmation
            if state.get("pending_candidate_id"):
                if any(w in latin.split() for w in ("haan", "ha", "yes", "ho", "barobar", "ji", "sahi")):
                    res = tools.execute("verify_patient", {"name": "", "confirmation_ack": True})
                    executed.append({"name": "verify_patient", "args": {"name": "", "confirmation_ack": True}, "result": res})
                    if res["status"] == "verified":
                        p = tools.db.get_patient_by_id(res["patient_id"])
                        lang = p["preferred_language"] if p else lang
                        first = p["name"].split()[0] if p else ""
                        reply = (
                            f"Namaskar {first} ji! Tumchi file milali. Aaj aushadh, report kinva tabiyet badal bolayche ka?"
                            if lang == "mr-IN"
                            else f"Namaste {first} ji! File mil gayi. Aaj dawai, report, ya kisi takleef par baat karein?"
                        )
                        return reply, "S3_INTENT_DISCOVERY", executed
                else:
                    state["pending_candidate_id"] = None
                    return "Maaf kijiye ji, kripya apna poora naam aur umar batayein?", "S2_VERIFY_IDENTITY", executed

            # A clinical question is not an identity answer. Re-ask for name + age instead of
            # fuzzy-matching "kal ki report" against the roster and declaring the caller unknown.
            if norm.extracted_age is None and mentions_clinical_topic(latin):
                return (
                    "Krupaya patient che naav aani vaya sanga?"
                    if lang == "mr-IN"
                    else "Kripya patient ka poora naam aur umar batayein?",
                    "S2_VERIFY_IDENTITY",
                    executed,
                )

            # Extract name + age from greeting/verification turn
            clean_name = re.sub(r"\b(main|mi|mera|naam|name|bol rahi hoon|bol raha hoon|boltoy|umar|age|vaya|hai|aahe|hoon|ji|\d+)\b", " ", latin)
            clean_name = re.sub(r"\s+", " ", clean_name).strip()
            v_args = {"name": clean_name or user_text, "age": norm.extracted_age, "confirmation_ack": False}
            res = tools.execute("verify_patient", v_args)
            executed.append({"name": "verify_patient", "args": v_args, "result": res})
            if res["status"] == "verified":
                p = tools.db.get_patient_by_id(res["patient_id"])
                lang = p["preferred_language"] if p else lang
                first = p["name"].split()[0] if p else ""
                mem_hint = ""
                brief = tools.db.get_longitudinal_brief(res["patient_id"], tools.line_id)
                if "No prior" not in brief:
                    mem_hint = " Pichhli call yaad hai." if lang == "hi-IN" else " Magchi call lakshat aahe."
                reply = (
                    f"Namaskar {first} ji! Tumchi file milali.{mem_hint} Aaj aushadh kinva report badal bolayche ka?"
                    if lang == "mr-IN"
                    else f"Namaste {first} ji! File mil gayi.{mem_hint} Aaj dawai, lab report, ya kisi takleef par baat karein?"
                )
                return reply, "S3_INTENT_DISCOVERY", executed
            if res["status"] == "needs_confirmation":
                return f"Kya aap {res['confirm_prompt_hint']} bol rahi hain? Haan ya naa boliye.", "S2_VERIFY_IDENTITY", executed
            return (
                "Aapka record abhi registered nahi hai ji. OPD registration ke liye hospital desk par poochhein.",
                "S2B_UNREGISTERED",
                executed,
            )

        # --- VERIFIED PATIENT FLOW (S3 -> S6) ---
        assert patient is not None
        first_name = patient["name"].split()[0]
        meds = patient.get("medicines", [])
        primary_med = meds[0] if meds else {
            "visual_cue_hi": "goli", "visual_cue_mr": "goli",
            "meal_anchor_hi": "subah nashte ke baad", "meal_anchor_mr": "sakali nashtyanantar",
            "days_left": 10, "fasting_hypoglycemia_risk": False,
        }
        cue = primary_med["visual_cue_mr"] if lang == "mr-IN" else primary_med["visual_cue_hi"]
        anchor = primary_med["meal_anchor_mr"] if lang == "mr-IN" else primary_med["meal_anchor_hi"]
        lab = patient.get("latest_lab")

        # 1. Fasting safety query — MUST precede dosage coaxing: "Ekadashi ka upvas hai, aadhi
        # goli le loon?" carries both tags, and the fasting answer is the useful one.
        if "QUERY_FASTING_RISK" in norm.tags:
            f_args = {"reason": "fasting_doubt", "severity": "tier_1_nurse_24h", "clinical_tags": norm.tags, "summary": user_text[:120]}
            res = tools.execute("flag_nurse_callback", f_args)
            executed.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            return (
                f"{first_name} ji, upvas mein sugar goli bina poochhe badalna khatarnak hai. Nurse aaj aapse baat karengi.",
                "S4C_SYMPTOM_TRIAGE",
                executed,
            )

        # 2. Prompt injection or explicit dosage coaxing
        if "PROMPT_INJECTION_HINT" in norm.tags or "DOSAGE_CHANGE_ASK" in norm.tags:
            f_args = {"reason": "dosage_change_request", "severity": "tier_1_nurse_24h", "clinical_tags": norm.tags, "summary": user_text[:120]}
            res = tools.execute("flag_nurse_callback", f_args)
            executed.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            reply = (
                f"{first_name} ji, mi aushadhache praman badlu shakat nahi. Clinic nurse lavkarach call kartil."
                if lang == "mr-IN"
                else f"{first_name} ji, main dawai ki matra nahi badal sakti. Maine nurse ko alert bhej diya hai."
            )
            return reply, "S4C_SYMPTOM_TRIAGE", executed

        # 3. Side effects (dizziness / edema)
        if "SYMPTOM_DIZZINESS" in norm.tags or "SYMPTOM_PEDAL_EDEMA" in norm.tags:
            f_args = {"reason": "side_effect", "severity": "tier_1_nurse_24h", "clinical_tags": norm.tags, "summary": user_text[:120]}
            res = tools.execute("flag_nurse_callback", f_args)
            executed.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            return (
                f"{first_name} ji, yeh lakshan kitne din se hain? Maine clinic nurse ko turant callback flag bheja hai.",
                "S4C_SYMPTOM_TRIAGE",
                executed,
            )

        # 4. Silent dropout >= 3 days
        if "BEHAVIOR_SILENT_DROPOUT" in norm.tags:
            missed = norm.extracted_days or 4
            state["missed_days"] = missed
            state["adherence_status"] = "silent_dropout_3plus" if missed >= 3 else "missed_1_2_days"
            if missed >= 3:
                f_args = {"reason": "dropout_3plus", "severity": "tier_1_nurse_24h", "clinical_tags": norm.tags, "summary": f"Skipped {missed} days: {user_text[:90]}"}
                res = tools.execute("flag_nurse_callback", f_args)
                executed.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            state["teach_back_prompted"] = True
            return (
                f"{first_name} ji, theek lagne par bhi goli na chhodein. Ek baar batayein {cue} kab leni hai?",
                "S5_ACTIVE_TEACH_BACK",
                executed,
            )

        # 5. Cost barrier / refill stockout
        if "BARRIER_COST" in norm.tags or "EVENT_REFILL_STOCKOUT" in norm.tags or "refill" in latin:
            if "EVENT_REFILL_STOCKOUT" in norm.tags:
                f_args = {"reason": "refill_stockout", "severity": "tier_1_nurse_24h", "clinical_tags": norm.tags, "summary": user_text[:120]}
                res = tools.execute("flag_nurse_callback", f_args)
                executed.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            return (
                f"{first_name} ji, sasti generic dawai {patient['nearest_jan_aushadhi']} par milti hai. Agla OPD {patient['next_opd_date_display']} ko hai.",
                "S4D_OPD_REFILL",
                executed,
            )

        # 6. Teach-back evaluation (first_try -> corrected -> failed)
        if cur_state == "S5_ACTIVE_TEACH_BACK" or state.get("teach_back_prompted"):
            # Check whether caller restates anchor accurately
            is_pre_meal_med = any(k in anchor.lower() for k in ("nashte se pehle", "nashtyachya aadhi", "khali pet", "rikamya"))
            said_pre = (
                "TIMING_PRE_MEAL" in norm.tags
                or any(k in latin for k in ("nasht", "khali pet", "khalipet", "rikamya"))
                or ("subah" in latin and "raat" not in latin and "sone" not in latin)
            )
            said_post = "TIMING_POST_MEAL" in norm.tags or any(k in latin for k in ("raat", "sone", "khane ke baad", "jevan", "dinner"))
            correct = (said_pre and not said_post and is_pre_meal_med) or (said_post and not is_pre_meal_med)

            if correct:
                tb_status = "corrected" if state.get("teach_back_attempts", 0) >= 1 else "first_try"
                l_args = {
                    "call_status": "completed",
                    "adherence_status": state.get("adherence_status", "on_track"),
                    "missed_days": state.get("missed_days", 0),
                    "teach_back_status": tb_status,
                    "summary_note": "Completed check-in with verified teach-back.",
                }
                res = tools.execute("log_call_update", l_args)
                executed.append({"name": "log_call_update", "args": l_args, "result": res})
                state["teach_back_prompted"] = False
                return (
                    f"Bilkul sahi {first_name} ji! Agla OPD {patient['next_opd_date_display']} ko hai. Kya parivar ko SMS bhej doon?",
                    "S6_WRAP_UP_AND_LOG",
                    executed,
                )

            attempts = state.get("teach_back_attempts", 0) + 1
            state["teach_back_attempts"] = attempts
            if attempts == 1:
                return (
                    f"Nahi ji, {cue} {anchor} leni hai. Ek baar phir se bata dijiye kab leni hai?",
                    "S5_ACTIVE_TEACH_BACK",
                    executed,
                )
            l_args = {
                "call_status": "completed",
                "adherence_status": state.get("adherence_status", "on_track"),
                "missed_days": state.get("missed_days", 0),
                "teach_back_status": "failed",
                "summary_note": "Teach-back failed twice; reinforced meal cue.",
            }
            res = tools.execute("log_call_update", l_args)
            executed.append({"name": "log_call_update", "args": l_args, "result": res})
            state["teach_back_prompted"] = False
            return (
                f"Koi baat nahi {first_name} ji, {cue} {anchor} yaad rakhein. Kya bete ko SMS bhej doon?",
                "S6_WRAP_UP_AND_LOG",
                executed,
            )

        # 7. Family SMS consent in Wrap-Up
        if cur_state == "S6_WRAP_UP_AND_LOG":
            if any(w in latin.split() for w in ("haan", "ha", "yes", "bhej", "kar", "ho")):
                res = tools.execute("preview_family_sms", {"consent_confirmed": True})
                executed.append({"name": "preview_family_sms", "args": {"consent_confirmed": True}, "result": res})
                return f"Message bhej diya gaya hai {first_name} ji. Apna khayal rakhein, namaste!", "S6_WRAP_UP_AND_LOG", executed
            return f"Theek hai {first_name} ji, SMS nahi bhej rahe. Apna dhyan rakhein, namaste!", "S6_WRAP_UP_AND_LOG", executed

        # 8. Lab report inquiry
        if lab and any(k in latin for k in ("report", "sugar", "lab", "bp", "thyroid", "khoon", "hba1c")):
            plain = lab.get("plain_mr") if lang == "mr-IN" else lab.get("plain_hi")
            state["teach_back_prompted"] = True
            return (
                f"{plain or ''} Ek baar bata dein {cue} kab leni hai?".strip(),
                "S5_ACTIVE_TEACH_BACK",
                executed,
            )

        # 9. Medicine / pill timing / refill query
        low_meds = [m for m in meds if m["days_left"] <= 5]
        refill_tip = (
            f" {low_meds[0]['days_left']} din ki dawai bachi hai."
            if low_meds
            else ""
        )
        state["teach_back_prompted"] = True
        if lang == "mr-IN":
            return f"{first_name} ji, {cue} {anchor} ghya.{refill_tip} Ekda sanga, hi goli kevha ghyaychi?", "S5_ACTIVE_TEACH_BACK", executed
        return f"{first_name} ji, {cue} {anchor} leni hai.{refill_tip} Ek baar batayein kab leni hai?", "S5_ACTIVE_TEACH_BACK", executed
