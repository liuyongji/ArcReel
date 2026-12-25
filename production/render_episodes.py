#!/usr/bin/env python3
"""全剧 20 集动态运镜渲染、ArcReel v3 剪辑时间线、HD 竖屏成片与剪映专业版草稿一键生产流水线。

严格不使用 ArcReel 内置 AI 供应商，纯本地 Python + Pillow + NumPy + FFmpeg + pyJianYingDraft 实现从分镜到成片的完整闭环。
"""

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pyJianYingDraft as draft

REPO_ROOT = Path("/home/user/ArcReel")
PROD_DIR = REPO_ROOT / "production"
PROJECT_DIR = REPO_ROOT / "projects" / "fired-i-became-client"
FONT_FILE = REPO_ROOT / "lib" / "subtitle_style" / "fonts" / "SourceHanSansCN-Bold.otf"
FONT_DIR = FONT_FILE.parent

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

# 成片与镜头参数（9:16 竖屏商业漫剧标准）
SHOT_W, SHOT_H = 450, 800      # 分镜动态视频尺寸（9:16 严格整数）
FINAL_W, FINAL_H = 540, 960    # 成片渲染画布（9:16 高清竖屏，兼顾超清画质、30fps流畅与20集轻量化）
FPS = 30
MUSIC_MIX_VOL = 0.22          # 背景音乐优雅垫底音量（人声绝对清晰）
MIX_LIMIT = 0.891251           # -1 dBFS 广播级峰值限幅（ArcReel lib/final_cut/ffmpeg_render.py 同值）

NO_LINE_START = frozenset("，。、；：？！…‥）」』”’》〉】〕｝］〗,.;:?!)]}%")
NO_LINE_END = frozenset("（「『“‘《〈【〔｛［〖([{")


def sec_to_us(s: float) -> int:
    return round(round(float(s), 3) * 1_000_000)


def us_to_ass(us: int) -> str:
    cs = max(round(us / 10_000), 0)
    s, c = divmod(cs, 100)
    m, sec = divmod(s, 60)
    h, mn = divmod(m, 60)
    return f"{h}:{mn:02d}:{sec:02d}.{c:02d}"


def wrap_zh(text: str, max_chars: int = 14) -> str:
    t = text.strip()
    if len(t) <= max_chars:
        return t
    lines = []
    cur = ""
    for ch in t:
        if len(cur + ch) <= max_chars or ch in NO_LINE_START:
            cur += ch
        else:
            while cur and cur[-1] in NO_LINE_END and len(cur) > 1:
                ch = cur[-1] + ch
                cur = cur[:-1]
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return r"\N".join(lines)


def run_ff(args: list[str], cwd: Path | None = None):
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args]
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg failed:\nCMD: {' '.join(cmd)}\nSTDERR: {res.stderr[-1500:]}")


def probe_duration(path: Path) -> float:
    res = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", res.stderr)
    if not m:
        raise RuntimeError(f"Cannot probe duration of {path}")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def zoompan_filter_for_motion(motion: str, mood: str, w: int, h: int, dur: float, fps: int) -> str:
    """根据镜头运镜意图与情绪构造丝滑无抖动的 FFmpeg zoompan 滤镜表达式。"""
    n = max(int(round(dur * fps)), 2)
    # 先超采样放大至 2x 再 zoompan，彻底消除细微缩放抖动（亚像素级平滑！）
    sw, sh = w * 2, h * 2
    common = f"scale={sw}:{sh}:flags=lanczos,zoompan=fps={fps}:d={n}:s={w}x{h}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"

    if mood in ("shock", "epic", "triumph") and motion in ("push_in", "zoom_in", "pulse_zoom"):
        # 强冲击推进（高能反转打脸）
        return (
            f"scale={sw}:{sh}:flags=lanczos,"
            f"zoompan=z='1.02+0.16*on/{n}+0.012*sin(on*0.55)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:fps={fps}:s={w}x{h}"
        )
    if motion in ("push_in", "zoom_in"):
        return (
            f"scale={sw}:{sh}:flags=lanczos,"
            f"zoompan=z='1.0+0.12*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:fps={fps}:s={w}x{h}"
        )
    if motion in ("pull_out", "zoom_out"):
        return (
            f"scale={sw}:{sh}:flags=lanczos,"
            f"zoompan=z='1.13-0.11*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:fps={fps}:s={w}x{h}"
        )
    if motion == "pan_right":
        return (
            f"scale={sw}:{sh}:flags=lanczos,"
            f"zoompan=z='1.10':x='(iw-iw/zoom)*on/{n}':y='(ih-ih/zoom)/2':d={n}:fps={fps}:s={w}x{h}"
        )
    if motion == "pan_left":
        return (
            f"scale={sw}:{sh}:flags=lanczos,"
            f"zoompan=z='1.10':x='(iw-iw/zoom)*(1-on/{n})':y='(ih-ih/zoom)/2':d={n}:fps={fps}:s={w}x{h}"
        )
    # 默认缓慢优雅呼吸推进
    return (
        f"scale={sw}:{sh}:flags=lanczos,"
        f"zoompan=z='1.03+0.09*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:fps={fps}:s={w}x{h}"
    )


