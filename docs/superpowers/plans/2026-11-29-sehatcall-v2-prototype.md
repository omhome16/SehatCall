# SehatCall v2.0 Full Prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a real, end-to-end working SehatCall v2.0 prototype featuring browser Silero VAD + Push-to-Talk + Text voice loop, pluggable free-first STT/LLM/TTS routers (`Sarvam` optional -> `Groq` / `Gemini 2.5 Flash` / keyless `edge-tts` / local `faster-whisper`), deterministic FSM + Pre-TTS clinical safety guardrails, 6 strict backend tool calls, 8-table SQLite WAL persistence, Gemini Vision OPD Prescription Uploader, and a Dual-Pane Mobile Phone Simulator + Live AI X-Ray & Nurse Desk UI.

**Architecture:** Guarded Single-Agent Pipeline inside a Deterministic Python FSM (`FastAPI` + `SQLite WAL`), communicating over `/ws/call/{call_id}` and `/api/*` with a Dual-Pane `React + Vite + Tailwind` frontend (`@ricky0123/vad-react` WASM client VAD + WebAudio `response_id` cancellation queue). Every turn obeys strict input precedence (`UI Control -> Tier-0 Emergency -> Speech Control & Normalizer -> Noise/Silence`), withholds patient medical fields before per-call verification (`S2`), validates complete `<= 25`-word replies pre-TTS (`safety_guard.py`), and logs idempotent turn telemetry by `(call_id, turn_id)`.

**Tech Stack:** Python 3.12 (`uv`), FastAPI, Uvicorn, Pydantic v2, `httpx`, `edge-tts`, `faster-whisper` (optional/local GPU fallback), `pytest`; React 18/19, TypeScript, Vite, Tailwind CSS, `@ricky0123/vad-react`, `@ricky0123/vad-web`, `onnxruntime-web`, `lucide-react`.

## Global Constraints

- Follow [docs/sehatcall/architecture.md](../../sehatcall/architecture.md), [docs/sehatcall/blueprint-audit.md](../../sehatcall/blueprint-audit.md), and [sehatcall_complete_engineering_product_blueprint.md](../../../sehatcall_complete_engineering_product_blueprint.md).
- Zero pre-verification medical disclosures: patient records and clinical tools stay hidden until `verify_patient` succeeds on the active `call_id`.
- Input precedence order before every FSM/LLM evaluation: `UI Stop/Hangup/Slow/Repeat -> Tier-0 Emergency (112/108) -> Speech Control & Colloquial Normalizer -> Empty/Noise/Silence Gate`.
- Pre-TTS Safety Validator checks complete `<= 25`-word replies before synthesis or captions; unauthorized dosage directives or unapproved drug names are replaced with localized nurse-handoff templates + `tier_1_nurse_24h` tickets.
- All callback timestamps use `Asia/Kolkata` ISO-8601; `teach_back_status` uses `not_attempted | first_try | corrected | failed`; `call_turns` enforces `UNIQUE(call_id, turn_id)`; audio playback enforces `response_id` cancellation; raw mic audio is never persisted in SQLite.
- Prototype must work 100% free out of the box (with `edge-tts` + `Groq`/`Gemini` + local `faster-whisper`/scripted fallback) and upgrade seamlessly when `SARVAM_API_KEY` is configured.

---

## File Map

