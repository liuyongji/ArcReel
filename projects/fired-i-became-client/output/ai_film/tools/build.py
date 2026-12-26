"""Episode renderer: still frames + AI voice takes -> vertical short drama (720x1280).

Video : per-shot Ken-Burns camera move, rain overlay, grade, grain, vignette,
        cinematic dissolves, title / end cards, burned-in ASS subtitles.
Audio : voice takes on the timeline, procedural score with side-chain ducking,
        rain / thunder / impact / riser sound design, broadcast limiting.

Two-stage render (per-shot clips, then one transition pass) keeps memory flat.

Usage:
  python3 build.py --episode 1 [--design tools/design_01.json]
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import imageio_ffmpeg
import score

HERE = Path(__file__).resolve().parent            # output/ai_film/tools
FILM = HERE.parent                                # output/ai_film
PROJECT = FILM.parent.parent                      # projects/fired-i-became-client
REPO = PROJECT.parent.parent
FONT = REPO / "lib/subtitle_style/fonts/SourceHanSansCN-Bold.otf"
SR = 48000
W, H, FPS = 720, 1280, 30
TR = 0.35                                          # cross-dissolve length
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

COLORS = {  # speaker -> subtitle name colour (ASS &HBBGGRR&)
    "林舟": "00D7FF", "苏曼": "C58CFF", "赵凯": "5C8BFF",
    "林晚": "B9A0FF", "陈默": "A6E3A1", "周鸿远": "B0B0B0",
}


# --------------------------------------------------------------------------- helpers
def run(cmd: list[str], label: str = ""):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        Path("/tmp/last_cmd.sh").write_text(" ".join("'" + c.replace("'", "") + "'" for c in cmd))
        Path("/tmp/last_err.txt").write_text(p.stderr)
        raise RuntimeError(f"ffmpeg failed ({label}):\n{p.stderr[-3000:]}")
    return p


def probe_duration(path: Path) -> float:
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    for line in p.stderr.splitlines():
        if "Duration:" in line:
            hh, mm, ss = line.split("Duration:")[1].split(",")[0].strip().split(":")
            return int(hh) * 3600 + int(mm) * 60 + float(ss)
    raise RuntimeError(f"cannot probe {path}")


def decode_audio(path: Path) -> np.ndarray:
    p = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
        capture_output=True,
    )
    return np.frombuffer(p.stdout, dtype=np.float32).astype(np.float64)


def cjk_wrap(text: str, limit: int) -> list[str]:
    text = text.strip()
    lines, cur = [], ""
    punct = "，。！？；：、…—）》"
    for ch in text:
        cur += ch
        if len(cur) >= limit:
            cut = cur
            for i in range(len(cur) - 1, max(0, len(cur) - 6), -1):
                if cur[i] in punct:
                    cut = cur[: i + 1]
                    break
            lines.append(cut)
            cur = cur[len(cut):]
    if cur:
        lines.append(cur)
    return lines


def wrapped(text: str, limit: int, max_lines: int = 2) -> str:
    lines = cjk_wrap(text, limit)
    if len(lines) > max_lines:
        per = math.ceil(len(text) / max_lines)
        lines = cjk_wrap(text, max(per, 9))[:max_lines]
    return "\\N".join(lines)


# --------------------------------------------------------------------------- cards
def card_background(frame: Path, blur: int = 20, darkness: float = 0.60) -> Image.Image:
    im = Image.open(frame).convert("RGB").resize((W, H), Image.LANCZOS)
    im = im.filter(ImageFilter.GaussianBlur(blur))
    im = Image.blend(im, Image.new("RGB", (W, H), (6, 8, 14)), darkness)
    grad = Image.new("L", (1, H))
    for y in range(H):
        grad.putpixel((0, y), int(190 * (abs(y / H - 0.5) * 2) ** 1.7))
    return Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), im, grad.resize((W, H)))


def text_center(draw, y, text, font, fill, spacing=0, shadow=True):
    if spacing:
        widths = [draw.textlength(ch, font=font) for ch in text]
        total = sum(widths) + spacing * (len(text) - 1)
        x = (W - total) / 2
        for ch, wch in zip(text, widths):
            if shadow:
                draw.text((x + 2, y + 3), ch, font=font, fill=(0, 0, 0, 180))
            draw.text((x, y), ch, font=font, fill=fill)
            x += wch + spacing
    else:
        wt = draw.textlength(text, font=font)
        if shadow:
            draw.text(((W - wt) / 2 + 2, y + 3), text, font=font, fill=(0, 0, 0, 180))
        draw.text(((W - wt) / 2, y), text, font=font, fill=fill)


def fs(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT), max(8, int(size * W / 1080)))


def make_title_card(ep: dict, frame: Path, out: Path):
    im = card_background(frame, blur=20, darkness=0.58).convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    gold, gold_line, white = (232, 197, 128, 255), (232, 197, 128, 165), (247, 248, 250, 255)
    k = W / 1080

    text_center(d, int(470 * k), "A R C　R E E L　原 创", fs(46), gold, spacing=1)
    d.line([(W / 2 - 140 * k, 560 * k), (W / 2 + 140 * k, 560 * k)], fill=gold_line, width=2)
    for i, line in enumerate(["被解雇后，", "我逆袭成甲方"]):
        text_center(d, int((640 + i * 132) * k), line, fs(104), white, spacing=3)
    d.line([(W / 2 - 110 * k, 948 * k), (W / 2 + 110 * k, 948 * k)], fill=gold_line, width=2)
    text_center(d, int(1000 * k), f"第 {ep['episode']:02d} 集", fs(62), gold, spacing=5)
    text_center(d, int(1104 * k), ep["title"], fs(58), white, spacing=2)
    text_center(d, int(1700 * k), "竖屏漫剧 · AI 全流程制作", fs(28), (200, 205, 215, 220), spacing=2)
    Image.alpha_composite(im, layer).convert("RGB").save(out, quality=94)


def make_end_card(ep: dict, frame: Path, out: Path):
    im = card_background(frame, blur=24, darkness=0.66).convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    gold, gold_line, white = (232, 197, 128, 255), (232, 197, 128, 165), (244, 245, 248, 255)
    k = W / 1080

    d.line([(W / 2 - 80 * k, 560 * k), (W / 2 + 80 * k, 560 * k)], fill=gold_line, width=2)
    text_center(d, int(600 * k), "下 集 预 告", fs(52), gold, spacing=3)
    d.line([(W / 2 - 80 * k, 700 * k), (W / 2 + 80 * k, 700 * k)], fill=gold_line, width=2)

    body = (ep.get("next_episode_teaser") or "").replace("下集预告：", "")
    y = 800 * k
    for line in cjk_wrap(body, 13)[:5]:
        text_center(d, int(y), line, fs(54), white, spacing=1)
        y += 84 * k
    if ep.get("hook"):
        y += 60 * k
        text_center(d, int(y), "— 本集钩子 —", fs(30), gold, spacing=3)
        y += 62 * k
        for line in cjk_wrap(ep["hook"], 14)[:4]:
            text_center(d, int(y), line, fs(42), (216, 220, 228, 255), spacing=1)
            y += 66 * k
    Image.alpha_composite(im, layer).convert("RGB").save(out, quality=94)


def make_rain_layer(out: Path, seed: int = 21):
    """Seamless vertical rain texture, W x 2H RGBA (tiles every H px)."""
    rng = np.random.default_rng(seed)
    tile = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    for _ in range(520):
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        ln, slant = rng.uniform(26, 86), rng.uniform(4, 13)
        d.line([(x, y), (x + slant, y + ln)],
               fill=(212, 230, 255, int(rng.uniform(10, 34))),
               width=2 if rng.random() < 0.7 else 3)
    tile = tile.filter(ImageFilter.GaussianBlur(1.1))     # soft rain: keeps bitrate sane
    layer = Image.new("RGBA", (W, H * 2), (0, 0, 0, 0))
    layer.paste(tile, (0, 0))
    layer.paste(tile, (0, H))
    layer.save(out)


# --------------------------------------------------------------------------- subtitles
def ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    return f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{sec % 60:05.2f}"


def build_ass(shots: list[dict], out: Path, series_title: str):
    head = f"""[Script Info]
