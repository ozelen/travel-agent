// Voice I/O for the chat widget — Whisper STT + OpenAI TTS, routed
// through agent-api so the OpenAI key never reaches the browser.
//
// Browser side:
//   - MediaRecorder captures audio while the mic button is held / toggled.
//   - On stop, the Blob is POSTed to /api/voice/transcribe as multipart
//     and the response text is fed to onFinal().
//   - speak() POSTs assistant text to /api/voice/speak and plays the
//     returned audio Blob via a managed <audio> element.
//
// Why not Web Speech API? It silently no-ops in several browsers, asks
// permission inconsistently, and many setups never deliver a final
// transcript at all. Whisper is one round-trip but it actually works.

import { useCallback, useEffect, useRef, useState } from "react";

import { config } from "./config";

// --- Speech recognition (mic → text via Whisper) --------------------

export interface UseDictationOptions {
  /** BCP-47 hint passed to Whisper (else auto-detected). */
  lang?: string;
  /** Called as the recorder accumulates audio time (in seconds).
   * Useful for a "Recording 0:03" badge. */
  onInterim?: (text: string) => void;
  /** Called once with the final transcript when stop() resolves. */
  onFinal: (text: string) => void;
}

export interface DictationHandle {
  /** True if the browser exposes MediaRecorder + getUserMedia. */
  supported: boolean;
  /** True while actively recording. */
  listening: boolean;
  /** True while the audio is being transcribed (post-stop). */
  transcribing: boolean;
  /** Start recording. No-op if already listening or unsupported. */
  start: () => void;
  /** Stop recording and POST to /voice/transcribe. */
  stop: () => void;
  /** Last error message, if any. */
  error: string | null;
}

function isSupported(): boolean {
  if (typeof window === "undefined") return false;
  if (!navigator.mediaDevices?.getUserMedia) return false;
  if (typeof (window as { MediaRecorder?: unknown }).MediaRecorder === "undefined") return false;
  return true;
}

// Pick the best mime type the browser supports — Whisper accepts all
// of these. webm/opus is the Chrome/Firefox default; Safari needs mp4.
function pickMimeType(): string {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus",
    "audio/mp4",
  ];
  for (const t of candidates) {
    if (MediaRecorder.isTypeSupported(t)) return t;
  }
  return "";
}

