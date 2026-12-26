"""Procedural score & SFX synthesiser for the AI film pipeline.

Everything is generated with numpy (no external samples, no cloud services):
  * cinematic tension / resolve beds (detuned saw pads, sub drone, ticks, bells)
  * rain ambience, thunder, impacts, risers, whooshes

CLI:
  python3 score.py bed   --mood tension_to_resolve --duration 62 --out bgm.wav
  python3 score.py rain  --duration 24 --out rain.wav
  python3 score.py thunder --out thunder.wav
  python3 score.py impact --out impact.wav
  python3 score.py riser --duration 3 --out riser.wav
"""
from __future__ import annotations

import argparse
import wave

import numpy as np

SR = 48000


# --------------------------------------------------------------------------- utils
def fft_filter(x: np.ndarray, gain_fn) -> np.ndarray:
    """Zero-phase spectral shaping; gain_fn(freqs) -> magnitude multiplier."""
    n = len(x)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    return np.fft.irfft(spec * gain_fn(freqs), n)


def lowpass(x, fc, order=2):
    return fft_filter(x, lambda f: 1.0 / np.sqrt(1.0 + (f / fc) ** (2 * order)))


def highpass(x, fc, order=2):
    return fft_filter(x, lambda f: 1.0 / np.sqrt(1.0 + (fc / np.maximum(f, 1e-6)) ** (2 * order)))


def bandpass(x, lo, hi, order=2):
    return fft_filter(
        x,
        lambda f: (1.0 / np.sqrt(1.0 + (lo / np.maximum(f, 1e-6)) ** (2 * order)))
        * (1.0 / np.sqrt(1.0 + (f / hi) ** (2 * order))),
    )


def reverb(x, decay=1.6, mix=0.28, predelay=0.02):
    """FFT convolution with a synthetic, progressively darker impulse response."""
    n_ir = int(decay * SR)
    rng = np.random.default_rng(7)
    ir = rng.standard_normal(n_ir) * np.exp(-np.arange(n_ir) / (n_ir / 4.5))
    ir = lowpass(ir, 5200, order=1)
    ir[: int(predelay * SR)] *= np.linspace(0, 1, int(predelay * SR))
    ir /= np.sqrt((ir**2).sum())

    n = len(x) + n_ir
    nfft = 1 << (n - 1).bit_length()
    wet = np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(ir, nfft), nfft)[: len(x)]
    return (1 - mix) * x + mix * wet * 1.8


def adsr(n, a=0.05, d=0.2, s=0.8, r=0.4):
    a_n, d_n, r_n = int(a * SR), int(d * SR), int(r * SR)
    env = np.full(n, s, dtype=np.float64)
    a_n = min(a_n, n)
    env[:a_n] = np.linspace(0, 1, a_n)
    if d_n and a_n + d_n < n:
        env[a_n : a_n + d_n] = np.linspace(1, s, d_n)
    if r_n and r_n < n:
        env[-r_n:] *= np.linspace(1, 0, r_n)
    return env


def norm(x, peak=0.9):
    m = np.max(np.abs(x)) or 1.0
    return x / m * peak


def write_wav(path: str, stereo: np.ndarray, sr: int = SR):
    data = np.clip(stereo, -1, 1)
    pcm = (data.T * 32767).astype("<i2")
    with wave.open(path, "w") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