; {series_title}
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,Source Han Sans CN,42,&H00FFFFFF,&H000000FF,&H00101418,&H96000000,-1,0,0,0,100,100,0.4,0,1,2.6,1.8,2,54,54,112,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    for sh in shots:
        if not sh["text"]:
            continue
        if sh["speaker"]:
            color = COLORS.get(sh["speaker"], "00FFFFFF")
            body = f"{{\\c&H{color}&}}【{sh['speaker']}】{{\\c&H00FFFFFF&}}" + wrapped(sh["text"], 15)
        else:
            body = wrapped(sh["text"], 14)
        events.append(f"Dialogue: 0,{ass_time(sh['sub_start'])},{ass_time(sh['sub_end'])},Main,,0,0,0,,{body}")
    out.write_text(head + "\n".join(events) + "\n", encoding="utf-8")


def build_srt(shots: list[dict], out: Path):
    def t(sec):
        ms = int(round(sec * 1000))
        return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"

    blocks = []
    for i, sh in enumerate(shots, 1):
        text = (f"【{sh['speaker']}】" if sh["speaker"] else "") + sh["text"]
        blocks.append(f"{i}\n{t(sh['sub_start'])} --> {t(sh['sub_end'])}\n{text}\n")
    out.write_text("\n".join(blocks), encoding="utf-8")


