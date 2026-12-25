#!/usr/bin/env python3
"""全剧 20 集 160 镜商业 2D 国漫分镜图合成引擎。

为每个分镜 (E1S1 .. E20S8) 合成独一无二、角色视觉高度一致、构图考究、光影与情绪特效饱满的竖屏 9:16 高清分镜图。
"""

import json
import math
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

REPO_ROOT = Path("/home/user/ArcReel")
PROD_DIR = REPO_ROOT / "production"
PROJECT_DIR = REPO_ROOT / "projects" / "fired-i-became-client"
SPRITE_DIR = PROD_DIR / "sprites"
FONT_PATH = REPO_ROOT / "lib" / "subtitle_style" / "fonts" / "SourceHanSansCN-Bold.otf"

W, H = 540, 960  # 9:16 高清竖屏（兼顾极高清晰度与160张体积轻量化）

CHAR_KEY_MAP = {
    "林舟": "林舟",
    "林舟/甲方高定": "林舟_甲方高定",
    "林舟/休闲西装": "林舟_休闲西装",
    "赵凯": "赵凯",
    "苏曼": "苏曼",
    "林晚": "林晚",
    "陈默": "陈默",
    "周鸿远": "周鸿远",
}

SCENE_FALLBACK = "鼎盛顶楼办公室"

# 漫画风高能情绪拟声/爆点贴字（仅少量高能镜头使用，画龙点睛）
FX_BADGES = {
    "E1S4": "当场解雇！",
    "E1S8": "逆袭开始！",
    "E2S5": "王者归来",
    "E4S4": "全场起立！",
    "E4S7": "身份曝光！",
    "E5S5": "铁证如山！",
    "E5S8": "永久拉黑！",
    "E8S4": "反杀解雇！",
    "E8S6": "爽！现世报",
    "E11S4": "最强甲方",
    "E13S5": "接管大屏！",
    "E13S6": "当场社死！",
    "E15S4": "直线涨停！",
    "E16S4": "收网时刻！",
    "E16S5": "恶有恶报！",
    "E19S3": "十亿基金！",
    "E20S6": "全剧高燃！",
}


class AssetCache:
    def __init__(self):
        self.scenes: dict[str, Image.Image] = {}
        self.props: dict[str, Image.Image] = {}
        self.char_full: dict[str, Image.Image] = {}
        self.char_bust: dict[str, Image.Image] = {}
        self.fonts: dict[int, ImageFont.FreeTypeFont] = {}

    def font(self, size: int) -> ImageFont.FreeTypeFont:
        if size not in self.fonts:
            self.fonts[size] = ImageFont.truetype(str(FONT_PATH), size)
        return self.fonts[size]

    def get_scene(self, name: str) -> Image.Image:
        if name not in self.scenes:
            p = PROJECT_DIR / "scenes" / f"{name}.png"
            if not p.is_file():
                p = PROJECT_DIR / "scenes" / f"{SCENE_FALLBACK}.png"
            im = Image.open(p).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
            self.scenes[name] = im
        return self.scenes[name]

    def get_prop(self, name: str) -> Image.Image:
        if name not in self.props:
            p = PROJECT_DIR / "props" / f"{name}.png"
            if not p.is_file():
                return None
            im = Image.open(p).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
            self.props[name] = im
        return self.props[name]

    def get_char(self, name: str, bust: bool = False) -> Image.Image | None:
        key = CHAR_KEY_MAP.get(name, name)
        store = self.char_bust if bust else self.char_full
        if key not in store:
            p = SPRITE_DIR / f"{key}_{'bust' if bust else 'full'}.png"
            if not p.is_file():
                return None
            store[key] = Image.open(p).convert("RGBA")
        return store[key]


