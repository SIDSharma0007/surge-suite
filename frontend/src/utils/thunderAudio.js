/**
 * Surge Suite — Optional Subtle Web Audio Thunder Synthesizer
 *
 * Synthesizes a restrained, short, low-frequency distant thunder rumble using
 * the native Web Audio API (zero external audio files or dependencies).
 *
 * AudioContext is ONLY initialized/resumed after explicit user interaction
 * via `unlock()`, respecting browser autoplay restrictions.
 */

export function createThunderAudio() {
  let ctx = null;
  let noiseBuffer = null;
  let activeNodes = new Set();
  let disposed = false;

  function ensureContext() {
    if (disposed || typeof window === 'undefined') return null;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return null;

    if (!ctx) {
      ctx = new AudioCtx();
    }
    return ctx;
  }

  function ensureNoiseBuffer(audioCtx) {
    if (noiseBuffer) return noiseBuffer;

    const sampleRate = audioCtx.sampleRate;
    const length = Math.floor(sampleRate * 2.2);
    const buffer = audioCtx.createBuffer(2, length, sampleRate);

    // Filtered brownian noise with gentle organic modulation for natural distant thunder
    for (let ch = 0; ch < 2; ch++) {
      const data = buffer.getChannelData(ch);
      let lastOut = 0;
      for (let i = 0; i < length; i++) {
        const white = Math.random() * 2 - 1;
        lastOut = (lastOut + 0.028 * white) / 1.028;
        data[i] = lastOut * 3.1;
      }
    }

    noiseBuffer = buffer;
    return buffer;
  }

  async function unlock() {
    const audioCtx = ensureContext();
    if (!audioCtx) return false;

    try {
      if (audioCtx.state === 'suspended') {
        await audioCtx.resume();
      }
      ensureNoiseBuffer(audioCtx);
      return audioCtx.state === 'running';
    } catch {
      return false;
    }
  }

  function playRumble({ intensity = 1, isEntryDischarge = false } = {}) {
    if (disposed || !ctx || ctx.state !== 'running') return;

    try {
      const buffer = ensureNoiseBuffer(ctx);
      const now = ctx.currentTime;
      const delaySec = isEntryDischarge ? 0.04 : 0.16;
      const startTime = now + delaySec;
      const totalDur = isEntryDischarge ? 1.55 : 1.35 + Math.random() * 0.3;

      const source = ctx.createBufferSource();
      source.buffer = buffer;

      // Sub-rumble low-pass sweep (natural distant atmospheric roll-off)
      const lowpass = ctx.createBiquadFilter();
      lowpass.type = 'lowpass';
      const startFreq = isEntryDischarge ? 185 : 130 + Math.random() * 35;
      lowpass.frequency.setValueAtTime(startFreq, startTime);
      lowpass.frequency.exponentialRampToValueAtTime(42, startTime + totalDur);
      lowpass.Q.setValueAtTime(0.85, startTime);

      // Clean sub-bass floor to avoid speaker DC thump
      const highpass = ctx.createBiquadFilter();
      highpass.type = 'highpass';
      highpass.frequency.setValueAtTime(28, startTime);

      // Restrained organic amplitude envelope
      const gain = ctx.createGain();
      const basePeak = isEntryDischarge ? 0.21 : 0.12;
      const peak = Math.min(0.26, basePeak * intensity);

      gain.gain.setValueAtTime(0.0001, startTime);
      gain.gain.exponentialRampToValueAtTime(peak, startTime + 0.09);
      gain.gain.exponentialRampToValueAtTime(peak * 0.45, startTime + 0.34);
      gain.gain.exponentialRampToValueAtTime(peak * 0.62, startTime + 0.52);
      gain.gain.exponentialRampToValueAtTime(0.0001, startTime + totalDur);

      source.connect(lowpass);
      lowpass.connect(highpass);
      highpass.connect(gain);
      gain.connect(ctx.destination);

      const entry = { source, gain };
      activeNodes.add(entry);

      source.onended = () => {
        activeNodes.delete(entry);
        try {
          source.disconnect();
          lowpass.disconnect();
          highpass.disconnect();
          gain.disconnect();
        } catch {
          // Ignore cleanup errors on already-disconnected nodes
        }
      };

      source.start(startTime);
      source.stop(startTime + totalDur + 0.05);
    } catch {
      // Never let audio playback errors disrupt visual transitions
    }
  }

  function stopAll() {
    activeNodes.forEach(({ source, gain }) => {
      try {
        if (ctx) {
          gain.gain.cancelScheduledValues(ctx.currentTime);
          gain.gain.setTargetAtTime(0.0001, ctx.currentTime, 0.03);
        }
        source.stop();
      } catch {
        // Ignore if already stopped
      }
    });
    activeNodes.clear();
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    stopAll();
    noiseBuffer = null;
    if (ctx) {
      const toClose = ctx;
      ctx = null;
      toClose.close().catch(() => {});
    }
  }

  return {
    unlock,
    playRumble,
    stopAll,
    dispose,
  };
}
