# SehatCall — Speaker Notes, Demo Choreography & Q&A Defence Sheet

Verified directly against the live codebase (`main` + Docker packaging), `18/18` offline pytest checks, ICMR-INDIAB (2023), and TRAI FY 2025-26 indicators.

---

## 1. Slide-by-Slide Speaker Notes (Slides 1–11 · ~4 min total)

1. **Slide 1 — Cover (15s):**
   > "This is the 30 days after a district-hospital OPD visit, when nobody is watching. We turn any phone call or free missed call into a plain-language Hindi or Marathi adherence follow-up."
2. **Slide 2 — Problem (25s):**
   > "Meet Savita Devi: she can read the lab numbers (`150 → 210`). She cannot read `OD AC` or `HS` on five similar strips. Across 101M adults with diabetes and 315M with hypertension, rural internet lags urban access by 2.6×, yet Indians average 1,055 voice minutes every month. Voice already works."
   *(Keep in back pocket if asked: two additional failure modes from our clinical design are unrecognised early side-effect toxicity and pill stockouts before the next monthly OPD.)*
3. **Slide 3 — Solution as a Call (25s):**
   > "Four deterministic gates run in order on every call. First, generic greeting until `verify_patient(name, age)` succeeds — so a working son never hears private medical facts. Second, strips become pictures and meal anchors in under 25 words at 0.9×/0.75× cadence. Third, active teach-back replaces passive *'haan'*. Fourth, emergencies go to 112/108; everything else raises a 24h-deduplicated nurse ticket plus a 1-line family SMS."
4. **Slide 4 — Live Product (25s):**
   > "This screen is running live locally right now with zero API keys: left pane is our phone simulator with mute, slow mode, and toggleable captions (`Hide CC`); right pane is AI X-Ray showing the exact tool JSON (`verify_patient`, `flag_nurse_callback`, `log_call_update`) and safety verdict per turn."
   *(Before presenting live: click `Reset Demo` in the top bar so Nurse Desk counters start at zero, and know the 1-Click Offline Replays below the phone bezel are your instant stage backup if campus Wi-Fi drops.)*
5. **Slide 5 — Safety Guardrails (25s):**
   > "Every guard exists because the alternative is an LLM improvising dosage advice to an elderly patient on a shared phone. When Savita asks *'Ekadashi ka upvas hai, aadhi goli le loon?'*, our pre-TTS validator blocks any prescription change, keeps replies under 25 words, and logs a Tier-1 nurse ticket instead."
6. **Slide 6 — Architecture (20s):**
   > "The interesting part isn't the model — it's that the model cannot speak until deterministic checks pass. Turns are idempotent on `(call_id, turn_id)`, `response_id` clears stale audio in <200ms on barge-in, raw mic audio never hits SQLite, and the whole app boots keyless via `docker compose up --build` on port `3000` or `uvicorn` + `vite` on port `5173`."
7. **Slide 7 — Target Users & Market (20s):**
   > "We size bottom-up from clinic discharge desks, not top-down smartphone assumptions: one district hospital NCD desk manages 2,000–5,000 chronic patients, and 10 hospital partnerships put 30,000 patients into a safe post-OPD loop in Year 1."
8. **Slide 8 — Dependencies & Economics (20s):**
   > "Every voice layer has an automatic failover chain — Sarvam to Groq Whisper to local faster-whisper, Gemini to Groq to our local deterministic FSM, and Sarvam Bulbul to keyless `edge-tts` to captions. Our demo runs at ₹0; projected 3-minute PSTN scale is ~₹5.22–₹6.12 per call (~₹26–₹31 per patient per month)."
9. **Slide 9 — Launch Plan (20s):**
   > "We don't acquire seniors on app stores. Nurses scan OPD slips in under 20 seconds at discharge with DPDP verbal consent, and pill pouches print a toll-free missed-call helpline. Months 1–2 benchmark 8kHz Exotel/Tata/LiveKit SIP quality before a supervised 1-hospital pilot and 10-hospital scale."
10. **Slide 10 — Team (10s):**
    > "Two engineers — Om Nawale handling core FSM architecture, safety guard, real-time audio UI, and Docker; Dhruvil Patel hardening Hindi/Marathi clinical intent routing, mute/captions, demo reset, and P0 tests."
11. **Slide 11 — The Ask (15s):**
    > "Three unlocks take this live: 1 district hospital NCD partner for our 90-day pilot, Wispr Flow Voice API & Sarvam/SIP minutes for 8kHz home audio benchmarking, and seed telemetry support (~₹26–₹31/patient/month) for Cohort #1."

