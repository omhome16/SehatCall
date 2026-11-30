# SehatCall v2.0 Phased Build & Pilot Roadmap

**Planning baseline:** Aligned to the [v2.0 architecture specification](architecture.md), [reconciled audit register](blueprint-audit.md), and [complete engineering blueprint](../../sehatcall_complete_engineering_product_blueprint.md). Sized for a 48-hour hackathon sprint on the verified local workstation (`Python 3.12`, `uv`, `Node 24`, `RTX 3050 4 GB GPU`) with zero paid API keys required to start.

**Prototype Goal:** Build a real, end-to-end working voice AI prototype featuring live browser VAD + barge-in, pluggable STT & TTS (`Sarvam` / `Groq` / `faster-whisper` / `edge-tts`), real tool-calling AI (`Gemini 2.5 Flash` / `Groq`), deterministic safety guardrails, SQLite longitudinal memory, a Gemini Vision OPD Prescription Uploader, and a live Nurse Desk + AI X-Ray Inspector.

---

## Phases and Exit Criteria

| Phase | Hours / Stage | Core Deliverables | Exit Criteria (Must Pass) |
| --- | --- | --- | --- |
| **0 · Contracts, Fixtures & Lexicon** | Hours 0–3 | Freeze 8-table SQLite schema, 5 synthetic patient profiles (`PT_001`–`PT_005` using opaque `line_id`s), 2 sample OPD slip fixtures, Hindi/Marathi colloquial normalizer tags, and pre-TTS blocklist regexes. | Seed DB loads cleanly in WAL mode; two callers (`PT_002`, `PT_005`) share `LINE_PATIL_SHARED`; every tool contract and enum matches `architecture.md`. |
| **1 · Deterministic Core, Tooling & AI Engine** | Hours 3–14 | Build FastAPI app (`fsm.py`, `normalizer.py`, `safety_guard.py`, `tools.py`, `LLMRouter` with Gemini 2.5 Flash $\rightarrow$ Groq failover, `db.py` atomic transactions + `call_turns` idempotency) plus REST/text turn endpoints. | All `pytest` invariant tests pass offline with mocks: zero pre-auth leaks, relative reschedule saves IST timestamp, Tier-0 bypasses verification, prompt-injection/dosage edits are 100% blocked, `turn_id` retries write once, `teach_back_status` tracks all 4 states accurately. |
| **2 · Pluggable Voice Pipeline & OPD Uploader** | Hours 14–26 | Implement `STTRouter` (`Sarvam` $\rightarrow$ `Groq Whisper` $\rightarrow$ local `faster-whisper` RTX 3050), `TTSRouter` (`Sarvam Bulbul` $\rightarrow$ `edge-tts` `0.9x`/`0.75x`), WebSocket `/ws/call/{call_id}` with `response_id` audio cancellation, and `POST /api/prescriptions/ingest` (Gemini Vision + fallback sample parser). | Live Hindi/Marathi/Hinglish speech transcribes and synthesizes at `0.9x` and `0.75x` with zero API keys (`Groq`/`edge-tts`/`faster-whisper`) AND upgrades seamlessly when `SARVAM_API_KEY` is added; `429`/timeout triggers automatic failover; OPD upload returns valid editable JSON. |
| **3 · Dual-Pane React Simulator & AI X-Ray UI** | Hours 26–38 | Build React + Vite + Tailwind app: Left Pane Phone Bezel (`@ricky0123/vad-react` Silero WASM + Speaker-Safe/PTT/Text toggles, Missed-Call 3s ringback, Slow/Repeat, Captions, Family SMS toast, Offline Replay drawer); Right Pane Command Center (Live AI X-Ray Inspector, Nurse Triage Desk, OPD Uploader preview card). | Barge-in or Stop clears buffered WebAudio immediately (`response_id` invalidated); mic permission denial falls back cleanly to PTT/Text; AI X-Ray displays live FSM transitions, tool JSON, safety verdicts, and stage latencies (`ms`); uploaded OPD slip can be saved and called immediately. |
| **4 · Verification, Chaos Testing & Demo Rehearsal** | Hours 38–48 | Run the automated `pytest` suite (17 tests) plus the remaining `TC` scenarios by hand; exercise failure scenarios (API `429`, Wi-Fi drop/offline replay, noisy room switch to PTT, duplicate turn retry, DB error banner); record observed P50/P95 latencies. | Three full live rehearsals complete within 3 minutes each (plus 1 offline scripted replay); zero duplicate alerts, zero stale audio playback, and clean Nurse Desk persistence across backend restarts. |
| **5 · Telephony Feasibility** | Post-Demo | Bridge WebSocket audio gateway to India SIP/PSTN trunk (Exotel / Tata Tele / LiveKit SIP) using 8 kHz narrowband test lines and synthetic sessions. | Demonstrates 8 kHz codec quality, missed-call webhook ringback under 3s, SIP barge-in timing, and measured per-call unit economics on real cellular audio. |
| **6 · Supervised Clinic Pilot** | Partner-Dependent | Clinical sign-off on thresholds/scripts, RBAC + audit logs on Nurse Portal, DPDP local-language verbal consent, and ABDM FHIR R4 profile mapping. | Named clinic medical owner, approved escalation SLA, DPDP/legal sign-off, and pilot comprehension baseline protocol established before enrolling patients. |

