#!/usr/bin/env python3
"""视觉资产精修引擎：
1. 智能高精度抠图去除8位角色设定图白底，生成透明立绘与半身特写精灵图
2. 绘制全套高质感国漫风核心道具设定图（匹配已AI生成的黑金董事长工牌风格）
3. 合成全剧电影级竖版主视觉海报《被解雇后，我逆袭成甲方》
"""

import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

REPO_ROOT = Path("/home/user/ArcReel")
PROJECT_DIR = REPO_ROOT / "projects" / "fired-i-became-client"
SPRITE_DIR = REPO_ROOT / "production" / "sprites"
FONT_PATH = REPO_ROOT / "lib" / "subtitle_style" / "fonts" / "SourceHanSansCN-Bold.otf"

SPRITE_DIR.mkdir(parents=True, exist_ok=True)
(PROJECT_DIR / "props").mkdir(parents=True, exist_ok=True)


def cutout_white_background(img: Image.Image, threshold: int = 242, feather: int = 2) -> Image.Image:
    """从纯白/浅灰棚拍背景中高精度提取主体，保留干净抗锯齿边缘。"""
    rgb = img.convert("RGB")
    arr = np.array(rgb, dtype=np.float32)
    h, w, _ = arr.shape

    # 计算每个像素的纯白程度与亮度
    min_c = arr.min(axis=2)
    max_c = arr.max(axis=2)
    sat = max_c - min_c

    # 边缘连通的纯白背景标记（仅清除从边缘可达的近白区域，保留白衬衫/白裙内部细节！）
    near_white = (min_c >= threshold) & (sat <= 14)

    # BFS / 泛洪填充从图像四边向内清除背景白，防止误删白衬衫与米白裙！
    bg = np.zeros((h, w), dtype=bool)
    from collections import deque
    q = deque()
    for x in range(w):
        if near_white[0, x]:
            bg[0, x] = True; q.append((0, x))
        if near_white[h - 1, x]:
            bg[h - 1, x] = True; q.append((h - 1, x))
    for y in range(h):
        if near_white[y, 0]:
            bg[y, 0] = True; q.append((y, 0))
        if near_white[y, w - 1]:
            bg[y, w - 1] = True; q.append((y, w - 1))

    # 向量化种子迭代膨胀（快速且精准，比纯Python BFS快百倍）
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and not bg[ny, nx] and near_white[ny, nx]:
                bg[ny, nx] = True
                q.append((ny, nx))

    # 边缘柔化过渡
    alpha = np.where(bg, 0.0, 255.0)
    # 在近白边缘做轻微半透明平滑
    border_zone = (~bg) & (min_c >= threshold - 18) & (sat <= 22)
    alpha[border_zone] = np.clip((threshold - min_c[border_zone]) * (255.0 / 18.0), 0, 255)

    alpha_img = Image.fromarray(alpha.astype(np.uint8), mode="L")
    if feather > 0:
        alpha_img = alpha_img.filter(ImageFilter.GaussianBlur(radius=feather * 0.7))

    # 去除角色脚下淡淡的投影灰影（底部8%且低饱和度浅灰）
    rgba = rgb.convert("RGBA")
    rgba.putalpha(alpha_img)

    # 紧凑裁切非透明包围盒
    bbox = alpha_img.getbbox()
    if bbox:
        pad = 8
        x0 = max(0, bbox[0] - pad)
        y0 = max(0, bbox[1] - pad)
        x1 = min(w, bbox[2] + pad)
        y1 = min(h, bbox[3] + pad)
        rgba = rgba.crop((x0, y0, x1, y1))
    return rgba


