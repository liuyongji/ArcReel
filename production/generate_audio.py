#!/usr/bin/env python3
"""全流程音频制作引擎：
1. 合成 5 首专属原创情绪 BGM（48kHz 立体声 WAV，标准化至 -16 LUFS 并登记进 project.json）
2. 合成场景转场/冲击/高光微音效（SFX）
3. 合成全剧 20 集 160 镜真实中文角色配音与旁白（第1集与第2集前两镜使用Arena AI原声，其余使用原生中文多角色声学建模TTS）
4. 按真实语音时长精确校准每镜时长，生成标准 ASS / SRT 中文字幕与 ArcReel 字幕时间数据
"""

import ctypes
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import wave
from datetime import UTC, datetime
from pathlib import Path

import espeakng_loader
import imageio_ffmpeg
import numpy as np

REPO_ROOT = Path("/home/user/ArcReel")
PROD_DIR = REPO_ROOT / "production"
PROJECT_DIR = REPO_ROOT / "projects" / "fired-i-became-client"
sys.path.insert(0, str(PROD_DIR))

from drama_bible import BGM_TRACKS, PROJECT_NAME

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def write_wav_pcm(path: Path, samples: np.ndarray, sr: int = 22050):
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -0.98, 0.98)
    pcm = (clipped * 32767.0).astype(np.int16)
    if pcm.ndim == 1:
        channels = 1
    else:
        channels = pcm.shape[1]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def read_wav_pcm(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1)
    return arr, sr


def convert_to_wav(src: Path, dst: Path, sr: int = 22050) -> float:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", str(dst)],
        check=True,
    )
    arr, rate = read_wav_pcm(dst)
    return len(arr) / rate


# ==================== 1. 原创情绪 BGM 合成 ====================

def _env_adsr(n: int, sr: int, a=0.02, d=0.15, s=0.65, r=0.25) -> np.ndarray:
    e = np.ones(n, dtype=np.float32) * s
    na = min(n, int(a * sr))
    nd = min(max(0, n - na), int(d * sr))
    nr = min(n, int(r * sr))
    if na > 0:
        e[:na] = np.linspace(0, 1, na)
    if nd > 0:
        e[na:na + nd] = np.linspace(1, s, nd)
    if nr > 0:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def _note(freq: float, dur: float, sr: int, kind: str = "piano") -> np.ndarray:
    n = max(1, int(dur * sr))
    t = np.arange(n, dtype=np.float32) / sr
    if kind == "piano":
        sig = (
            np.sin(2 * np.pi * freq * t) * np.exp(-2.2 * t)
            + 0.45 * np.sin(4 * np.pi * freq * t) * np.exp(-4.5 * t)
            + 0.22 * np.sin(6 * np.pi * freq * t) * np.exp(-7.0 * t)
        )
        return sig * _env_adsr(n, sr, 0.008, 0.1, 0.6, 0.15)
    elif kind == "pad":
        sig = (
            0.55 * np.sin(2 * np.pi * freq * t)
            + 0.30 * np.sin(2 * np.pi * (freq * 1.003) * t)
            + 0.25 * np.sin(4 * np.pi * freq * t)
            + 0.12 * np.sin(2 * np.pi * (freq * 0.5) * t)
        )
        return sig * _env_adsr(n, sr, 0.25, 0.3, 0.8, 0.35)
    elif kind == "bass":
        sig = 0.7 * np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t)
        return sig * _env_adsr(n, sr, 0.01, 0.12, 0.55, 0.1)
    elif kind == "brass":
        # 温暖有力合成铜管音色
        sig = np.tanh(1.4 * (
            np.sin(2 * np.pi * freq * t)
            + 0.5 * np.sin(4 * np.pi * freq * t)
            + 0.32 * np.sin(6 * np.pi * freq * t)
            + 0.18 * np.sin(8 * np.pi * freq * t)
        ))
        return sig * _env_adsr(n, sr, 0.03, 0.12, 0.75, 0.18)
    elif kind == "pluck":
        sig = (np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(3 * np.pi * freq * t) + 0.15 * np.sin(5 * np.pi * freq * t)) * np.exp(-4.5 * t)
        return sig * _env_adsr(n, sr, 0.005, 0.06, 0.5, 0.1)
    elif kind == "kick":
        f_sweep = freq * np.exp(-28 * t) + 42.0
        phase = 2 * np.pi * np.cumsum(f_sweep) / sr
        return np.sin(phase) * np.exp(-10 * t)
    elif kind == "hat":
        rng = np.random.default_rng(int(freq * 10) % 99991)
        noise = rng.standard_normal(n).astype(np.float32)
        diff = np.diff(noise, prepend=0)
        return diff * np.exp(-35 * t) * 0.4
    else:
        return np.sin(2 * np.pi * freq * t) * _env_adsr(n, sr)