# --------------------------------------------------------------------------- audio
def build_mix(shots: list[dict], total: float, out: Path, design: dict):
    n = int(total * SR)
    voice = np.zeros(n)
    for sh in shots:
        clip = decode_audio(PROJECT / sh["audio"])
        s0 = int(sh["voice_start"] * SR)
        seg = clip[: max(0, n - s0)]
        voice[s0: s0 + len(seg)] += seg

    # soft compressor on the dialogue bus
    env = np.convolve(np.abs(voice), np.ones(int(0.05 * SR)) / int(0.05 * SR), mode="same")
    voice *= np.clip(np.where(env > 0.12, 0.12 / np.maximum(env, 1e-6) ** 0.5, 1.0), 0.4, 1.0)

    bed = score.build_bed(total, tension_until=design.get("turn", 0.72), seed=design.get("seed", 11))
    if bed.shape[1] < n:
        bed = np.pad(bed, ((0, 0), (0, n - bed.shape[1])))
    bed = bed[:, :n]

    # side-chain ducking (fast attack / slow release approximation)
    duck = np.clip(np.convolve(np.abs(voice), np.ones(int(0.08 * SR)) / int(0.08 * SR), mode="same") / 0.06, 0, 1)
    duck = np.maximum(
        np.convolve(duck, np.ones(int(0.03 * SR)) / int(0.03 * SR), mode="same"),
        np.convolve(duck, np.ones(int(0.40 * SR)) / int(0.40 * SR), mode="same"),
    )
    bed *= (1.0 - 0.62 * duck) * design.get("bgm", 0.30)

    mix = np.vstack([bed[0], bed[1]])
    mix[0] += voice
    mix[1] += voice

    for r in design.get("rain", []):
        dur = r["end"] - r["start"]
        if dur <= 0:
            continue
        rain = score.make_rain(dur + 1.0, intensity=1.0, seed=31)
        s0 = int(r["start"] * SR)
        en = min(s0 + rain.shape[1], n)
        w = np.ones(en - s0)
        fade = min(len(w), int(1.2 * SR))
        w[:fade] *= np.linspace(0, 1, fade)
        w[-fade:] *= np.linspace(1, 0, fade)
        mix[0, s0:en] += rain[0, : en - s0] * w * design.get("rain_gain", 0.15)
        mix[1, s0:en] += rain[1, : en - s0] * w * design.get("rain_gain", 0.15)

    for acc in design.get("accents", []):
        kind, at = acc["kind"], acc["at"]
        if kind == "thunder":
            clip = score.make_thunder()
        elif kind == "impact":
            clip = score.make_impact()
        elif kind == "riser":
            length = acc.get("len", 2.6)
            clip = score.make_riser(length)
            at = at - length + 0.35
        else:
            clip = score.make_whoosh()
        s0 = max(0, int(at * SR))
        en = min(s0 + clip.shape[1], n)
        g = acc.get("gain", 0.5)
        mix[0, s0:en] += clip[0, : en - s0] * g
        mix[1, s0:en] += clip[1, : en - s0] * g

    rms = np.sqrt(np.mean(mix ** 2)) or 1e-9
    mix *= 10 ** (-18.0 / 20) / rms
    peak = np.max(np.abs(mix)) or 1.0
    if peak > 0.85:                       # soft knee limiter, keeps transients musical
        mix = np.tanh(mix / peak * 1.35) / np.tanh(1.35) * 0.89
    print(f"  [mix] voice/bed/mix rms dB: "
          f"{20*np.log10((np.sqrt(np.mean(voice**2)) or 1e-9)):.1f} / "
          f"{20*np.log10((np.sqrt(np.mean(bed**2)) or 1e-9)):.1f} / "
          f"{20*np.log10((np.sqrt(np.mean(mix**2)) or 1e-9)):.1f}")
    mix[:, : int(0.25 * SR)] *= np.linspace(0, 1, int(0.25 * SR))
    mix[:, -int(0.9 * SR):] *= np.linspace(1, 0, int(0.9 * SR))
    score.write_wav(str(out), mix)


