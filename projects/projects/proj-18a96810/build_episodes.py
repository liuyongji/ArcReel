#!/usr/bin/env python3
"""Batch builder for episodes 3-10 silent-cut deliverables.

Mirrors the ep1/ep2 local ffmpeg pipeline (build_ep1.py / build_ep2.py):
- storyboard stills + Ken Burns motion, 1080x1920, 24fps, h264 crf23, aac 128k,
  0.2s fade in/out; hard-cut concat; external SRT (not burned in).
- Narration mp3s are optional: if ``audio/epN/{sid}_{i}.mp3`` exists it is delayed
  0.4s and mixed onto a silent stereo base; missing clips leave the shot silent.
- SRT entries are still written for every non-empty utterance in the script
  (voiceover speaker shown as 旁白), so subtitles stay complete on the silent cut.

Usage:
    python build_episodes.py            # episodes 3..10
    python build_episodes.py 3 4 5      # explicit episodes
"""

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image

ROOT = Path(__file__).resolve().parent
STORYBOARD_DIR = ROOT / "storyboards"
OUTPUT_DIR = ROOT / "outputs"

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
FPS = 24
W, H = 1080, 1920
# Chinese narration estimate: ~4 chars/sec, used only when no mp3 duration exists.
CHARS_PER_SEC = 4.0
MIN_UTT_SEC = 1.2
LEAD_IN = 0.4
GAP_AFTER_UTT = 0.5


