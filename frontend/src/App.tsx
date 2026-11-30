import { useCallback, useEffect, useState } from 'react';
import { Activity, FileText, KeyRound, RotateCcw, Stethoscope } from 'lucide-react';
import { AiXRayPanel } from './components/AiXRayPanel';
import { NurseDeskPanel } from './components/NurseDeskPanel';
import { OpdUploader } from './components/OpdUploader';
import { PhoneBezel } from './components/PhoneBezel';
import { ProviderModal } from './components/ProviderModal';
import { useVoiceCall } from './hooks/useVoiceCall';
import type {
  CallbackRequest,
  CallLog,
  LineInfo,
  NurseTicket,
  PatientRecord,
  ProviderStatus,
  ReplayScenario,
  TurnTelemetry,
} from './types/sehatcall';

type RightTab = 'xray' | 'nurse' | 'opd';

export default function App() {
  const [rightTab, setRightTab] = useState<RightTab>('xray');
  const [providers, setProviders] = useState<ProviderStatus | null>(null);
  const [lines, setLines] = useState<LineInfo[]>([]);
  const [selectedLineId, setSelectedLineId] = useState('LINE_SAVITA_01');
  const [patients, setPatients] = useState<PatientRecord[]>([]);
  const [tickets, setTickets] = useState<NurseTicket[]>([]);
  const [callbacks, setCallbacks] = useState<CallbackRequest[]>([]);
  const [calls, setCalls] = useState<CallLog[]>([]);
  const [familyMessages, setFamilyMessages] = useState<any[]>([]);
  const [replayScenarios, setReplayScenarios] = useState<ReplayScenario[]>([]);
  const [xrayTurns, setXrayTurns] = useState<TurnTelemetry[]>([]);
  const [keysOpen, setKeysOpen] = useState(false);

  const refreshWorkspace = useCallback(async () => {
    try {
      const data = await fetch('/api/workspace').then((r) => r.json());
      setProviders(data.health.providers);
      setLines(data.lines);
      setPatients(data.patients);
      setTickets(data.tickets);
      setCallbacks(data.callbacks);
      setCalls(data.calls);
      setFamilyMessages(data.family_messages);
      setReplayScenarios(data.replay_scenarios);
    } catch {
      // Backend starting up
    }
  }, []);

  useEffect(() => {
    refreshWorkspace();
  }, [refreshWorkspace]);

  const voice = useVoiceCall({
    providers,
    onTurnCommitted: (turn) => setXrayTurns((prev) => [...prev, turn]),
    onCallMetaChange: refreshWorkspace,
  });

  const handleStartCall = (direction: 'outbound' | 'inbound_missed_call' | 'inbound_direct') => {
    setXrayTurns([]);
    setRightTab('xray');
    const lineMeta = lines.find((l) => l.line_id === selectedLineId);
    voice.startCall(selectedLineId, direction, lineMeta?.default_language || 'hi-IN');
  };

  const handleRunReplay = async (scenarioId: string) => {
    const res = await fetch(`/api/replay/${scenarioId}?synthesize_audio=true`, { method: 'POST' });
    const data = await res.json();
    setSelectedLineId(data.start.line_id);
    setXrayTurns(data.turns);
    setRightTab('xray');
    voice.syncReplayOutcome(data.start, data.turns);
    refreshWorkspace();
  };

  const handleTicketStatus = async (ticketId: string, status: 'acknowledged' | 'resolved') => {
    await fetch(`/api/nurse/tickets/${ticketId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    });
    refreshWorkspace();
  };

  const handleResetDemo = async () => {
    if (!window.confirm('Clear all calls, nurse tickets and callbacks, and restore the seeded patients?')) {
      return;
    }
    await fetch('/api/demo/reset', { method: 'POST' });
    voice.resetLocalState();
    setXrayTurns([]);
    await refreshWorkspace();
  };

  const activeSttLabel = providers?.stt.sarvam
    ? 'Sarvam Saaras'
    : providers?.stt.groq_whisper
      ? 'Groq Whisper'
      : providers?.stt.local_faster_whisper
        ? 'faster-whisper'
        : 'Browser Speech';

  const activeLlmLabel = providers?.llm.gemini
    ? 'Gemini 2.5 Flash'
    : providers?.llm.groq
      ? 'Groq Failover'
      : 'Deterministic Engine';

  const activeTtsLabel = providers?.tts.sarvam_bulbul ? 'Sarvam Bulbul' : 'Edge-TTS Neural';

  return (
    <div className="min-h-screen bg-[#F3F7F6] text-[#102421]">
      {/* Top Bar */}
      <header className="sticky top-0 z-30 border-b border-[#D6E2DF] bg-white/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#0B6E68] text-white font-bold">
              S
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold tracking-tight text-[#102421]">SehatCall v2.0</h1>
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-900">
                  Synthetic Prototype
                </span>
              </div>
              <p className="text-xs text-[#4F6B66]">Post-OPD Chronic-Care Voice Companion · Dual-Pane Simulator</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-lg border border-[#D6E2DF] bg-[#F7FAF9] px-2.5 py-1 font-mono text-[11px] text-[#4F6B66]">
              STT: <strong className="text-[#102421]">{activeSttLabel}</strong>
            </span>
            <span className="rounded-lg border border-[#D6E2DF] bg-[#F7FAF9] px-2.5 py-1 font-mono text-[11px] text-[#4F6B66]">
              AI: <strong className="text-[#102421]">{activeLlmLabel}</strong>
            </span>
            <span className="rounded-lg border border-[#D6E2DF] bg-[#F7FAF9] px-2.5 py-1 font-mono text-[11px] text-[#4F6B66]">
              TTS: <strong className="text-[#0B6E68]">{activeTtsLabel}</strong>
            </span>
            <button
              onClick={handleResetDemo}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#E7D3C3] bg-white px-3 py-1.5 text-xs font-semibold text-[#B45309] hover:border-[#B45309] hover:bg-amber-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Demo
            </button>
            <button
              onClick={() => setKeysOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#C7D8D4] bg-white px-3 py-1.5 text-xs font-semibold text-[#102421] hover:border-[#0B6E68]"
            >
              <KeyRound className="h-3.5 w-3.5 text-[#0B6E68]" />
              API Keys
            </button>
          </div>
        </div>
      </header>

      {/* Main Dual-Pane Grid */}
      <main className="mx-auto grid max-w-7xl gap-6 px-4 py-6 lg:grid-cols-[410px_1fr]">
        {/* Left Pane: Phone Simulator */}
        <aside>
          <PhoneBezel
            lines={lines}
            selectedLineId={selectedLineId}
            onSelectLine={setSelectedLineId}
            callId={voice.callId}
            callStatus={voice.callStatus}
            ringbackCountdown={voice.ringbackCountdown}
            callSeconds={voice.callSeconds}
            language={voice.language}
            playbackSpeed={voice.playbackSpeed}
            verifiedPatientId={voice.verifiedPatientId}
            fsmState={voice.fsmState}
            lastCaption={voice.lastCaption}
            lastTranscript={voice.lastTranscript}
            familySmsPreview={voice.familySmsPreview}
            isPlayingAudio={voice.isPlayingAudio}
            isProcessingTurn={voice.isProcessingTurn}
            vadListening={voice.vadListening}
            userSpeaking={voice.userSpeaking}
            vadError={voice.vadError}
            voiceMode={voice.voiceMode}
            onVoiceModeChange={voice.setVoiceMode}
            speakerSafe={voice.speakerSafe}
            onSpeakerSafeChange={voice.setSpeakerSafe}
            pttRecording={voice.pttRecording}
            micMuted={voice.micMuted}
            onToggleMicMute={voice.toggleMicMute}
            sttMode={voice.sttMode}
            ttsProvider={voice.ttsProvider}
            onPttStart={voice.startPtt}
            onPttStop={voice.stopPtt}
            onStartCall={handleStartCall}
            onHangUp={voice.hangUp}
            onStopAudio={voice.stopAudio}
            onToggleSlow={voice.toggleSlow}
            onRepeatLast={voice.repeatLast}
            onSendText={(txt) => voice.sendTextTurn(txt)}
            replayScenarios={replayScenarios}
            onRunReplay={handleRunReplay}
          />
        </aside>

        {/* Right Pane: Clinical & AI Command Center */}
        <section className="space-y-4">
          <div className="flex flex-wrap gap-2 rounded-2xl border border-[#D6E2DF] bg-white p-1.5">
            <button
              onClick={() => setRightTab('xray')}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
                rightTab === 'xray' ? 'bg-[#0B6E68] text-white' : 'text-[#4F6B66] hover:bg-[#F3F7F6]'
              }`}
            >
              <Activity className="h-4 w-4" />
              Live AI X-Ray Inspector ({xrayTurns.length})
            </button>
            <button
              onClick={() => setRightTab('nurse')}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
                rightTab === 'nurse' ? 'bg-[#0B6E68] text-white' : 'text-[#4F6B66] hover:bg-[#F3F7F6]'
              }`}
            >
              <Stethoscope className="h-4 w-4" />
              Nurse Desk & Records
              {tickets.filter((t) => t.status !== 'resolved').length > 0 && (
                <span className="rounded-full bg-[#B45309] px-1.5 py-0.5 text-[10px] text-white">
                  {tickets.filter((t) => t.status !== 'resolved').length}
                </span>
              )}
            </button>
            <button
              onClick={() => setRightTab('opd')}
              className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-bold transition ${
                rightTab === 'opd' ? 'bg-[#0B6E68] text-white' : 'text-[#4F6B66] hover:bg-[#F3F7F6]'
              }`}
            >
              <FileText className="h-4 w-4" />
              OPD Prescription Uploader
            </button>
          </div>

          {rightTab === 'xray' && <AiXRayPanel turns={xrayTurns} activeCallId={voice.callId} />}
          {rightTab === 'nurse' && (
            <NurseDeskPanel
              tickets={tickets}
              callbacks={callbacks}
              calls={calls}
              patients={patients}
              familyMessages={familyMessages}
              onTicketStatus={handleTicketStatus}
              onStartPatientCall={(lineId, lang) => {
                setSelectedLineId(lineId);
                setXrayTurns([]);
                setRightTab('xray');
                voice.startCall(lineId, 'outbound', lang);
              }}
            />
          )}
          {rightTab === 'opd' && (
            <OpdUploader
              onSavedAndCall={async (patient) => {
                setSelectedLineId(patient.line_id);
                setXrayTurns([]);
                setRightTab('xray');
                await Promise.all([
                  refreshWorkspace(),
                  voice.startCall(patient.line_id, 'outbound', patient.preferred_language),
                ]);
              }}
            />
          )}
        </section>
      </main>

      <ProviderModal open={keysOpen} onClose={() => setKeysOpen(false)} onSaved={refreshWorkspace} />
    </div>
  );
}