# --------------------------------------------------------------------------- video
MOTIONS = {
    "in":        (lambda N: f"1+0.11*on/{N}", lambda N: "(iw-iw/zoom)/2", lambda N: "(ih-ih/zoom)/2"),
    "out":       (lambda N: f"1.11-0.11*on/{N}", lambda N: "(iw-iw/zoom)/2", lambda N: "(ih-ih/zoom)/2"),
    "left":      (lambda N: "1.10", lambda N: f"(iw-iw/zoom)*(on/{N})", lambda N: "(ih-ih/zoom)/2"),
    "right":     (lambda N: "1.10", lambda N: f"(iw-iw/zoom)*(1-on/{N})", lambda N: "(ih-ih/zoom)/2"),
    "up":        (lambda N: "1.10", lambda N: "(iw-iw/zoom)/2", lambda N: f"(ih-ih/zoom)*(1-on/{N})"),
    "down":      (lambda N: "1.10", lambda N: "(iw-iw/zoom)/2", lambda N: f"(ih-ih/zoom)*(on/{N})"),
    "in_strong": (lambda N: f"1+0.17*on/{N}", lambda N: "(iw-iw/zoom)/2", lambda N: "(ih-ih/zoom)/2"),
}


def render_clip(clip: dict, idx: int, card: bool, out: Path, rain_layer: Path | None):
    dur = clip["dur"]
    N = max(1, int(round(dur * FPS)))
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
           "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(clip["path"])]
    if card:
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase:out_range=tv,crop={W}:{H},setsar=1,"
              f"zoompan=z='1+0.03*on/{N}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
              f"d=1:s={W}x{H}:fps={FPS},trim=duration={dur:.3f},setsar=1,format=yuv420p")
        cmd += ["-vf", vf]
    else:
        zf, xf, yf = MOTIONS[clip["motion"]]
        base = (f"scale={int(W * 1.45)}:{int(H * 1.45)}:force_original_aspect_ratio=increase:out_range=tv,"
                f"crop={int(W * 1.45)}:{int(H * 1.45)},setsar=1,"
                f"zoompan=z='{zf(N)}':x='{xf(N)}':y='{yf(N)}':d=1:s={W}x{H}:fps={FPS},"
                f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,"
                f"eq=contrast=1.045:saturation=1.06:gamma=0.985")
        if clip["flash"]:
            base += ",fade=t=in:st=0:d=0.10:color=white"
        base += ",vignette=PI/4.8"
        if clip["rain"]:
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(rain_layer)]
            expr = f"-{H}+(t*640+{idx * 137})-{H}*floor((t*640+{idx * 137})/{H})"
            fc = (f"[0:v]{base}[s];[1:v]format=rgba,colorchannelmixer=aa=0.62[rain];"
                  f"[s][rain]overlay=x=0:y='{expr}'[o];[o]format=yuv420p")
            cmd += ["-filter_complex", fc]
        else:
            cmd += ["-vf", base + ",format=yuv420p"]
    cmd += ["-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-pix_fmt", "yuv420p", "-color_range", "tv", "-an", str(out)]
    run(cmd, f"clip{idx}")