def grade_scene(img: Image.Image, mood: str, shot_type: str, ep_num: int, shot_idx: int) -> Image.Image:
    """按情绪与景别对场景底图施加电影感调色、景深虚化与微妙机位裁切。"""
    im = img.copy()
    # 微妙机位偏移/缩放（模拟真实多机位拍摄）
    rng = random.Random(ep_num * 100 + shot_idx)
    zoom = 1.04 + rng.uniform(0.0, 0.06)
    if shot_type in ("closeup", "extreme_closeup"):
        im = im.filter(ImageFilter.GaussianBlur(radius=5))
        zoom = 1.12
    elif shot_type == "prop_insert":
        im = im.filter(ImageFilter.GaussianBlur(radius=8))
        zoom = 1.08
    elif shot_type == "wide":
        im = im.filter(ImageFilter.GaussianBlur(radius=0.5))

    nw, nh = int(W * zoom), int(H * zoom)
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = (nw - W) // 2 + rng.randint(-12, 12)
    oy = (nh - H) // 2 + rng.randint(-18, 18)
    ox = max(0, min(nw - W, ox))
    oy = max(0, min(nh - H, oy))
    im = im.crop((ox, oy, ox + W, oy + H)).convert("RGBA")

    # 电影色彩分级
    arr = np.array(im, dtype=np.float32)
    if mood == "cold":
        # 冷灰蓝压抑职场感
        arr[..., 0] *= 0.80; arr[..., 1] *= 0.88; arr[..., 2] *= 1.06
        arr[..., :3] = arr[..., :3] * 0.86 + np.array([12, 22, 42], dtype=np.float32) * 0.14
    elif mood == "rain":
        # 暴雨深蓝霓虹
        arr[..., 0] *= 0.74; arr[..., 1] *= 0.84; arr[..., 2] *= 1.12
        arr *= 0.84
    elif mood == "tense":
        # 紧张冷峻微红压迫
        arr[..., 0] *= 1.04; arr[..., 1] *= 0.86; arr[..., 2] *= 0.92
        arr *= 0.90
    elif mood == "shock":
        # 高对比戏剧反转
        arr = np.clip((arr - 128) * 1.18 + 128, 0, 255)
        arr[..., 0] *= 1.06; arr[..., 2] *= 0.98
    elif mood in ("epic", "triumph"):
        # 逆袭金橙高光辉煌！
        arr[..., 0] = np.clip(arr[..., 0] * 1.12 + 18, 0, 255)
        arr[..., 1] = np.clip(arr[..., 1] * 1.04 + 10, 0, 255)
        arr[..., 2] *= 0.90
    elif mood == "warm":
        # 温暖治愈阳光
        arr[..., 0] = np.clip(arr[..., 0] * 1.07 + 14, 0, 255)
        arr[..., 1] = np.clip(arr[..., 1] * 1.04 + 8, 0, 255)
        arr[..., 2] *= 0.95
    elif mood == "dark":
        # 阴谋暗涌低光
        arr[..., 0] *= 0.68; arr[..., 1] *= 0.74; arr[..., 2] *= 0.92
        arr *= 0.78
    else:
        arr[..., 0] *= 0.95; arr[..., 1] *= 0.96; arr[..., 2] *= 1.02

    # 四周电影暗角
    yy = np.linspace(-1, 1, H)[:, None]
    xx = np.linspace(-1, 1, W)[None, :]
    vig = np.clip(1.0 - 0.28 * (xx ** 2 + yy ** 2), 0.42, 1.0)
    arr *= vig[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGBA")


def apply_rim_tint(sprite: Image.Image, mood: str) -> Image.Image:
    """给角色叠加轻微环境光融合与情绪背光，消除贴图生硬感。"""
    arr = np.array(sprite, dtype=np.float32)
    rgb = arr[..., :3]
    alpha = arr[..., 3:4] / 255.0
    if mood in ("cold", "rain"):
        rgb[..., 0] *= 0.88; rgb[..., 1] *= 0.94; rgb[..., 2] *= 1.04
    elif mood in ("epic", "triumph"):
        rgb[..., 0] = np.clip(rgb[..., 0] * 1.06 + 8, 0, 255)
        rgb[..., 1] = np.clip(rgb[..., 1] * 1.03 + 4, 0, 255)
    elif mood == "dark":
        rgb *= 0.84
    elif mood == "warm":
        rgb[..., 0] = np.clip(rgb[..., 0] * 1.04 + 6, 0, 255)
    elif mood == "shock":
        rgb = np.clip((rgb - 128) * 1.08 + 128, 0, 255)
    # 轻微外发光/背光边缘（对 epic/triumph/warm 添柔和金边）
    out = np.concatenate([rgb, arr[..., 3:4]], axis=2)
    res = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGBA")
    if mood in ("epic", "triumph"):
        # 金色微光背晕
        glow_a = sprite.split()[3].filter(ImageFilter.GaussianBlur(10)).point(lambda p: int(p * 0.32))
        glow = Image.new("RGBA", sprite.size, (255, 215, 115, 0))
        glow.putalpha(glow_a)
        comp = Image.new("RGBA", (sprite.width + 24, sprite.height + 24), (0, 0, 0, 0))
        comp.alpha_composite(glow, (12, 12))
        comp.alpha_composite(res, (12, 12))
        return comp
    return res


def place_char(canvas: Image.Image, sprite: Image.Image, cx: float, cy: float, target_h: int, flip: bool = False, darken: float = 1.0, feather_bottom: bool = False):
    if sprite is None:
        return
    sp = sprite.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if flip else sprite
    scale = target_h / sp.height
    target_w = max(1, int(sp.width * scale))
    sp = sp.resize((target_w, target_h), Image.Resampling.LANCZOS)
    if darken < 1.0:
        r, g, b, a = sp.split()
        sp = Image.merge("RGBA", (r.point(lambda v: int(v * darken)), g.point(lambda v: int(v * darken)), b.point(lambda v: int(v * darken)), a))
    if feather_bottom:
        # 柔和羽化半身立绘底部，彻底消除生硬水平裁切线！
        sp = sp.copy()
        alpha_arr = np.array(sp.split()[3], dtype=np.float32)
        fade_h = min(150, target_h // 3)
        grad = np.linspace(1.0, 0.0, fade_h) ** 1.35
        alpha_arr[target_h - fade_h:, :] *= grad[:, None]
        sp.putalpha(Image.fromarray(np.clip(alpha_arr, 0, 255).astype(np.uint8), mode="L"))
    px = int(cx - target_w / 2)
    py = int(cy - target_h / 2)
    canvas.alpha_composite(sp, (px, py))


def draw_fx_layer(canvas: Image.Image, fx: str, mood: str, seed: int):
    """绘制雨丝、放射速度线、金色粒子、聚光灯光束、冲击闪光等国漫特效。"""
    rng = random.Random(seed)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    if fx in ("rain",) or mood == "rain":
        for _ in range(120):
            x = rng.randint(-40, W + 40)
            y = rng.randint(-20, H)
            ln = rng.randint(24, 68)
            al = rng.randint(70, 175)
            d.line([(x, y), (x - ln // 4, y + ln)], fill=(195, 220, 255, al), width=1 if al < 130 else 2)

    if fx in ("impact_lines", "speedlines"):
        cx, cy = W // 2, int(H * 0.42)
        for i in range(44):
            ang = (i / 44.0) * 2 * math.pi + rng.uniform(-0.04, 0.04)
            r0 = rng.randint(int(W * 0.34), int(W * 0.52))
            r1 = int(W * 1.15)
            x0, y0 = cx + math.cos(ang) * r0, cy + math.sin(ang) * r0
            x1, y1 = cx + math.cos(ang) * r1, cy + math.sin(ang) * r1
            col = (255, 230, 170, rng.randint(120, 210)) if mood in ("epic", "triumph") else (255, 245, 245, rng.randint(120, 195))
            d.line([(x0, y0), (x1, y1)], fill=col, width=rng.randint(2, 4))

    if fx in ("gold_sparks",) or mood in ("epic", "triumph"):
        for _ in range(30):
            x = rng.randint(20, W - 20)
            y = rng.randint(40, H - 140)
            r = rng.randint(3, 10)
            al = rng.randint(95, 210)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 224, 128, al))
        overlay = overlay.filter(ImageFilter.GaussianBlur(1.4))
        # 顶部神圣暖光束
        beam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(beam)
        bd.polygon([(W // 2 - 70, 0), (W // 2 + 70, 0), (W - 10, H * 0.72), (10, H * 0.72)], fill=(255, 218, 125, 38))
        beam = beam.filter(ImageFilter.GaussianBlur(18))
        overlay.alpha_composite(beam)

    if fx in ("spotlight",):
        beam = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        bd = ImageDraw.Draw(beam)
        bd.polygon([(W // 2 - 45, 0), (W // 2 + 45, 0), (W - 60, H * 0.78), (60, H * 0.78)], fill=(255, 244, 210, 52))
        beam = beam.filter(ImageFilter.GaussianBlur(20))
        overlay.alpha_composite(beam)

    if fx in ("flash",):
        # 镜头眩光星芒
        gx, gy = int(W * 0.72), int(H * 0.18)
        flare = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(flare)
        for deg in range(0, 180, 30):
            rad = math.radians(deg)
            fd.line([(gx - math.cos(rad) * 140, gy - math.sin(rad) * 140), (gx + math.cos(rad) * 140, gy + math.sin(rad) * 140)], fill=(255, 250, 225, 130), width=2)
        fd.ellipse([gx - 42, gy - 42, gx + 42, gy + 42], fill=(255, 245, 200, 95))
        flare = flare.filter(ImageFilter.GaussianBlur(6))
        overlay.alpha_composite(flare)

    if fx in ("dark_vignette",):
        # 底部与四角压迫暗角
        yy = np.linspace(0, 1, H)[:, None]
        top_dark = np.clip((0.28 - yy) * 220, 0, 95)
        arr = np.zeros((H, W, 4), dtype=np.uint8)
        arr[..., 3] = np.broadcast_to(top_dark, (H, W)).astype(np.uint8)
        overlay.alpha_composite(Image.fromarray(arr, mode="RGBA"))

    canvas.alpha_composite(overlay)


def draw_overlay_ui(canvas: Image.Image, cache: AssetCache, ep_num: int, shot_id: str, mood: str):
    """绘制精致电影角标、高光漫画风动态气泡贴字与底部字幕护底渐变。"""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # 顶部微暗渐变 + 精致集数镜号标
    d.rounded_rectangle([22, 22, 198, 64], radius=10, fill=(10, 14, 24, 150), outline=(238, 198, 108, 145), width=1)
    d.text((35, 43), f"EP.{ep_num:02d} · {shot_id}", font=cache.font(21), fill=(252, 224, 148, 240), anchor="lm")

    # 底部柔和深蓝黑渐变（确保半身立绘丝滑融入暗底且烧入中文字幕极度清晰可读）
    for y in range(H - 290, H):
        t = (y - (H - 290)) / 290.0
        al = int(248 * (t ** 1.25))
        d.line([(0, y), (W, y)], fill=(7, 10, 18, al))

    # 高能名场面动态贴字（国漫爽剧灵魂！）
    badge = FX_BADGES.get(shot_id)
    if badge:
        # 漫画斜切高光标签
        bx, by = W - 205, 104
        fill_c = (218, 42, 42, 235) if mood in ("shock", "epic") else (214, 148, 22, 235)
        out_c = (255, 232, 145, 255)
        d.rounded_rectangle([bx, by, W - 24, by + 66], radius=14, fill=fill_c, outline=out_c, width=3)
        d.text(((bx + W - 24) // 2, by + 33), badge, font=cache.font(32), fill=(255, 255, 255, 255), anchor="mm")

    canvas.alpha_composite(ov)


def render_shot_storyboard(cache: AssetCache, ep_num: int, shot_idx: int, shot_meta: dict, scene_obj: dict) -> tuple[Image.Image, Image.Image]:
    sid = scene_obj["scene_id"]
    shot_type = shot_meta["shot_type"]
    mood = shot_meta["mood"]
    fx = shot_meta["fx"]
    motion = shot_meta["camera_motion"]
    chars = shot_meta["characters"]
    scns = shot_meta["scenes"]
    props = shot_meta["props"]

    scene_name = scns[0] if scns else SCENE_FALLBACK
    bg = grade_scene(cache.get_scene(scene_name), mood, shot_type, ep_num, shot_idx)
    canvas = bg.copy()

    # 角色景别与构图合成
    use_bust = shot_type in ("closeup", "extreme_closeup")
    if shot_type == "prop_insert" and props:
        # 道具特写镜头：核心道具以高精卡片聚光居中呈现，角色在背景两侧柔暗呼应
        if len(chars) >= 1:
            bg_c = cache.get_char(chars[0], bust=False)
            if bg_c:
                place_char(canvas, apply_rim_tint(bg_c, "cold"), W * 0.24, H * 0.56, 620, flip=False, darken=0.55)
        if len(chars) >= 2:
            bg_c2 = cache.get_char(chars[1], bust=False)
            if bg_c2:
                place_char(canvas, apply_rim_tint(bg_c2, "cold"), W * 0.78, H * 0.56, 620, flip=True, darken=0.55)
        prop_img = cache.get_prop(props[0])
        if prop_img is not None:
            # 将720x720道具居中裁切精美圆角卡片展示
            card_sz = 430
            p_crop = prop_img.resize((card_sz, card_sz), Image.Resampling.LANCZOS).convert("RGBA")
            mask = Image.new("L", (card_sz, card_sz), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, card_sz, card_sz], radius=28, fill=255)
            p_crop.putalpha(mask)
            frame = Image.new("RGBA", (card_sz + 14, card_sz + 14), (0, 0, 0, 0))
            fd = ImageDraw.Draw(frame)
            fd.rounded_rectangle([0, 0, card_sz + 14, card_sz + 14], radius=32, fill=(255, 215, 118, 235) if mood in ("epic", "triumph", "shock") else (180, 200, 230, 210))
            frame.alpha_composite(p_crop, (7, 7))
            canvas.alpha_composite(frame, ((W - card_sz - 14) // 2, int(H * 0.22)))
    else:
        if len(chars) == 0:
            # 纯空镜/环境氛围镜头：若有道具则精美呈现
            if props:
                prop_img = cache.get_prop(props[0])
                if prop_img:
                    p_small = prop_img.resize((320, 320), Image.Resampling.LANCZOS).convert("RGBA")
                    mask = Image.new("L", (320, 320), 0)
                    ImageDraw.Draw(mask).rounded_rectangle([0, 0, 320, 320], radius=22, fill=255)
                    p_small.putalpha(mask)
                    canvas.alpha_composite(p_small, ((W - 320) // 2, int(H * 0.28)))
        elif len(chars) == 1:
            ch = cache.get_char(chars[0], bust=use_bust)
            if ch:
                ch_tinted = apply_rim_tint(ch, mood)
                if shot_type in ("closeup", "extreme_closeup"):
                    place_char(canvas, ch_tinted, W * 0.50, H * 0.45, 740, flip=(shot_idx % 2 == 0), feather_bottom=use_bust)
                elif shot_type == "wide":
                    place_char(canvas, ch_tinted, W * 0.50, H * 0.56, 640, flip=False, feather_bottom=use_bust)
                else:
                    place_char(canvas, ch_tinted, W * 0.50, H * 0.54, 800, flip=(shot_idx % 2 == 1), feather_bottom=use_bust)
        elif len(chars) == 2:
            c1 = cache.get_char(chars[0], bust=(shot_type in ("closeup",)))
            c2 = cache.get_char(chars[1], bust=(shot_type in ("closeup",)))
            # 智能判断正反站位（让说话主角更显眼！）
            speaker = shot_meta["utterances"][0].get("speaker")
            s1_base = chars[0].split("/")[0]
            s2_base = chars[1].split("/")[0]
            if speaker and s2_base == speaker and s1_base != speaker:
                # 说话人在右侧，让右侧成为视觉焦点！
                if c1:
                    place_char(canvas, apply_rim_tint(c1, mood), W * 0.25, H * 0.55, 650 if not use_bust else 580, flip=False, darken=0.88, feather_bottom=use_bust)
                if c2:
                    place_char(canvas, apply_rim_tint(c2, mood), W * 0.66, H * 0.51, 800 if not use_bust else 720, flip=True, darken=1.0, feather_bottom=use_bust)
            else:
                if c1:
                    place_char(canvas, apply_rim_tint(c1, mood), W * 0.34, H * 0.51, 800 if not use_bust else 720, flip=(shot_type == "two_shot"), darken=1.0, feather_bottom=use_bust)
                if c2:
                    place_char(canvas, apply_rim_tint(c2, mood), W * 0.75, H * 0.55, 650 if not use_bust else 590, flip=(shot_type != "two_shot"), darken=0.90, feather_bottom=use_bust)
        else:
            # 3人同框：中心主角色 + 左右两位配角
            positions = [(0.22, 0.54, 580, False, 0.90), (0.50, 0.49, 740, False, 1.0), (0.78, 0.54, 580, True, 0.90)]
            for ch_name, (rx, ry, rh, fl, dk) in zip(chars[:3], positions):
                c_sp = cache.get_char(ch_name, bust=False)
                if c_sp:
                    place_char(canvas, apply_rim_tint(c_sp, mood), W * rx, H * ry, rh, flip=fl, darken=dk)

        # 如果镜头明确指定了关键道具且非道具特写，在角落微光嵌入道具徽标提示
        if props and shot_type not in ("closeup",):
            prop_img = cache.get_prop(props[0])
            if prop_img is not None:
                ps = 128
                p_thumb = prop_img.resize((ps, ps), Image.Resampling.LANCZOS).convert("RGBA")
                mask = Image.new("L", (ps, ps), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, ps, ps], radius=16, fill=255)
                p_thumb.putalpha(mask)
                pf = Image.new("RGBA", (ps + 6, ps + 6), (0, 0, 0, 0))
                ImageDraw.Draw(pf).rounded_rectangle([0, 0, ps + 6, ps + 6], radius=18, fill=(242, 204, 118, 210))
                pf.alpha_composite(p_thumb, (3, 3))
                canvas.alpha_composite(pf, (W - ps - 24, H - ps - 205))

    # 叠加国漫动态氛围特效与电影角标
    draw_fx_layer(canvas, fx, mood, seed=ep_num * 1000 + shot_idx)
    draw_overlay_ui(canvas, cache, ep_num, sid, mood)

    rgb = canvas.convert("RGB")
    thumb = rgb.resize((270, 480), Image.Resampling.LANCZOS)
    return rgb, thumb


def main():
    sys.path.insert(0, str(PROD_DIR))
    from episodes_01_10 import EPISODES_PART1
    from episodes_11_20 import EPISODES_PART2

    all_eps = EPISODES_PART1 + EPISODES_PART2
    cache = AssetCache()

    sb_dir = PROJECT_DIR / "storyboards"
    th_dir = PROJECT_DIR / "thumbnails"
    sb_dir.mkdir(parents=True, exist_ok=True)
    th_dir.mkdir(parents=True, exist_ok=True)

    total = 0
    for ep in all_eps:
        ep_num = ep["episode"]
        for idx, shot_meta in enumerate(ep["shots"], 1):
            sid = f"E{ep_num}S{idx}"
            scene_obj = {"scene_id": sid}
            full_img, thumb_img = render_shot_storyboard(cache, ep_num, idx, shot_meta, scene_obj)
            # 保存为高精 450x800 优化 PNG（100% 兼容 ArcReel storyboards/scene_{id}.png，无色块断层，极致轻量化！）
            sb_opt = full_img.resize((450, 800), Image.Resampling.LANCZOS).convert(
                "P", palette=Image.Palette.ADAPTIVE, colors=256, dither=Image.Dither.NONE
            )
            sb_opt.save(sb_dir / f"scene_{sid}.png", optimize=True, compress_level=9)
            thumb_img.save(th_dir / f"scene_{sid}.jpg", quality=82, optimize=True)
            total += 1
        print(f"Storyboards rendered: Episode {ep_num:02d} (8 shots)")

    print(f"ALL {total} STORYBOARDS & THUMBNAILS COMPLETE!")


if __name__ == "__main__":
    main()
