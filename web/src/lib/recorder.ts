/* ---------- microphone -> WAV, for Gradium speech recognition ----------
   Records one spoken question and stops by itself: after a short pause once you have spoken, after a few seconds of
   silence if you never start, or after MAX_S. The result is 16 kHz 16-bit mono WAV (small, and what Gradium reads). */

const RATE = 16000, MAX_S = 15, PAUSE_S = 1.2, NO_SPEECH_S = 6;

export interface Recording {
  /** Stop now and get the WAV (null when nothing was said). */
  stop(): Promise<Blob | null>;
  /** Stop and throw the audio away. */
  cancel(): void;
}

export async function record(opts: {onLevel?: (level: number) => void; onAutoStop?: () => void} = {}): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true, channelCount: 1}});
  const AC = window.AudioContext || (window as unknown as {webkitAudioContext: typeof AudioContext}).webkitAudioContext;
  const ctx = new AC();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);   // old but everywhere (Safari too); fine for a few seconds of audio
  const chunks: Float32Array[] = [];
  let t = 0, spoke = false, quietFor = 0, floor = 0.006, done = false;

  proc.onaudioprocess = e => {
    if (done) return;
    const x = e.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(x));
    let sum = 0; for (let i = 0; i < x.length; i++) sum += x[i] * x[i];
    const rms = Math.sqrt(sum / x.length), dt = x.length / ctx.sampleRate;
    t += dt;
    if (!spoke) floor = Math.min(0.05, floor * 0.95 + rms * 0.05);   // learn the room's noise before you speak
    const loud = rms > Math.max(0.012, floor * 3);
    if (loud) { spoke = true; quietFor = 0; } else quietFor += dt;
    opts.onLevel?.(Math.min(1, rms * 12));
    if ((spoke && quietFor > PAUSE_S) || (!spoke && t > NO_SPEECH_S) || t > MAX_S) opts.onAutoStop?.();
  };
  src.connect(proc); proc.connect(ctx.destination);

  const close = () => {
    done = true;
    try { proc.disconnect(); src.disconnect(); } catch { /* already */ }
    stream.getTracks().forEach(tr => tr.stop());
    ctx.close().catch(() => {});
  };
  return {
    async stop() {
      if (done) return null;
      const rate = ctx.sampleRate; close();
      if (!spoke) return null;
      return wav(downsample(chunks, rate, RATE), RATE);
    },
    cancel: close,
  };
}

function downsample(chunks: Float32Array[], from: number, to: number): Float32Array {
  const n = chunks.reduce((a, c) => a + c.length, 0), all = new Float32Array(n);
  let o = 0; chunks.forEach(c => { all.set(c, o); o += c.length; });
  if (from === to) return all;
  const k = from / to, out = new Float32Array(Math.floor(n / k));
  for (let i = 0; i < out.length; i++) {   // average the samples that fall into each output sample
    const a = Math.floor(i * k), b = Math.min(n, Math.floor((i + 1) * k));
    let s = 0; for (let j = a; j < b; j++) s += all[j];
    out[i] = s / Math.max(1, b - a);
  }
  return out;
}

function wav(x: Float32Array, rate: number): Blob {
  const buf = new ArrayBuffer(44 + x.length * 2), v = new DataView(buf);
  const str = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + x.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, x.length * 2, true);
  for (let i = 0; i < x.length; i++) v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x[i])) * 0x7fff, true);
  return new Blob([buf], {type: "audio/wav"});
}
