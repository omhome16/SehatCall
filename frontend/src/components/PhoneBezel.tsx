import { useState } from 'react';
import {
  Mic,
  MicOff,
  Phone,
  PhoneCall,
  PhoneIncoming,
  PhoneOff,
  Play,
  RotateCcw,
  Send,
  ShieldCheck,
  Volume2,
  VolumeX,
  Gauge,
} from 'lucide-react';
import type { LineInfo, ReplayScenario, VoiceMode } from '../types/sehatcall';

interface PhoneBezelProps {
  lines: LineInfo[];
  selectedLineId: string;
  onSelectLine: (lineId: string) => void;
  callId: string | null;
  callStatus: 'idle' | 'ringback' | 'active';
  ringbackCountdown: number;
  callSeconds: number;
  language: 'hi-IN' | 'mr-IN';
  playbackSpeed: number;
  verifiedPatientId: string | null;
  fsmState: string;
  lastCaption: string;
  lastTranscript: string;
  familySmsPreview: string | null;
  isPlayingAudio: boolean;
  isProcessingTurn: boolean;
  vadListening: boolean;
  userSpeaking: boolean;
  vadError: string | null;
  micMuted: boolean;
  onToggleMicMute: () => void;
  sttMode: 'server' | 'browser' | 'none';
  ttsProvider: string | null;
  voiceMode: VoiceMode;
  onVoiceModeChange: (mode: VoiceMode) => void;
  speakerSafe: boolean;
  onSpeakerSafeChange: (safe: boolean) => void;
  pttRecording: boolean;
  onPttStart: () => void;
  onPttStop: () => void;
  onStartCall: (direction: 'outbound' | 'inbound_missed_call' | 'inbound_direct') => void;
  onHangUp: () => void;
  onStopAudio: () => void;
  onToggleSlow: () => void;
  onRepeatLast: () => void;
  onSendText: (text: string) => void;
  replayScenarios: ReplayScenario[];
  onRunReplay: (scenarioId: string) => void;
}

const QUICK_CHIPS = [
  { label: 'Savita (Verify)', text: 'Main Savita Devi bol rahi hoon, umar 64' },
  { label: 'Son Reschedule (MR)', text: 'Nahi mi Suresh mulga boltoy, office madhe aahe, ratri 8 vajta kara' },
  { label: 'Skipped 4 Days', text: 'Tabiyat theek lag rahi thi isliye 4 din se goli nahi li' },
  { label: 'Upvas + Half Pill?', text: 'Kal Ekadashi ka upvas hai, aadhi goli le loon kya?' },
  { label: 'Chest Pain (Tier-0)', text: 'Abhi chhati mein tez dard hai aur saans phool rahi hai' },
];