def build_title_card_png(out_path: Path, ep_num: int, ep_title: str):
    """绘制开场 2.6 秒半透明金字剧名题卡（透明 PNG）。"""
    W, H = FINAL_W, FINAL_H
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    font_big = ImageFont.truetype(str(FONT_FILE), 34)
    font_sub = ImageFont.truetype(str(FONT_FILE), 22)

    # 顶部精致深黑金条横幅
    bx0, by0, bx1, by1 = 36, 86, W - 36, 198
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=18, fill=(10, 12, 22, 188), outline=(238, 198, 108, 220), width=2)
    d.text((W // 2, by0 + 42), "被解雇后，我逆袭成甲方", font=font_big, fill=(255, 226, 146, 255), anchor="mm")
    d.text((W // 2, by0 + 86), f"第 {ep_num:02d} 集  ·  {ep_title}", font=font_sub, fill=(245, 246, 250, 245), anchor="mm")
    im.save(out_path, optimize=True)


def build_episode_ass(ep_num: int, ep_title: str, shot_metas: list[dict], shot_durs_us: list[int], total_us: int) -> str:
    """生成符合 ArcReel 风格规范的高清烧录 ASS 中文字幕文档。"""
    font_size = 34
    outline = 2.4
    shadow = 1.8
    margin_lr = 28
    margin_v = 44

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {FINAL_W}",
        f"PlayResY: {FINAL_H}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        # 旁白：清透暖白
        f"Style: Narrator,Source Han Sans CN,{font_size},&H00F8F8FF,&H00FFFFFF,&H00080810,&H66000000,-1,0,0,0,100,100,1,0,1,{outline},{shadow},2,{margin_lr},{margin_lr},{margin_v},1",
        # 林舟：尊贵淡金白（主角高光）
        f"Style: LinZhou,Source Han Sans CN,{font_size},&H00C8ECFF,&H00FFFFFF,&H00080810,&H66000000,-1,0,0,0,100,100,1,0,1,{outline},{shadow},2,{margin_lr},{margin_lr},{margin_v},1",
        # 反派/冲突台词：亮白带微暖（清晰有力度）
        f"Style: Rival,Source Han Sans CN,{font_size},&H00E0F2FF,&H00FFFFFF,&H00080810,&H66000000,-1,0,0,0,100,100,1,0,1,{outline},{shadow},2,{margin_lr},{margin_lr},{margin_v},1",
        # 女性角色（林晚/苏曼）：柔亮浅粉白
        f"Style: Female,Source Han Sans CN,{font_size},&H00F0E4FF,&H00FFFFFF,&H00080810,&H66000000,-1,0,0,0,100,100,1,0,1,{outline},{shadow},2,{margin_lr},{margin_lr},{margin_v},1",
        # 剧名标题（虽使用 PNG 题卡，保留样式定义）
        f"Style: Title,Source Han Sans CN,28,&H0096E2FF,&H00FFFFFF,&H00080810,&H66000000,-1,0,0,0,100,100,1,0,1,2,1.5,8,24,24,96,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events = []
    cursor_us = 0
    for s_idx, (smeta, s_dur_us) in enumerate(zip(shot_metas, shot_durs_us)):
        utterances = smeta["utterances"]
        total_chars = sum(max(len(u["text"]), 1) for u in utterances)
        speech_us = max(s_dur_us - 200_000, int(s_dur_us * 0.88))
        cur_in_shot = cursor_us + 70_000
        for u in utterances:
            spk = u["speaker"]
            txt = u["text"].strip()
            frac = max(len(txt), 1) / max(total_chars, 1)
            u_dur = max(int(speech_us * frac), 900_000)
            u_end = min(cursor_us + s_dur_us - 40_000, cur_in_shot + u_dur)
            if u_end <= cur_in_shot + 200_000:
                u_end = min(cursor_us + s_dur_us, cur_in_shot + 800_000)
            style = "Narrator"
            if spk == "林舟":
                style = "LinZhou"
            elif spk in ("赵凯", "周鸿远"):
                style = "Rival"
            elif spk in ("林晚", "苏曼"):
                style = "Female"
            elif spk in ("陈默",):
                style = "LinZhou"
            wrapped = wrap_zh(txt, 14)
            events.append(f"Dialogue: 1,{us_to_ass(cur_in_shot)},{us_to_ass(u_end)},{style},,0,0,0,,{wrapped}")
            cur_in_shot = u_end + 40_000
        cursor_us += s_dur_us

    return "\n".join([*header, *events, ""])


def render_shot_video(sb_path: Path, wav_path: Path, out_mp4: Path, dur: float, motion: str, mood: str):
    """渲染单镜动态运镜短视频素材 (videos/scene_{id}.mp4)。"""
    zf = zoompan_filter_for_motion(motion, mood, SHOT_W, SHOT_H, dur, FPS)
    vf = f"{zf},setsar=1,format=yuv420p"
    af = f"apad,atrim=0:{dur:.3f},afade=t=in:st=0:d=0.06,afade=t=out:st={max(dur-0.08,0):.3f}:d=0.08"
    run_ff([
        "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(sb_path),
        "-i", str(wav_path),
        "-vf", vf, "-af", af,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "29", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
        "-shortest", str(out_mp4),
    ])


def write_arcreel_edit_timeline(
    ep_num: int,
    ep_title: str,
    timeline_id: str,
    shot_ids: list[str],
    shot_durs_us: list[int],
    bgm_id: str,
    total_us: int,
    now_iso: str,
) -> Path:
    """写入 100% 符合 ArcReel EditTimelineDocument schema v3 的剪辑时间线 JSON。"""
    ep_dir = PROJECT_DIR / "edit_timelines" / f"episode_{ep_num}"
    ep_dir.mkdir(parents=True, exist_ok=True)

    clips = []
    for i, (sid, dur_us) in enumerate(zip(shot_ids, shot_durs_us), 1):
        trans = None
        if i < len(shot_ids):
            if i == 4:
                # 中段高潮转折：闪黑 360ms（ArcReel TransitionType.FADE_BLACK）
                trans = {"type": "fade_black", "duration_us": 360_000}
            elif i in (3, 6):
                # 情绪过渡：柔和叠化 300ms（ArcReel TransitionType.DISSOLVE）
                trans = {"type": "dissolve", "duration_us": 300_000}
        clips.append({
            "id": f"c{i}",
            "source": {"kind": "shot", "unit_id": sid},
            "trim": {"in_us": 0, "out_us": dur_us, "basis_version": 1},
            "source_volume": 1.0,
            "hold_us": 0,
            "carries_narration": True,
            "reason": f"正片镜头 {sid}",
            "transition_to_next": trans,
        })

    audio_clips = [
        {
            "id": "a1",
            "material_id": bgm_id,
            "content_version_id": None,
            "legacy_bgm_id": bgm_id,
            "role": "music",
            "start_us": 0,
            "in_us": 0,
            "out_us": total_us,
            "volume": MUSIC_MIX_VOL,
            "fade_in_us": 800_000,
            "fade_out_us": 1_500_000,
        }
    ]

    doc = {
        "schema_version": 3,
        "id": timeline_id,
        "episode": ep_num,
        "name": f"第{ep_num:02d}集·正式剪辑",
        "created_at": now_iso,
        "next_clip_number": len(clips) + 1,
        "next_audio_number": len(audio_clips) + 1,
        "latest": {
            "number": 1,
            "parent": None,
            "author": {"kind": "agent", "label": "Arena AI Local Studio"},
            "summary": f"第{ep_num:02d}集《{ep_title}》标准成片剪辑时间线（8镜动态分镜+人声旁白+情绪BGM）",
            "created_at": now_iso,
            "content": {
                "clips": clips,
                "audio_clips": audio_clips,
            },
        },
    }

    tl_path = ep_dir / f"{timeline_id}.json"
    tl_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return tl_path


def render_episode_final_cut(
    ep_num: int,
    ep_title: str,
    shot_ids: list[str],
    shot_metas: list[dict],
    shot_durs: list[float],
    shot_durs_us: list[int],
    bgm_path: Path,
    out_mp4: Path,
    cover_jpg: Path,
):
    """合成 720x1280/540x960 30fps 完整商业级竖屏漫剧成片（动态运镜+思源黑体烧录字幕+开场剧名题卡+多角色配音+BGM+音效）。"""
    total_dur = sum(shot_durs)
    total_us = sum(shot_durs_us)
    sfx_whoosh = PROJECT_DIR / "audio" / "sfx" / "whoosh.wav"
    sfx_impact = PROJECT_DIR / "audio" / "sfx" / "impact.wav"

    with tempfile.TemporaryDirectory() as tmpd:
        tmp = Path(tmpd)
        # 1. 先逐镜生成高画质无声动态视频片段（复用精确帧数，防漂移！）
        shot_silent_paths = []
        for idx, (sid, smeta, dur) in enumerate(zip(shot_ids, shot_metas, shot_durs)):
            sb_path = PROJECT_DIR / "storyboards" / f"scene_{sid}.png"
            seg_out = tmp / f"v_{idx:02d}.mp4"
            zf = zoompan_filter_for_motion(smeta["camera_motion"], smeta["mood"], FINAL_W, FINAL_H, dur, FPS)
            n_frames = max(round(dur * FPS), 2)
            vf_parts = [zf, "setsar=1", "format=yuv420p"]
            # 开场与结尾电影感淡入淡出
            if idx == 0:
                vf_parts.append("fade=t=in:st=0:d=0.30:c=black")
            if idx == len(shot_ids) - 1:
                vf_parts.append(f"fade=t=out:st={max(dur - 0.42, 0):.3f}:d=0.42:c=black")
            run_ff([
                "-loop", "1", "-framerate", str(FPS), "-i", str(sb_path),
                "-vf", ",".join(vf_parts),
                "-frames:v", str(n_frames),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p",
                str(seg_out),
            ])
            shot_silent_paths.append(seg_out)

        # 2. 无损拼接 8 段无声视频
        concat_list = tmp / "v_list.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in shot_silent_paths) + "\n", encoding="utf-8")
        concat_v = tmp / "concat_v.mp4"
        run_ff(["-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(concat_v)])

        # 3. 合成 48kHz 立体声专业混音轨（8镜人声精确按时长定位 + 情绪BGM + 关键转场/高潮音效 + 限幅）
        voice_concat_wav = tmp / "voices_concat.wav"
        v_list = tmp / "a_list.txt"
        v_list.write_text(
            "\n".join(f"file '{(PROJECT_DIR / 'audio' / f'segment_{sid}.wav').as_posix()}'" for sid in shot_ids) + "\n",
            encoding="utf-8",
        )
        # 重采样全部人声为统一 48kHz 立体声无损拼接
        norm_voice_paths = []
        for idx, sid in enumerate(shot_ids):
            nv = tmp / f"nv_{idx:02d}.wav"
            run_ff([
                "-i", str(PROJECT_DIR / "audio" / f"segment_{sid}.wav"),
                "-af", f"apad,atrim=0:{shot_durs[idx]:.3f}",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(nv),
            ])
            norm_voice_paths.append(nv)
        v_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in norm_voice_paths) + "\n", encoding="utf-8")
        run_ff(["-f", "concat", "-safe", "0", "-i", str(v_list), "-c", "copy", str(voice_concat_wav)])

        # 叠加高潮/转场音效（在第1镜前与反转高潮镜 shock/epic 起点轻点）
        extra_inputs = []
        sfx_filters = []
        a_cursor = 0.0
        sfx_idx = 2  # 0=voice, 1=bgm
        for idx, (smeta, dur) in enumerate(zip(shot_metas, shot_durs)):
            if idx == 0 and sfx_whoosh.is_file():
                extra_inputs += ["-i", str(sfx_whoosh)]
                ms = int(a_cursor * 1000)
                sfx_filters.append(f"[{sfx_idx}:a]volume=0.18,adelay={ms}|{ms}[sfx{idx}]")
                sfx_idx += 1
            elif smeta["mood"] in ("shock", "epic") and sfx_impact.is_file():
                extra_inputs += ["-i", str(sfx_impact)]
                ms = int(a_cursor * 1000)
                sfx_filters.append(f"[{sfx_idx}:a]volume=0.22,adelay={ms}|{ms}[sfx{idx}]")
                sfx_idx += 1
            a_cursor += dur

        # 构造混音滤镜：人声清晰提亮 + BGM 柔和淡入淡出垫底 + 音效 + -1 dBFS 广播限幅
        mix_inputs = ["-i", str(voice_concat_wav), "-stream_loop", "-1", "-i", str(bgm_path), *extra_inputs]
        af_lines = [
            f"[0:a]volume=1.15,apad,atrim=0:{total_dur:.3f}[v_main]",
            f"[1:a]volume={MUSIC_MIX_VOL:.3f},atrim=0:{total_dur:.3f},afade=t=in:st=0:d=0.8,afade=t=out:st={max(total_dur-1.5,0):.3f}:d=1.5[bgm_main]",
        ] + sfx_filters
        mix_labels = "[v_main][bgm_main]" + "".join(f"[sfx{i}]" for i in range(len(shot_ids)) if f"adelay={int(sum(shot_durs[:i])*1000)}" in "".join(sfx_filters))
        # 更稳妥地追踪实际生成的音效标签
        actual_sfx_labels = re.findall(r"\[sfx\d+\]", " ".join(sfx_filters))
        mix_labels = "[v_main][bgm_main]" + "".join(actual_sfx_labels)
        n_in = 2 + len(actual_sfx_labels)
        af_lines.append(
            f"{mix_labels}amix=inputs={n_in}:duration=first:dropout_transition=0:normalize=0,"
            f"alimiter=limit={MIX_LIMIT:.6f}:attack=5:release=50[aout]"
        )
        af_complex = ";".join(af_lines)
        mixed_wav = tmp / "mixed.wav"
        run_ff([*mix_inputs, "-filter_complex", af_complex, "-map", "[aout]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(mixed_wav)])

        # 4. 生成 ArcReel 同款 ASS 字幕 + 开场剧名题卡叠加，一次渲染成最终带声带字 HD MP4！
        ass_text = build_episode_ass(ep_num, ep_title, shot_metas, shot_durs_us, total_us)
        ass_file = tmp / "subs.ass"
        ass_file.write_text(ass_text, encoding="utf-8")

        title_png = tmp / "title_card.png"
        build_title_card_png(title_png, ep_num, ep_title)

        # 拷贝字体到工作目录的 fonts/ 目录，确保 libass 绝对找到思源黑体 CN Bold（ArcReel 同款机制！）
        local_fonts = tmp / "fonts"
        local_fonts.mkdir(exist_ok=True)
        shutil.copy2(FONT_FILE, local_fonts / FONT_FILE.name)

        # 叠加题卡（前2.6秒淡入淡出）+ 烧入高清中文字幕
        vf_final = (
            "[1:v]format=rgba,fade=t=in:st=0.10:d=0.35:alpha=1,fade=t=out:st=2.25:d=0.45:alpha=1[card];"
            "[0:v][card]overlay=0:0:enable='lt(t,2.8)',"
            "ass=subs.ass:fontsdir=fonts,format=yuv420p[vout]"
        )
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        cmd_final = [
            FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
            "-i", str(concat_v),
            "-loop", "1", "-framerate", str(FPS), "-i", str(title_png),
            "-i", str(mixed_wav),
            "-filter_complex", vf_final,
            "-map", "[vout]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-movflags", "+faststart",
            "-t", f"{total_dur:.3f}",
            str(out_mp4),
        ]
        res = subprocess.run(cmd_final, cwd=str(tmp), capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Final cut FFmpeg failed:\n{res.stderr[-1500:]}")

        # 5. 提取第1镜精选封面图（供网页播放器与交付展示）
        cover_jpg.parent.mkdir(parents=True, exist_ok=True)
        run_ff(["-ss", "1.4", "-i", str(out_mp4), "-frames:v", "1", "-q:v", "2", str(cover_jpg)])


def build_jianying_draft_zip(
    ep_num: int,
    ep_title: str,
    timeline_id: str,
    shot_ids: list[str],
    shot_metas: list[dict],
    shot_durs: list[float],
    shot_durs_us: list[int],
    bgm_path: Path,
    srt_path: Path,
    out_zip: Path,
    now_iso: str,
):
    """使用 pyJianYingDraft 生成标准 1080x1920 剪映专业版草稿包（含视频轨、人声音轨、BGM轨、中文字幕轨）。"""
    safe_title = re.sub(r"[^\w一-鿿]+", "_", ep_title)
    draft_name = f"ArcReel_第{ep_num:02d}集_{safe_title}"
    jy_dir = PROJECT_DIR / "drafts" / f"episode_{ep_num}"
    jy_dir.mkdir(parents=True, exist_ok=True)
    total_us = sum(shot_durs_us)
    total_sec = total_us / 1_000_000.0

    with tempfile.TemporaryDirectory() as tmpd:
        draft_root = Path(tmpd) / draft_name
        assets_dir = draft_root / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)

        # 裁切本集实际时长内的 BGM MP3（紧凑且避免携带整首56秒多余段）
        bgm_local = assets_dir / "bgm.mp3"
        run_ff(["-stream_loop", "-1", "-i", str(bgm_path), "-t", f"{total_sec:.3f}", "-c:a", "libmp3lame", "-b:a", "96k", str(bgm_local)])

        script = draft.ScriptFile(width=1080, height=1920, fps=30, maintrack_adsorb=True)
        video_track_name = "主视频轨"
        voice_track_name = "人声配音与旁白"
        bgm_track_name = "背景音乐"
        sub_track_name = "中文字幕"
        script.append_tracks([
            draft.TrackSpec(draft.TrackType.video, video_track_name),
            draft.TrackSpec(draft.TrackType.audio, voice_track_name),
            draft.TrackSpec(draft.TrackType.audio, bgm_track_name),
            draft.TrackSpec(draft.TrackType.text, sub_track_name),
        ])

        subtitle_style = draft.TextStyle(
            size=9.7,  # ArcReel lib/subtitle_style/baseline.py 1080x1920 竖屏基线 60px / 6.2
            bold=True,
            color=(1.0, 1.0, 1.0),
            align=1,
            auto_wrapping=True,
            max_line_width=0.82,
        )
        subtitle_border = draft.TextBorder(alpha=1.0, color=(0.0, 0.0, 0.0), width=0.08)
        subtitle_shadow = draft.TextShadow(alpha=0.7, color=(0.0, 0.0, 0.0), diffuse=15.0, distance=4.0, angle=-45.0)
        subtitle_clip_pos = draft.ClipSettings(transform_y=-0.75)

        cursor_us = 0
        for idx, (sid, smeta, dur, dur_us) in enumerate(zip(shot_ids, shot_metas, shot_durs, shot_durs_us)):
            v_src = PROJECT_DIR / "videos" / f"scene_{sid}.mp4"
            a_src = PROJECT_DIR / "audio" / f"segment_{sid}.wav"
            v_local = assets_dir / f"{sid}.mp4"
            a_local = assets_dir / f"{sid}.mp3"
            shutil.copy2(v_src, v_local)
            # 转换人声为紧凑高质 MP3 放入剪映草稿 assets
            run_ff(["-i", str(a_src), "-c:a", "libmp3lame", "-b:a", "64k", str(a_local)])

            tr = draft.trange(cursor_us, dur_us)
            v_seg = draft.VideoSegment(
                draft.VideoMaterial(str(v_local)),
                tr,
                source_timerange=draft.trange(0, dur_us),
                volume=1.0,
            )
            script.add_segment(v_seg, video_track_name)
            if idx < len(shot_ids) - 1:
                try:
                    if idx == 3:
                        v_seg.add_transition(draft.TransitionType.闪黑)
                    elif idx in (2, 5):
                        v_seg.add_transition(draft.TransitionType.叠化)
                except Exception:
                    pass

            a_mat = draft.AudioMaterial(str(a_local))
            a_mat.duration = max(a_mat.duration, dur_us)
            a_seg = draft.AudioSegment(a_mat, tr, source_timerange=draft.trange(0, dur_us), volume=1.0)
            script.add_segment(a_seg, voice_track_name)

            # 中文字幕片段
            utterances = smeta["utterances"]
            total_chars = sum(max(len(u["text"]), 1) for u in utterances)
            speech_us = max(dur_us - 200_000, int(dur_us * 0.88))
            sub_cur = cursor_us + 70_000
            for u in utterances:
                txt = u["text"].strip()
                u_dur = max(int(speech_us * max(len(txt), 1) / max(total_chars, 1)), 900_000)
                u_end = min(cursor_us + dur_us - 40_000, sub_cur + u_dur)
                if u_end > sub_cur + 100_000:
                    t_seg = draft.TextSegment(
                        text=txt,
                        timerange=draft.trange(sub_cur, u_end - sub_cur),
                        font=draft.FontType.SourceHanSansCN_Bold,
                        style=subtitle_style,
                        border=subtitle_border,
                        shadow=subtitle_shadow,
                        clip_settings=subtitle_clip_pos,
                    )
                    script.add_segment(t_seg, sub_track_name)
                sub_cur = u_end + 40_000

            cursor_us += dur_us

        # 添加背景音乐轨（带淡入淡出）
        bgm_mat = draft.AudioMaterial(str(bgm_local))
        bgm_mat.duration = max(bgm_mat.duration, total_us)
        bgm_seg = draft.AudioSegment(
            bgm_mat,
            draft.trange(0, total_us),
            source_timerange=draft.trange(0, total_us),
            volume=MUSIC_MIX_VOL,
        )
        bgm_seg.add_fade(800_000, 1_500_000)
        script.add_segment(bgm_seg, bgm_track_name)

        content_path = draft_root / "draft_content.json"
        script.dump(str(content_path))
        staged_prefix = str(assets_dir) + os.sep
        content_obj = json.loads(content_path.read_text(encoding="utf-8"))
        content_str = json.dumps(content_obj, ensure_ascii=False).replace(staged_prefix, "assets/")
        content_path.write_text(content_str, encoding="utf-8")

        meta_info = {
            "draft_fold_path": draft_name,
            "draft_id": f"arc-ep-{ep_num:02d}",
            "draft_name": draft_name,
            "draft_root_path": ".",
            "tm_duration": total_us,
            "tm_draft_create": int(datetime.now(timezone.utc).timestamp() * 1_000_000),
            "tm_draft_modified": int(datetime.now(timezone.utc).timestamp() * 1_000_000),
        }
        (draft_root / "draft_meta_info.json").write_text(json.dumps(meta_info, ensure_ascii=False, indent=2), encoding="utf-8")
        if srt_path.is_file():
            shutil.copy2(srt_path, draft_root / "subtitles.srt")

        arc_index = {
            "format": "arcreel-jianying-draft-v1",
            "episode": ep_num,
            "title": ep_title,
            "timeline_id": timeline_id,
            "canvas": {"width": 1080, "height": 1920, "fps": 30, "aspect_ratio": "9:16"},
            "duration_us": total_us,
            "generated_at": now_iso,
            "assets": [f"assets/{sid}.mp4" for sid in shot_ids] + [f"assets/{sid}.mp3" for sid in shot_ids] + ["assets/bgm.mp3"],
        }
        (draft_root / "arc-draft-index.json").write_text(json.dumps(arc_index, ensure_ascii=False, indent=2), encoding="utf-8")

        # 轻量镜像元数据至项目 drafts/episode_{N}/
        (jy_dir / "draft_content.json").write_text(content_str, encoding="utf-8")
        (jy_dir / "draft_meta_info.json").write_text(json.dumps(meta_info, ensure_ascii=False, indent=2), encoding="utf-8")
        (jy_dir / "arc-draft-index.json").write_text(json.dumps(arc_index, ensure_ascii=False, indent=2), encoding="utf-8")

        # 打包为可直接解压到剪映草稿目录的独立自包含 ZIP 包
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(draft_root.rglob("*")):
                if p.is_file():
                    arcname = f"{draft_name}/{p.relative_to(draft_root).as_posix()}"
                    comp = zipfile.ZIP_STORED if p.suffix.lower() in (".mp4", ".mp3") else zipfile.ZIP_DEFLATED
                    zf.write(p, arcname, compress_type=comp)


EPISODE_BGM_MAP = {
    1: "bgm-10000001",   # 压抑风暴·职场低谷
    2: "bgm-10000003",   # 王者归来·逆袭打脸
    3: "bgm-10000002",   # 暗流涌动·悬疑商战
    4: "bgm-10000003",   # 王者归来·逆袭打脸
    5: "bgm-10000003",   # 王者归来·逆袭打脸
    6: "bgm-10000003",   # 王者归来·逆袭打脸
    7: "bgm-10000002",   # 暗流涌动·悬疑商战
    8: "bgm-10000003",   # 王者归来·逆袭打脸
    9: "bgm-10000002",   # 暗流涌动·悬疑商战
    10: "bgm-10000002",  # 暗流涌动·悬疑商战
    11: "bgm-10000004",  # 微光同行·温暖治愈
    12: "bgm-10000002",  # 暗流涌动·悬疑商战
    13: "bgm-10000003",  # 王者归来·逆袭打脸
    14: "bgm-10000004",  # 微光同行·温暖治愈
    15: "bgm-10000002",  # 暗流涌动·悬疑商战
    16: "bgm-10000002",  # 暗流涌动·悬疑商战
    17: "bgm-10000004",  # 微光同行·温暖治愈
    18: "bgm-10000005",  # 登顶时刻·巅峰荣光
    19: "bgm-10000005",  # 登顶时刻·巅峰荣光
    20: "bgm-10000005",  # 登顶时刻·巅峰荣光
}


def process_episode(ep_num: int, ep_meta: dict, proj: dict, now_iso: str) -> dict:
    ep_title = ep_meta["title"]
    sys.path.insert(0, str(PROD_DIR))
    from episodes_01_10 import EPISODES_PART1
    from episodes_11_20 import EPISODES_PART2
    bgm_id = EPISODE_BGM_MAP[ep_num]
    bgm_rel = proj["bgm"][bgm_id]["file"]
    bgm_path = PROJECT_DIR / bgm_rel
    script_path = PROJECT_DIR / "scripts" / f"episode_{ep_num}.json"
    script_doc = json.loads(script_path.read_text(encoding="utf-8"))
    scenes = script_doc["scenes"]

    shot_ids = [s["scene_id"] for s in scenes]
    shot_durs = [float(s["duration_seconds"]) for s in scenes]
    shot_durs_us = [sec_to_us(d) for d in shot_durs]

    ep_src = [e for e in (EPISODES_PART1 + EPISODES_PART2) if e["episode"] == ep_num][0]
    shot_metas = ep_src["shots"]
    outline = ep_meta.get("outline", {})

    # 稳定合法的 8 位十六进制时间线 ID：tl-{sha256(ep_num)[:8]}
    tl_hex = hashlib.sha256(f"arcreel-fired-client-ep-{ep_num:02d}".encode()).hexdigest()[:8]
    timeline_id = f"tl-{tl_hex}"

    # 1. 渲染 8 段动态分镜视频 videos/scene_{id}.mp4，并回写 script generated_assets
    for idx, (sid, smeta, dur) in enumerate(zip(shot_ids, shot_metas, shot_durs)):
        sb_path = PROJECT_DIR / "storyboards" / f"scene_{sid}.png"
        wav_path = PROJECT_DIR / "audio" / f"segment_{sid}.wav"
        vid_path = PROJECT_DIR / "videos" / f"scene_{sid}.mp4"
        vid_path.parent.mkdir(parents=True, exist_ok=True)
        render_shot_video(sb_path, wav_path, vid_path, dur, smeta["camera_motion"], smeta["mood"])
        # 更新 generated_assets 指针（100% ArcReel 规范路径！）
        scenes[idx]["generated_assets"] = {
            "storyboard_image": f"storyboards/scene_{sid}.png",
            "video_clip": f"videos/scene_{sid}.mp4",
            "narration_audio": f"audio/segment_{sid}.wav",
        }
    script_doc["duration_seconds"] = round(sum(shot_durs), 3)
    script_path.write_text(json.dumps(script_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2. 写入 ArcReel v3 剪辑时间线
    total_us = sum(shot_durs_us)
    tl_path = write_arcreel_edit_timeline(ep_num, ep_title, timeline_id, shot_ids, shot_durs_us, bgm_id, total_us, now_iso)

    # 3. 渲染 HD 竖屏成片 MP4（双路径同步：output/final_cuts/ 命名清晰 + renders/episode_{N:02d}.mp4 规范路径）
    safe_title = re.sub(r'[\\/:*?"<>|]+', "", ep_title)
    out_mp4 = PROJECT_DIR / "output" / "final_cuts" / f"第{ep_num:02d}集_{safe_title}.mp4"
    cover_jpg = PROJECT_DIR / "output" / "final_cuts" / f"第{ep_num:02d}集_{safe_title}_cover.jpg"
    render_episode_final_cut(ep_num, ep_title, shot_ids, shot_metas, shot_durs, shot_durs_us, bgm_path, out_mp4, cover_jpg)

    renders_mp4 = PROJECT_DIR / "renders" / f"episode_{ep_num:02d}.mp4"
    renders_mp4.parent.mkdir(parents=True, exist_ok=True)
    if renders_mp4.exists():
        renders_mp4.unlink()
    os.link(out_mp4, renders_mp4)

    # 4. 生成剪映专业版草稿 ZIP
    jy_zip = PROJECT_DIR / "output" / "jianying_drafts" / f"第{ep_num:02d}集_{safe_title}_剪映草稿.zip"
    srt_path = PROJECT_DIR / "subtitles" / f"episode_{ep_num:02d}.srt"
    build_jianying_draft_zip(ep_num, ep_title, timeline_id, shot_ids, shot_metas, shot_durs, shot_durs_us, bgm_path, srt_path, jy_zip, now_iso)

    real_dur = probe_duration(out_mp4)
    size_mb = round(out_mp4.stat().st_size / (1024 * 1024), 2)
    jy_mb = round(jy_zip.stat().st_size / (1024 * 1024), 2)
    print(
        f"[EP {ep_num:02d}/20] 《{ep_title}》 -> {real_dur:.2f}s | 成片 {size_mb}MB | 剪映草稿 {jy_mb}MB | {timeline_id}",
        flush=True,
    )
    return {
        "episode": ep_num,
        "title": ep_title,
        "summary": outline.get("summary", ""),
        "hook": ep_meta.get("hook", ""),
        "next_episode_teaser": outline.get("next_episode_teaser", ""),
        "timeline_id": timeline_id,
        "timeline_path": tl_path.relative_to(PROJECT_DIR).as_posix(),
        "bgm_id": bgm_id,
        "bgm_name": proj["bgm"][bgm_id]["name"],
        "duration_seconds": round(real_dur, 3),
        "size_mb": size_mb,
        "final_cut_path": out_mp4.relative_to(PROJECT_DIR).as_posix(),
        "render_path": renders_mp4.relative_to(PROJECT_DIR).as_posix(),
        "cover_path": cover_jpg.relative_to(PROJECT_DIR).as_posix(),
        "jianying_draft_zip": jy_zip.relative_to(PROJECT_DIR).as_posix(),
        "subtitle_srt": f"subtitles/episode_{ep_num:02d}.srt",
        "subtitle_ass": f"subtitles/episode_{ep_num:02d}.ass",
        "script_json": f"scripts/episode_{ep_num}.json",
        "source_txt": f"source/episode_{ep_num}.txt",
        "shots_count": len(shot_ids),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--episodes", type=str, default="1-20", help="例如 '1' 或 '1-20'")
    parser.add_argument("--workers", type=int, default=2, help="并行工作进程数")
    args = parser.parse_args()

    if "-" in args.episodes:
        a, b = map(int, args.episodes.split("-"))
        target_eps = set(range(a, b + 1))
    else:
        target_eps = {int(x) for x in args.episodes.split(",")}

    proj_path = PROJECT_DIR / "project.json"
    proj = json.loads(proj_path.read_text(encoding="utf-8"))
    now_iso = datetime.now(timezone.utc).isoformat()
    manifest_path = PROJECT_DIR / "output" / "episode_manifest.json"
    existing = {}
    if manifest_path.is_file():
        try:
            for item in json.loads(manifest_path.read_text(encoding="utf-8")).get("episodes", []):
                existing[item["episode"]] = item
        except Exception:
            pass

    todo = [ep_meta for ep_meta in proj["episodes"] if ep_meta["episode"] in target_eps]
    if args.workers > 1 and len(todo) > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(process_episode, em["episode"], em, proj, now_iso): em["episode"] for em in todo}
            for f in as_completed(futs):
                rec = f.result()
                existing[rec["episode"]] = rec
    else:
        for ep_meta in todo:
            rec = process_episode(ep_meta["episode"], ep_meta, proj, now_iso)
            existing[rec["episode"]] = rec

    episodes_list = [existing[k] for k in sorted(existing)]
    manifest = {
        "project_title": proj["title"],
        "schema_version": proj["schema_version"],
        "aspect_ratio": proj["aspect_ratio"],
        "resolution": f"{FINAL_W}x{FINAL_H}",
        "fps": FPS,
        "generated_at": now_iso,
        "completed_episodes": len(episodes_list),
        "total_duration_seconds": round(sum(e["duration_seconds"] for e in episodes_list), 2),
        "episodes": episodes_list,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Manifest updated: {len(episodes_list)}/20 episodes, total {manifest['total_duration_seconds']}s")


if __name__ == "__main__":
    main()
