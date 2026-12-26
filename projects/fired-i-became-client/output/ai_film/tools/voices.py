"""Split one grouped TTS take into per-line clips for the edit.

Voices are registered per character, so a single call can carry every line a
character speaks in an episode. This tool cuts that take back into the exact
number of lines the storyboard needs, using silence detection with a
duration-proportional prior (robust even when a pause is short).

Usage:
  python3 voices.py --spec /tmp/spec2.json        # writes audio_split/<SID>.wav
spec: [{"file": "grp/E2_A.mp3", "voice": "林舟",
        "lines": [{"sid": "E2S6", "text": "..."}, ...]}]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import wave
from pathlib import Path

import numpy as np

import imageio_ffmpeg

SR = 48000
HERE = Path(__file__).resolve().parent
FILM = HERE.parent
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def decode(path: Path) -> np.ndarray:
    p = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        capture_output=True,
    )
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode()[-2000:])
    return np.frombuffer(p.stdout, dtype=np.float32).astype(np.float64)


def envelope(x: np.ndarray, hop_ms: float = 10.0):
    hop = int(SR * hop_ms / 1000)
    n = len(x) // hop
    frames = x[: n * hop].reshape(n, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-12)
    return db, hop_ms / 1000.0


def find_gaps(db: np.ndarray, hop: float, min_gap=0.11, rel_db=-34.0):
    thr = max(db.max() + rel_db, -55.0)
    silent = db < thr
    gaps = []
    i = 0
    while i < len(silent):
        if silent[i]:
            j = i
            while j < len(silent) and silent[j]:
                j += 1
            if (j - i) * hop >= min_gap:
                gaps.append(((i + j) / 2 * hop, (j - i) * hop))
            i = j
        else:
            i += 1
    return gaps, thr


def choose_cuts(gaps, expected, dur):
    """Pick K-1 cut points from detected gaps, nearest to the expected boundaries."""
    if not expected:
        return []
    candidates = sorted({g[0] for g in gaps if 0.15 < g[0] < dur - 0.15})
    cuts, used = [], set()
    for e in expected:
        best, bestd = None, 1e9
        for c in candidates:
            if c in used:
                continue
            d = abs(c - e)
            if d < bestd:
                best, bestd = c, d
        if best is not None and bestd < max(0.9, 0.35 * dur / max(1, len(expected))):
            used.add(best)
            cuts.append(best)
        else:
            cuts.append(e)                      # fall back on the proportional guess
    return sorted(cuts)


def trim(x: np.ndarray, thr_db=-42.0, pad=0.12):
    db, hop = envelope(x)
    keep = np.where(db > thr_db)[0]
    if not len(keep):
        return x
    a = max(0, int(keep[0] * hop * SR) - int(pad * SR))
    b = min(len(x), int((keep[-1] + 1) * hop * SR) + int(pad * SR))
    return x[a:b]


def write_take(path: Path, x: np.ndarray):
    """Write a mono take as 64 kbps mp3 (small enough to keep under version control)."""
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(tmp),
                    "-c:a", "libmp3lame", "-b:a", "64k", str(path)], check=True)
    tmp.unlink(missing_ok=True)


def split_group(spec_entry: dict, out_dir: Path, verbose=True):
    src = FILM / spec_entry["file"]
    x = decode(src)
    dur = len(x) / SR
    db, hop = envelope(x)
    gaps, thr = find_gaps(db, hop)

    lines = spec_entry["lines"]
    weights = [max(4, len(l["text"])) for l in lines]
    total_w = sum(weights)
    expected, acc = [], 0.0
    for w in weights[:-1]:
        acc += w
        expected.append(dur * acc / total_w)

    cuts = choose_cuts(gaps, expected, dur)
    bounds = [0.0] + cuts + [dur]
    out = []
    for i, line in enumerate(lines):
        seg = x[int(bounds[i] * SR): int(bounds[i + 1] * SR)]
        seg = trim(seg)
        dst = out_dir / f"{line['sid']}.mp3"
        write_take(dst, seg)
        out.append({"sid": line["sid"], "text": line["text"], "seconds": round(len(seg) / SR, 2)})
    if verbose:
        print(f"{spec_entry.get('voice', '?')}: {dur:.2f}s -> "
              + ", ".join(f"{o['sid']}={o['seconds']}" for o in out)
              + f"  (gaps={len(gaps)}, thr={thr:.0f}dB)")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    out_dir = Path(a.out) if a.out else FILM / "audio_split"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = []
    for entry in spec:
        report += split_group(entry, out_dir)
    Path(out_dir / "split_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
