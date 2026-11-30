import { useCallback, useEffect, useRef, useState } from 'react';
import { useMicVAD } from '@ricky0123/vad-react';
import type { ProviderStatus, TurnTelemetry, VoiceMode } from '../types/sehatcall';
import { encodeWav16k } from '../utils/wavEncoder';

interface UseVoiceCallArgs {
  providers: ProviderStatus | null;
  onTurnCommitted: (turn: TurnTelemetry) => void;
  onCallMetaChange: () => void;
}

export function useVoiceCall({ providers, onTurnCommitted, onCallMetaChange }: UseVoiceCallArgs) {
  const [callId, setCallId] = useState<string | null>(null);
  const [callStatus, setCallStatus] = useState<'idle' | 'ringback' | 'active'>('idle');
  const [ringbackCountdown, setRingbackCountdown] = useState(0);
  const [callSeconds, setCallSeconds] = useState(0);
  const [language, setLanguage] = useState<'hi-IN' | 'mr-IN'>('hi-IN');
  const [playbackSpeed, setPlaybackSpeed] = useState(0.9);
  const [verifiedPatientId, setVerifiedPatientId] = useState<string | null>(null);
  const [fsmState, setFsmState] = useState('S1_GREETING_LANG_LOCK');
  const [lastCaption, setLastCaption] = useState('');
  const [lastTranscript, setLastTranscript] = useState('');
  const [familySmsPreview, setFamilySmsPreview] = useState<string | null>(null);
  const [isPlayingAudio, setIsPlayingAudio] = useState(false);
  const [isProcessingTurn, setIsProcessingTurn] = useState(false);
  const [voiceMode, setVoiceMode] = useState<VoiceMode>('vad');
  const [speakerSafe, setSpeakerSafe] = useState(true);
  const [pttRecording, setPttRecording] = useState(false);
  const [micPermissionError, setMicPermissionError] = useState<string | null>(null);
  const [micMuted, setMicMuted] = useState(false);
  const [ttsProvider, setTtsProvider] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const activeAudioRef = useRef<HTMLAudioElement | null>(null);
  const activeAudioUrlRef = useRef<string | null>(null);
  const activeResponseIdRef = useRef<string | null>(null);
  const cancelledIdsRef = useRef<Set<string>>(new Set());
  const turnCounterRef = useRef(0);
  const callIdRef = useRef<string | null>(null);

  // PTT audio capture refs
  const pttCtxRef = useRef<AudioContext | null>(null);
  const pttStreamRef = useRef<MediaStream | null>(null);
  const pttChunksRef = useRef<Float32Array[]>([]);
  const speechRecRef = useRef<any>(null);

  const hasServerStt = Boolean(
    providers?.stt.sarvam || providers?.stt.groq_whisper || providers?.stt.local_faster_whisper,
  );

  // Which speech engine is actually live right now — surfaced on the handset so a missing
  // key or an unsupported browser is never a silent dead end on stage.
  const browserSttAvailable = Boolean(
    (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition,
  );
  const sttMode: 'server' | 'browser' | 'none' = hasServerStt
    ? 'server'
    : browserSttAvailable
      ? 'browser'
      : 'none';

  const nextTurnId = () => {
    turnCounterRef.current += 1;
    return `T${turnCounterRef.current}_${Date.now().toString(36)}`;
  };

  const stopAudio = useCallback((notifyServer = true) => {
    if (activeAudioRef.current) {
      activeAudioRef.current.pause();
      activeAudioRef.current.src = '';
      activeAudioRef.current = null;
    }
    if (activeAudioUrlRef.current) {
      URL.revokeObjectURL(activeAudioUrlRef.current);
      activeAudioUrlRef.current = null;
    }
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    const respId = activeResponseIdRef.current;
    if (respId) {
      cancelledIdsRef.current.add(respId);
      if (notifyServer && wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'cancel_response', response_id: respId }));
      }
      activeResponseIdRef.current = null;
    }
    setIsPlayingAudio(false);
  }, []);

  const playResponseAudio = useCallback(
    (responseId: string, b64: string | null, mime: string, textFallback: string, lang: string, speed: number) => {
      if (cancelledIdsRef.current.has(responseId)) return;
      stopAudio(false);
      activeResponseIdRef.current = responseId;

      if (b64 && mime) {
        try {
          const bin = atob(b64);
          const bytes = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          const blob = new Blob([bytes], { type: mime });
          const url = URL.createObjectURL(blob);
          const audio = new Audio(url);
          activeAudioRef.current = audio;
          activeAudioUrlRef.current = url;
          setIsPlayingAudio(true);
          audio.onended = () => {
            setIsPlayingAudio(false);
            if (activeAudioUrlRef.current === url) {
              URL.revokeObjectURL(url);
              activeAudioUrlRef.current = null;
            }
          };
          audio.onerror = () => setIsPlayingAudio(false);
          audio.play().catch(() => setIsPlayingAudio(false));
          return;
        } catch {
          setIsPlayingAudio(false);
        }
      }

      if (textFallback && 'speechSynthesis' in window) {
        const utter = new SpeechSynthesisUtterance(textFallback);
        utter.lang = lang;
        utter.rate = speed;
        utter.onstart = () => setIsPlayingAudio(true);
        utter.onend = () => setIsPlayingAudio(false);
        utter.onerror = () => setIsPlayingAudio(false);
        window.speechSynthesis.speak(utter);
      }
    },
    [stopAudio],
  );

  const applyTurnTelemetry = useCallback(
    (t: TurnTelemetry) => {
      setIsProcessingTurn(false);
      setLastTranscript(t.transcript);
      setLastCaption(t.reply_text);
      setLanguage(t.language);
      setPlaybackSpeed(t.playback_speed);
      setFsmState(t.fsm_state_after);
      setVerifiedPatientId(t.verified_patient_id);
      setTtsProvider(t.providers?.tts ?? null);
      if (t.family_sms_preview) {
        setFamilySmsPreview(t.family_sms_preview);
      }
      onTurnCommitted(t);
      onCallMetaChange();
      if (t.reply_text) {
        playResponseAudio(t.response_id, t.audio_b64, t.audio_mime, t.reply_text, t.language, t.playback_speed);
      }
    },
    [onCallMetaChange, onTurnCommitted, playResponseAudio],
  );

  const sendTextTurn = useCallback(
    async (text: string, uiEvent?: string, inputSource = 'text') => {
      const cid = callIdRef.current;
      if (!cid) return;
      if (uiEvent === 'stop_playback') {
        stopAudio(true);
        return;
      }
      setIsProcessingTurn(true);
      const turnId = nextTurnId();
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: uiEvent ? 'ui_event' : 'turn_text',
            turn_id: turnId,
            text,
            ui_event: uiEvent,
            input_source: inputSource,
            synthesize_audio: true,
          }),
        );
      } else {
        const res = await fetch(`/api/calls/${cid}/turn`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            turn_id: turnId,
            text,
            ui_event: uiEvent,
            input_source: inputSource,
            synthesize_audio: true,
          }),
        });
        const data: TurnTelemetry = await res.json();
        applyTurnTelemetry(data);
      }
    },
    [applyTurnTelemetry, stopAudio],
  );

  const sendAudioSegment = useCallback(
    async (samples: Float32Array, sampleRate: number, source: 'vad_voice' | 'ptt_voice') => {
      const cid = callIdRef.current;
      if (!cid || samples.length < 1600) return;

      // Resample to 16 kHz if AudioContext captured at 44.1/48 kHz
      let pcm16k = samples;
      if (sampleRate !== 16000) {
        const ratio = sampleRate / 16000;
        const newLen = Math.floor(samples.length / ratio);
        pcm16k = new Float32Array(newLen);
        for (let i = 0; i < newLen; i++) {
          pcm16k[i] = samples[Math.floor(i * ratio)];
        }
      }

      const wav = encodeWav16k(pcm16k, 16000);
      const turnId = nextTurnId();
      setIsProcessingTurn(true);

      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'audio_meta', turn_id: turnId, input_source: source, synthesize_audio: true }));
        wsRef.current.send(wav);
      } else {
        const form = new FormData();
        form.append('turn_id', turnId);
        form.append('input_source', source);
        form.append('audio', new Blob([wav], { type: 'audio/wav' }), 'speech.wav');
        const res = await fetch(`/api/calls/${cid}/audio`, { method: 'POST', body: form });
        const data: TurnTelemetry = await res.json();
        applyTurnTelemetry(data);
      }
    },
    [applyTurnTelemetry],
  );

  // Hands-free Silero VAD (WASM served locally from /vad/)
  const vad = useMicVAD({
    startOnLoad: false,
    model: 'v5',
    baseAssetPath: '/vad/',
    onnxWASMBasePath: '/vad/',
    positiveSpeechThreshold: 0.6,
    negativeSpeechThreshold: 0.4,
    redemptionMs: 1400,
    preSpeechPadMs: 250,
    minSpeechMs: 250,
    onSpeechStart: () => {
      if (!speakerSafe && isPlayingAudio) {
        stopAudio(true); // Instant barge-in cancellation
      }
    },
    onSpeechEnd: (audio: Float32Array) => {
      if (callStatus !== 'active' || voiceMode !== 'vad') return;
      if (speakerSafe && isPlayingAudio) return;
      if (hasServerStt) {
        sendAudioSegment(audio, 16000, 'vad_voice');
      }
    },
  });

  useEffect(() => {
    if (vad.errored) {
      setMicPermissionError(String(vad.errored));
      if (voiceMode === 'vad') setVoiceMode('ptt');
    }
  }, [vad.errored, voiceMode]);

  // Keep VAD listening state synced to callStatus, voiceMode, and speakerSafe lock
  useEffect(() => {
    const shouldListen =
      callStatus === 'active' &&
      voiceMode === 'vad' &&
      hasServerStt &&
      !micMuted &&
      !(speakerSafe && isPlayingAudio) &&
      !isProcessingTurn;

    if (shouldListen && !vad.listening && !vad.errored) {
      vad.start();
    } else if (!shouldListen && vad.listening) {
      vad.pause();
    }
  }, [callStatus, voiceMode, hasServerStt, micMuted, speakerSafe, isPlayingAudio, isProcessingTurn, vad]);

  // Zero-key browser SpeechRecognition fallback when user selects VAD/PTT without server STT keys
  useEffect(() => {
    if (hasServerStt || micMuted || callStatus !== 'active' || voiceMode !== 'vad') {
      if (speechRecRef.current) {
        try { speechRecRef.current.stop(); } catch {}
        speechRecRef.current = null;
      }
      return;
    }
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRec) return;

    if (speakerSafe && isPlayingAudio) {
      if (speechRecRef.current) {
        try { speechRecRef.current.stop(); } catch {}
      }
      return;
    }

    const rec = new SpeechRec();
    rec.lang = language;
    rec.continuous = true;
    rec.interimResults = false;
    rec.onresult = (event: any) => {
      const latest = event.results[event.results.length - 1];
      if (latest?.isFinal) {
        const text = latest[0]?.transcript?.trim();
        if (text) sendTextTurn(text, undefined, 'browser_speech');
      }
    };
    rec.onerror = (ev: any) => {
      if (ev.error === 'not-allowed') {
        setMicPermissionError('Microphone permission denied');
        setVoiceMode('text');
      }
    };
    try {
      rec.start();
      speechRecRef.current = rec;
    } catch {}
    return () => {
      try { rec.stop(); } catch {}
    };
  }, [hasServerStt, micMuted, callStatus, voiceMode, language, speakerSafe, isPlayingAudio, sendTextTurn]);

  // Call timer
  useEffect(() => {
    if (callStatus !== 'active') return;
    const t = setInterval(() => setCallSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [callStatus]);

  const openWebSocket = useCallback(
    (cid: string) => {
      if (wsRef.current) wsRef.current.close();
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const ws = new WebSocket(`${proto}://${window.location.host}/ws/call/${cid}`);
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'turn_result') {
          applyTurnTelemetry(msg as TurnTelemetry);
        }
      };
      wsRef.current = ws;
    },
    [applyTurnTelemetry],
  );

  const startCall = useCallback(
    async (lineId: string, direction: 'outbound' | 'inbound_missed_call' | 'inbound_direct', defaultLang: 'hi-IN' | 'mr-IN') => {
      stopAudio(false);
      cancelledIdsRef.current.clear();
      turnCounterRef.current = 0;
      setCallSeconds(0);
      setFamilySmsPreview(null);
      setLastTranscript('');
      setMicPermissionError(null);
      setMicMuted(false);

      if (direction === 'inbound_missed_call') {
        setCallStatus('ringback');
        setRingbackCountdown(3);
        for (let sec = 3; sec >= 1; sec--) {
          setRingbackCountdown(sec);
          await new Promise((r) => setTimeout(r, 900));
        }
      }

      const res = await fetch('/api/calls/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ line_id: lineId, direction, language: defaultLang, synthesize_audio: true }),
      });
      const data = await res.json();
      callIdRef.current = data.call_id;
      setCallId(data.call_id);
      setCallStatus('active');
      setLanguage(data.language);
      setPlaybackSpeed(data.playback_speed);
      setVerifiedPatientId(null);
      setFsmState(data.fsm_state);
      setTtsProvider(data.tts_provider ?? null);
      setLastCaption(data.reply_text);
      openWebSocket(data.call_id);
      onCallMetaChange();
      playResponseAudio(data.response_id, data.audio_b64, data.audio_mime, data.reply_text, data.language, data.playback_speed);
    },
    [onCallMetaChange, openWebSocket, playResponseAudio, stopAudio],
  );

  const hangUp = useCallback(async () => {
    stopAudio(true);
    if (callIdRef.current) {
      await sendTextTurn('', 'hangup', 'ui');
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    vad.pause();
    callIdRef.current = null;
    setCallId(null);
    setCallStatus('idle');
    onCallMetaChange();
  }, [onCallMetaChange, sendTextTurn, stopAudio, vad]);

  const startPtt = useCallback(async () => {
    stopAudio(true);
    if (micMuted) return;
    if (!hasServerStt) {
      const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
      if (SpeechRec) {
        const rec = new SpeechRec();
        rec.lang = language;
        rec.interimResults = false;
        rec.onresult = (e: any) => {
          const text = e.results[0]?.[0]?.transcript?.trim();
          if (text) sendTextTurn(text, undefined, 'ptt_browser_speech');
        };
        rec.onerror = () => setPttRecording(false);
        rec.onend = () => setPttRecording(false);
        speechRecRef.current = rec;
        setPttRecording(true);
        rec.start();
        return;
      }
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const ctx = new AudioContext({ sampleRate: 16000 });
      const src = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      pttChunksRef.current = [];
      proc.onaudioprocess = (ev) => {
        pttChunksRef.current.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
      };
      src.connect(proc);
      proc.connect(ctx.destination);
      pttStreamRef.current = stream;
      pttCtxRef.current = ctx;
      setPttRecording(true);
    } catch {
      setMicPermissionError('Microphone permission denied');
      setVoiceMode('text');
    }
  }, [hasServerStt, micMuted, language, sendTextTurn, stopAudio]);

  const stopPtt = useCallback(() => {
    setPttRecording(false);
    if (speechRecRef.current && !hasServerStt) {
      try { speechRecRef.current.stop(); } catch {}
      return;
    }
    const ctx = pttCtxRef.current;
    const stream = pttStreamRef.current;
    pttCtxRef.current = null;
    pttStreamRef.current = null;
    if (stream) stream.getTracks().forEach((t) => t.stop());
    if (ctx) {
      const sr = ctx.sampleRate;
      ctx.close().catch(() => {});
      const total = pttChunksRef.current.reduce((acc, c) => acc + c.length, 0);
      const merged = new Float32Array(total);
      let off = 0;
      for (const c of pttChunksRef.current) {
        merged.set(c, off);
        off += c.length;
      }
      pttChunksRef.current = [];
      sendAudioSegment(merged, sr, 'ptt_voice');
    }
  }, [hasServerStt, sendAudioSegment]);

  const toggleMicMute = useCallback(() => {
    setMicMuted((prev) => {
      const next = !prev;
      if (next) setPttRecording(false);
      return next;
    });
  }, []);

  const resetLocalState = useCallback(() => {
    stopAudio(false);
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    vad.pause();
    callIdRef.current = null;
    setCallId(null);
    setCallStatus('idle');
    setCallSeconds(0);
    setRingbackCountdown(0);
    setVerifiedPatientId(null);
    setFsmState('S1_GREETING_LANG_LOCK');
    setTtsProvider(null);
    setLastCaption('');
    setLastTranscript('');
    setFamilySmsPreview(null);
    setPttRecording(false);
    setMicMuted(false);
    setIsProcessingTurn(false);
  }, [stopAudio, vad]);

  return {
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
    vadListening: vad.listening,
    userSpeaking: vad.userSpeaking,
    vadError: micPermissionError,
    voiceMode,
    setVoiceMode,
    speakerSafe,
    setSpeakerSafe,
    pttRecording,
    startPtt,
    stopPtt,
    micMuted,
    toggleMicMute,
    sttMode,
    ttsProvider,
    startCall,
    hangUp,
    resetLocalState,
    stopAudio: () => stopAudio(true),
    toggleSlow: () => sendTextTurn('', 'toggle_slow_mode', 'ui'),
    repeatLast: () => sendTextTurn('', 'repeat_last', 'ui'),
    sendTextTurn,
    syncReplayOutcome: (startResp: any, turns: TurnTelemetry[]) => {
      const last = turns[turns.length - 1];
      setCallId(startResp.call_id);
      setLanguage(last?.language || startResp.language);
      setPlaybackSpeed(last?.playback_speed || 0.9);
      setFsmState(last?.fsm_state_after || startResp.fsm_state);
      setVerifiedPatientId(last?.verified_patient_id || null);
      setTtsProvider(last?.providers?.tts ?? startResp.tts_provider ?? null);
      setLastCaption(last?.reply_text || startResp.reply_text);
      setLastTranscript(last?.transcript || '');
      if (last?.family_sms_preview) setFamilySmsPreview(last.family_sms_preview);
      if (last?.reply_text) {
        playResponseAudio(last.response_id, last.audio_b64, last.audio_mime, last.reply_text, last.language, last.playback_speed);
      }
    },
  };
}
