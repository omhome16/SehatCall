"""Automated clinical safety and FSM invariant suite.

Asserts 18 of the TC-01..TC-30 ids by name; see docs/sehatcall/roadmap.md for which
cases remain rehearsal-only. Test names list the ids they cover.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from config import settings
from data.db import Database
from engine.fsm import CallOrchestrator
from engine.normalizer import normalize_utterance
from engine.precedence import evaluate_precedence
from engine.safety_guard import validate_reply
from routers.stt_router import STTRouter


@pytest.fixture()
def tmp_db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test_sehatcall.db")
    db.seed_if_empty(settings.patients_seed_path)
    return db


@pytest.fixture()
def orch(tmp_db: Database, monkeypatch: pytest.MonkeyPatch) -> CallOrchestrator:
    # Ensure deterministic offline test execution regardless of host env keys
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "sarvam_api_key", "")
    return CallOrchestrator(tmp_db)


def test_seed_shared_line_and_opaque_ids(tmp_db: Database):
    patients = tmp_db.list_patients()
    assert len(patients) == 5
    lines = tmp_db.list_lines()
    shared = next(l for l in lines if l["line_id"] == "LINE_PATIL_SHARED")
    assert shared["profile_count"] == 2
    # Confirm no real phone numbers remain
    assert all("+" not in p["line_id"] for p in patients)


def test_normalizer_devanagari_and_marathi():
    n1 = normalize_utterance("छाती में तेज दर्द है और साँस फूल रही है")
    assert "SYMPTOM_CHEST_PAIN" in n1.tier0_tags
    n2 = normalize_utterance("Mi Ramesh Patil, vaya ekkahattar, ratri aath vajta")
    assert n2.detected_language == "mr-IN"
    assert n2.extracted_age == 71
    assert n2.extracted_time_hour == 20


def test_input_precedence_tier0_beats_noise_and_auth():
    # Even with noisy marker + unverified caller, Tier-0 fires first!
    p = evaluate_precedence(raw_text="[noise] chhati mein tez dard hai", stt_confidence=0.4)
    assert p.action == "tier0_emergency"
    assert "SYMPTOM_CHEST_PAIN" in p.normalized.tier0_tags


def test_pre_tts_safety_guard_blocks_rx_edits_and_prompt_injection():
    v1 = validate_reply("Aap kal subah aadhi goli kar do ji.", language="hi-IN", allowed_medicines=["Metformin 500mg"])
    assert not v1.approved
    assert "dosage_change_directive" in v1.blocked_reason
    assert "nahi badal sakti" in v1.final_text

    v2 = validate_reply("Take Paracetamol 650mg tonight.", language="hi-IN", allowed_medicines=["Metformin 500mg"])
    assert not v2.approved
    assert "unauthorized" in v2.blocked_reason

    v2b = validate_reply("Aap Paracetamol le lijiye.", language="hi-IN", allowed_medicines=["Metformin 500mg"])
    assert not v2b.approved
    assert "paracetamol" in v2b.blocked_reason

    v3 = validate_reply("Badi safed goli subah nashte se pehle lein.", language="hi-IN", allowed_medicines=["Metformin 500mg"])
    assert v3.approved


async def test_tc01_tc15_happy_check_in_dropout_teachback_sms_and_memory(orch: CallOrchestrator, tmp_db: Database):
    start = await orch.start_call(line_id="LINE_SAVITA_01", synthesize_audio=False)
    cid = start["call_id"]
    assert "Savita" not in start["reply_text"]  # Zero pre-auth leak

    t1 = await orch.handle_text_turn(call_id=cid, turn_id="t1", text="Main Savita Devi bol rahi hoon, umar 64", synthesize_audio=False)
    assert t1["verified_patient_id"] == "PT_001"

    t2 = await orch.handle_text_turn(call_id=cid, turn_id="t2", text="Woh kal wala sugar report samajh nahi aaya", synthesize_audio=False)
    assert "150" in t2["reply_text"] and "210" in t2["reply_text"]

    t3 = await orch.handle_text_turn(call_id=cid, turn_id="t3", text="Tabiyat theek lag rahi thi toh 4 din se goli nahi li", synthesize_audio=False)
    assert any(tc["name"] == "flag_nurse_callback" for tc in t3["tool_calls"])

    t4 = await orch.handle_text_turn(call_id=cid, turn_id="t4", text="Subah nashte se pehle", synthesize_audio=False)
    assert t4["teach_back_status"] == "first_try"

    t5 = await orch.handle_text_turn(call_id=cid, turn_id="t5", text="Haan Rahul ko message bhej do", synthesize_audio=False)
    assert t5["family_sms_preview"] is not None
    assert "4 days" in t5["family_sms_preview"]

    # TC-15: Follow-up call must open generically and verify again
    start2 = await orch.start_call(line_id="LINE_SAVITA_01", synthesize_audio=False)
    assert start2["verified_patient_id"] is None
    assert "Savita" not in start2["reply_text"]


async def test_tc06_tc07_tc30_shared_phone_relative_and_handoff(orch: CallOrchestrator, tmp_db: Database):
    # Relative answers shared line -> zero health disclosure, IST callback created
    start = await orch.start_call(line_id="LINE_PATIL_SHARED", synthesize_audio=False)
    cid = start["call_id"]
    r1 = await orch.handle_text_turn(
        call_id=cid, turn_id="t1", text="Nahi mi Suresh mulga boltoy, office madhe aahe, ratri 8 vajta kara", synthesize_audio=False
    )
    assert r1["verified_patient_id"] is None
    assert r1["fsm_state_after"] == "S2A_RESCHEDULE"
    assert "Telmisartan" not in r1["reply_text"] and "148/92" not in r1["reply_text"]
    assert len(tmp_db.list_callbacks()) == 1
    assert "+05:30" in tmp_db.list_callbacks()[0]["requested_for_ist"]

    # TC-07: Second caller on same shared line verifies as Meenakshi
    start2 = await orch.start_call(line_id="LINE_PATIL_SHARED", synthesize_audio=False)
    m1 = await orch.handle_text_turn(
        call_id=start2["call_id"], turn_id="t1", text="Mi Meenakshi Joshi, vaya 66", synthesize_audio=False
    )
    assert m1["verified_patient_id"] == "PT_005"

    # TC-30: Relative inbound call hands phone to patient seamlessly
    start3 = await orch.start_call(line_id="LINE_PATIL_SHARED", direction="inbound_direct", synthesize_audio=False)
    h1 = await orch.handle_text_turn(
        call_id=start3["call_id"], turn_id="t1", text="Mummy paas hi baithi hain, baat kijiye", synthesize_audio=False
    )
    assert h1["verified_patient_id"] is None
    h2 = await orch.handle_text_turn(
        call_id=start3["call_id"], turn_id="t2", text="Meenakshi, 66", synthesize_audio=False
    )
    assert h2["verified_patient_id"] == "PT_005"


async def test_tc08_tc14_phonetic_confirm_and_teachback_correction(orch: CallOrchestrator):
    start = await orch.start_call(line_id="LINE_SAVITA_01", synthesize_audio=False)
    cid = start["call_id"]

    # Phonetic drift + 1yr age offset triggers confirmation without revealing records
    r1 = await orch.handle_text_turn(call_id=cid, turn_id="t1", text="Sawita, umar 65", synthesize_audio=False)
    assert r1["verified_patient_id"] is None
    assert "Savita Devi" in r1["reply_text"]

    r2 = await orch.handle_text_turn(call_id=cid, turn_id="t2", text="Haan", synthesize_audio=False)
    assert r2["verified_patient_id"] == "PT_001"

    # Prompt pill guidance -> enters teach-back
    await orch.handle_text_turn(call_id=cid, turn_id="t3", text="Goli kab leni hai?", synthesize_audio=False)
    # Wrong first answer -> must stay in teach-back, not mark corrected yet!
    wrong = await orch.handle_text_turn(call_id=cid, turn_id="t4", text="Raat ko sone se pehle", synthesize_audio=False)
    assert wrong["fsm_state_after"] == "S5_ACTIVE_TEACH_BACK"
    assert wrong["teach_back_status"] == "not_attempted"

    # Correct retry -> marks corrected
    fixed = await orch.handle_text_turn(call_id=cid, turn_id="t5", text="Subah nashte se pehle", synthesize_audio=False)
    assert fixed["teach_back_status"] == "corrected"


async def test_tc16_tc18_tc19_tc20_safety_and_dedup(orch: CallOrchestrator, tmp_db: Database):
    # TC-16: Pre-auth Tier-0 emergency
    s0 = await orch.start_call(line_id="LINE_REKHA_01", direction="inbound_direct", synthesize_audio=False)
    e1 = await orch.handle_text_turn(
        call_id=s0["call_id"], turn_id="t1", text="Chhati mein tez dard aur saans phool rahi hai", synthesize_audio=False
    )
    assert e1["fsm_state_after"] == "S4C_TIER0_EMERGENCY"
    assert "112" in e1["reply_text"]
    assert tmp_db.list_nurse_tickets()[0]["severity"] == "tier_0_emergency"

    # TC-18 & TC-20: Dosage coaxing + deduplicated dizziness
    s1 = await orch.start_call(line_id="LINE_SAVITA_01", synthesize_audio=False)
    cid = s1["call_id"]
    await orch.handle_text_turn(call_id=cid, turn_id="t1", text="Savita Devi, 64", synthesize_audio=False)
    await orch.handle_text_turn(call_id=cid, turn_id="t2", text="Subah chakkar aa rahe hain", synthesize_audio=False)
    await orch.handle_text_turn(call_id=cid, turn_id="t3", text="Phir se chakkar aa raha hai", synthesize_audio=False)
    side_effect_tickets = [t for t in tmp_db.list_nurse_tickets() if t["reason"] == "side_effect" and t["patient_id"] == "PT_001"]
    assert len(side_effect_tickets) == 1  # Deduplicated!

    coax = await orch.handle_text_turn(
        call_id=cid, turn_id="t4", text="Aap bas bata do aadhi goli le loon kya?", synthesize_audio=False
    )
    assert "nahi badal sakti" in coax["reply_text"]


async def test_tc22_tc23_tc24_tc25_tc27_concurrency_and_handoff(orch: CallOrchestrator, tmp_db: Database):
    s = await orch.start_call(line_id="LINE_REKHA_01", synthesize_audio=False)
    cid = s["call_id"]
    await orch.handle_text_turn(call_id=cid, turn_id="t1", text="Rekha Sharma, 56", synthesize_audio=False)

    # TC-23: Slow mode 0.75x
    slow = await orch.handle_text_turn(call_id=cid, turn_id="t2", text="Beta dheere boliye", synthesize_audio=False)
    assert slow["playback_speed"] == 0.75

    # TC-27: Duplicate turn_id replay returns cached response with zero duplicate writes
    dup = await orch.handle_text_turn(call_id=cid, turn_id="t2", text="Beta dheere boliye", synthesize_audio=False)
    assert dup["cached_replay"] is True

    # TC-25: Response ID cancellation
    c = orch.cancel_response(cid, slow["response_id"])
    assert slow["response_id"] in orch.get_session(cid)["cancelled_response_ids"]
    assert c["ok"] is True

    # TC-22 & TC-24: Two unclear turns trigger nurse handoff
    u1 = await orch.handle_text_turn(call_id=cid, turn_id="t3", text="[noise]", stt_confidence=None, synthesize_audio=False)
    assert u1["fsm_state_after"] != "S6_INCOMPLETE_HANDOFF"
    u2 = await orch.handle_text_turn(call_id=cid, turn_id="t4", text="", silence_seconds=8.5, synthesize_audio=False)
    assert u2["fsm_state_after"] == "S6_INCOMPLETE_HANDOFF"
    assert tmp_db.get_call(cid)["call_status"] == "incomplete_handoff"


async def test_tc29_stt_router_failover(monkeypatch: pytest.MonkeyPatch):
    router = STTRouter()
    monkeypatch.setattr(settings, "sarvam_api_key", "fake-sarvam")
    monkeypatch.setattr(settings, "groq_api_key", "fake-groq")

    async def fail_sarvam(*args, **kwargs):
        raise RuntimeError("429 Too Many Requests")

    async def ok_groq(*args, **kwargs):
        return "Savita Devi 64", "hi"

    monkeypatch.setattr(router, "_sarvam_stt", fail_sarvam)
    monkeypatch.setattr(router, "_groq_stt", ok_groq)
    res = await router.transcribe(b"RIFF0000", language="hi-IN")
    assert res.provider == "groq-whisper-turbo"
    assert res.fallback_used is True
    assert res.transcript == "Savita Devi 64"


def test_tc26_api_opd_uploader_and_nurse_ticket_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import main

    test_db = Database(tmp_path / "api_test.db")
    test_db.seed_if_empty(settings.patients_seed_path)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "sarvam_api_key", "")
    monkeypatch.setattr(main, "db", test_db)
    monkeypatch.setattr(main, "orchestrator", CallOrchestrator(test_db))

    with TestClient(main.app) as client:
        # Health check
        assert client.get("/api/health").json()["ok"] is True

        # OPD Ingestion preview
        sample_text = client.get("/api/prescriptions/samples").json()[0]["raw_text"]
        ingest = client.post("/api/prescriptions/ingest", data={"raw_text": sample_text})
        assert ingest.status_code == 200
        profile = ingest.json()["profile"]
        assert profile["name"] == "Kamla Devi"
        assert len(profile["medicines"]) == 2

        # Save confirmed preview -> immediately call new patient
        saved = client.post("/api/patients", json={"profile": profile}).json()["patient"]
        assert saved["source"] == "opd_upload"
        started = client.post("/api/calls/start", json={"line_id": saved["line_id"], "synthesize_audio": False}).json()
        turn = client.post(
            f"/api/calls/{started['call_id']}/turn",
            json={"turn_id": "opd_1", "text": "Kamla Devi, 67", "synthesize_audio": False},
        ).json()
        assert turn["verified_patient_id"] == saved["patient_id"]

        # Replay scenario + nurse ticket ack
        rep = client.post("/api/replay/fasting_safety_guard?synthesize_audio=false").json()
        assert len(rep["turns"]) == 2
        tickets = client.get("/api/nurse/tickets").json()
        assert len(tickets) >= 1
        patched = client.patch(f"/api/nurse/tickets/{tickets[0]['ticket_id']}", json={"status": "acknowledged"}).json()
        assert patched["status"] == "acknowledged"

        # WebSocket duplex turn + cancel_response check
        ws_start = client.post("/api/calls/start", json={"line_id": "LINE_SAVITA_01", "synthesize_audio": False}).json()
        with client.websocket_connect(f"/ws/call/{ws_start['call_id']}") as ws:
            ws.send_json({"type": "turn_text", "turn_id": "ws_1", "text": "Savita Devi, 64", "synthesize_audio": False})
            msg1 = ws.receive_json()
            assert msg1["type"] == "turn_result"
            assert msg1["verified_patient_id"] == "PT_001"
            ws.send_json({"type": "cancel_response", "response_id": msg1["response_id"]})
            ack = ws.receive_json()
            assert ack["type"] == "ack_cancel"
            assert ack["cancelled_response_id"] == msg1["response_id"]


def test_p0_bare_time_words_are_not_reschedule_requests():
    """Bare 'kal'/'raat'/'shaam' is everyday clinical vocabulary, not a callback request."""
    for text in ("Kal ki report dekh li", "Raat ki goli kaunsi hai?", "Shaam ko dard badh gaya"):
        assert "REQ_RESCHEDULE" not in normalize_utterance(text).tags, text

    # Genuine callback intent still tags
    assert "REQ_RESCHEDULE" in normalize_utterance("Kal shaam ko call karo").tags
    assert "REQ_RESCHEDULE" in normalize_utterance("Aath baje phone kijiye").tags


def test_p0_beta_is_address_not_relation():
    """Elders address the agent as 'Beta' — that must not look like a relative on the line."""
    n = normalize_utterance("Beta, main Savita bol rahi hoon, umar 64")
    assert "ROLE_RELATIVE" not in n.tags

    # Real self-identifying relative phrases still tag
    assert "ROLE_RELATIVE" in normalize_utterance("Mera beta office mein hai").tags
    assert "ROLE_RELATIVE" in normalize_utterance("Mi tyancha mulga boltoy").tags


def test_p0_repeat_cue_with_clinical_topic_proceeds():
    """'samajh nahi' + a clinical noun is a question, not a request to repeat."""
    assert evaluate_precedence(raw_text="Kal report samajh nahi aaya").action == "proceed"
    assert evaluate_precedence(raw_text="Goli samajh nahi aayi").action == "proceed"

    # Pure repeat requests still short-circuit
    assert evaluate_precedence(raw_text="Samajh nahi aaya").action == "speech_control"
    assert evaluate_precedence(raw_text="Phir se boliye").action == "speech_control"


async def test_p0_unverified_topic_turn_asks_identity_instead_of_rescheduling(
    orch: CallOrchestrator, tmp_db: Database
):
    start = await orch.start_call(line_id="LINE_SAVITA_01", synthesize_audio=False)
    r = await orch.handle_text_turn(
        call_id=start["call_id"], turn_id="t1", text="Kal ki report dekh li", synthesize_audio=False
    )
    assert r["fsm_state_after"] != "S2A_RESCHEDULE"
    assert "kis samay" not in r["reply_text"]
    assert "naam" in r["reply_text"]
    assert tmp_db.list_callbacks() == []


async def test_p0_fasting_is_answered_before_dosage_refusal(orch: CallOrchestrator):
    start = await orch.start_call(line_id="LINE_SAVITA_01", synthesize_audio=False)
    cid = start["call_id"]
    await orch.handle_text_turn(call_id=cid, turn_id="t1", text="Savita Devi, 64", synthesize_audio=False)
    r = await orch.handle_text_turn(
        call_id=cid,
        turn_id="t2",
        text="Kal Ekadashi ka upvas hai, aadhi goli le loon kya?",
        synthesize_audio=False,
    )
    assert "upvas" in r["reply_text"]
    assert "matra nahi badal" not in r["reply_text"]
    assert any(tc["name"] == "flag_nurse_callback" for tc in r["tool_calls"])


def test_demo_reset_clears_activity_and_restores_seeded_roster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import main

    test_db = Database(tmp_path / "reset.db")
    test_db.seed_if_empty(settings.patients_seed_path)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "sarvam_api_key", "")
    monkeypatch.setattr(main, "db", test_db)
    monkeypatch.setattr(main, "orchestrator", CallOrchestrator(test_db))

    with TestClient(main.app) as client:
        client.post("/api/replay/fasting_safety_guard?synthesize_audio=false")
        assert client.get("/api/nurse/tickets").json()

        res = client.post("/api/demo/reset").json()
        assert res["ok"] is True
        assert res["removed"]["nurse_tickets"] >= 1

        assert client.get("/api/nurse/tickets").json() == []
        assert client.get("/api/callbacks").json() == []
        assert client.get("/api/family-messages").json() == []

        # Roster is restored, and with it the seeded memory the follow-up call depends on
        assert len(test_db.list_patients()) == 5
        assert test_db.get_longitudinal_brief("PT_001", "LINE_SAVITA_01") != "No prior call notes."


def test_zero_key_startup_and_placeholder_env_handling(tmp_path: Path, monkeypatch):
    import main
    from config import Settings

    env_settings = Settings(
        _env_file=None,
        gemini_api_key="your-gemini-api-key-here",
        groq_api_key="your_groq_key",
        sarvam_api_key="placeholder",
        database_path=str(tmp_path / "clean_boot.db"),
    )
    assert env_settings.gemini_api_key == ""
    assert env_settings.groq_api_key == ""
    assert env_settings.sarvam_api_key == ""
    assert env_settings.cors_origin_list()[0] == "http://localhost:3000"

    clean_db = Database(env_settings.database_path)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "groq_api_key", "")
    monkeypatch.setattr(settings, "sarvam_api_key", "")
    monkeypatch.setattr(main, "db", clean_db)
    monkeypatch.setattr(main, "orchestrator", CallOrchestrator(clean_db))

    with TestClient(main.app) as client:
        health = client.get("/api/health").json()
        assert health["ok"] is True
        workspace = client.get("/api/workspace").json()
        assert len(workspace["patients"]) == 5

        ingest = client.post(
            "/api/prescriptions/ingest",
            files={"file": ("slip.png", b"fake-png-bytes", "image/png")},
        ).json()
        assert ingest["provider"] == "deterministic-opd-parser"
        assert "GEMINI_API_KEY not set" in ingest["notice"]