export function useDictation(opts: UseDictationOptions): DictationHandle {
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const recRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const startTimeRef = useRef<number>(0);
  const interimTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const onInterimRef = useRef(opts.onInterim);
  const onFinalRef = useRef(opts.onFinal);
  useEffect(() => {
    onInterimRef.current = opts.onInterim;
    onFinalRef.current = opts.onFinal;
  }, [opts.onInterim, opts.onFinal]);

  const supported = isSupported();

  // Cleanup on unmount.
  useEffect(() => {
    return () => {
      try {
        recRef.current?.stop();
      } catch {
        /* noop */
      }
      streamRef.current?.getTracks().forEach((t) => t.stop());
      if (interimTimerRef.current) clearInterval(interimTimerRef.current);
    };
  }, []);

  async function start() {
    console.debug("[voice] start() — supported=%s listening=%s", supported, listening);
    if (!supported) {
      setError("MediaRecorder / getUserMedia not supported in this browser");
      return;
    }
    if (listening) return;
    setError(null);
    chunksRef.current = [];
    let stream: MediaStream;
    try {
      console.debug("[voice] requesting getUserMedia({audio:true})…");
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      console.debug("[voice] mic granted, tracks=", stream.getAudioTracks().length);
    } catch (e) {
      console.warn("[voice] getUserMedia failed", e);
      setError(`mic permission denied: ${(e as Error).message || e}`);
      return;
    }
    streamRef.current = stream;

    const mimeType = pickMimeType();
    const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    recRef.current = rec;

    rec.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
    };
    rec.onerror = (ev) => {
      // `MediaRecorderErrorEvent` is poorly typed across browsers.
      const err = (ev as unknown as { error?: { message?: string } }).error;
      setError(`recorder error: ${err?.message ?? "unknown"}`);
    };
    rec.onstop = async () => {
      // Tear down the mic before the network call so the OS indicator
      // turns off promptly.
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
      if (interimTimerRef.current) {
        clearInterval(interimTimerRef.current);
        interimTimerRef.current = null;
      }
      setListening(false);

      const blob = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
      chunksRef.current = [];
      if (blob.size < 1000) {
        // ~1KB threshold rules out accidental taps. No transcription
        // worth doing on a 200ms blip.
        return;
      }

      setTranscribing(true);
      try {
        const form = new FormData();
        const ext = (blob.type.split("/")[1] || "webm").split(";")[0];
        form.append("audio", blob, `clip.${ext}`);
        if (opts.lang) form.append("language", opts.lang.split("-")[0]);

        const resp = await fetch(`${config.apiBase}/voice/transcribe`, {
          method: "POST",
          body: form,
        });
        if (!resp.ok) {
          const detail = await resp.text();
          throw new Error(`HTTP ${resp.status}: ${detail.slice(0, 200)}`);
        }
        const data = (await resp.json()) as { text: string; language?: string };
        const text = (data.text || "").trim();
        if (text) onFinalRef.current(text);
      } catch (e) {
        setError(`transcription failed: ${(e as Error).message || e}`);
      } finally {
        setTranscribing(false);
      }
    };

    startTimeRef.current = Date.now();
    rec.start();
    setListening(true);

    // Lightweight "interim" — surface elapsed seconds as a hint so the
    // UI can show a recording timer. The real transcript only arrives
    // after stop() returns.
    interimTimerRef.current = setInterval(() => {
      const secs = Math.floor((Date.now() - startTimeRef.current) / 1000);
      onInterimRef.current?.(`Recording ${secs}s…`);
    }, 1000);
  }

  function stop() {
    const rec = recRef.current;
    if (!rec || rec.state === "inactive") {
      setListening(false);
      return;
    }
    try {
      rec.stop();
    } catch {
      /* noop */
    }
  }

  return { supported, listening, transcribing, start, stop, error };
}

// --- TTS (assistant text → audio via OpenAI TTS) --------------------

// Module-level player so a new speak() call cancels the previous one.
let currentAudio: HTMLAudioElement | null = null;
const seenSpeakUrls = new Set<string>();

export interface SpeakOptions {
  text: string;
  lang?: string;
  voice?: string;
}

export async function speak({ text, voice }: SpeakOptions): Promise<void> {
  if (!text.trim() || typeof window === "undefined") return;

  cancelSpeech();

  try {
    const resp = await fetch(`${config.apiBase}/voice/speak`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, voice: voice ?? "alloy", fmt: "mp3" }),
    });
    if (!resp.ok) {
      console.warn("[voice] tts failed", resp.status, await resp.text());
      return;
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    seenSpeakUrls.add(url);
    const audio = new Audio(url);
    audio.onended = () => {
      URL.revokeObjectURL(url);
      seenSpeakUrls.delete(url);
      if (currentAudio === audio) currentAudio = null;
    };
    audio.onerror = () => {
      URL.revokeObjectURL(url);
      seenSpeakUrls.delete(url);
      if (currentAudio === audio) currentAudio = null;
    };
    currentAudio = audio;
    await audio.play();
  } catch (e) {
    console.warn("[voice] speak threw", e);
  }
}

export function cancelSpeech(): void {
  if (!currentAudio) return;
  try {
    currentAudio.pause();
    currentAudio.currentTime = 0;
  } catch {
    /* noop */
  }
  currentAudio = null;
  // Free any object URLs we haven't released yet.
  for (const url of seenSpeakUrls) {
    try {
      URL.revokeObjectURL(url);
    } catch {
      /* noop */
    }
  }
  seenSpeakUrls.clear();
}

/** True while the assistant is currently playing back. Used by the
 *  live-conversation hook to pause the mic so we don't echo ourselves. */
export function isSpeaking(): boolean {
  return Boolean(currentAudio && !currentAudio.paused && !currentAudio.ended);
}

// --- Live conversation (voice ↔ voice with VAD) ---------------------