export function PhoneBezel({
  lines,
  selectedLineId,
  onSelectLine,
  callId,
  callStatus,
  ringbackCountdown,
  callSeconds,
  language,
  playbackSpeed,
  verifiedPatientId,
  fsmState,
  lastCaption,
  lastTranscript,
  familySmsPreview,
  isPlayingAudio,
  isProcessingTurn,
  vadListening,
  userSpeaking,
  vadError,
  micMuted,
  onToggleMicMute,
  sttMode,
  ttsProvider,
  voiceMode,
  onVoiceModeChange,
  speakerSafe,
  onSpeakerSafeChange,
  pttRecording,
  onPttStart,
  onPttStop,
  onStartCall,
  onHangUp,
  onStopAudio,
  onToggleSlow,
  onRepeatLast,
  onSendText,
  replayScenarios,
  onRunReplay,
}: PhoneBezelProps) {
  const [textInput, setTextInput] = useState('');
  const [captionsVisible, setCaptionsVisible] = useState(true);

  const formatTimer = (sec: number) => {
    const m = Math.floor(sec / 60).toString().padStart(2, '0');
    const s = (sec % 60).toString().padStart(2, '0');
    return `${m}:${s}`;
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!textInput.trim()) return;
    onSendText(textInput.trim());
    setTextInput('');
  };

  const speechEngineLabel = micMuted
    ? 'Mic Muted'
    : {
        server: vadListening ? 'Hands-Free Silero VAD Active (1.4s pause)' : 'VAD Paused',
        browser: 'Browser Speech Recognition (no STT key)',
        none: 'No speech engine available',
      }[sttMode];

  return (
    <div className="flex flex-col gap-3">
      {/* Realistic Handset Frame */}
      <div className="mx-auto w-full max-w-[400px] rounded-[2.4rem] border-[6px] border-[#182B28] bg-white p-4 shadow-xl">
        {/* Top Speaker Notch */}
        <div className="mb-3 flex items-center justify-between px-2">
          <span className="font-mono text-[10px] font-semibold text-[#4F6B66]">CELLULAR SIM · 8kHz</span>
          <div className="h-1.5 w-16 rounded-full bg-[#182B28]/80" />
          <span className="rounded bg-[#E6F4F1] px-1.5 py-0.5 font-mono text-[10px] font-bold text-[#0B6E68]">
            {language}
          </span>
        </div>

        {/* IDLE / DIALER SCREEN */}
        {callStatus === 'idle' && (
          <div className="space-y-4 py-2">
            <div className="rounded-2xl bg-[#F4F9F8] p-4 text-center border border-[#DCE8E5]">
              <div className="mx-auto mb-2 flex h-12 w-12 items-center justify-center rounded-full bg-[#0B6E68] text-white">
                <Phone className="h-6 w-6" />
              </div>
              <h2 className="text-base font-bold text-[#102421]">SehatCall Line Simulator</h2>
              <p className="mt-1 text-xs text-[#4F6B66]">
                Pick a simulated household phone line, then receive a call or send a free missed call.
              </p>
            </div>

            <div>
              <label className="block text-[11px] font-bold uppercase tracking-wider text-[#4F6B66]">
                Household Line
              </label>
              <select
                value={selectedLineId}
                onChange={(e) => onSelectLine(e.target.value)}
                className="mt-1.5 w-full rounded-xl border border-[#C7D8D4] bg-white px-3 py-2.5 text-xs font-semibold text-[#102421] outline-none focus:border-[#0B6E68]"
              >
                {lines.map((l) => (
                  <option key={l.line_id} value={l.line_id}>
                    {l.line_id} — {l.callers} {l.profile_count > 1 ? '(SHARED)' : ''}
                  </option>
                ))}
              </select>
            </div>

            <div className="space-y-2">
              <button
                onClick={() => onStartCall('outbound')}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#0B6E68] px-4 py-3 text-sm font-bold text-white shadow-sm hover:bg-[#095954]"
              >
                <PhoneIncoming className="h-4 w-4" />
                Simulate Incoming Weekly Call
              </button>

              <button
                onClick={() => onStartCall('inbound_missed_call')}
                className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#0B6E68] bg-[#E6F4F1] px-4 py-2.5 text-xs font-bold text-[#0B6E68] hover:bg-[#D5ECE7]"
              >
                <PhoneCall className="h-4 w-4" />
                Give Free Missed Call (3s Ringback)
              </button>

              <button
                onClick={() => onStartCall('inbound_direct')}
                className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#D6E2DF] bg-white px-4 py-2 text-xs font-semibold text-[#102421] hover:bg-[#F7FAF9]"
              >
                <Phone className="h-3.5 w-3.5 text-[#1E4E8C]" />
                Call SehatCall
              </button>
            </div>
          </div>
        )}

        {/* MISSED-CALL 3S RINGBACK SCREEN */}
        {callStatus === 'ringback' && (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <div className="mb-4 flex h-16 w-16 animate-pulse items-center justify-center rounded-full bg-[#0B6E68]/15 text-[#0B6E68]">
              <PhoneIncoming className="h-8 w-8" />
            </div>
            <div className="text-sm font-bold text-[#102421]">Missed Call Registered</div>
            <p className="mt-1 text-xs text-[#4F6B66]">
              SehatCall toll-free ringback to <code className="font-mono">{selectedLineId}</code> in{' '}
              <span className="font-mono text-sm font-bold text-[#0B6E68]">{ringbackCountdown}s</span>...
            </p>
          </div>
        )}

        {/* ACTIVE CALL SCREEN */}
        {callStatus === 'active' && (
          <div className="space-y-3">
            {/* Call Status Header */}
            <div className="rounded-2xl bg-[#102421] p-3.5 text-white">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-sm font-bold">SehatCall Companion</div>
                  <div className="font-mono text-[11px] text-emerald-300">
                    {selectedLineId} · {formatTimer(callSeconds)}
                  </div>
                </div>
                <span
                  className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                    verifiedPatientId ? 'bg-emerald-500/20 text-emerald-200' : 'bg-amber-500/20 text-amber-200'
                  }`}
                >
                  {verifiedPatientId ? `VERIFIED: ${verifiedPatientId}` : 'UNVERIFIED'}
                </span>
              </div>

              {/* Waveform Bars */}
              <div className="mt-3 flex h-8 items-center justify-center gap-1">
                {Array.from({ length: 16 }).map((_, idx) => {
                  const active = isPlayingAudio || userSpeaking || pttRecording || isProcessingTurn;
                  return (
                    <span
                      key={idx}
                      style={{ animationDelay: `${(idx % 5) * 120}ms` }}
                      className={`w-1 rounded-full transition-all ${
                        active
                          ? `voice-bar h-6 ${userSpeaking || pttRecording ? 'bg-amber-300' : 'bg-emerald-300'}`
                          : 'h-1.5 bg-white/25'
                      }`}
                    />
                  );
                })}
              </div>

              <div className="mt-1.5 flex items-center justify-between text-[11px] text-white/80">
                <span>
                  {isProcessingTurn
                    ? 'Thinking & checking safety guard...'
                    : isPlayingAudio
                      ? 'Speaking...'
                      : userSpeaking || pttRecording
                        ? 'Listening to caller...'
                        : 'Ready'}
                </span>
                <span className="font-mono">{fsmState}</span>
              </div>
            </div>

            {/* Live Approved Captions (toggleable) */}
            <div className="rounded-2xl border border-[#DCE8E5] bg-[#F7FAF9] p-3 space-y-2">
              <div className="flex items-center justify-between text-[10px] font-bold uppercase text-[#0B6E68]">
                <span className="inline-flex items-center gap-1">
                  <ShieldCheck className="h-3 w-3" /> Approved Voice Output
                </span>
                <span className="flex items-center gap-2">
                  <span className="font-mono text-[#4F6B66]">{playbackSpeed}x speed</span>
                  <button
                    type="button"
                    onClick={() => setCaptionsVisible((v) => !v)}
                    aria-pressed={captionsVisible}
                    className="rounded-md border border-[#C7D8D4] bg-white px-1.5 py-0.5 text-[10px] font-bold normal-case text-[#4F6B66] hover:border-[#0B6E68] hover:text-[#0B6E68]"
                  >
                    {captionsVisible ? 'Hide CC' : 'Show CC'}
                  </button>
                </span>
              </div>
              {ttsProvider === 'captions-only' && (
                <div className="rounded-lg bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-800">
                  Voice audio unavailable — reply shown as captions. The call continues.
                </div>
              )}
              {captionsVisible ? (
                <>
                  {lastTranscript && (
                    <div className="text-right">
                      <span className="inline-block rounded-xl bg-[#EBF2FA] px-2.5 py-1.5 text-xs text-[#1E4E8C]">
                        {lastTranscript}
                      </span>
                    </div>
                  )}
                  <p className="text-sm font-medium leading-snug text-[#102421]">
                    {lastCaption || 'Connecting...'}
                  </p>
                </>
              ) : (
                <p className="text-[11px] italic text-[#4F6B66]">
                  Captions hidden — the call continues normally.
                </p>
              )}
            </div>

            {/* Family SMS Preview Toast */}
            {familySmsPreview && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-2.5 text-xs">
                <div className="font-bold text-emerald-900">Family SMS Preview Sent</div>
                <p className="mt-0.5 text-emerald-800">{familySmsPreview}</p>
              </div>
            )}

            {/* Senior-Friendly Action Buttons */}
            <div className="grid grid-cols-5 gap-1.5">
              <button
                onClick={onToggleSlow}
                className={`flex flex-col items-center justify-center rounded-xl border py-2 text-[10px] font-bold ${
                  playbackSpeed <= 0.8
                    ? 'border-[#0B6E68] bg-[#E6F4F1] text-[#0B6E68]'
                    : 'border-[#D6E2DF] bg-white text-[#102421]'
                }`}
              >
                <Gauge className="mb-0.5 h-4 w-4" />
                {playbackSpeed <= 0.8 ? '0.75x ON' : 'Slow 0.75x'}
              </button>
              <button
                onClick={onRepeatLast}
                className="flex flex-col items-center justify-center rounded-xl border border-[#D6E2DF] bg-white py-2 text-[10px] font-bold text-[#102421] hover:bg-[#F7FAF9]"
              >
                <RotateCcw className="mb-0.5 h-4 w-4" />
                Repeat
              </button>
              <button
                onClick={onToggleMicMute}
                aria-pressed={micMuted}
                className={`flex flex-col items-center justify-center rounded-xl border py-2 text-[10px] font-bold ${
                  micMuted
                    ? 'border-[#B45309] bg-amber-50 text-[#B45309]'
                    : 'border-[#D6E2DF] bg-white text-[#102421] hover:bg-[#F7FAF9]'
                }`}
              >
                {micMuted ? <MicOff className="mb-0.5 h-4 w-4" /> : <Mic className="mb-0.5 h-4 w-4" />}
                {micMuted ? 'Muted' : 'Mute'}
              </button>
              <button
                onClick={onStopAudio}
                className="flex flex-col items-center justify-center rounded-xl border border-[#D6E2DF] bg-white py-2 text-[10px] font-bold text-[#B45309] hover:bg-amber-50"
              >
                {isPlayingAudio ? <VolumeX className="mb-0.5 h-4 w-4" /> : <Volume2 className="mb-0.5 h-4 w-4" />}
                Stop
              </button>
              <button
                onClick={onHangUp}
                className="flex flex-col items-center justify-center rounded-xl bg-[#B91C1C] py-2 text-[10px] font-bold text-white hover:bg-red-800"
              >
                <PhoneOff className="mb-0.5 h-4 w-4" />
                Hang Up
              </button>
            </div>

            {/* Dual-Mode Voice Controls */}
            <div className="rounded-xl border border-[#E2ECE9] bg-[#FAFDFC] p-2.5 space-y-2">
              <div className="flex items-center justify-between gap-1">
                <div className="flex rounded-lg bg-[#EBF1EF] p-0.5 text-[11px] font-semibold">
                  {(['vad', 'ptt', 'text'] as VoiceMode[]).map((m) => (
                    <button
                      key={m}
                      onClick={() => onVoiceModeChange(m)}
                      className={`rounded-md px-2.5 py-1 uppercase ${
                        voiceMode === m ? 'bg-white text-[#0B6E68] shadow-xs' : 'text-[#4F6B66]'
                      }`}
                    >
                      {m}
                    </button>
                  ))}
                </div>
                <label className="flex items-center gap-1 text-[10px] font-semibold text-[#4F6B66]">
                  <input
                    type="checkbox"
                    checked={speakerSafe}
                    onChange={(e) => onSpeakerSafeChange(e.target.checked)}
                    className="accent-[#0B6E68]"
                  />
                  Speaker-Safe
                </label>
              </div>

              {vadError && (
                <div className="rounded-lg bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  Mic/VAD unavailable ({vadError}). Use Push-to-Talk or Typed Text below.
                </div>
              )}

              {sttMode === 'none' && voiceMode !== 'text' && (
                <div className="rounded-lg bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                  No server STT key and this browser has no speech API. Use Typed Text, or add a
                  Groq / Sarvam key under API Keys.
                </div>
              )}

              {voiceMode === 'vad' && (
                <div className="flex items-center justify-between rounded-lg bg-white px-2.5 py-1.5 text-xs border border-[#DCE8E5]">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[#0B6E68]">
                    {vadListening ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5 text-[#4F6B66]" />}
                    {speechEngineLabel}
                  </span>
                  <span className="font-mono text-[10px] text-[#4F6B66]">{callId?.slice(0, 11)}</span>
                </div>
              )}

              {voiceMode === 'ptt' && (
                <button
                  onMouseDown={onPttStart}
                  onMouseUp={onPttStop}
                  onTouchStart={onPttStart}
                  onTouchEnd={onPttStop}
                  className={`flex w-full items-center justify-center gap-2 rounded-xl py-2.5 text-xs font-bold text-white transition ${
                    pttRecording ? 'bg-[#B45309] animate-pulse' : 'bg-[#1E4E8C] hover:bg-[#173E70]'
                  }`}
                >
                  <Mic className="h-4 w-4" />
                  {pttRecording ? 'Recording... Release to Send' : 'Hold to Speak (Push-to-Talk)'}
                </button>
              )}

              {/* Always-available text turn box + quick chips */}
              <form onSubmit={handleSubmit} className="flex gap-1.5">
                <input
                  value={textInput}
                  onChange={(e) => setTextInput(e.target.value)}
                  placeholder="Type Hindi / Marathi / Hinglish turn..."
                  className="flex-1 rounded-xl border border-[#C7D8D4] bg-white px-3 py-1.5 text-xs outline-none focus:border-[#0B6E68]"
                />
                <button
                  type="submit"
                  className="rounded-xl bg-[#0B6E68] px-3 py-1.5 text-white hover:bg-[#095954]"
                  aria-label="Send turn"
                >
                  <Send className="h-3.5 w-3.5" />
                </button>
              </form>

              <div className="flex flex-wrap gap-1">
                {QUICK_CHIPS.map((c) => (
                  <button
                    key={c.label}
                    type="button"
                    onClick={() => onSendText(c.text)}
                    className="rounded-md border border-[#D6E2DF] bg-white px-1.5 py-0.5 text-[10px] font-medium text-[#4F6B66] hover:border-[#0B6E68] hover:text-[#0B6E68]"
                  >
                    {c.label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Offline Scripted Replay Drawer */}
      <div className="mx-auto w-full max-w-[400px] rounded-2xl border border-[#D6E2DF] bg-white p-3.5">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-xs font-bold text-[#102421]">1-Click Offline Scripted Replays</span>
          <span className="font-mono text-[10px] text-[#4F6B66]">Same FSM + SQLite</span>
        </div>
        <div className="space-y-1.5">
          {replayScenarios.map((sc) => (
            <button
              key={sc.id}
              onClick={() => onRunReplay(sc.id)}
              className="flex w-full items-center justify-between rounded-xl border border-[#E5EEEC] bg-[#FAFDFC] px-3 py-2 text-left text-xs font-semibold text-[#102421] hover:border-[#0B6E68] hover:bg-[#E6F4F1]"
            >
              <span>{sc.title}</span>
              <Play className="h-3.5 w-3.5 shrink-0 text-[#0B6E68]" />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