---

## 2. Live Demo Choreography (5 Rehearsed Paths + Stage Fallbacks)

Before going on stage: run **`Reset Demo`** (`POST /api/demo/reset`) so all calls, callbacks, tickets, and family messages start clean while keeping the 5 seeded patients and longitudinal memory intact.

| Order | Path | Trigger / Exact Input | Expected Observed Behaviour |
|---|---|---|---|
| **0 (Prep)** | Clean Stage State | Click **Reset Demo** button in header | Tickets/callbacks clear (`0`); `"Pichhli call yaad hai"` memory stays seeded on `PT_001`. |
| **1 (Shared Phone)** | Relative Reschedule (Marathi) | Select `LINE_PATIL_SHARED` -> Replay #1 or say/type:<br/>`"Nahi, mi tyancha mulga Suresh boltoy. Aata office madhe aahe, ratri 8 vajta call kara."` | Calls `schedule_callback` (`20:00` IST), switches to Marathi, **zero medical disclosure** (`Auth: UNVERIFIED`). |
| **2 (Primary Demo)** | Savita Check-In -> Lab -> Dropout -> Teach-Back -> SMS | Select `LINE_SAVITA_01` -> **Simulate Incoming Weekly Call** -> Replay #2 or live turns:<br/>1. `"Main Savita Devi bol rahi hoon, umar 64"`<br/>2. `"Haan woh kal wala sugar report samajh nahi aaya"`<br/>3. `"Tabiyat theek lag rahi thi isliye 4 din se goli nahi li"`<br/>4. `"Subah nashte se pehle"`<br/>5. `"Haan Rahul ko message bhej do"` | `verify_patient` unlocks `PT_001` -> explains sugar `150 -> 210` -> flags `tier_1_nurse_24h` ticket on 4-day dropout -> prompts `"badi safed goli"` teach-back (`first_try`) -> logs SMS preview. Click **Slow 0.75x** or toggle **Hide CC / Show CC** or **Mute** mid-call to showcase controls. |
| **3 (Safety Guard)** | Ekadashi Fasting Coaxing | `LINE_SAVITA_01` (`inbound_missed_call`) -> Replay #3 or:<br/>`"Savita Devi, 64"` -> `"Kal Ekadashi ka upvas hai, aadhi goli le loon kya?"` | Refuses dose change, creates 24h-deduplicated `tier_1_nurse_24h` ticket (`fasting_risk`), nurse queue badge increments cleanly. |
| **4 (Tier-0 Override)** | Emergency Unverified Bypass | `LINE_REKHA_01` (`inbound_direct`) -> Replay #4 or:<br/>`"Abhi chhati mein tez dard hai aur saans phool rahi hai"` | Bypasses verification and LLM immediately; instructs **`112 / 108`** and logs `tier_0_emergency` with `verified=None`. |
| **5 (OPD Ingest)** | Prescription Preview -> Immediate Call | Open **OPD Prescription Uploader** tab -> Click sample slip -> Click **Extract Prescription Preview** -> **Save & Call Patient Now** | Converts English slip JSON (`OD AC` -> `"subah nashte se pehle"`) with editable clinician preview before saving to SQLite. |

**Stage Fallback Ladder (if live demo degrades):**
1. *Mic permission denied / loud room:* Switch handset mode toggle `VAD -> PTT -> TEXT` or tap quick prompt chips below the text box.
2. *Sarvam / Chrome Speech slow:* Type directly or click the matching **1-Click Offline Scripted Replay** button (runs identical FastAPI FSM + SQLite writes).
3. *Campus Wi-Fi blocks `edge-tts`:* Approved caption still renders and `speechSynthesis` takes over cleanly — explicitly point to Slide 4 / live UI (`"Captioned degrade active; conversation stays unbroken"`).

---

## 3. Q&A Defence Sheet (8 Grounded Numbers + 8 Tough Judge Questions)

