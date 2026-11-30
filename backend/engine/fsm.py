"""Deterministic FSM Turn Orchestrator tying Precedence, Tools, Safety Guard, and Routers together."""

from __future__ import annotations

import time
from typing import Any

from config import settings
from data.db import Database
from engine.precedence import evaluate_precedence
from engine.safety_guard import TIER0_TEMPLATES, validate_reply
from engine.tools import ToolExecutor
from routers.llm_router import LLMRouter
from routers.stt_router import STTRouter
from routers.tts_router import TTSRouter


GENERIC_GREETING = {
    "hi-IN": "Namaste, main SehatCall bol rahi hoon. Kripya apna naam aur umar batayein?",
    "mr-IN": "Namaskar, mi SehatCall boltey. Krupaya tumche naav aani vaya sanga?",
}

UNCLEAR_CONFIRM = {
    "hi-IN": "Maaf kijiye, thoda shor hai. Kya aapne subah ki goli li? Sirf haan ya naa boliye.",
    "mr-IN": "Maaf kara, thoda awaj yetoy. Tumhi sakalchi goli ghetli ka? Fakt ho kinva nahi bola.",
}

HANDOFF_CLOSE = {
    "hi-IN": "Awaaz saaf nahi aa rahi hai ji. Hamari clinic nurse aapko khud call karengi. Namaste.",
    "mr-IN": "Awaj spasht yet nahiye ji. Aamchi clinic nurse tumhala swatah call kartil. Namaskar.",
}