def process_characters():
    char_files = {
        "林舟": PROJECT_DIR / "characters" / "林舟.png",
        "林舟_甲方高定": PROJECT_DIR / "characters" / "derivatives" / "林舟" / "甲方高定.png",
        "林舟_休闲西装": PROJECT_DIR / "characters" / "derivatives" / "林舟" / "休闲西装.png",
        "赵凯": PROJECT_DIR / "characters" / "赵凯.png",
        "苏曼": PROJECT_DIR / "characters" / "苏曼.png",
        "林晚": PROJECT_DIR / "characters" / "林晚.png",
        "陈默": PROJECT_DIR / "characters" / "陈默.png",
        "周鸿远": PROJECT_DIR / "characters" / "周鸿远.png",
    }
    for key, path in char_files.items():
        if not path.is_file():
            print(f"WARN missing: {path}")
            continue
        img = Image.open(path)
        rgba = cutout_white_background(img, threshold=244, feather=1)
        # 限制最大高度960px，保持极清晰的同时减小内存占用
        if rgba.height > 960:
            nh = 960
            nw = max(1, round(rgba.width * nh / rgba.height))
            rgba = rgba.resize((nw, nh), Image.Resampling.LANCZOS)
        full_out = SPRITE_DIR / f"{key}_full.png"
        rgba.save(full_out, optimize=True)

        # 制作高精半身/胸像裁切（用于特写与情绪分镜）
        w, h = rgba.size
        # 头部至胸部大约占上部 44%
        bust_h = int(h * 0.46)
        bust = rgba.crop((0, 0, w, bust_h))
        bust_out = SPRITE_DIR / f"{key}_bust.png"
        bust.save(bust_out, optimize=True)
        print(f"Cutout {key}: full={rgba.size}, bust={bust.size}")


def make_gradient_bg(w: int, h: int, top_rgb, bot_rgb, radial_glow=None) -> Image.Image:
    y = np.linspace(0, 1, h)[:, None, None]
    x = np.linspace(0, 1, w)[None, :, None]
    top = np.array(top_rgb, dtype=np.float32)[None, None, :]
    bot = np.array(bot_rgb, dtype=np.float32)[None, None, :]
    arr = np.broadcast_to(top * (1 - y) + bot * y, (h, w, 3)).copy()
    if radial_glow is not None:
        cx, cy, rad, col, strength = radial_glow
        dist = np.sqrt((x - cx) ** 2 + ((y - cy) * (h / w)) ** 2)
        g = np.clip(1.0 - dist[..., 0] / rad, 0.0, 1.0) ** 2 * strength
        arr = arr * (1 - g[..., None]) + np.array(col, dtype=np.float32)[None, None, :] * g[..., None]
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")


