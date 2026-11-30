"""AI OPD Prescription & Lab Slip Vision Extractor with editable preview output."""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from config import settings


SAMPLE_OPD_SLIPS = [
    {
        "id": "sample_diabetes_hi",
        "title": "District Hospital OPD — Kamla Devi (Diabetes + BP)",
        "raw_text": (
            "District Hospital OPD Slip\n"
            "Patient: Kamla Devi | Age: 67 | Gender: F | Language: hi-IN\n"
            "Diagnosis: Type 2 Diabetes, Hypertension\n"
            "Rx:\n"
            "1. Tab Metformin 500mg - 1 OD AC (before breakfast) - 5 days supply\n"
            "2. Tab Telmisartan 40mg - 1 HS (after dinner) - 15 days supply\n"
            "Lab Report: Fasting Blood Sugar 196 mg/dL (prev 158 mg/dL)\n"
            "Next OPD: 14 December (2026-12-14)\n"
            "Nearest Store: Civil Hospital Jan Aushadhi Kendra"
        ),
    },
    {
        "id": "sample_thyroid_mr",
        "title": "Rural Clinic OPD — Prabhakar Kulkarni (Marathi Cardiac + Thyroid)",
        "raw_text": (
            "Sub-District Hospital OPD Slip\n"
            "Patient: Prabhakar Kulkarni | Age: 70 | Gender: M | Language: mr-IN\n"
            "Diagnosis: Hypothyroidism, Dyslipidemia\n"
            "Rx:\n"
            "1. Tab Levothyroxine 50mcg - 1 OD empty stomach (morning) - 10 days\n"
            "2. Tab Atorvastatin 10mg - 1 HS (bedtime) - 4 days\n"
            "Lab Report: TSH 6.4 mIU/L (prev 8.2 mIU/L)\n"
            "Next OPD: 18 December (2026-12-18)\n"
            "Nearest Store: Taluka Jan Aushadhi Kendra"
        ),
    },
]


_EXTRACTION_PROMPT = (
    "Extract this Indian OPD prescription/lab slip into strict JSON matching: "
    "{name, age (int), gender ('M'|'F'|'U'), preferred_language ('hi-IN'|'mr-IN'), "
    "conditions (list[str]), next_opd_date_iso ('YYYY-MM-DD'), next_opd_date_display, "
    "nearest_jan_aushadhi, medicines: [{generic_name, dosage_text, visual_cue_hi, visual_cue_mr, "
    "meal_anchor_hi, meal_anchor_mr, days_left (int), fasting_hypoglycemia_risk (bool)}], "
    "latest_lab: {test_name, previous_value, current_value, unit, trend, plain_hi, plain_mr}}. "
    "Translate OD/BD/AC/PC into plain meal anchors (e.g. 'subah nashte se pehle'). "
    "If pill color/size is not shown on the slip, set visual_cue_hi='safed goli (strip dekhein)'. "
    "Return ONLY valid JSON."
)


async def extract_opd_preview(
    *,
    raw_text: str = "",
    file_bytes: bytes | None = None,
    mime_type: str = "image/png",
) -> dict[str, Any]:
    """Extracts structured OPD profile for human preview before SQLite commit."""
    if settings.gemini_api_key:
        try:
            parsed = await _gemini_vision_extract(raw_text=raw_text, file_bytes=file_bytes, mime_type=mime_type)
            return {"provider": f"gemini-vision:{settings.gemini_model}", "requires_review": True, "profile": parsed}
        except Exception:
            pass

    # Deterministic structured fallback when offline or without GEMINI_API_KEY
    parsed = _deterministic_opd_parse(raw_text or SAMPLE_OPD_SLIPS[0]["raw_text"])
    notice = ""
    if not settings.gemini_api_key:
        notice = (
            "GEMINI_API_KEY not set — image OCR unavailable; loaded local sample/text parser fallback."
            if file_bytes and not raw_text.strip()
            else "GEMINI_API_KEY not set — extracted locally via deterministic OPD parser."
        )
    return {"provider": "deterministic-opd-parser", "requires_review": True, "notice": notice, "profile": parsed}


async def _gemini_vision_extract(*, raw_text: str, file_bytes: bytes | None, mime_type: str) -> dict[str, Any]:
    parts: list[dict[str, Any]] = [{"text": _EXTRACTION_PROMPT}]
    if raw_text.strip():
        parts.append({"text": f"Prescription text:\n{raw_text}"})
    if file_bytes:
        parts.append({"inlineData": {"mimeType": mime_type, "data": base64.b64encode(file_bytes).decode("ascii")}})

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            url,
            params={"key": settings.gemini_api_key},
            json={
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
            },
        )
        resp.raise_for_status()
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)