/**
 * Hands-free voice loop:
 *   1. Open the mic; keep it open.
 *   2. Watch audio energy with WebAudio AnalyserNode (VAD).
 *   3. When sustained speech starts, begin recording.
 *   4. When the user pauses ~SILENCE_HOLD_MS, stop the recording,
 *      hand the blob to Whisper, fire ``onUtterance(text)``.
 *   5. Suspend the loop while the parent says ``pauseWhile()``
 *      returns true (typically: while we're streaming a reply or
 *      while the TTS audio is playing — avoids self-echo).
 *   6. When the parent un-pauses, resume listening.
 */

export type LiveState =
  | "starting"
  | "listening"
  | "transcribing"
  | "thinking"
  | "speaking"
  | "idle";

export interface UseLiveConversationOptions {
  /** Top-level on/off. When false the hook stops and releases the mic. */
  enabled: boolean;
  /** A predicate the hook polls; while it returns true the mic is held
   *  open but the VAD loop is suspended (no recording, no sending). */
  pauseWhile?: () => boolean;
  /** Called once per detected utterance with the transcribed text. */
  onUtterance: (text: string) => void;
  /** BCP-47 hint passed to Whisper (else auto-detected). */
  lang?: string;
}

export interface LiveHandle {
  state: LiveState;
  error: string | null;
}

// --- VAD tuning. RMS units are in 0..1; speech tends to land at 0.04+,
// quiet rooms at < 0.008. Tweak per environment if the loop never
// triggers (raise threshold) or triggers on background noise (raise
// further or extend SPEECH_HOLD_MS).
const RMS_THRESHOLD = 0.018;
const SPEECH_HOLD_MS = 150;    // sustained speech before we start recording
const SILENCE_HOLD_MS = 1200;  // sustained silence before we stop + send
const MIN_RECORDING_MS = 500;  // ignore < 0.5s "blips"
const MAX_RECORDING_MS = 30_000; // hard cap so a stuck mic doesn't run forever

