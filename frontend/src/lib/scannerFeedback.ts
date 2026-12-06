let audioCtx: AudioContext | null = null;

function playTone(freq: number, durationMs: number, type: OscillatorType = "sine", volume = 0.16) {
  try {
    const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    if (!audioCtx) audioCtx = new Ctx();
    if (audioCtx.state === "suspended") void audioCtx.resume();
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = type;
    osc.frequency.value = freq;
    gain.gain.value = volume;
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    const now = audioCtx.currentTime;
    osc.start(now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + durationMs / 1000);
    osc.stop(now + durationMs / 1000);
  } catch {
    // Ignore audio blocked errors
  }
}

export function playConfirmedFeedback(sound: boolean, vibration: boolean) {
  if (sound) {
    playTone(1046.5, 90, "sine", 0.18);
    window.setTimeout(() => playTone(1318.5, 110, "sine", 0.18), 85);
  }
  if (vibration && typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
    navigator.vibrate([45, 30, 60]);
  }
}

export function playErrorFeedback(sound: boolean, vibration: boolean) {
  if (sound) {
    playTone(260, 180, "triangle", 0.2);
  }
  if (vibration && typeof navigator !== "undefined" && typeof navigator.vibrate === "function") {
    navigator.vibrate([120, 50, 120]);
  }
}