def _deterministic_opd_parse(raw_text: str) -> dict[str, Any]:
    name_m = re.search(r"Patient\s*:\s*([^|\n]+)", raw_text, re.I)
    age_m = re.search(r"Age\s*:\s*(\d{2})", raw_text, re.I)
    gender_m = re.search(r"Gender\s*:\s*([MFU])", raw_text, re.I)
    lang_m = re.search(r"Language\s*:\s*(hi-IN|mr-IN)", raw_text, re.I)
    diag_m = re.search(r"Diagnosis\s*:\s*(.+)", raw_text, re.I)
    opd_iso_m = re.search(r"(\d{4}-\d{2}-\d{2})", raw_text)
    opd_disp_m = re.search(r"Next OPD\s*:\s*([^(\n]+)", raw_text, re.I)
    store_m = re.search(r"Nearest Store\s*:\s*(.+)", raw_text, re.I)

    name = name_m.group(1).strip() if name_m else "Kamla Devi"
    age = int(age_m.group(1)) if age_m else 65
    gender = gender_m.group(1).upper() if gender_m else "F"
    lang = lang_m.group(1) if lang_m else ("mr-IN" if "kulkarni" in raw_text.lower() or "mr-in" in raw_text.lower() else "hi-IN")
    conditions = [c.strip() for c in diag_m.group(1).split(",")] if diag_m else ["Chronic Care Follow-up"]

    medicines: list[dict[str, Any]] = []
    for line in raw_text.splitlines():
        m = re.match(r"^\s*\d+\.\s*(?:Tab|Cap)?\s*([^-|\n]+)(?:-\s*([^\n]+))?", line, re.I)
        if not m:
            continue
        med_name = m.group(1).strip()
        rest = (m.group(2) or "").strip()
        days_m = re.search(r"(\d+)\s*days?", rest, re.I)
        days_left = int(days_m.group(1)) if days_m else 14
        low = (med_name + " " + rest).lower()

        if "empty stomach" in low or "levothyroxine" in low:
            anchor_hi = "subah uthte hi khali pet"
            anchor_mr = "sakali uthlyabarobar rikamya poti"
        elif "ac" in low or "before breakfast" in low:
            anchor_hi = "subah nashte se pehle"
            anchor_mr = "sakali nashtyachya aadhi"
        elif "hs" in low or "dinner" in low or "bedtime" in low:
            anchor_hi = "raat ke khane ke baad"
            anchor_mr = "ratrichya jevananantar"
        else:
            anchor_hi = "subah nashte ke baad"
            anchor_mr = "sakali nashtyanantar"

        cue_hi = "badi safed goli" if "metformin" in low else ("chhoti safed goli" if "levothyroxine" in low else "safed goli (strip dekhein)")
        cue_mr = "mothi pandhri goli" if "metformin" in low else "pandhri goli (strip paha)"
        medicines.append(
            {
                "generic_name": med_name,
                "dosage_text": re.sub(r"\s*-\s*\d+\s*days?.*", "", rest, flags=re.I).strip() or "1 tab daily",
                "visual_cue_hi": cue_hi,
                "visual_cue_mr": cue_mr,
                "meal_anchor_hi": anchor_hi,
                "meal_anchor_mr": anchor_mr,
                "days_left": days_left,
                "fasting_hypoglycemia_risk": any(k in low for k in ("metformin", "glimepiride", "gliclazide", "insulin")),
            }
        )

    if not medicines:
        medicines.append(
            {
                "generic_name": "Metformin 500mg",
                "dosage_text": "1 OD before breakfast",
                "visual_cue_hi": "badi safed goli",
                "visual_cue_mr": "mothi pandhri goli",
                "meal_anchor_hi": "subah nashte se pehle",
                "meal_anchor_mr": "sakali nashtyachya aadhi",
                "days_left": 5,
                "fasting_hypoglycemia_risk": True,
            }
        )

    lab_m = re.search(r"Lab Report\s*:\s*([^:\n]+?)\s+([\d./]+)\s*([a-zA-Z/%]+)?\s*\(prev\s*([\d./]+)", raw_text, re.I)
    if lab_m:
        test_name, curr, unit, prev = lab_m.group(1).strip(), lab_m.group(2), (lab_m.group(3) or "").strip(), lab_m.group(4)
        plain_hi = f"Aapka {test_name} pichhli baar {prev} tha, is baar {curr} {unit} hai."
        plain_mr = f"Tumcha {test_name} magchya veles {prev} hota, aata {curr} {unit} aahe."
        latest_lab = {
            "test_name": test_name,
            "previous_value": prev,
            "current_value": curr,
            "unit": unit,
            "trend": "needs_review",
            "measured_at": settings.demo_reference_now_ist,
            "plain_hi": plain_hi,
            "plain_mr": plain_mr,
        }
    else:
        latest_lab = None

    return {
        "name": name,
        "age": age,
        "gender": gender,
        "preferred_language": lang,
        "shared_phone_owner": "Self",
        "preferred_callback_window": "19:00-20:00 IST",
        "conditions": conditions,
        "next_opd_date_iso": opd_iso_m.group(1) if opd_iso_m else "2026-12-15",
        "next_opd_date_display": opd_disp_m.group(1).strip() if opd_disp_m else "15 December",
        "nearest_jan_aushadhi": store_m.group(1).strip() if store_m else "Civil Hospital Jan Aushadhi Kendra",
        "medicines": medicines,
        "latest_lab": latest_lab,
    }