### Backend (`backend/`)
- `backend/pyproject.toml` — `uv` project dependencies and pytest config.
- `backend/.env.example` — Optional provider keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `SARVAM_API_KEY`) and router overrides.
- `backend/config.py` — Typed `Settings` loaded from env + defaults.
- `backend/data/patients.json` — 5 seeded synthetic profiles (`PT_001`–`PT_005`) with opaque `line_id`s + 2 sample OPD slip fixtures.
- `backend/data/db.py` — SQLite WAL connection manager, 8-table schema, seeding, atomic writes, `call_turns` idempotency, episode-aware `dedup_key` nurse tickets, and ~60-token longitudinal memory builder.
- `backend/engine/normalizer.py` — Hindi/Marathi/Hinglish colloquial clinical tag extractor & Tier-0 / speech-control matcher.
- `backend/engine/precedence.py` — Deterministic 4-level input precedence gate.
- `backend/engine/safety_guard.py` — Pre-TTS clinical safety blocker & word-count checker with localized safe fallback templates.
- `backend/engine/tools.py` — 6 strictly typed tools (`verify_patient`, `schedule_callback`, `flag_nurse_callback`, `log_call_update`, `set_speech_mode`, `preview_family_sms`) + tool schemas.
- `backend/engine/fsm.py` — Deterministic FSM (`S1`–`S6`, `S2A_RESCHEDULE`, `S2B_UNREGISTERED`) + turn orchestrator tying precedence, scoped LLM calls, tools, and pre-TTS guard together.
- `backend/routers/stt_router.py` — `Sarvam Saaras -> Groq whisper-large-v3-turbo -> local faster-whisper -> offline error` router.
- `backend/routers/llm_router.py` — `Gemini 2.5 Flash -> Groq free-tier -> deterministic local FSM fallback` router supporting tool calls.
- `backend/routers/tts_router.py` — `Sarvam Bulbul -> keyless edge-tts (hi/mr Neural -10%/-25%) -> silent caption fallback` router.
- `backend/routers/vision_opd.py` — `POST /api/prescriptions/ingest` using Gemini Flash Vision (+ deterministic sample parser fallback) to produce human-editable OPD profile JSON.
- `backend/main.py` — FastAPI app, CORS, REST endpoints (`/api/health`, `/api/lines`, `/api/patients`, `/api/calls`, `/api/nurse/tickets`, `/api/prescriptions/ingest`, `/api/replay/{scenario}`), and WebSocket `/ws/call/{call_id}`.
- `backend/tests/test_clinical_suite.py` — Automated `pytest` suite covering a named subset of `TC-01`–`TC-30` (18 ids by name, 17 tests), safety invariants, idempotency, `response_id` cancellation, and router failovers.