# --------------------------------------------------------------------------- voices
def pad_voice(freq, dur, harmonics=7, detune=0.0016, bright=2600, seed=0):
    """Detuned additive pad: warm, string-like, no aliasing."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    out = np.zeros(n)
    for k in range(1, harmonics + 1):
        for d in (-detune, 0.0, detune):
            f = freq * k * (1 + d)
            if f > 16000:
                continue
            amp = 1.0 / (k ** 1.55)
            phase = rng.uniform(0, 2 * np.pi)
            out += amp * np.sin(2 * np.pi * f * t + phase)
    out += 0.05 * rng.standard_normal(n)  # air
    out = lowpass(out, bright)
    return out


def sine_voice(freq, dur, vib=0.15, vib_hz=5.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    drift = 1 + 0.0015 * np.sin(2 * np.pi * 0.13 * t)
    phase = 2 * np.pi * freq * t * drift + vib * np.sin(2 * np.pi * vib_hz * t)
    return np.sin(phase)


def bell(freq, dur=2.2):
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.sin(2 * np.pi * freq * t) * np.exp(-t / 0.5)
    out += 0.4 * np.sin(2 * np.pi * freq * 2.01 * t) * np.exp(-t / 0.22)
    out += 0.2 * np.sin(2 * np.pi * freq * 3.02 * t) * np.exp(-t / 0.12)
    return out


NOTE = {"C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
        "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11}


def hz(name: str) -> float:
    """'D3' -> 146.83"""
    name = name.strip()
    octave = int(name[-1])
    semi = NOTE[name[:-1]]
    midi = 12 * (octave + 1) + semi
    return 440.0 * 2 ** ((midi - 69) / 12)


# --------------------------------------------------------------------------- cues
TENSION = [["D3", "F3", "A3"], ["Bb2", "D3", "F3"], ["G2", "Bb2", "D3"], ["A2", "C#3", "E3"]]
RESOLVE = [["D3", "F#3", "A3"], ["A2", "C#3", "E3"], ["Bb2", "D3", "F3"], ["D3", "F#3", "A3", "D4"]]


def build_bed(duration, tension_until=0.72, weather=0.0, seed=11):
    """Layered cinematic bed. tension_until: 0-1 position of the dramatic turn."""
    n = int(duration * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    mix = np.zeros((2, n))

    bar = 4 * 60 / 62  # 4 beats @ 62bpm
    prog_t, prog_r = TENSION, RESOLVE
    turn = tension_until * duration

    # --- harmonic progression
    pos = 0.0
    i = 0
    while pos < duration:
        seg = min(bar, duration - pos)
        n0, n1 = int(pos * SR), int(min(pos + seg, duration) * SR)
        chord = (prog_t if pos < turn else prog_r)[i % 4]
        i += 1
        for j, note in enumerate(chord):
            f = hz(note)
            voiced = pad_voice(f, seg + 1.2, harmonics=6, bright=2200 if pos < turn else 3200, seed=seed + i * 10 + j)
            env = adsr(len(voiced), a=1.1, d=0.4, s=0.85, r=1.2)
            waves = voiced * env * (0.36 if pos < turn else 0.42)
            pan = 0.5 + (j - 1) * 0.22
            end = min(n, n0 + len(waves))
            mix[0, n0:end] += waves[: end - n0] * (1 - pan) * 2
            mix[1, n0:end] += waves[: end - n0] * pan * 2
        pos += seg

    # --- sub drone (D1/D2)
    sub = sine_voice(hz("D2"), duration) * 0.30
    sub += sine_voice(hz("D1"), duration) * 0.22
    swell = 0.72 + 0.28 * np.sin(2 * np.pi * t / 9.0)
    mix += sub * swell

    # --- clock ticks (tension only)
    tick = bandpass(rng.standard_normal(int(0.05 * SR)), 2200, 7000) * np.exp(-np.arange(int(0.05 * SR)) / (0.008 * SR))
    step = 60 / 62
    k = 0
    while k * step < turn:
        s0 = int(k * step * SR)
        if s0 + len(tick) < n:
            amp = 0.10 if k % 4 == 0 else 0.05
            mix[:, s0 : s0 + len(tick)] += tick * amp
        k += 1

    # --- high shimmer once the storm breaks
    k = 0
    while True:
        at = turn + k * 3.4 + rng.uniform(0, 1.1)
        if at >= duration - 1.0:
            break
        b = bell(hz(["D5", "A5", "F5", "C6"][k % 4]), 2.6) * 0.16
        s0 = int(at * SR)
        en = min(s0 + len(b), n)
        pan = rng.uniform(0.25, 0.75)
        mix[0, s0:en] += b[: en - s0] * (1 - pan)
        mix[1, s0:en] += b[: en - s0] * pan
        k += 1

    # --- rain wash inside the bed
    if weather > 0:
        bed_rain = make_rain(duration, intensity=0.5)
        mix += bed_rain * weather * 0.55

    # --- mixdown
    out = np.zeros_like(mix)
    for ch in range(2):
        out[ch] = reverb(mix[ch], decay=1.8, mix=0.3)
    # gentle glue + fades
    fade = int(1.2 * SR)
    out[:, :fade] *= np.linspace(0, 1, fade)
    out[:, -int(1.8 * SR):] *= np.linspace(1, 0, int(1.8 * SR))
    return norm(out, 0.72)


# --------------------------------------------------------------------------- sfx
def make_rain(duration, intensity=1.0, seed=3):
    n = int(duration * SR)
    rng = np.random.default_rng(seed)
    out = np.zeros((2, n))
    for ch in range(2):
        body = highpass(bandpass(rng.standard_normal(n), 300, 9000), 250)
        body /= np.max(np.abs(body))
        # droplets
        drops = np.zeros(n)
        for _ in range(int(duration * 220)):
            s0 = rng.integers(0, n - int(0.03 * SR) - 1)
            ln = int(rng.uniform(0.006, 0.03) * SR)
            drops[s0 : s0 + ln] += (
                rng.standard_normal(ln)
                * np.exp(-np.arange(ln) / (ln / 3))
                * rng.uniform(0.15, 0.6)
            )
        drops = bandpass(drops, 1800, 9000)
        layer = body * 0.5 + drops * 0.5
        # slow gust movement
        gust = 0.75 + 0.25 * np.sin(2 * np.pi * np.arange(n) / SR / 7.5 + ch * 1.7)
        out[ch] = layer * gust
    out = out / (np.max(np.abs(out)) or 1) * 0.9 * intensity
    fade = int(1.0 * SR)
    out[:, :fade] *= np.linspace(0, 1, fade)
    out[:, -fade:] *= np.linspace(1, 0, fade)
    return out


def make_thunder(duration=2.1, seed=5):
    n = int(duration * SR)
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n)
    body = lowpass(noise, 160, order=2)
    body += 0.6 * lowpass(noise, 60, order=1)
    env = np.exp(-np.arange(n) / (0.55 * SR))
    env[: int(0.03 * SR)] = np.linspace(0, 1, int(0.03 * SR))
    crack = highpass(rng.standard_normal(n), 1500) * np.exp(-np.arange(n) / (0.05 * SR)) * 0.25
    mono = norm(body * env + crack, 0.95)
    return np.vstack([mono, np.roll(mono, 37)])


def make_impact(duration=1.5, seed=9):
    n = int(duration * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    boom = np.sin(2 * np.pi * (70 * np.exp(-t / 0.25) + 38) * t) * np.exp(-t / 0.42)
    transient = lowpass(rng.standard_normal(n), 3500) * np.exp(-t / 0.06)
    mono = norm(boom + transient * 0.55, 0.95)
    mono = reverb(mono, decay=1.4, mix=0.25)
    return np.vstack([mono, np.roll(mono, 19)])


def make_riser(duration=2.6, seed=13):
    n = int(duration * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    sweep = np.sin(2 * np.pi * (200 * np.exp(t / duration * 1.4)) * t) * 0.25
    noise = bandpass(rng.standard_normal(n), 400, 3200) * np.linspace(0.1, 0.8, n)
    env = np.linspace(0.05, 1.0, n) ** 2
    mono = norm((noise + sweep) * env, 0.9)
    return np.vstack([mono, np.roll(mono, 51)])


def make_whoosh(duration=0.7, seed=17):
    n = int(duration * SR)
    rng = np.random.default_rng(seed)
    noise = bandpass(rng.standard_normal(n), 500, 6000)
    env = np.sin(np.linspace(0, np.pi, n)) ** 2
    mono = norm(noise * env, 0.8)
    return np.vstack([mono, np.roll(mono, 29)])


# --------------------------------------------------------------------------- cli
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["bed", "rain", "thunder", "impact", "riser", "whoosh"])
    ap.add_argument("--duration", type=float, default=60.0)
    ap.add_argument("--turn", type=float, default=0.72, help="0-1 position of dramatic turn (bed)")
    ap.add_argument("--weather", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    if a.kind == "bed":
        audio = build_bed(a.duration, tension_until=a.turn, weather=a.weather, seed=a.seed)
    elif a.kind == "rain":
        audio = make_rain(a.duration)
    elif a.kind == "thunder":
        audio = make_thunder()
    elif a.kind == "impact":
        audio = make_impact()
    elif a.kind == "riser":
        audio = make_riser(a.duration)
    else:
        audio = make_whoosh(a.duration)
    write_wav(a.out, audio)
    print(f"wrote {a.out} {audio.shape[1] / SR:.2f}s")


if __name__ == "__main__":
    main()