export function useLiveConversation(opts: UseLiveConversationOptions): LiveHandle {
  const [state, setStateRaw] = useState<LiveState>("idle");
  const [error, setError] = useState<string | null>(null);

  // The tick loop runs inside an effect with a closure over `state` —
  // that's a stale read. We mirror the latest value in a ref and use a
  // small setter that updates both, so the loop always sees what's
  // current AND only fires a React render when the value actually changes.
  const stateRef = useRef<LiveState>("idle");
  const setState = useCallback((next: LiveState) => {
    if (stateRef.current === next) return;
    stateRef.current = next;
    setStateRaw(next);
  }, []);

  const onUtteranceRef = useRef(opts.onUtterance);
  const pauseWhileRef = useRef(opts.pauseWhile);
  useEffect(() => {
    onUtteranceRef.current = opts.onUtterance;
    pauseWhileRef.current = opts.pauseWhile;
  }, [opts.onUtterance, opts.pauseWhile]);

  useEffect(() => {
    if (!opts.enabled) {
      setState("idle");
      return;
    }
    if (!isSupported()) {
      setError("voice mode requires MediaRecorder + getUserMedia (Chrome/Edge/Safari)");
      setState("idle");
      return;
    }

    let stopped = false;
    let stream: MediaStream | null = null;
    let audioCtx: AudioContext | null = null;
    let analyser: AnalyserNode | null = null;
    let recorder: MediaRecorder | null = null;
    let chunks: Blob[] = [];
    let rafHandle = 0;
    let speechStart = 0;
    let silenceStart = 0;
    let recordingStart = 0;
    let recording = false;

    setState("starting");
    setError(null);

    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      } catch (e) {
        setError(`mic permission denied: ${(e as Error).message || e}`);
        setState("idle");
        return;
      }
      if (stopped) {
        stream?.getTracks().forEach((t) => t.stop());
        return;
      }
      // The AudioContext type isn't on the standard window in TS DOM
      // libs older than 2024; webkitAudioContext is the iOS fallback.
      const Ctx =
        (window as unknown as { AudioContext?: typeof AudioContext }).AudioContext ??
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) {
        setError("AudioContext unavailable");
        setState("idle");
        return;
      }
      audioCtx = new Ctx();
      const src = audioCtx.createMediaStreamSource(stream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      src.connect(analyser);
      const buf = new Float32Array(analyser.fftSize);

      const mimeType = pickMimeType();
      recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      recorder.ondataavailable = (ev) => {
        if (ev.data?.size) chunks.push(ev.data);
      };
      recorder.onstop = async () => {
        // The recorder is restarted per utterance — but we keep the
        // stream so the mic indicator stays solid.
        const blob = new Blob(chunks, { type: recorder?.mimeType || "audio/webm" });
        chunks = [];
        const duration = Date.now() - recordingStart;
        if (blob.size < 1000 || duration < MIN_RECORDING_MS) {
          // Too short to be meaningful — keep listening.
          if (!stopped) setState("listening");
          return;
        }
        setState("transcribing");
        try {
          const form = new FormData();
          const ext = (blob.type.split("/")[1] || "webm").split(";")[0];
          form.append("audio", blob, `clip.${ext}`);
          if (opts.lang) form.append("language", opts.lang.split("-")[0]);
          const resp = await fetch(`${config.apiBase}/voice/transcribe`, {
            method: "POST",
            body: form,
          });
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          const data = (await resp.json()) as { text: string };
          const text = (data.text || "").trim();
          if (text) {
            setState("thinking");
            onUtteranceRef.current(text);
          } else if (!stopped) {
            setState("listening");
          }
        } catch (e) {
          setError(`transcription failed: ${(e as Error).message || e}`);
          if (!stopped) setState("listening");
        }
      };

      setState("listening");

      const tick = () => {
        if (stopped) return;
        rafHandle = requestAnimationFrame(tick);

        // Honor parent pause (we're streaming a reply, TTS is playing,
        // etc.) — keep the mic open so we don't keep re-prompting, but
        // don't sample audio.
        const paused = Boolean(pauseWhileRef.current?.());
        if (paused) {
          if (stateRef.current !== "speaking" && stateRef.current !== "thinking") {
            setState(isSpeaking() ? "speaking" : "thinking");
          }
          // If we were mid-recording when the assistant started, drop
          // what we have — it's our own playback we're hearing.
          if (recording && recorder?.state === "recording") {
            try { recorder.stop(); } catch { /* noop */ }
            chunks = [];
            recording = false;
          }
          speechStart = 0;
          silenceStart = 0;
          return;
        }
        // Just un-paused — switch back to listening.
        if (
          !recording &&
          stateRef.current !== "listening" &&
          stateRef.current !== "transcribing"
        ) {
          setState("listening");
        }

        if (!analyser) return;
        analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
        const rms = Math.sqrt(sum / buf.length);
        const now = Date.now();

        if (rms >= RMS_THRESHOLD) {
          if (!speechStart) speechStart = now;
          silenceStart = 0;
          // Begin recording once we have sustained speech.
          if (!recording && now - speechStart >= SPEECH_HOLD_MS) {
            try {
              chunks = [];
              recordingStart = now;
              recorder?.start();
              recording = true;
            } catch { /* noop */ }
          }
          // Hard cap on recording length so a stuck signal doesn't run
          // forever.
          if (recording && now - recordingStart >= MAX_RECORDING_MS) {
            try { recorder?.stop(); } catch { /* noop */ }
            recording = false;
          }
        } else {
          speechStart = 0;
          if (recording) {
            if (!silenceStart) silenceStart = now;
            if (now - silenceStart >= SILENCE_HOLD_MS) {
              try { recorder?.stop(); } catch { /* noop */ }
              recording = false;
              silenceStart = 0;
            }
          }
        }
      };
      rafHandle = requestAnimationFrame(tick);
    })();

    return () => {
      stopped = true;
      if (rafHandle) cancelAnimationFrame(rafHandle);
      try { recorder?.stop(); } catch { /* noop */ }
      stream?.getTracks().forEach((t) => t.stop());
      audioCtx?.close().catch(() => undefined);
      setState("idle");
    };
    // intentionally re-init only on enabled toggle — pauseWhile/onUtterance
    // are pinned via refs above.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opts.enabled, opts.lang]);

  return { state, error };
}