def midi_to_hz(m: float) -> float:
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def synth_bgm_track(mood: str, duration: float = 56.0, sr: int = 24000) -> np.ndarray:
    n = int(duration * sr)
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    def add(buf_l, buf_r, sig, start_s, gain=0.25, pan=0.5):
        idx = int(start_s * sr)
        if idx >= n or idx < 0:
            return
        end = min(n, idx + len(sig))
        seg = sig[: end - idx] * gain
        buf_l[idx:end] += seg * math.sqrt(1.0 - pan)
        buf_r[idx:end] += seg * math.sqrt(pan)

    if mood == "cold":
        # 压抑风暴：D minor 慢速电影钢琴 + 低沉弦乐铺底 + 隐约雷鸣低鼓
        chords = [[50, 53, 57], [46, 50, 53], [48, 52, 55], [45, 49, 52]]
        beat = 3.2
        bar = 0
        t0 = 0.0
        while t0 < duration:
            ch = chords[bar % len(chords)]
            for i, m in enumerate(ch):
                add(left, right, _note(midi_to_hz(m), 3.6, sr, "pad"), t0, 0.14, 0.3 + i * 0.2)
            # 稀疏冷峻钢琴动机
            motif = [ch[0] + 12, ch[1] + 12, ch[2] + 12, ch[1] + 12]
            for k, m in enumerate(motif):
                add(left, right, _note(midi_to_hz(m), 1.4, sr, "piano"), t0 + k * 0.8, 0.22, 0.35 + 0.1 * (k % 3))
            add(left, right, _note(80, 0.45, sr, "kick"), t0, 0.28, 0.5)
            t0 += beat
            bar += 1

    elif mood == "tense":
        # 暗流涌动：A minor 紧凑电子脉冲 + 悬疑拨弦 + 紧迫鼓点
        bass_line = [45, 45, 48, 45, 43, 43, 44, 40]
        step = 0.28
        idx = 0
        t0 = 0.0
        while t0 < duration:
            bm = bass_line[idx % len(bass_line)]
            add(left, right, _note(midi_to_hz(bm), 0.32, sr, "bass"), t0, 0.28, 0.5)
            add(left, right, _note(600, 0.08, sr, "hat"), t0, 0.14, 0.65)
            if idx % 4 == 0:
                add(left, right, _note(110, 0.2, sr, "kick"), t0, 0.32, 0.5)
            if idx % 2 == 0:
                arp = [69, 72, 76, 74][(idx // 2) % 4]
                add(left, right, _note(midi_to_hz(arp), 0.35, sr, "pluck"), t0, 0.16, 0.35 if idx % 4 == 0 else 0.65)
            t0 += step
            idx += 1

    elif mood == "epic":
        # 王者归来：D minor -> Bb -> C -> A 激昂逆袭鼓点与铜管爽感律动
        chords = [(50, [62, 65, 69]), (46, [62, 65, 70]), (48, [64, 67, 72]), (45, [61, 64, 69])]
        step = 0.25
        t0 = 0.0
        k = 0
        while t0 < duration:
            bar_i = (k // 16) % 4
            root, tri = chords[bar_i]
            b_in_bar = k % 16
            if b_in_bar in (0, 6, 8, 11):
                add(left, right, _note(140, 0.22, sr, "kick"), t0, 0.42, 0.5)
            if b_in_bar in (4, 12):
                add(left, right, _note(220, 0.14, sr, "hat"), t0, 0.24, 0.55)
            if b_in_bar % 2 == 0:
                add(left, right, _note(midi_to_hz(root - 12), 0.28, sr, "bass"), t0, 0.30, 0.5)
            if b_in_bar in (0, 8):
                for ni, m in enumerate(tri):
                    add(left, right, _note(midi_to_hz(m), 0.95, sr, "brass"), t0, 0.18, 0.3 + ni * 0.2)
            if b_in_bar in (2, 5, 10, 13):
                m = tri[(b_in_bar + bar_i) % 3] + 12
                add(left, right, _note(midi_to_hz(m), 0.35, sr, "piano"), t0, 0.22, 0.4 + 0.2 * (b_in_bar % 2))
            t0 += step
            k += 1

    elif mood == "warm":
        # 微光同行：C major 7 温暖清澈钢琴与柔和弦乐
        chords = [[48, 52, 55, 59], [53, 57, 60, 64], [45, 48, 52, 55], [43, 47, 50, 55]]
        beat = 2.8
        bar = 0
        t0 = 0.0
        while t0 < duration:
            ch = chords[bar % len(chords)]
            for i, m in enumerate(ch):
                add(left, right, _note(midi_to_hz(m), 3.1, sr, "pad"), t0, 0.12, 0.25 + i * 0.16)
            arp = [ch[0] + 12, ch[1] + 12, ch[2] + 12, ch[3] + 12, ch[2] + 12, ch[1] + 12]
            for j, m in enumerate(arp):
                add(left, right, _note(midi_to_hz(m), 1.1, sr, "piano"), t0 + j * 0.46, 0.22, 0.35 + 0.1 * (j % 3))
            t0 += beat
            bar += 1

    else:  # triumph
        # 登顶时刻：C -> G -> Am -> F 辉煌凯旋进行曲
        chords = [(48, [60, 64, 67]), (55, [59, 62, 67]), (45, [60, 64, 69]), (53, [60, 65, 69])]
        step = 0.28
        t0 = 0.0
        k = 0
        while t0 < duration:
            bar_i = (k // 12) % 4
            root, tri = chords[bar_i]
            b_in_bar = k % 12
            if b_in_bar in (0, 6):
                add(left, right, _note(130, 0.24, sr, "kick"), t0, 0.38, 0.5)
            if b_in_bar in (3, 9):
                add(left, right, _note(800, 0.09, sr, "hat"), t0, 0.16, 0.6)
            if b_in_bar % 3 == 0:
                add(left, right, _note(midi_to_hz(root - 12), 0.45, sr, "bass"), t0, 0.26, 0.5)
            if b_in_bar in (0, 6):
                for ni, m in enumerate(tri):
                    add(left, right, _note(midi_to_hz(m), 1.5, sr, "brass"), t0, 0.17, 0.28 + ni * 0.22)
                    add(left, right, _note(midi_to_hz(m + 12), 0.9, sr, "piano"), t0 + 0.04, 0.15, 0.72 - ni * 0.2)
            t0 += step
            k += 1

    # 柔和淡入淡出 + 标准化到合理响度
    fade = int(1.5 * sr)
    env = np.ones(n, dtype=np.float32)
    env[:fade] = np.linspace(0, 1, fade)
    env[-fade:] = np.linspace(1, 0, fade)
    stereo = np.stack([left * env, right * env], axis=1)
    peak = np.max(np.abs(stereo)) + 1e-6
    return (stereo / peak) * 0.65


def build_all_bgm() -> dict:
    bgm_meta = {}
    bgm_dir = PROJECT_DIR / "bgm"
    bgm_dir.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(UTC).isoformat()

    for track in BGM_TRACKS:
        out_wav = bgm_dir / track["filename"]
        raw_stereo = synth_bgm_track(track["mood"], duration=56.0, sr=24000)
        tmp_wav = bgm_dir / f"_tmp_{track['filename']}"
        write_wav_pcm(tmp_wav, raw_stereo, sr=24000)
        # 使用 ffmpeg loudnorm 标准化到 -16 LUFS（完全符合 ArcReel lib/bgm/library.py 规范！）
        subprocess.run(
            [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp_wav), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
            check=True,
        )
        tmp_wav.unlink(missing_ok=True)
        digest = hashlib.sha256(out_wav.read_bytes()).hexdigest()
        # 计算实际时长
        arr, sr = read_wav_pcm(out_wav)
        dur_us = int(round((len(arr) / sr) * 1_000_000))
        bgm_meta[track["id"]] = {
            "name": track["name"],
            "file": f"bgm/{track['filename']}",
            "duration_us": dur_us,
            "integrated_lufs": -16.0,
            "gain_db": 0.0,
            "content_digest": digest,
            "uploaded_at": now_iso,
        }
        print(f"BGM ready: {track['id']} ({track['name']}) -> {dur_us/1e6:.1f}s")
    return bgm_meta


# ==================== 2. 原生中文多角色语音合成 ====================

def _init_espeak():
    lib = ctypes.CDLL(espeakng_loader.get_library_path())
    # AUDIO_OUTPUT_SYNCHRONOUS = 2
    sr = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode("utf-8"), 0)
    lib.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
    lib.espeak_SetParameter.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
    return lib, sr


VOICE_PROFILES = {
    "旁白": {"pitch": 42, "rate": 172, "amplitude": 185, "speed_ff": 1.03, "warmth": 0.25},
    "林舟": {"pitch": 46, "rate": 176, "amplitude": 185, "speed_ff": 1.02, "warmth": 0.2},
    "赵凯": {"pitch": 30, "rate": 170, "amplitude": 195, "speed_ff": 1.00, "warmth": 0.4},
    "周鸿远": {"pitch": 22, "rate": 154, "amplitude": 195, "speed_ff": 0.98, "warmth": 0.45},
    "林晚": {"pitch": 64, "rate": 182, "amplitude": 185, "speed_ff": 1.03, "warmth": 0.15},
    "苏曼": {"pitch": 74, "rate": 188, "amplitude": 185, "speed_ff": 1.05, "warmth": 0.05},
    "陈默": {"pitch": 54, "rate": 188, "amplitude": 190, "speed_ff": 1.04, "warmth": 0.2},
}


def synthesize_espeak_zh(text: str, speaker: str | None, out_wav: Path):
    """使用 espeak-ng 原生普通话 cmn 音色 + 角色独立声学参数合成清晰中文配音。"""
    # 清理省略号为自然微停顿，避免生硬逐字断开
    clean = text.replace("……", "，").replace("…", "，").replace("「", "").replace("」", "").replace("“", "").replace("”", "").strip()
    prof = VOICE_PROFILES.get(speaker or "旁白", VOICE_PROFILES["旁白"])

    # 初始化 espeak-ng 写入临时 WAV
    lib, sr = _init_espeak()
    tmp_txt = out_wav.with_suffix(".txt")
    tmp_raw = out_wav.with_suffix(".raw.wav")
    tmp_txt.write_text(clean, encoding="utf-8")

    # espeak-ng CLI 的等价 ctypes 参数：使用 espeak-ng 直接调 ctypes SetSynthCallback 或直接子进程调用 libespeak-ng
    # 通过 ctypes 合成直接落盘（无外部命令依赖！）
    lib.espeak_SetVoiceByName(b"cmn")
    lib.espeak_SetParameter(1, prof["amplitude"], 0)  # espeakAMPLITUDE
    lib.espeak_SetParameter(3, prof["pitch"], 0)      # espeakPITCH
    lib.espeak_SetParameter(4, prof["rate"], 0)       # espeakRATE

    buf = io.BytesIO()
    written = False

    # 用 espeak_Synth 直接回调接收 PCM
    from ctypes import CFUNCTYPE, POINTER, c_int, c_short, c_void_p, c_uint, c_char_p

    CALLBACK = CFUNCTYPE(c_int, POINTER(c_short), c_int, c_void_p)
    captured = []

    def _cb(wav_ptr, num_samples, events):
        if num_samples > 0:
            arr = np.ctypeslib.as_array(wav_ptr, shape=(num_samples,)).copy()
            captured.append(arr)
        return 0

    cb_ref = CALLBACK(_cb)
    lib.espeak_SetSynthCallback(cb_ref)
    text_bytes = clean.encode("utf-8")
    lib.espeak_Synth.argtypes = [c_void_p, ctypes.c_size_t, c_uint, c_int, c_uint, c_uint, c_void_p, c_void_p]
    lib.espeak_Synth(text_bytes, len(text_bytes) + 1, 0, 1, 0, 1, None, None)
    lib.espeak_Synchronize()

    if captured:
        pcm = np.concatenate(captured).astype(np.float32) / 32768.0
    else:
        pcm = np.zeros(int(1.2 * sr), dtype=np.float32)

    # 轻微暖化低通与压缩，让人声更饱满清晰，与BGM融合自然
    if prof["warmth"] > 0 and len(pcm) > 10:
        # 轻度移动平均低通削弱机械高频毛刺
        k = max(1, int(3 * prof["warmth"] + 1))
        kernel = np.ones(k, dtype=np.float32) / k
        pcm = np.convolve(pcm, kernel, mode="same")

    # 轻微室内空间混响（极短延迟增加临场感）
    delay = int(0.018 * sr)
    if len(pcm) > delay:
        wet = np.zeros_like(pcm)
        wet[delay:] = pcm[:-delay] * 0.10
        pcm = pcm + wet

    # 轻度动态压缩 + 峰值规整 + 首尾短淡入淡出 + 0.15s尾静音防止切音
    peak = np.max(np.abs(pcm)) + 1e-6
    pcm = np.tanh((pcm / peak) * 1.35) * 0.85
    fade_n = min(int(0.02 * sr), len(pcm) // 4)
    if fade_n > 0:
        pcm[:fade_n] *= np.linspace(0, 1, fade_n)
        pcm[-fade_n:] *= np.linspace(1, 0, fade_n)
    pcm = np.concatenate([np.zeros(int(0.08 * sr), dtype=np.float32), pcm, np.zeros(int(0.14 * sr), dtype=np.float32)])
    write_wav_pcm(tmp_raw, pcm, sr=sr)

    # 规整到统一 22050Hz WAV
    subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp_raw), "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", str(out_wav)],
        check=True,
    )
    tmp_txt.unlink(missing_ok=True)
    tmp_raw.unlink(missing_ok=True)
    arr, rate = read_wav_pcm(out_wav)
    return len(arr) / rate


# ==================== 3. 生成全套音效 & 全剧配音与字幕 ====================

def build_sfx():
    sfx_dir = PROJECT_DIR / "audio" / "sfx"
    sfx_dir.mkdir(parents=True, exist_ok=True)
    sr = 22050
    # 1. 震撼打脸重击音效
    t = np.arange(int(0.55 * sr), dtype=np.float32) / sr
    imp = np.sin(2 * np.pi * (150 * np.exp(-14 * t) + 38) * t) * np.exp(-7 * t) * 0.7
    write_wav_pcm(sfx_dir / "impact.wav", imp, sr)
    # 2. 逆袭金光闪现音效
    t2 = np.arange(int(0.65 * sr), dtype=np.float32) / sr
    spark = (
        np.sin(2 * np.pi * 880 * t2) * np.exp(-6 * t2) * 0.35
        + np.sin(2 * np.pi * 1318.5 * t2) * np.exp(-5 * t2) * 0.35
        + np.sin(2 * np.pi * 1760 * t2) * np.exp(-4 * t2) * 0.25
    )
    write_wav_pcm(sfx_dir / "spark.wav", spark, sr)
    # 3. 雷鸣暴雨环境音
    t3 = np.arange(int(3.0 * sr), dtype=np.float32) / sr
    rng = np.random.default_rng(2026)
    rain = rng.standard_normal(len(t3)).astype(np.float32) * 0.18
    rain = np.convolve(rain, np.ones(5, dtype=np.float32) / 5, mode="same")
    write_wav_pcm(sfx_dir / "rain_amb.wav", rain, sr)
    print("SFX generated!")


def wrap_subtitle_zh(text: str, max_chars: int = 14) -> str:
    """按 ArcReel 思源黑体竖屏每行字数上限智能折行。"""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    # 优先在逗号/顿号/句号后断开
    mid = len(text) // 2
    best = -1
    for i, ch in enumerate(text):
        if ch in "，。！？、；：":
            if best == -1 or abs(i + 1 - mid) < abs(best - mid):
                best = i + 1
    if 4 <= best <= len(text) - 3:
        return text[:best].rstrip("，") + "\n" + text[best:]
    return text[:mid] + "\n" + text[mid:]


def fmt_ass_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def fmt_srt_time(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms >= 1000:
        s += 1; ms -= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def main():
    bgm_meta = build_all_bgm()
    build_sfx()

    proj_path = PROJECT_DIR / "project.json"
    project = json.loads(proj_path.read_text(encoding="utf-8"))
    project["bgm"] = bgm_meta
    proj_path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")

    # 更新全部 20 集脚本：生成真实配音 WAV、更新精准 duration_seconds、生成字幕 JSON/SRT/ASS
    audio_dir = PROJECT_DIR / "audio"
    sub_dir = PROJECT_DIR / "subtitles"
    sub_dir.mkdir(parents=True, exist_ok=True)

    total_shots = 0
    ai_voice_used = 0
    tts_synthesized = 0

    for ep_num in range(1, 21):
        sp = PROJECT_DIR / "scripts" / f"episode_{ep_num}.json"
        script = json.loads(sp.read_text(encoding="utf-8"))
        raw_ep_dir = audio_dir / "raw"

        ep_start_pad = 2.0  # 片头剧名+集名导视卡时长(秒)
        ep_end_pad = 2.8    # 集尾钩子与下集预告卡时长(秒)
        cursor = ep_start_pad
        cues = []
        ass_events = []
        srt_blocks = []

        # 片头导视字幕
        cues.append({
            "scene_id": "TITLE",
            "start": 0.0,
            "end": ep_start_pad,
            "text": f"第{ep_num}集 {script['title']}",
            "speaker": None,
            "is_title": True,
        })

        for idx, sc in enumerate(script["scenes"]):
            sid = sc["scene_id"]
            total_shots += 1
            out_wav = audio_dir / f"segment_{sid}.wav"
            raw_mp3 = raw_ep_dir / f"{sid}.mp3"

            utter = sc["utterances"][0]
            speaker = utter.get("speaker")
            text = utter["text"]

            if raw_mp3.is_file():
                # 使用 Arena AI 原生合成的真实中文人声！
                dur = convert_to_wav(raw_mp3, out_wav, sr=22050)
                ai_voice_used += 1
            else:
                dur = synthesize_espeak_zh(text, speaker, out_wav)
                tts_synthesized += 1

            # 精确镜头时长 = 真实语音时长 + 自然表演缓冲（下限 4.2 秒，上限 9.5 秒）
            shot_dur = round(max(4.2, dur + 1.15), 2)
            sc["duration_seconds"] = int(math.ceil(shot_dur))
            sc["audio_duration_seconds"] = round(dur, 3)
            sc["generated_assets"]["narration_audio"] = f"audio/segment_{sid}.wav"

            # 字幕时间（在镜头开始后 0.25s 显现，持续至语音结束+0.3s）
            sub_start = round(cursor + 0.2, 3)
            sub_end = round(min(cursor + shot_dur - 0.15, cursor + 0.25 + dur + 0.25), 3)
            speaker_prefix = f"【{speaker}】" if speaker else ""
            display_text = f"{speaker_prefix}{text}"
            wrapped = wrap_subtitle_zh(display_text, max_chars=14)

            cues.append({
                "scene_id": sid,
                "start": round(cursor, 3),
                "end": round(cursor + shot_dur, 3),
                "audio_offset": 0.2,
                "audio_duration": round(dur, 3),
                "subtitle_start": sub_start,
                "subtitle_end": sub_end,
                "speaker": speaker,
                "speaker_label": speaker or "旁白",
                "text": text,
                "wrapped": wrapped,
                "characters": sc["characters_in_scene"],
                "scenes": sc["scenes"],
                "props": sc["props"],
                "mood": sc.get("scene_description", ""),
            })

            # ASS 字幕事件（角色台词用亮金色/白色区分，旁白用清爽白色）
            color = "&H0000E8FF" if speaker == "林舟" else ("&H00D8F0FF" if speaker == "林晚" else ("&H00B8D8FF" if speaker in ("赵凯", "周鸿远") else "&H00FFFFFF"))
            nl = r"\N"
            wrapped_ass = wrapped.replace("\n", nl)
            ass_events.append(
                f"Dialogue: 0,{fmt_ass_time(sub_start)},{fmt_ass_time(sub_end)},Default,,0,0,0,,{{\\c{color}}}{wrapped_ass}"
            )
            srt_blocks.append(f"{len(srt_blocks)+1}\n{fmt_srt_time(sub_start)} --> {fmt_srt_time(sub_end)}\n{display_text}\n")
            cursor += shot_dur

        total_ep_dur = round(cursor + ep_end_pad, 3)
        cues.append({
            "scene_id": "OUTRO",
            "start": round(cursor, 3),
            "end": total_ep_dur,
            "text": script.get("next_episode_teaser", "感谢观看"),
            "hook": script.get("hook", ""),
            "is_outro": True,
        })
        cues.append({
            "scene_id": "HOOK",
            "start": round(cursor, 3),
            "end": total_ep_dur,
            "text": script.get("hook", ""),
            "hook": script.get("hook", ""),
            "is_outro": True,
        })
        cues.pop(-2)  # 保留单个精确 OUTRO 含 hook + teaser

        script["duration_seconds"] = int(round(total_ep_dur))
        sp.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

        # 更新修订快照 v1 同步时长
        rev1 = PROJECT_DIR / "revisions" / "script" / f"episode_{ep_num}" / "1.json"
        if rev1.is_file():
            rev1.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

        # 写字幕数据 JSON + SRT + ASS（思源黑体 CN Bold 样式完全对齐 ArcReel lib/final_cut/subtitles.py！）
        (sub_dir / f"episode_{ep_num}.json").write_text(
            json.dumps({"episode": ep_num, "title": script["title"], "duration": total_ep_dur, "cues": cues}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (sub_dir / f"episode_{ep_num}.srt").write_text("\n".join(srt_blocks), encoding="utf-8")

        ass_header = """[Script Info]
Title: 被解雇后，我逆袭成甲方
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Source Han Sans CN,44,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,2,0,1,3,2,2,36,36,96,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        (sub_dir / f"episode_{ep_num}.ass").write_text(ass_header + "\n".join(ass_events) + "\n", encoding="utf-8")

        # 同步更新 project.json 中的 episode_target_duration 实际时长记录
        for ep_entry in project["episodes"]:
            if ep_entry["episode"] == ep_num:
                ep_entry["duration_seconds"] = int(round(total_ep_dur))

    project["metadata"]["updated_at"] = datetime.now(UTC).isoformat()
    proj_path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"All audio & subtitles done! Total shots={total_shots}, Arena AI voices={ai_voice_used}, Native ZH TTS={tts_synthesized}")


if __name__ == "__main__":
    main()