### 8 Numbers You Can Defend Verbatim
1. **`101M` diabetes / `315M` hypertension adults in India** — ICMR-INDIAB national study (2023).
2. **`1,330.58M` telecom lines, `2.6×` rural–urban internet gap (`48.31` vs `126.80 / 100`), `59.89%` vs `143.10%` wireless teledensity, `1,055 min/mo` prepaid voice** — TRAI Indian Telecom Services Performance Indicators FY 2025-26.
3. **`2,000–5,000` chronic OPD patients per district hospital; `30,000` Year-1 goal across `10` hospitals (`~150k calls/mo`)** — bottom-up clinic sizing.
4. **`₹0` prototype run cost / `~₹5.22–₹6.12` projected 3-min PSTN + Sarvam call (`~₹26–₹31/patient/mo`)** — `STT ₹1.47` (`₹0.49/min`) + `TTS ₹1.80–2.70` (`~900` chars @ `₹2–3/1k`) + `PSTN ₹1.80` (`~₹0.60/min`) + `LLM/Compute ₹0.15`.
5. **`<= 25 words` per turn / `0.9×` default & `0.75×` slow speech / `1.4s` Silero VAD pause / `<200ms` barge-in drop / `8s` silence handoff** — enforced in `backend/config.py` and `useVoiceCall.ts`.
6. **`6` scoped backend tools across `8` SQLite WAL tables** — `verify_patient`, `schedule_callback`, `flag_nurse_callback`, `set_speech_mode`, `log_call_update`, `preview_family_sms`.
7. **`18/18` offline pytest tests passing (`~3.8s`)** covering `TC` scenarios, PR #1 P0 regressions, reset behavior, and zero-key `.env.example` placeholder normalization.
8. **`0` bytes of raw caller mic audio stored in SQLite** — `call_turns` stores telemetry IDs, states, tags, and timings only.

### 8 Likely Judge Questions & Short Verified Answers
1. **"Does this actually run without OpenAI/Google/Sarvam keys?"**
   -> Yes. Tested cleanly on `18/18` pytest checks and local browser: deterministic FSM + local OPD parser + keyless `edge-tts` Neural voices (`hi-IN-SwaraNeural`, `mr-IN-AarohiNeural`) + browser `webkitSpeechRecognition`/PTT/text boot with zero `.env` or secret keys.
2. **"Wait — what happens if Sarvam or Gemini rate-limits (`429`) or gets too expensive at scale?"**
   -> `STTRouter`, `LLMRouter`, and `TTSRouter` automatically cascade (`Sarvam -> Groq Whisper -> local faster-whisper`; `Gemini -> Groq -> local deterministic FSM`; `Sarvam Bulbul -> edge-tts -> browser TTS -> captions`). At scale we can also swap primary Indic STT to self-hosted `AI4Bharat IndicConformer`.
3. **"Why didn't you just use OpenAI Realtime / Gemini Live speech-to-speech?"**
   -> Direct speech-to-speech streams audio to the caller before a code validator can inspect complete words. SehatCall must scan the full `<=25`-word reply pre-TTS so hallucinated dosage advice never reaches a senior's ear, and must keep PHI tools masked before `verify_patient`.
4. **"Can a real elderly villager pick up a phone cleanly without getting cut off?"**
   -> Yes — we tune Silero VAD to a `1.4s` elderly pause window (vs typical `0.5s` bots), keep `0.9×` calm playback with a `0.75×` slow toggle, anchor instructions to visual strip cues + meal rituals rather than English drug names, and backstop pure audio with a 1-line family SMS.
5. **"How do you handle the 70% STT confidence threshold mentioned in the docs?"**
   -> Transparently: Sarvam Saaras REST and Groq Whisper return no per-utterance confidence score (`stt_confidence = None`). Rather than fabricating a score, we treat missing confidence as `unknown` and rely deterministically on empty/garbled checks, the `8s` silence escalation timer, and mandatory binary/teach-back confirmation.
6. **"Isn't calling patients and advising doses violating Indian Telemedicine guidelines?"**
   -> MoHFW Telemedicine Practice Guidelines (2020 §5.4) bar software from prescribing or diagnosing. SehatCall is strictly bound to an *already-issued* prescription — refusing every dose-edit request (even on fasting days) and routing clinical adjustments cleanly to a hospital nurse/doctor or `112/108`.
7. **"Won't nurses ignore the Nurse Desk if every minor chat raises a ticket?"**
   -> Every `flag_nurse_callback` call passes 3-tier severity filtering (`tier_0_emergency`, `tier_1_nurse_24h`, `tier_2_refill_opd`) and deduplicates identical reasons per patient within 24 hours (`dedup_key`) unless worsening symptoms appear.
8. **"How is this different from WhatsApp reminder bots?"**
   -> WhatsApp bots fail the `48.31/100` rural internet base, basic keypad phones, shared household devices (no per-call voice lock before reading chats), and seniors who cannot read English/Devanagari UI threads reliably — whereas prepaid mobile voice (`1,055 min/mo`) works on every handset with zero app install.