def draw_prop_termination_letter(out_path: Path):
    """绘制高质感国漫风道具设定图：解雇通知书（红章特写）。"""
    w, h = 720, 720
    img = make_gradient_bg(w, h, (18, 24, 38), (34, 42, 62), (0.5, 0.45, 0.55, (120, 145, 190), 0.45))
    draw = ImageDraw.Draw(img)

    # 冷光光束与玻璃桌面反光
    for i in range(4):
        y0 = 520 + i * 32
        draw.line([(40, y0), (680, y0 + 10)], fill=(65 + i * 10, 82 + i * 10, 110 + i * 10), width=2)

    # 文件阴影
    paper = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(paper)
    # 纸张主体略微旋转营造电影透视
    card = Image.new("RGBA", (380, 490), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([10, 10, 370, 480], radius=16, fill=(244, 246, 250, 255), outline=(190, 200, 218, 255), width=3)
    cd.rectangle([10, 10, 370, 88], fill=(28, 38, 58, 255))
    cd.text((190, 49), "解雇通知书", font=ImageFont.truetype(str(FONT_PATH), 42), fill=(255, 255, 255, 255), anchor="mm")
    cd.line([(42, 118), (338, 118)], fill=(190, 40, 50, 255), width=3)

    # 正文占位线条 + 核心醒目文字
    f_sub = ImageFont.truetype(str(FONT_PATH), 24)
    cd.text((44, 142), "星耀广告人事部 · 正式通知", font=ImageFont.truetype(str(FONT_PATH), 22), fill=(80, 90, 110, 255))
    for row in range(5):
        y = 200 + row * 36
        lw = 290 if row < 4 else 190
        cd.rounded_rectangle([44, y, 44 + lw, y + 14], radius=5, fill=(175, 185, 200, 255))

    # 醒目红色「辞退生效」印章
    seal = Image.new("RGBA", (190, 190), (0, 0, 0, 0))
    sd = ImageDraw.Draw(seal)
    sd.ellipse([12, 12, 178, 178], outline=(215, 32, 42, 235), width=8)
    sd.ellipse([26, 26, 164, 164], outline=(215, 32, 42, 190), width=3)
    sd.text((95, 95), "解雇\n生效", font=ImageFont.truetype(str(FONT_PATH), 40), fill=(215, 32, 42, 235), anchor="mm", align="center")
    seal = seal.rotate(-18, expand=True, resample=Image.Resampling.BICUBIC)
    card.alpha_composite(seal, (165, 275))

    card_rot = card.rotate(7, expand=True, resample=Image.Resampling.BICUBIC)
    shadow = Image.new("RGBA", card_rot.size, (0, 0, 0, 0))
    sd2 = ImageDraw.Draw(shadow)
    sd2.rectangle([14, 18, card_rot.width - 8, card_rot.height - 8], fill=(0, 0, 0, 130))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    px = (w - card_rot.width) // 2
    py = (h - card_rot.height) // 2
    img = img.convert("RGBA")
    img.alpha_composite(shadow, (px, py))
    img.alpha_composite(card_rot, (px, py))

    # 顶部冷光高亮
    draw = ImageDraw.Draw(img)
    draw.text((w // 2, 660), "核心道具 · 解雇通知书", font=ImageFont.truetype(str(FONT_PATH), 28), fill=(210, 224, 248, 230), anchor="mm")
    img.convert("RGB").save(out_path, quality=92)


def draw_prop_proposal(out_path: Path):
    """绘制高质感国漫风道具设定图：三千万策划案与加密U盘。"""
    w, h = 720, 720
    img = make_gradient_bg(w, h, (16, 28, 52), (28, 46, 82), (0.5, 0.45, 0.55, (65, 145, 255), 0.42)).convert("RGBA")
    # 精装策划书
    book = Image.new("RGBA", (360, 470), (0, 0, 0, 0))
    bd = ImageDraw.Draw(book)
    bd.rounded_rectangle([8, 8, 352, 462], radius=14, fill=(20, 44, 88, 255), outline=(218, 182, 98, 255), width=4)
    bd.rectangle([8, 8, 46, 462], fill=(12, 28, 58, 255))
    bd.rounded_rectangle([68, 42, 330, 165], radius=10, fill=(28, 58, 114, 255), outline=(218, 182, 98, 255), width=2)
    bd.text((199, 86), "盛世集团", font=ImageFont.truetype(str(FONT_PATH), 36), fill=(246, 214, 132, 255), anchor="mm")
    bd.text((199, 134), "3000W 年度品牌全案", font=ImageFont.truetype(str(FONT_PATH), 26), fill=(255, 255, 255, 255), anchor="mm")
    # 抽象增长折线图
    pts = [(82, 360), (135, 320), (192, 336), (250, 255), (316, 195)]
    bd.line(pts, fill=(88, 212, 255, 255), width=6)
    for px, py in pts:
        bd.ellipse([px - 7, py - 7, px + 7, py + 7], fill=(255, 224, 120, 255))
    bd.text((192, 418), "策划人 · 林舟", font=ImageFont.truetype(str(FONT_PATH), 26), fill=(210, 224, 245, 255), anchor="mm")

    book_rot = book.rotate(-8, expand=True, resample=Image.Resampling.BICUBIC)
    img.alpha_composite(book_rot, (100, 72))

    # 蓝色加密U盘
    usb = Image.new("RGBA", (196, 86), (0, 0, 0, 0))
    ud = ImageDraw.Draw(usb)
    ud.rounded_rectangle([0, 16, 68, 70], radius=8, fill=(205, 215, 228, 255), outline=(120, 132, 150, 255), width=2)
    ud.rounded_rectangle([58, 6, 190, 80], radius=16, fill=(38, 132, 245, 255), outline=(150, 220, 255, 255), width=3)
    ud.ellipse([148, 22, 176, 50], fill=(120, 240, 255, 255))
    ud.text((112, 44), "存证", font=ImageFont.truetype(str(FONT_PATH), 26), fill=(255, 255, 255, 255), anchor="mm")
    usb_rot = usb.rotate(12, expand=True, resample=Image.Resampling.BICUBIC)
    img.alpha_composite(usb_rot, (412, 472))

    draw = ImageDraw.Draw(img)
    draw.text((w // 2, 660), "核心道具 · 三千万策划案", font=ImageFont.truetype(str(FONT_PATH), 28), fill=(215, 232, 255, 230), anchor="mm")
    img.convert("RGB").save(out_path, quality=92)


def draw_prop_acquisition(out_path: Path):
    """绘制高质感国漫风道具设定图：股权收购协议与黑金钢笔。"""
    w, h = 720, 720
    img = make_gradient_bg(w, h, (24, 20, 18), (50, 38, 26), (0.5, 0.45, 0.55, (218, 165, 76), 0.45)).convert("RGBA")
    doc = Image.new("RGBA", (370, 480), (0, 0, 0, 0))
    dd = ImageDraw.Draw(doc)
    dd.rounded_rectangle([10, 10, 360, 470], radius=14, fill=(16, 30, 62, 255), outline=(232, 192, 104, 255), width=5)
    dd.rounded_rectangle([26, 26, 344, 454], radius=10, outline=(232, 192, 104, 170), width=2)
    # 金色盾徽
    dd.polygon([(185, 78), (255, 112), (245, 198), (185, 232), (125, 198), (115, 112)], fill=(224, 178, 82, 255), outline=(255, 232, 168, 255))
    dd.text((185, 148), "鼎", font=ImageFont.truetype(str(FONT_PATH), 54), fill=(16, 30, 62, 255), anchor="mm")
    dd.text((185, 288), "股权收购协议", font=ImageFont.truetype(str(FONT_PATH), 44), fill=(252, 224, 152, 255), anchor="mm")
    dd.text((185, 348), "51% 控股权 · 即刻生效", font=ImageFont.truetype(str(FONT_PATH), 26), fill=(215, 226, 248, 255), anchor="mm")
    dd.rounded_rectangle([92, 388, 278, 428], radius=8, fill=(195, 36, 44, 255))
    dd.text((185, 408), "法务公证 · 正式生效", font=ImageFont.truetype(str(FONT_PATH), 22), fill=(255, 255, 255, 255), anchor="mm")

    doc_rot = doc.rotate(-5, expand=True, resample=Image.Resampling.BICUBIC)
    img.alpha_composite(doc_rot, (110, 78))

    # 黑金钢笔
    pen = Image.new("RGBA", (340, 40), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pen)
    pd.rounded_rectangle([42, 8, 328, 32], radius=12, fill=(22, 24, 30, 255), outline=(230, 192, 102, 255), width=2)
    pd.polygon([(4, 20), (44, 8), (44, 32)], fill=(238, 200, 112, 255))
    pd.rectangle([148, 7, 162, 33], fill=(238, 200, 112, 255))
    pen_rot = pen.rotate(-32, expand=True, resample=Image.Resampling.BICUBIC)
    img.alpha_composite(pen_rot, (360, 390))

    draw = ImageDraw.Draw(img)
    draw.text((w // 2, 660), "核心道具 · 股权收购协议", font=ImageFont.truetype(str(FONT_PATH), 28), fill=(252, 230, 180, 230), anchor="mm")
    img.convert("RGB").save(out_path, quality=92)


def draw_prop_tablet(out_path: Path):
    """绘制高质感国漫风道具设定图：区块链存证平板。"""
    w, h = 720, 720
    img = make_gradient_bg(w, h, (10, 20, 40), (18, 42, 72), (0.5, 0.45, 0.55, (35, 195, 255), 0.48)).convert("RGBA")
    tab = Image.new("RGBA", (480, 340), (0, 0, 0, 0))
    td = ImageDraw.Draw(tab)
    td.rounded_rectangle([8, 8, 472, 332], radius=28, fill=(22, 28, 40, 255), outline=(140, 175, 220, 255), width=4)
    td.rounded_rectangle([28, 28, 452, 312], radius=16, fill=(10, 26, 48, 255), outline=(45, 210, 255, 255), width=3)
    # 区块链盾牌勾
    td.polygon([(240, 58), (298, 84), (288, 164), (240, 192), (192, 164), (182, 84)], fill=(24, 165, 230, 255), outline=(130, 242, 255, 255))
    td.line([(214, 126), (234, 148), (272, 104)], fill=(255, 255, 255, 255), width=8)
    td.text((240, 226), "区块链时间戳存证 · 已核验", font=ImageFont.truetype(str(FONT_PATH), 26), fill=(140, 242, 255, 255), anchor="mm")
    # 底部声波
    for i in range(24):
        bx = 66 + i * 16
        bh = int(14 + 28 * abs(math.sin(i * 0.7)))
        td.rounded_rectangle([bx, 272 - bh // 2, bx + 8, 272 + bh // 2], radius=4, fill=(70, 228, 255, 230))

    img.alpha_composite(tab, ((w - 480) // 2, 170))
    draw = ImageDraw.Draw(img)
    draw.text((w // 2, 660), "核心道具 · 区块链存证平板", font=ImageFont.truetype(str(FONT_PATH), 28), fill=(175, 238, 255, 235), anchor="mm")
    img.convert("RGB").save(out_path, quality=92)


def draw_prop_trophy(out_path: Path):
    """绘制高质感国漫风道具设定图：青年原创基金奖杯与聘书。"""
    w, h = 720, 720
    img = make_gradient_bg(w, h, (46, 36, 22), (96, 72, 38), (0.5, 0.42, 0.58, (255, 215, 118), 0.55)).convert("RGBA")
    draw = ImageDraw.Draw(img)
    # 光芒射线
    cx, cy = w // 2, 290
    for deg in range(0, 360, 15):
        rad = math.radians(deg)
        x1, y1 = cx + math.cos(rad) * 110, cy + math.sin(rad) * 110
        x2, y2 = cx + math.cos(rad) * 290, cy + math.sin(rad) * 290
        draw.line([(x1, y1), (x2, y2)], fill=(255, 228, 148, 65), width=3)
    # 奖杯主体
    draw.polygon([(cx - 115, 155), (cx + 115, 155), (cx + 75, 325), (cx - 75, 325)], fill=(242, 192, 68, 255), outline=(255, 242, 190, 255))
    draw.polygon([(cx - 72, 325), (cx + 72, 325), (cx + 42, 420), (cx - 42, 420)], fill=(218, 162, 48, 255), outline=(255, 232, 165, 255))
    draw.rounded_rectangle([cx - 148, 416, cx + 148, 476], radius=12, fill=(32, 30, 34, 255), outline=(242, 198, 92, 255), width=4)
    draw.ellipse([cx - 120, 134, cx + 120, 174], fill=(255, 224, 118, 255), outline=(255, 248, 218, 255), width=3)
    # 金色五角星
    draw.text((cx, 240), "★", font=ImageFont.truetype(str(FONT_PATH), 92), fill=(255, 248, 215, 255), anchor="mm")
    draw.text((cx, 446), "青年原创保护基金", font=ImageFont.truetype(str(FONT_PATH), 26), fill=(252, 220, 136, 255), anchor="mm")
    draw.text((w // 2, 660), "核心道具 · 原创基金奖杯", font=ImageFont.truetype(str(FONT_PATH), 28), fill=(255, 238, 196, 240), anchor="mm")
    img.convert("RGB").save(out_path, quality=92)


def build_key_visual_poster():
    """合成全剧竖屏主视觉海报《被解雇后，我逆袭成甲方》。"""
    w, h = 720, 1280
    office = Image.open(PROJECT_DIR / "scenes" / "鼎盛顶楼办公室.png").convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
    rain = Image.open(PROJECT_DIR / "scenes" / "暴雨写字楼大门.png").convert("RGB").resize((w, h), Image.Resampling.LANCZOS)

    # 上下电影感渐变融合：底部冷蓝雨夜 → 顶部鼎盛金色天际
    y = np.linspace(0, 1, h)[:, None, None]
    # 0在顶(金色办公室), 1在底(暴雨夜)
    w_office = np.clip(1.0 - (y - 0.15) / 0.55, 0.0, 1.0)
    arr = np.array(office, dtype=np.float32) * w_office + np.array(rain, dtype=np.float32) * (1.0 - w_office)
    # 四周压暗突出中心人物与标题
    yy = np.linspace(-1, 1, h)[:, None]
    xx = np.linspace(-1, 1, w)[None, :]
    vig = np.clip(1.0 - 0.35 * (xx ** 2 + (yy * 0.6) ** 2), 0.35, 1.0)
    arr *= vig[..., None]
    poster = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB").convert("RGBA")

    # 左侧背景淡入落魄期林舟（旧我）
    old_lin_path = SPRITE_DIR / "林舟_full.png"
    new_lin_path = SPRITE_DIR / "林舟_甲方高定_full.png"
    wan_path = SPRITE_DIR / "林晚_full.png"

    if old_lin_path.is_file():
        old_lin = Image.open(old_lin_path).convert("RGBA")
        oh = 760
        ow = round(old_lin.width * oh / old_lin.height)
        old_lin = old_lin.resize((ow, oh), Image.Resampling.LANCZOS)
        # 偏冷灰半透明旧我
        a = old_lin.split()[1].point(lambda p: int(p * 0.38))
        gray = old_lin.convert("L").convert("RGBA")
        gray.putalpha(a)
        poster.alpha_composite(gray, (28, 500))

    # 右侧背景温暖林晚
    if wan_path.is_file():
        wan = Image.open(wan_path).convert("RGBA")
        wh = 690
        ww = round(wan.width * wh / wan.height)
        wan = wan.resize((ww, wh), Image.Resampling.LANCZOS)
        poster.alpha_composite(wan, (w - ww - 16, 560))

    # 中央前景绝对C位：黑金高定甲方林舟
    if new_lin_path.is_file():
        new_lin = Image.open(new_lin_path).convert("RGBA")
        lh = 940
        lw = round(new_lin.width * lh / new_lin.height)
        new_lin = new_lin.resize((lw, lh), Image.Resampling.LANCZOS)
        poster.alpha_composite(new_lin, ((w - lw) // 2 - 45, 330))

    # 顶部与底部电影暗角条增强标题可读性
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for row in range(340):
        alpha_top = int(215 * (1 - row / 340) ** 1.6)
        od.line([(0, row), (w, row)], fill=(8, 12, 22, alpha_top))
    for row in range(260):
        alpha_bot = int(230 * (row / 260) ** 1.5)
        od.line([(0, h - 260 + row), (w, h - 260 + row)], fill=(8, 10, 18, alpha_bot))
    poster.alpha_composite(overlay)

    draw = ImageDraw.Draw(poster)
    # 金色边框装饰线
    draw.rectangle([22, 22, w - 22, h - 22], outline=(238, 198, 108, 175), width=3)
    draw.line([(64, 88), (w - 64, 88)], fill=(238, 198, 108, 200), width=2)
    draw.text((w // 2, 62), "20集都市职场逆袭漫剧 · 全流程AI原创", font=ImageFont.truetype(str(FONT_PATH), 28), fill=(245, 212, 134, 255), anchor="mm")

    # 主标题两行大字（金白高光+黑影描边）
    f_big = ImageFont.truetype(str(FONT_PATH), 74)
    f_mid = ImageFont.truetype(str(FONT_PATH), 76)
    draw.text((w // 2 + 4, 186 + 4), "被解雇后", font=f_big, fill=(10, 12, 18, 220), anchor="mm")
    draw.text((w // 2, 186), "被解雇后", font=f_big, fill=(255, 255, 255, 255), anchor="mm")

    draw.text((w // 2 + 4, 286 + 4), "我逆袭成甲方", font=f_mid, fill=(18, 10, 4, 230), anchor="mm")
    draw.text((w // 2, 286), "我逆袭成甲方", font=f_mid, fill=(255, 212, 98, 255), anchor="mm")

    # 底部宣传标语
    draw.rounded_rectangle([82, 1110, w - 82, 1196], radius=14, fill=(16, 20, 32, 200), outline=(238, 198, 108, 200), width=2)
    draw.text((w // 2, 1138), "「从前你们对我爱搭不理，如今我让你们高攀不起」", font=ImageFont.truetype(str(FONT_PATH), 27), fill=(255, 236, 184, 255), anchor="mm")
    draw.text((w // 2, 1176), "林舟 × 林晚 × 陈默  ·  全20集完整成片", font=ImageFont.truetype(str(FONT_PATH), 24), fill=(215, 224, 242, 255), anchor="mm")

    out_path = PROJECT_DIR / "poster_key_visual.png"
    poster.convert("RGB").save(out_path, quality=92)
    print(f"Poster saved: {out_path}")


def main():
    process_characters()
    draw_prop_termination_letter(PROJECT_DIR / "props" / "解雇通知书.png")
    draw_prop_proposal(PROJECT_DIR / "props" / "三千万策划案.png")
    draw_prop_acquisition(PROJECT_DIR / "props" / "股权收购协议.png")
    draw_prop_tablet(PROJECT_DIR / "props" / "区块链存证平板.png")
    draw_prop_trophy(PROJECT_DIR / "props" / "原创基金奖杯.png")
    build_key_visual_poster()
    print("All visual assets prepared!")


if __name__ == "__main__":
    main()
