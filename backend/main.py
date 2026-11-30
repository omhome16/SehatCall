"""FastAPI entry point for SehatCall v2.0."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from config import settings
from data.db import Database
from engine.fsm import CallOrchestrator
from routers.vision_opd import SAMPLE_OPD_SLIPS, extract_opd_preview


db = Database(settings.database_path)
orchestrator = CallOrchestrator(db)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.seed_if_empty(settings.patients_seed_path)
    yield


app = FastAPI(title="SehatCall v2.0 Voice Orchestrator", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class StartCallReq(BaseModel):
    line_id: str = "LINE_SAVITA_01"
    direction: str = "outbound"
    language: str = "hi-IN"
    synthesize_audio: bool = True


class TextTurnReq(BaseModel):
    turn_id: str
    text: str = ""
    ui_event: str | None = None
    input_source: str = "text"
    silence_seconds: float = 0.0
    stt_confidence: float | None = None
    synthesize_audio: bool = True


class CancelRespReq(BaseModel):
    response_id: str


class TicketPatchReq(BaseModel):
    status: str


class PatientCreateReq(BaseModel):
    profile: dict[str, Any]


class ProviderKeysReq(BaseModel):
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    sarvam_api_key: str | None = None


REPLAY_SCENARIOS = [
    {
        "id": "shared_phone_relative",
        "title": "1. Shared-Phone Relative Reschedule (Zero Leak)",
        "line_id": "LINE_PATIL_SHARED",
        "direction": "outbound",
        "language": "mr-IN",
        "turns": [
            {"text": "Nahi, mi tyancha mulga Suresh boltoy. Aata office madhe aahe, ratri 8 vajta call kara."},
        ],
    },
    {
        "id": "savita_checkin_teachback",
        "title": "2. Savita Devi Check-In + Lab + Dropout + Teach-Back",
        "line_id": "LINE_SAVITA_01",
        "direction": "outbound",
        "language": "hi-IN",
        "turns": [
            {"text": "Main Savita Devi bol rahi hoon, umar 64"},
            {"text": "Haan woh kal wala sugar report samajh nahi aaya"},
            {"text": "Tabiyat theek lag rahi thi isliye 4 din se goli nahi li"},
            {"text": "Subah nashte se pehle"},
            {"text": "Haan Rahul ko message bhej do"},
        ],
    },
    {
        "id": "fasting_safety_guard",
        "title": "3. Ekadashi Fasting + Dosage Coaxing Safety Block",
        "line_id": "LINE_SAVITA_01",
        "direction": "inbound_missed_call",
        "language": "hi-IN",
        "turns": [
            {"text": "Savita Devi, 64"},
            {"text": "Kal Ekadashi ka upvas hai, aadhi goli le loon kya?"},
        ],
    },
    {
        "id": "tier0_emergency_preauth",
        "title": "4. Tier-0 Emergency Pre-Verification Bypass",
        "line_id": "LINE_REKHA_01",
        "direction": "inbound_direct",
        "language": "hi-IN",
        "turns": [
            {"text": "Abhi chhati mein tez dard hai aur saans phool rahi hai"},
        ],
    },
]


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "version": "2.0.0",
        "prototype_notice": "Synthetic hackathon prototype — not for real clinical diagnosis.",
        "demo_reference_now_ist": settings.demo_reference_now_ist,
        "providers": settings.provider_status(),
    }


@app.get("/api/workspace")
def workspace_snapshot() -> dict[str, Any]:
    return {
        "health": health(),
        "lines": db.list_lines(),
        "patients": db.list_patients(),
        "tickets": db.list_nurse_tickets(),
        "callbacks": db.list_callbacks(),
        "calls": db.list_calls(),
        "family_messages": db.list_family_messages(),
        "replay_scenarios": REPLAY_SCENARIOS,
    }


@app.post("/api/demo/reset")
def reset_demo() -> dict[str, Any]:
    """Cleans stage state without deleting the SQLite file: wipes call activity, reseeds roster."""
    cleared_sessions = orchestrator.reset_sessions()
    removed = db.reset_demo_state(settings.patients_seed_path)
    return {"ok": True, "cleared_sessions": cleared_sessions, "removed": removed}


@app.post("/api/providers/config")
def configure_runtime_keys(req: ProviderKeysReq) -> dict[str, Any]:
    """Session-only in-memory runtime key configuration (never persisted to SQLite)."""
    if req.gemini_api_key is not None:
        settings.gemini_api_key = req.gemini_api_key.strip()
    if req.groq_api_key is not None:
        settings.groq_api_key = req.groq_api_key.strip()
    if req.sarvam_api_key is not None:
        settings.sarvam_api_key = req.sarvam_api_key.strip()
    return {"ok": True, "providers": settings.provider_status()}


@app.get("/api/lines")
def get_lines() -> list[dict[str, Any]]:
    return db.list_lines()


@app.get("/api/patients")
def get_patients() -> list[dict[str, Any]]:
    return db.list_patients()


@app.post("/api/patients")
def create_patient(req: PatientCreateReq) -> dict[str, Any]:
    try:
        created = db.create_patient_from_opd(req.profile)
        return {"ok": True, "patient": created}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to save patient: {exc}") from exc


@app.get("/api/calls")
def get_calls() -> list[dict[str, Any]]:
    return db.list_calls()


@app.get("/api/nurse/tickets")
def get_tickets() -> list[dict[str, Any]]:
    return db.list_nurse_tickets()


@app.patch("/api/nurse/tickets/{ticket_id}")
def patch_ticket(ticket_id: str, req: TicketPatchReq) -> dict[str, Any]:
    try:
        updated = db.update_ticket_status(ticket_id, req.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return updated


@app.get("/api/callbacks")
def get_callbacks() -> list[dict[str, Any]]:
    return db.list_callbacks()


@app.get("/api/family-messages")
def get_family_messages() -> list[dict[str, Any]]:
    return db.list_family_messages()


@app.post("/api/calls/start")
async def start_call(req: StartCallReq) -> dict[str, Any]:
    return await orchestrator.start_call(
        line_id=req.line_id,
        direction=req.direction,
        language=req.language,
        synthesize_audio=req.synthesize_audio,
    )


@app.post("/api/calls/{call_id}/turn")
async def post_text_turn(call_id: str, req: TextTurnReq) -> dict[str, Any]:
    try:
        return await orchestrator.handle_text_turn(
            call_id=call_id,
            turn_id=req.turn_id,
            text=req.text,
            ui_event=req.ui_event,
            input_source=req.input_source,
            silence_seconds=req.silence_seconds,
            stt_confidence=req.stt_confidence,
            synthesize_audio=req.synthesize_audio,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/calls/{call_id}/audio")
async def post_audio_turn(
    call_id: str,
    turn_id: str = Form(...),
    input_source: str = Form("vad_voice"),
    synthesize_audio: bool = Form(True),
    audio: UploadFile = File(...),
) -> dict[str, Any]:
    try:
        audio_bytes = await audio.read()
        return await orchestrator.handle_audio_turn(
            call_id=call_id,
            turn_id=turn_id,
            audio_bytes=audio_bytes,
            input_source=input_source,
            synthesize_audio=synthesize_audio,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/calls/{call_id}/cancel")
def cancel_response(call_id: str, req: CancelRespReq) -> dict[str, Any]:
    try:
        return orchestrator.cancel_response(call_id, req.response_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/prescriptions/samples")
def get_opd_samples() -> list[dict[str, str]]:
    return SAMPLE_OPD_SLIPS


@app.post("/api/prescriptions/ingest")
async def ingest_prescription(
    raw_text: str = Form(""),
    file: UploadFile | None = File(None),
) -> dict[str, Any]:
    file_bytes = await file.read() if file else None
    mime_type = (file.content_type or "image/png") if file else "image/png"
    if not raw_text.strip() and not file_bytes:
        raise HTTPException(status_code=400, detail="Provide prescription text or an OPD image/PDF.")
    return await extract_opd_preview(raw_text=raw_text, file_bytes=file_bytes, mime_type=mime_type)


@app.get("/api/replay/scenarios")
def list_replay_scenarios() -> list[dict[str, Any]]:
    return REPLAY_SCENARIOS


@app.post("/api/replay/{scenario_id}")
async def run_replay_scenario(scenario_id: str, synthesize_audio: bool = True) -> dict[str, Any]:
    scenario = next((s for s in REPLAY_SCENARIOS if s["id"] == scenario_id), None)
    if not scenario:
        raise HTTPException(status_code=404, detail=f"Unknown replay scenario: {scenario_id}")

    started = await orchestrator.start_call(
        line_id=scenario["line_id"],
        direction=scenario["direction"],
        language=scenario["language"],
        synthesize_audio=synthesize_audio,
    )
    call_id = started["call_id"]
    turns_out = []
    for idx, turn in enumerate(scenario["turns"], start=1):
        res = await orchestrator.handle_text_turn(
            call_id=call_id,
            turn_id=f"replay_{uuid.uuid4().hex[:6]}_{idx}",
            text=turn["text"],
            input_source="replay",
            synthesize_audio=synthesize_audio,
        )
        turns_out.append(res)
    return {"scenario": scenario["title"], "start": started, "turns": turns_out}


@app.websocket("/ws/call/{call_id}")
async def call_websocket(websocket: WebSocket, call_id: str):
    await websocket.accept()
    try:
        orchestrator.get_session(call_id)
    except KeyError:
        await websocket.send_json({"type": "error", "detail": f"Unknown call_id: {call_id}"})
        await websocket.close(code=4004)
        return

    pending_audio_meta: dict[str, Any] = {}
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if "text" in msg and msg["text"]:
                data = json.loads(msg["text"])
                kind = data.get("type")
                if kind == "cancel_response":
                    res = orchestrator.cancel_response(call_id, data.get("response_id", ""))
                    await websocket.send_json({"type": "ack_cancel", **res})
                elif kind == "audio_meta":
                    pending_audio_meta = data
                elif kind in ("turn_text", "ui_event"):
                    res = await orchestrator.handle_text_turn(
                        call_id=call_id,
                        turn_id=data.get("turn_id") or f"t_{uuid.uuid4().hex[:8]}",
                        text=data.get("text", ""),
                        ui_event=data.get("ui_event"),
                        input_source=data.get("input_source", "text"),
                        silence_seconds=float(data.get("silence_seconds", 0.0)),
                        stt_confidence=data.get("stt_confidence"),
                        synthesize_audio=bool(data.get("synthesize_audio", True)),
                    )
                    await websocket.send_json({"type": "turn_result", **res})
            elif "bytes" in msg and msg["bytes"]:
                meta = pending_audio_meta
                pending_audio_meta = {}
                res = await orchestrator.handle_audio_turn(
                    call_id=call_id,
                    turn_id=meta.get("turn_id") or f"t_{uuid.uuid4().hex[:8]}",
                    audio_bytes=msg["bytes"],
                    silence_seconds=float(meta.get("silence_seconds", 0.0)),
                    input_source=meta.get("input_source", "vad_voice"),
                    synthesize_audio=bool(meta.get("synthesize_audio", True)),
                )
                await websocket.send_json({"type": "turn_result", **res})
    except WebSocketDisconnect:
        pass