def get_audio_duration(path: Path) -> float:
    """Parse duration from ffmpeg -i stderr."""
    res = subprocess.run(
        [FFMPEG, "-i", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    for line in res.stderr.splitlines():
        if "Duration:" in line:
            part = line.split("Duration:")[1].split(",")[0].strip()
            hh, mm, ss = part.split(":")
            return int(hh) * 3600 + int(mm) * 60 + float(ss)
    return 2.0


def fmt_srt_time(seconds: float) -> str:
    seconds = max(seconds, 0.0)
    ms = int(round((seconds - math.floor(seconds)) * 1000))
    total = int(math.floor(seconds))
    if ms >= 1000:
        ms -= 1000
        total += 1
    hh = total // 3600
    mm = (total % 3600) // 60
    ss = total % 60
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def prepare_image(src: Path, dst: Path) -> None:
    im = Image.open(src).convert("RGB")
    tw, th = 1440, 2560
    src_ratio = im.width / im.height
    dst_ratio = tw / th
    if src_ratio > dst_ratio:
        new_h = th
        new_w = int(round(th * src_ratio))
    else:
        new_w = tw
        new_h = int(round(th / src_ratio))
    im = im.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - tw) // 2
    top = (new_h - th) // 2
    im = im.crop((left, top, left + tw, top + th))
    im.save(dst, "JPEG", quality=92)


def zoompan_filter(idx: int, frames: int) -> str:
    mode = idx % 4
    if mode == 0:
        return (
            f"zoompan=z='min(zoom+0.0008,1.12)'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={W}x{H}:fps={FPS}"
        )
    if mode == 1:
        return (
            f"zoompan=z='if(lte(zoom,1.0),1.12,max(1.001,zoom-0.0008))'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={W}x{H}:fps={FPS}"
        )
    if mode == 2:
        return (
            f"zoompan=z='1.08'"
            f":x='iw/2-(iw/zoom/2)'"
            f":y='(ih-ih/zoom)*(on/{max(frames - 1, 1)})'"
            f":d={frames}:s={W}x{H}:fps={FPS}"
        )
    return (
        f"zoompan=z='1.08'"
        f":x='iw/2-(iw/zoom/2)'"
        f":y='(ih-ih/zoom)*(1-on/{max(frames - 1, 1)})'"
        f":d={frames}:s={W}x{H}:fps={FPS}"
    )


def _speaker_label(speaker: str | None) -> str:
    return speaker.strip() if speaker else "旁白"


def build_episode(ep: int) -> dict:
    script_path = ROOT / "scripts" / f"episode_{ep}.json"
    audio_dir = ROOT / "audio" / f"ep{ep}"
    video_dir = ROOT / "videos" / f"episode_{ep}"
    tmp_dir = video_dir / "_tmp_frames"
    video_dir.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    data = json.loads(script_path.read_text(encoding="utf-8"))
    scenes = data["scenes"]

    clip_paths: list[Path] = []
    srt_entries: list[tuple[float, float, str, str]] = []
    t_offset = 0.0
    missing_mp3 = 0
    used_mp3 = 0

    for idx, scene in enumerate(scenes):
        sid = scene["scene_id"]
        dur = float(scene.get("duration_seconds", 6))
        frames = max(int(round(dur * FPS)), 1)

        src_img = STORYBOARD_DIR / f"scene_{sid}.png"
        if not src_img.is_file():
            raise FileNotFoundError(f"缺少分镜图: {src_img.name}")
        prep_img = tmp_dir / f"{sid}.jpg"
        prepare_image(src_img, prep_img)

        utts = scene.get("utterances", []) or []
        audio_clips: list[tuple[Path, float, float, str, str]] = []
        cur = LEAD_IN
        for u_idx, u in enumerate(utts):
            text = (u.get("text") or "").strip()
            if not text:
                continue
            speaker = _speaker_label(u.get("speaker"))
            mp3 = audio_dir / f"{sid}_{u_idx}.mp3"
            if mp3.exists():
                a_dur = get_audio_duration(mp3)
                audio_clips.append((mp3, cur, a_dur, speaker, text))
                srt_entries.append(
                    (t_offset + cur, t_offset + min(cur + a_dur, dur - 0.1), speaker, text)
                )
                cur += a_dur + GAP_AFTER_UTT
                used_mp3 += 1
            else:
                est = max(MIN_UTT_SEC, len(text) / CHARS_PER_SEC)
                est = min(est, max(dur - cur - 0.2, 0.8))
                srt_entries.append(
                    (t_offset + cur, t_offset + min(cur + est, dur - 0.1), speaker, text)
                )
                cur += est + GAP_AFTER_UTT
                missing_mp3 += 1

        # Stretch shot if real audio overruns its planned duration.
        if audio_clips:
            last_end = audio_clips[-1][1] + audio_clips[-1][2] + 0.4
            if last_end > dur:
                dur = last_end
                frames = max(int(round(dur * FPS)), 1)

        out_mp4 = video_dir / f"scene_{sid}.mp4"
        zp = zoompan_filter(idx, frames)
        vf = (
            f"{zp},fade=t=in:st=0:d=0.2,"
            f"fade=t=out:st={max(dur - 0.2, 0):.3f}:d=0.2,format=yuv420p"
        )

        cmd = [FFMPEG, "-y", "-i", str(prep_img)]
        if not audio_clips:
            cmd += [
                "-f", "lavfi", "-t", f"{dur:.3f}",
                "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-c:a", "aac", "-b:a", "128k",
                "-shortest",
                str(out_mp4),
            ]
        else:
            for mp3, _, _, _, _ in audio_clips:
                cmd += ["-i", str(mp3)]
            filter_parts = [f"[0:v]{vf}[vout]"]
            mix_inputs = []
            for i, (_, delay_s, _, _, _) in enumerate(audio_clips, start=1):
                delay_ms = int(round(delay_s * 1000))
                filter_parts.append(
                    f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,"
                    f"adelay={delay_ms}|{delay_ms},apad=whole_dur={dur:.3f}[a{i}]"
                )
                mix_inputs.append(f"[a{i}]")
            if len(mix_inputs) == 1:
                filter_parts.append(f"{mix_inputs[0]}atrim=0:{dur:.3f}[aout]")
            else:
                joined = "".join(mix_inputs)
                filter_parts.append(
                    f"{joined}amix=inputs={len(mix_inputs)}:duration=longest:normalize=0,"
                    f"atrim=0:{dur:.3f}[aout]"
                )
            cmd += [
                "-filter_complex", ";".join(filter_parts),
                "-map", "[vout]", "-map", "[aout]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                "-c:a", "aac", "-b:a", "128k",
                "-t", f"{dur:.3f}",
                str(out_mp4),
            ]

        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ffmpeg failed on {sid}:\n{res.stderr[-1500:]}")
        clip_paths.append(out_mp4)
        t_offset += dur
        print(f"  ep{ep} [{idx + 1:02d}/{len(scenes)}] {out_mp4.name} ({dur:.2f}s, "
              f"{len(audio_clips)} audio)")

    # Concat hard-cut into final video.
    concat_file = tmp_dir / "concat.txt"
    concat_file.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in clip_paths), encoding="utf-8"
    )
    final_mp4 = OUTPUT_DIR / f"episode_{ep}_final.mp4"
    res = subprocess.run(
        [FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
         "-c", "copy", "-movflags", "+faststart", str(final_mp4)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Concat failed ep{ep}:\n{res.stderr[-1500:]}")

    srt_path = OUTPUT_DIR / f"episode_{ep}.srt"
    with open(srt_path, "w", encoding="utf-8") as f:
        for i, (st, en, sp, text) in enumerate(srt_entries, start=1):
            f.write(f"{i}\n{fmt_srt_time(st)} --> {fmt_srt_time(en)}\n{sp}：{text}\n\n")

    # Cleanup temporary frames; keep per-shot clips like ep1/ep2.
    shutil.rmtree(tmp_dir, ignore_errors=True)

    size_mb = final_mp4.stat().st_size / (1024 * 1024)
    summary = {
        "episode": ep,
        "shots": len(scenes),
        "duration": round(t_offset, 2),
        "size_mb": round(size_mb, 2),
        "srt_lines": len(srt_entries),
        "used_mp3": used_mp3,
        "missing_mp3": missing_mp3,
        "final_mp4": str(final_mp4),
        "srt": str(srt_path),
    }
    print(f"DONE ep{ep}: {size_mb:.2f} MB, {t_offset:.1f}s, "
          f"{len(srt_entries)} SRT lines, {used_mp3} mp3 used / {missing_mp3} silent")
    return summary


def main() -> None:
    if len(sys.argv) > 1:
        episodes = [int(a) for a in sys.argv[1:]]
    else:
        episodes = list(range(3, 11))
    summaries = []
    for ep in episodes:
        summaries.append(build_episode(ep))

    print("\n===== 汇总 =====")
    for s in summaries:
        print(f"ep{s['episode']}: {s['shots']}镜 {s['duration']}s {s['size_mb']}MB "
              f"SRT {s['srt_lines']}行 配音 {s['used_mp3']}/缺 {s['missing_mp3']}")


if __name__ == "__main__":
    main()