def build_video(script: dict, shots: list[dict], cards: dict, ass: Path, mix: Path,
                out: Path, design: dict, work: Path) -> float:
    clips = (
        [{"path": cards["title"], "dur": cards["title_dur"], "motion": None,
          "rain": False, "flash": False}]
        + [{"path": PROJECT / s["frame"], "dur": s["dur"], "motion": s["motion"],
            "rain": s["rain"], "flash": s["flash"]} for s in shots]
        + [{"path": cards["end"], "dur": cards["end_dur"], "motion": None,
            "rain": False, "flash": False}]
    )
    n = len(clips)
    total = sum(c["dur"] for c in clips) - (n - 1) * TR
    rain_layer = cards["rain"] if any(c["rain"] for c in clips) else None

    # stage 1: one lightweight clip at a time
    clip_files = []
    for i, c in enumerate(clips):
        f = work / f"clip_{i:02d}.mp4"
        if not f.exists():
            render_clip(c, i, c["motion"] is None, f, rain_layer)
        clip_files.append(f)

    # stage 2: transitions + subtitles + audio
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    for f in clip_files:
        cmd += ["-i", str(f)]
    cmd += ["-i", str(mix)]
    filters, prev, acc = [], "0:v", clips[0]["dur"]
    for i in range(1, n):
        trans = design.get("transitions", {}).get(str(i), "fade")
        filters.append(f"[{prev}][{i}:v]xfade=transition={trans}:duration={TR}:offset={acc - TR:.3f}[x{i}]")
        prev = f"x{i}"
        acc = acc + clips[i]["dur"] - TR
    filters.append(f"[{prev}]ass=filename={ass}:fontsdir={FONT.parent},format=yuv420p[vout]")
    cmd += ["-filter_complex", ";".join(filters),
            "-map", "[vout]", "-map", f"{n}:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "440k", "-bufsize", "880k", "-pix_fmt", "yuv420p",
            "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-r", str(FPS), "-g", "60", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "160k", "-ar", str(SR),
            "-t", f"{total:.3f}", str(out)]
    run(cmd, "final")
    return total


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", type=int, required=True)
    ap.add_argument("--design", type=str, default="")
    ap.add_argument("--cache-mix", action="store_true")
    ap.add_argument("--keep-work", action="store_true")
    args = ap.parse_args()

    ep_no = args.episode
    script = json.loads((PROJECT / f"scripts/episode_{ep_no}.json").read_text(encoding="utf-8"))
    design = json.loads(Path(args.design).read_text(encoding="utf-8")) if args.design else {}
    design.setdefault("bgm", 0.30)

    shots = []
    for sc in script["scenes"]:
        sid = sc["scene_id"]
        utt = sc["utterances"][0]
        wav = PROJECT / "output/ai_film/audio_split" / f"{sid}.wav"
        mp3 = PROJECT / "output/ai_film/audio" / f"{sid}.mp3"
        audio = wav if wav.exists() else mp3
        vdur = probe_duration(audio)
        shots.append({
            "id": sid,
            "frame": next(f"output/ai_film/frames/{sid}{ext}" for ext in (".png", ".jpg", ".jpeg") if (FILM / f"frames/{sid}{ext}").exists()),
            "audio": f"output/ai_film/audio_split/{sid}.wav" if (PROJECT / f"output/ai_film/audio_split/{sid}.wav").exists()
            else f"output/ai_film/audio/{sid}.mp3",
            "text": utt["text"],
            "speaker": utt.get("speaker") or "",
            "voice_dur": round(vdur, 2),
            "dur": round(max(4.4, vdur + 1.35), 2),
            "rain": "雨" in (sc["scenes"][0] if sc["scenes"] else ""),
            "motion": design.get("motion", {}).get(sid, "in"),
            "flash": sid in design.get("flash", []),
        })

    title_dur = 2.9
    t = title_dur
    for i, sh in enumerate(shots):
        sh["start"] = t if i == 0 else t - TR
        sh["voice_start"] = sh["start"] + 0.30
        sh["sub_start"] = sh["start"] + 0.28
        sh["sub_end"] = min(sh["start"] + sh["dur"] - 0.10, sh["sub_start"] + sh["voice_dur"] + 0.45)
        t = sh["start"] + sh["dur"]
    end_dur = design.get("end_dur", 3.6)
    total = t + end_dur - TR

    ep_dir = FILM / f"episode_{ep_no:02d}"
    ep_dir.mkdir(parents=True, exist_ok=True)
    work = ep_dir / "work"
    work.mkdir(exist_ok=True)
    cards = {"title_dur": title_dur, "end_dur": end_dur,
             "title": ep_dir / "title_card.jpg", "end": ep_dir / "end_card.jpg",
             "rain": work / "rain_layer.png"}
    make_title_card(script, PROJECT / shots[0]["frame"], cards["title"])
    make_end_card(script, PROJECT / shots[-1]["frame"], cards["end"])
    if any(s["rain"] for s in shots):
        make_rain_layer(cards["rain"])

    rain_shots = [s for s in shots if s["rain"]]
    design.setdefault("rain", [{"start": rain_shots[0]["start"], "end": total - TR}] if rain_shots else [])
    design.setdefault("accents", [])
    if rain_shots:
        design["accents"].append({"kind": "thunder", "at": rain_shots[0]["start"] + 1.3, "gain": 0.5})
    for sh in shots:
        if sh["flash"]:
            design["accents"].append({"kind": "impact", "at": sh["start"], "gain": 0.40})
    design["accents"].append({"kind": "riser", "at": shots[-1]["start"], "len": 2.4, "gain": 0.30})
    design["accents"].append({"kind": "impact", "at": shots[-1]["start"], "gain": 0.46})

    ass = ep_dir / f"episode_{ep_no:02d}.ass"
    build_ass(shots, ass, script["novel"]["title"])
    build_srt(shots, ep_dir / f"episode_{ep_no:02d}.srt")
    (ep_dir / f"episode_{ep_no:02d}.score.json").write_text(
        json.dumps({"episode": ep_no, "title": script["title"], "total_seconds": round(total, 2),
                    "design": design, "shots": shots}, ensure_ascii=False, indent=1),
        encoding="utf-8")

    mix_wav = work / "mix.wav"
    if not (args.cache_mix and mix_wav.exists()):
        build_mix(shots, total, mix_wav, design)

    out = FILM / f"第{ep_no:02d}集_{script['title']}.mp4"
    total2 = build_video(script, shots, cards, ass, mix_wav, out, design, work)
    print(f"OK ep{ep_no:02d} {total2:.2f}s -> {out}")

    cover = ep_dir / f"cover_{ep_no:02d}.jpg"
    run([FFMPEG, "-v", "error", "-y", "-ss", f"{total2 * 0.35:.1f}", "-i", str(out),
         "-frames:v", "1", "-update", "1", str(cover)], "cover")
    if not args.keep_work:
        for f in work.glob("clip_*.mp4"):
            f.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