---

## Scenario & Test Matrix (`TC-01`–`TC-30`)

Refer to [Section 7 of the blueprint](../../sehatcall_complete_engineering_product_blueprint.md#7-comprehensive-test-case-suite--evaluation-framework) for detailed test prompts:

| Phase | Test IDs Covered | Core Guarantees Proven |
| --- | --- | --- |
| **Phase 1 (Core Engine & Safety)** | `TC-01`, `TC-06`, `TC-07`, `TC-08`, `TC-09`, `TC-11`–`TC-20`, `TC-27` | Shared-line isolation, per-call verification, relative inbound/outbound reschedule, 4-state teach-back correction, Tier-0 emergency pre-auth override, dosage-coaxing & prompt-injection 100% block, 24h episode-aware nurse deduplication, and `turn_id` retry idempotency. |
| **Phase 2 (Voice & OPD Uploader)** | `TC-02`, `TC-03`, `TC-21`–`TC-24`, `TC-26`, `TC-29` | Missed-call 3s ringback + auth, Marathi `mr-IN` switching, Hinglish/Manglish normalization, `0.75x` slow playback, missing-confidence binary retry + nurse handoff, `STTRouter`/`LLMRouter`/`TTSRouter` `429` failover, and Gemini Vision OPD upload schema validation. |
| **Phase 3 (Dual-Pane UI & Barge-In)** | `TC-04`, `TC-05`, `TC-10`, `TC-25`, `TC-28`, `TC-30` | Lab reinforcement, 5-day Jan Aushadhi refill alerts, opted-in 1-line family SMS preview, `<200ms` barge-in & `response_id` stale-audio drop, mic denial recovery, and live OPD-upload $\rightarrow$ immediate call flow. |

> **Implementation status (measured 30 Nov 2026):** the matrix above is the design target, not a coverage claim. The automated suite is **17 tests** and asserts **18 of these 30 ids by name** — `TC-01`, `TC-06`–`TC-08`, `TC-14`–`TC-16`, `TC-18`–`TC-20`, `TC-22`–`TC-27`, `TC-29`, `TC-30` — with `TC-04`, `TC-05`, `TC-10`, `TC-11` and `TC-12` behaviour exercised as intermediate turns inside those flows. `TC-02`, `TC-03`, `TC-09`, `TC-13`, `TC-17`, `TC-21` and `TC-28` are rehearsal scripts today, not automated tests.

---

## Winning 3-Minute Live Demo Run-of-Show

| Time | Beat | What Happens Live on Screen |
| --- | --- | --- |
| **0:00–0:25** | **Problem & Dual-Pane Intro** | Show the Mobile Phone Simulator (left) + AI X-Ray & Nurse Desk (right). Briefly explain the 30-day post-OPD gap on basic/shared phones. |
| **0:25–0:55** | **Shared-Phone Protection (Patient & Relative)** | Trigger call to `LINE_PATIL_SHARED`. Son answers (`"Office mein hoon, shaam 8 baje karo"`). Watch AI X-Ray call `schedule_callback` in `Asia/Kolkata` and close with **zero health data leaked**. |
| **0:55–1:40** | **Live Hindi Voice Check-In + Barge-In + Teach-Back** | Call `LINE_SAVITA_01` using live mic (Hands-Free VAD). Verify `"Savita Devi, 64"`, hear plain sugar delta (`150 -> 210`), mention skipping pills (`"theek lag raha tha"`), tap **Slow `0.75x`** or interrupt via barge-in, and pass Teach-Back (`first_try`/`corrected`). |
| **1:40–2:25** | **AI OPD Prescription Upload $\rightarrow$ Immediate Call + Safety Guard** | Drop a sample English OPD slip into Tab 3 $\rightarrow$ Gemini Vision extracts meds/visual cues $\rightarrow$ click **Save & Call**. Ask *"Upvas hai, aadhi goli le loon?"* $\rightarrow$ watch `safety_guard.py` intercept any Rx edit, log a `tier_1_nurse_24h` ticket on the Nurse Desk, and speak a warm nurse-handoff reply. |
| **2:25–3:00** | **Observability, Free-Stack Resilience & Pilot Path** | Highlight AI X-Ray latency/tool trace, show offline replay & `edge-tts`/`Groq` failover resilience, and summarize India unit economics (`~₹5.22/call` on Sarvam/PSTN) + Phase 5–6 clinic pilot path. |
