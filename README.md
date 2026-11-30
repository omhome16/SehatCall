# SehatCall v2.0 — Post-OPD Chronic-Care Voice Companion

> **Synthetic Hackathon Prototype** — Guarded Single-Agent Voice AI + Deterministic Clinical FSM + Pluggable Free-First STT/LLM/TTS Routers + Dual-Pane Phone Simulator & AI X-Ray.

---

## Architecture & Documentation
- [Architecture Specification](docs/sehatcall/architecture.md) · [System Diagram](docs/sehatcall/diagrams/system-architecture.png)
- [Blueprint Audit & Resolution Register](docs/sehatcall/blueprint-audit.md) · [FSM & Precedence Diagram](docs/sehatcall/diagrams/conversation-states.png)
- [Phased Build & Pilot Roadmap](docs/sehatcall/roadmap.md) · [Roadmap Diagram](docs/sehatcall/diagrams/rollout-roadmap.png)
- [Complete Product & Engineering Blueprint](sehatcall_complete_engineering_product_blueprint.md) · [Sequence Diagram](docs/sehatcall/diagrams/shared-phone-sequence.png)
- [Pitch Deck (PDF)](SehatCall_Pitch_Deck.pdf) · [Speaker Notes & Q&A Defence](docs/sehatcall/pitch-speaker-notes-qa.md) · [Environment Example](.env.example) · [Docker Compose Setup](docker-compose.yml)

---

## One-Command Docker Start (Zero API Keys Required)

**Prerequisites:** Docker + Docker Compose. No `.env` file or secret API keys are needed to boot and demo the full app.

```bash
docker compose up --build
```

Then open **http://localhost:3000** in your browser.

- Nginx serves the production React bundle (including `/vad/` Silero WASM assets) on port **3000** and proxies `/api/*` and `/ws/*` to the FastAPI backend.
- Optional keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `SARVAM_API_KEY`) can be exported in your shell, placed in `.env` (see [`.env.example`](.env.example)), or entered in the **API Keys** modal at runtime.

---

## Quick Start (macOS / Linux — runs 100% free with zero API keys)

**Prerequisites**
- **Python 3.12+** — `uv` downloads it for you if it is missing
- **Node 20+** and npm
- **uv** — `brew install uv` (macOS) or `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Chrome or Edge** for the keyless browser-speech fallback (see [Known limitations](#known-limitations-named-not-hidden))

### 1. Backend (`FastAPI` + `SQLite WAL` + `Edge-TTS`)
```bash
cd backend
uv sync --extra dev
uv run uvicorn main:app --host 127.0.0.1 --port 8000
```

Leave `--reload` **off** for a demo run: call sessions live in memory, so a reload drops any call in progress. The SQLite database reseeds itself on startup, so a fresh clone needs no migration step.

*(Optional: copy `backend/.env.example` to `backend/.env` and add `GEMINI_API_KEY`, `GROQ_API_KEY`, or `SARVAM_API_KEY` — or enter them at runtime via the **API Keys** button in the top bar. Nothing is required.)*

### 2. Frontend (`React + Vite + @ricky0123/vad-react`)
In a second terminal:
```bash
cd frontend
npm install
npm run dev
```
Open **http://localhost:5173** in Chrome or Edge.

### 3. Run the automated tests
```bash
cd backend
uv run pytest -v
```
18 tests, no network or API keys needed.

### Windows (PowerShell)
The same commands work; only the shell syntax differs:
```powershell
cd backend
uv sync --extra dev
uv run uvicorn main:app --host 127.0.0.1 --port 8000

cd frontend
npm install
npm run dev
```

---

## Resetting the demo between runs

Click **Reset Demo** in the header, or:
```bash
curl -X POST http://127.0.0.1:8000/api/demo/reset
```
It clears calls, turns, nurse tickets, callback requests and family messages, drops in-memory call sessions, and reseeds the 5-patient roster — keeping the database file itself, so the next call still has the seeded "Pichhli call yaad hai" history.

---

## Known limitations (named, not hidden)

- **The 0.70 STT-confidence rule cannot fire on the default stack.** Sarvam Saaras and Groq Whisper return no per-utterance confidence score, so `stt_confidence` arrives as `None` and the threshold never triggers. What actually catches a bad turn is deterministic: empty or ultra-short segments, the 8-second silence timer, and forced binary confirmation on identity and teach-back slots.
- **With no STT key, hands-free speech uses `webkitSpeechRecognition`, which exists only in Chrome and Edge.** Firefox and Safari fall back to Push-to-Talk or typed input — the handset states the active engine so this is never a silent dead end.
- **TTS and server STT are network calls.** Sarvam and `edge-tts` both need internet. If they fail, the reply still renders as an approved caption and the browser's `speechSynthesis` takes over speaking; the call continues rather than going dead.
- **Test coverage is a subset of the TC matrix.** 18 automated tests assert 18 of the `TC-01`–`TC-30` ids by name alongside zero-key startup invariants; the rest are rehearsal scripts. [Roadmap](docs/sehatcall/roadmap.md) lists the exact split.
- **Single-process, in-memory call state.** Run one uvicorn worker. Restarting mid-call loses that call's session (the database writes already committed are kept).