### Frontend (`frontend/`)
- `frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `index.html`, `src/index.css` — React + TypeScript + Vite + Tailwind CSS + `@ricky0123/vad-react` + `lucide-react`.
- `frontend/src/types/sehatcall.ts` — Shared TypeScript interfaces matching FastAPI WebSocket/REST contracts.
- `frontend/src/hooks/useVoiceCall.ts` — WebSocket manager, `@ricky0123/vad-react` Silero WASM capture (16 kHz WAV encoder), PTT/Text fallback, Speaker-Safe mode, and `response_id` WebAudio cancellation queue.
- `frontend/src/components/PhoneBezel.tsx` — Mobile phone simulator frame, dialer/missed-call 3s ringback, active call waveform, Slow `0.75x`/Repeat/Stop/Mute controls, live captions, Family SMS toast, and Offline Replay Drawer.
- `frontend/src/components/AiXRayPanel.tsx` — Real-time AI X-Ray Inspector (FSM transitions, active STT/LLM/TTS badges, normalizer tags, tool call JSON & return payloads, safety guard verdicts, per-stage `ms` latency).
- `frontend/src/components/NurseDeskPanel.tsx` — Live Nurse Triage Queue (`queued -> acknowledged -> resolved`), IST callback schedule, call history, and synthetic patient/longitudinal viewer.
- `frontend/src/components/OpdUploader.tsx` — Upload English Rx/lab image or paste text (plus 1-click sample slips) -> Gemini Vision extraction -> editable human preview card -> `Save & Call Patient Now`.
- `frontend/src/App.tsx` — Dual-pane workspace shell with top synthetic-prototype banner, provider status indicators, and responsive layout.

---

### Task 1: Backend Scaffold, Config, Seed Fixtures & SQLite WAL Store
**Files:** `backend/pyproject.toml`, `backend/.env.example`, `backend/config.py`, `backend/data/patients.json`, `backend/data/db.py`
- [ ] Write failing DB/seed/idempotency/dedup tests (`test_db_seed_and_idempotency`).
- [ ] Create `backend/pyproject.toml` and sync environment via `uv sync`.
- [ ] Write `config.py`, `patients.json` (`PT_001`–`PT_005` + sample OPD slips), and `db.py` (8 relational tables in WAL mode).
- [ ] Run pytest on DB tests and verify PASS.

### Task 2: Input Precedence, Colloquial Normalizer & Pre-TTS Safety Guard
**Files:** `backend/engine/normalizer.py`, `backend/engine/precedence.py`, `backend/engine/safety_guard.py`
- [ ] Write failing unit tests for Tier-0 emergency pre-auth override, Marathi/Hinglish lexicon normalization, missing confidence handling, dosage-coaxing block, and prompt-injection block.
- [ ] Implement `normalizer.py`, `precedence.py`, and `safety_guard.py`.
- [ ] Verify all unit tests PASS.

### Task 3: Scoped Backend Tools, Pluggable Routers & Deterministic FSM
**Files:** `backend/engine/tools.py`, `backend/routers/llm_router.py`, `backend/routers/stt_router.py`, `backend/routers/tts_router.py`, `backend/engine/fsm.py`
- [ ] Write failing integration tests covering `TC-01`–`TC-25`, `TC-27`, `TC-29`, `TC-30` (shared-line isolation, per-call verification, relative inbound/outbound reschedule & handoff, 4-state teach-back, `turn_id` duplicate replay, and router `429` failover).
- [ ] Implement `tools.py`, `llm_router.py` (Gemini 2.5 Flash + Groq + smart deterministic offline fallback so text/replay/tests work with 0 keys!), `stt_router.py`, `tts_router.py` (`Sarvam` + `edge-tts` verified async streaming), and `fsm.py`.
- [ ] Verify integration suite PASSES 100%.

### Task 4: FastAPI WebSocket/REST Server & Gemini Vision OPD Uploader
**Files:** `backend/routers/vision_opd.py`, `backend/main.py`
- [ ] Write failing API + WebSocket tests covering `POST /api/prescriptions/ingest` (`TC-26`), `/ws/call/{call_id}` turn round-trips, `cancel_response(response_id)`, and `/api/nurse/tickets` status transitions.
- [ ] Implement `vision_opd.py` and `main.py` + scripted replay endpoints.
- [ ] Run full `pytest` suite (`TC-01`–`TC-30`) and verify 0 failures.

### Task 5: Dual-Pane React + Vite Frontend & Voice Simulator
**Files:** `frontend/*` (`package.json`, `vite.config.ts`, `src/types/sehatcall.ts`, `src/hooks/useVoiceCall.ts`, `PhoneBezel.tsx`, `AiXRayPanel.tsx`, `NurseDeskPanel.tsx`, `OpdUploader.tsx`, `App.tsx`)
- [ ] Scaffold Vite + React + TypeScript + Tailwind + `@ricky0123/vad-react` + `onnxruntime-web` + `lucide-react`.
- [ ] Implement `useVoiceCall.ts` (Silero WASM VAD + PTT + Text + Speaker-Safe toggle + `response_id` WebAudio cancellation) and all Dual-Pane UI components.
- [ ] Run `npm run build` / TypeScript typecheck and confirm 0 errors.

### Task 6: Live Full-Stack Verification (Playwright + Live Server + Audio Synthesis Check)
- [ ] Start FastAPI backend + Vite frontend locally, test `edge-tts` real Hindi/Marathi synthesis + WebSocket voice/text turns + OPD Uploader + Nurse Desk updates in Playwright Chromium, inspect console errors and visual screenshots, and record exact observed outputs before claiming completion.