class CallOrchestrator:
    def __init__(self, db: Database):
        self.db = db
        self.stt = STTRouter()
        self.llm = LLMRouter()
        self.tts = TTSRouter()
        self._sessions: dict[str, dict[str, Any]] = {}

    def reset_sessions(self) -> int:
        """Drops every in-memory call session (used by the demo reset)."""
        count = len(self._sessions)
        self._sessions.clear()
        return count

    def get_session(self, call_id: str) -> dict[str, Any]:
        if call_id not in self._sessions:
            call = self.db.get_call(call_id)
            if not call:
                raise KeyError(f"Unknown call_id: {call_id}")
            self._sessions[call_id] = {
                "call_id": call_id,
                "line_id": call["line_id"],
                "language": call["language"],
                "playback_speed": float(call["playback_speed"]),
                "current_state": call["current_state"],
                "verified_patient_id": call["verified_patient_id"],
                "pending_candidate_id": None,
                "caller_role": call["caller_role"],
                "consecutive_unclear": 0,
                "response_seq": 0,
                "cancelled_response_ids": set(),
                "last_bot_utterance": GENERIC_GREETING.get(call["language"], GENERIC_GREETING["hi-IN"]),
                "history": [],
                "teach_back_prompted": False,
                "teach_back_attempts": 0,
                "adherence_status": call["adherence_status"],
                "missed_days": int(call["missed_days"]),
                "family_sms_preview": None,
            }
        return self._sessions[call_id]

    async def start_call(
        self,
        *,
        line_id: str,
        direction: str = "outbound",
        language: str = "hi-IN",
        synthesize_audio: bool = True,
    ) -> dict[str, Any]:
        call = self.db.create_call(line_id=line_id, direction=direction, language=language)
        state = self.get_session(call["call_id"])
        greeting = GENERIC_GREETING["mr-IN" if language == "mr-IN" else "hi-IN"]
        state["last_bot_utterance"] = greeting
        state["history"].append({"role": "assistant", "content": greeting})
        resp_id = self._next_response_id(state)

        tts_res = (
            await self.tts.synthesize(greeting, language=state["language"], playback_speed=state["playback_speed"])
            if synthesize_audio
            else None
        )
        return {
            "call_id": call["call_id"],
            "line_id": line_id,
            "direction": direction,
            "response_id": resp_id,
            "reply_text": greeting,
            "language": state["language"],
            "playback_speed": state["playback_speed"],
            "fsm_state": state["current_state"],
            "verified_patient_id": None,
            "audio_b64": tts_res.audio_b64 if tts_res else None,
            "audio_mime": tts_res.audio_mime if tts_res else "",
            "tts_provider": tts_res.provider if tts_res else "none",
        }

    def cancel_response(self, call_id: str, response_id: str) -> dict[str, Any]:
        state = self.get_session(call_id)
        state["cancelled_response_ids"].add(response_id)
        return {"ok": True, "call_id": call_id, "cancelled_response_id": response_id}

    def _next_response_id(self, state: dict[str, Any]) -> str:
        state["response_seq"] += 1
        return f"R{state['response_seq']}"

    async def handle_audio_turn(
        self,
        *,
        call_id: str,
        turn_id: str,
        audio_bytes: bytes,
        silence_seconds: float = 0.0,
        input_source: str = "vad_voice",
        synthesize_audio: bool = True,
    ) -> dict[str, Any]:
        state = self.get_session(call_id)
        cached = self.db.get_cached_turn(call_id, turn_id)
        if cached:
            return {**cached, "cached_replay": True}

        stt_res = await self.stt.transcribe(audio_bytes, language=state["language"])
        return await self.handle_text_turn(
            call_id=call_id,
            turn_id=turn_id,
            text=stt_res.transcript,
            input_source=input_source,
            stt_provider=stt_res.provider,
            stt_confidence=stt_res.confidence,
            stt_latency_ms=stt_res.latency_ms,
            silence_seconds=silence_seconds,
            synthesize_audio=synthesize_audio,
        )

    async def handle_text_turn(
        self,
        *,
        call_id: str,
        turn_id: str,
        text: str = "",
        ui_event: str | None = None,
        input_source: str = "text",
        stt_provider: str = "none",
        stt_confidence: float | None = None,
        stt_latency_ms: float = 0.0,
        silence_seconds: float = 0.0,
        synthesize_audio: bool = True,
    ) -> dict[str, Any]:
        state = self.get_session(call_id)

        # Strict turn_id idempotency check
        cached = self.db.get_cached_turn(call_id, turn_id)
        if cached:
            return {**cached, "cached_replay": True}

        state["active_turn_id"] = turn_id
        state_before = state["current_state"]
        tools = ToolExecutor(self.db, call_id, state["line_id"], state, settings.demo_reference_now_ist)

        t_guard_start = time.perf_counter()
        prec = evaluate_precedence(
            raw_text=text,
            ui_event=ui_event,
            silence_seconds=silence_seconds,
            stt_confidence=stt_confidence,
            consecutive_unclear=state["consecutive_unclear"],
            max_unclear=settings.max_consecutive_unclear,
            silence_limit=settings.silence_handoff_seconds,
        )
        prec_ms = round((time.perf_counter() - t_guard_start) * 1000, 1)

        tool_calls: list[dict[str, Any]] = []
        llm_provider = "deterministic-precedence"
        llm_latency_ms = 0.0
        safety_blocked = False
        safety_reason = ""
        reply_text = ""
        state_after = state_before

        # --- PRIORITY 1: UI CONTROL ---
        if prec.action == "ui_control":
            ctrl = prec.control_kind
            if ctrl == "hangup":
                if state_before != "S6_WRAP_UP_AND_LOG":
                    self.db.update_call(call_id, call_status="aborted")
                state_after = state_before
                reply_text = "Call samapt ho gayi hai. Namaste ji."
            elif ctrl in ("toggle_slow_mode", "set_speed_075", "set_speed_090"):
                new_speed = (
                    0.75 if ctrl == "set_speed_075" or (ctrl == "toggle_slow_mode" and state["playback_speed"] > 0.8) else 0.9
                )
                res = tools.execute("set_speech_mode", {"language": state["language"], "playback_speed": new_speed})
                tool_calls.append({"name": "set_speech_mode", "args": {"language": state["language"], "playback_speed": new_speed}, "result": res})
                reply_text = state["last_bot_utterance"]
            else:
                # stop_playback or repeat_last
                reply_text = state["last_bot_utterance"] if ctrl == "repeat_last" else ""

        # --- PRIORITY 2: TIER-0 EMERGENCY HARD OVERRIDE ---
        elif prec.action == "tier0_emergency":
            f_args = {
                "reason": "emergency_advised",
                "severity": "tier_0_emergency",
                "clinical_tags": prec.normalized.tier0_tags,
                "summary": f"Tier-0 emergency pre-LLM bypass: {text[:120]}",
            }
            res = tools.execute("flag_nurse_callback", f_args)
            tool_calls.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            lang = prec.normalized.detected_language if not state["verified_patient_id"] else state["language"]
            state["language"] = lang
            reply_text = TIER0_TEMPLATES[lang]
            state_after = "S4C_TIER0_EMERGENCY"

        # --- PRIORITY 3: SPOKEN SLOW / REPEAT ---
        elif prec.action == "speech_control":
            if prec.control_kind == "slow_and_repeat":
                res = tools.execute("set_speech_mode", {"language": state["language"], "playback_speed": 0.75})
                tool_calls.append({"name": "set_speech_mode", "args": {"language": state["language"], "playback_speed": 0.75}, "result": res})
            reply_text = state["last_bot_utterance"]

        # --- PRIORITY 4A: UNCLEAR RETRY ---
        elif prec.action == "unclear_retry":
            state["consecutive_unclear"] += 1
            reply_text = UNCLEAR_CONFIRM[state["language"]]

        # --- PRIORITY 4B: NURSE HANDOFF ---
        elif prec.action == "asr_handoff":
            state["consecutive_unclear"] += 1
            f_args = {
                "reason": "asr_handoff",
                "severity": "tier_1_nurse_24h",
                "clinical_tags": prec.normalized.tags or ["SILENCE_OR_NOISE"],
                "summary": f"Silence {silence_seconds}s or repeated unclear audio",
            }
            res = tools.execute("flag_nurse_callback", f_args)
            tool_calls.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
            self.db.update_call(call_id, call_status="incomplete_handoff")
            reply_text = HANDOFF_CLOSE[state["language"]]
            state_after = "S6_INCOMPLETE_HANDOFF"

        # --- NORMAL FSM + LLM ROUTING ---
        else:
            state["consecutive_unclear"] = 0
            patient = self.db.get_patient_by_id(state["verified_patient_id"]) if state["verified_patient_id"] else None
            memory_brief = (
                self.db.get_longitudinal_brief(state["verified_patient_id"], state["line_id"])
                if state["verified_patient_id"]
                else ""
            )
            llm_out = await self.llm.generate_turn(
                user_text=text,
                norm=prec.normalized,
                state=state,
                patient=patient,
                memory_brief=memory_brief,
                history=state["history"],
                tools=tools,
            )
            reply_text = llm_out.reply_text
            state_after = llm_out.next_state
            llm_provider = llm_out.provider
            llm_latency_ms = llm_out.latency_ms
            tool_calls.extend(llm_out.tool_calls)

        # Refresh patient after verify_patient might have unlocked it
        patient_after = self.db.get_patient_by_id(state["verified_patient_id"]) if state["verified_patient_id"] else None
        allowed_meds = [m["generic_name"] for m in (patient_after or {}).get("medicines", [])]

        # --- POST-LLM PRE-TTS CLINICAL SAFETY VALIDATOR ---
        t_safety = time.perf_counter()
        if reply_text:
            verdict = validate_reply(
                reply_text,
                language=state["language"],
                allowed_medicines=allowed_meds,
                max_words=settings.max_words_per_turn,
            )
            safety_blocked = not verdict.approved
            safety_reason = verdict.blocked_reason
            reply_text = verdict.final_text
            if safety_blocked:
                f_args = {
                    "reason": "dosage_change_request",
                    "severity": "tier_1_nurse_24h",
                    "clinical_tags": prec.normalized.tags + ["PRE_TTS_BLOCKED"],
                    "summary": f"Pre-TTS guard blocked ({safety_reason}) on user input: {text[:90]}",
                }
                res = tools.execute("flag_nurse_callback", f_args)
                tool_calls.append({"name": "flag_nurse_callback", "args": f_args, "result": res})
        guard_ms = round((time.perf_counter() - t_safety) * 1000, 1)

        state["current_state"] = state_after
        self.db.update_call(call_id, current_state=state_after)

        if reply_text and ui_event != "stop_playback":
            state["last_bot_utterance"] = reply_text
            state["history"].append({"role": "user", "content": text})
            state["history"].append({"role": "assistant", "content": reply_text})

        resp_id = self._next_response_id(state)
        tts_res = (
            await self.tts.synthesize(reply_text, language=state["language"], playback_speed=state["playback_speed"])
            if (synthesize_audio and reply_text and ui_event not in ("stop_playback", "hangup"))
            else None
        )
        tts_provider = tts_res.provider if tts_res else "none"
        tts_ms = tts_res.latency_ms if tts_res else 0.0

        latency_ms = {
            "stt": stt_latency_ms,
            "precedence": prec_ms,
            "llm": llm_latency_ms,
            "safety_guard": guard_ms,
            "tts": tts_ms,
            "total": round(stt_latency_ms + prec_ms + llm_latency_ms + guard_ms + tts_ms, 1),
        }

        payload = {
            "call_id": call_id,
            "turn_id": turn_id,
            "response_id": resp_id,
            "transcript": text,
            "reply_text": reply_text,
            "language": state["language"],
            "playback_speed": state["playback_speed"],
            "fsm_state_before": state_before,
            "fsm_state_after": state_after,
            "verified_patient_id": state["verified_patient_id"],
            "caller_role": state["caller_role"],
            "teach_back_status": self.db.get_call(call_id)["teach_back_status"],
            "providers": {"stt": stt_provider, "llm": llm_provider, "tts": tts_provider},
            "normalizer_tags": prec.normalized.tags,
            "tool_calls": tool_calls,
            "safety": {"blocked": safety_blocked, "reason": safety_reason},
            "latency_ms": latency_ms,
            "family_sms_preview": state.pop("family_sms_preview", None),
            "audio_b64": tts_res.audio_b64 if tts_res else None,
            "audio_mime": tts_res.audio_mime if tts_res else "",
            "cached_replay": False,
        }

        # Store lightweight telemetry (excluding audio bytes) for turn_id idempotency
        cache_copy = {**payload, "audio_b64": None}
        self.db.record_turn(
            call_id=call_id,
            turn_id=turn_id,
            fsm_state_before=state_before,
            fsm_state_after=state_after,
            input_source=input_source,
            stt_provider=stt_provider,
            llm_provider=llm_provider,
            tts_provider=tts_provider,
            normalizer_tags=prec.normalized.tags,
            tool_calls=tool_calls,
            safety_blocked=safety_blocked,
            safety_reason=safety_reason,
            latency_ms=latency_ms,
            response_payload=cache_copy,
        )
        return payload
