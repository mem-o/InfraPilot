from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


ROOT = Path(__file__).resolve().parent
REFS = ROOT / "image2_clean_refs"
GENERATED_BASE = Path(
    r"C:\Users\nemo\.codex\generated_images\019e3b9b-f23d-7282-bf8b-985a4bc0feae\ig_085b2070da6bef78016a0b40fc6ce4819392a8d9304f3c4eb2.png"
)
OUT_PNG = ROOT / "桥路慧检_80x85_最终展板.png"
OUT_PDF = ROOT / "桥路慧检_80x85_最终展板.pdf"

W, H = 6400, 6800
DPI = (203, 203)

FONT_DIR = Path("C:/Windows/Fonts")
FONT_REG = FONT_DIR / "Noto Sans SC (TrueType).otf"
FONT_MED = FONT_DIR / "Noto Sans SC Medium (TrueType).otf"
FONT_BOLD = FONT_DIR / "Noto Sans SC Bold (TrueType).otf"
if not FONT_REG.exists():
    FONT_REG = FONT_DIR / "msyh.ttc"
    FONT_MED = FONT_DIR / "msyh.ttc"
    FONT_BOLD = FONT_DIR / "msyhbd.ttc"


def font(size, weight="regular"):
    path = {"regular": FONT_REG, "medium": FONT_MED, "bold": FONT_BOLD}[weight]
    return ImageFont.truetype(str(path), size)


F = {
    "title": font(430, "bold"),
    "subtitle": font(118, "bold"),
    "h1": font(104, "bold"),
    "h2": font(76, "bold"),
    "body": font(54, "regular"),
    "body_bold": font(58, "bold"),
    "small": font(42, "regular"),
    "small_bold": font(44, "bold"),
    "tiny": font(34, "regular"),
    "label": font(38, "bold"),
}

COL = {
    "bg": "#f5f8fa",
    "panel": "#ffffff",
    "ink": "#112033",
    "muted": "#6a7a88",
    "line": "#d9e5ea",
    "teal": "#007f78",
    "teal2": "#21a9ad",
    "teal_soft": "#dff2f1",
    "blue": "#0f5fb3",
    "blue_soft": "#e7f1fb",
    "amber": "#d68a28",
    "amber_soft": "#fff2e4",
    "gray_panel": "#edf4f6",
}


def draw_text(draw, xy, text, font_obj, fill=COL["ink"], **kwargs):
    draw.text(xy, text, font=font_obj, fill=fill, **kwargs)


def text_size(draw, text, font_obj):
    box = draw.textbbox((0, 0), text, font=font_obj)
    return box[2] - box[0], box[3] - box[1]


def wrap(draw, text, font_obj, max_w):
    lines, cur = [], ""
    for ch in text:
        if text_size(draw, cur + ch, font_obj)[0] <= max_w:
            cur += ch
        else:
            if cur:
                lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def add_shadow(base, box, radius=36, blur=34, offset=(0, 18), alpha=48):
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x1, y1, x2, y2 = box
    ox, oy = offset
    d.rounded_rectangle([x1 + ox, y1 + oy, x2 + ox, y2 + oy], radius=radius, fill=(27, 56, 70, alpha))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    base.alpha_composite(layer)


def rounded(draw, box, radius=30, fill="#fff", outline=None, width=2):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def lighten_texture(base):
    if not GENERATED_BASE.exists():
        return
    tex = Image.open(GENERATED_BASE).convert("RGBA")
    scale = max(W / tex.width, H / tex.height)
    tex = tex.resize((int(tex.width * scale), int(tex.height * scale)), Image.Resampling.LANCZOS)
    crop = tex.crop(((tex.width - W) // 2, (tex.height - H) // 2, (tex.width + W) // 2, (tex.height + H) // 2))
    crop = crop.filter(ImageFilter.GaussianBlur(18))
    white = Image.new("RGBA", base.size, (255, 255, 255, 225))
    crop = Image.alpha_composite(crop, white)
    crop.putalpha(80)
    base.alpha_composite(crop)


def draw_background(base, draw):
    # Soft vertical gradient.
    for y in range(H):
        t = y / H
        r = int(247 - 5 * t)
        g = int(250 - 9 * t)
        b = int(251 - 11 * t)
        draw.line([(0, y), (W, y)], fill=(r, g, b))
    lighten_texture(base)

    # Faint grid.
    for x in range(0, W, 160):
        draw.line([(x, 0), (x, H)], fill=(205, 220, 228, 28), width=1)
    for y in range(0, H, 160):
        draw.line([(0, y), (W, y)], fill=(205, 220, 228, 24), width=1)

    # Architectural planes, not bridge/road imagery.
    plane = Image.new("RGBA", base.size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(plane)
    pd.polygon([(3320, 0), (6400, 0), (6400, 1280), (4200, 820)], fill=(96, 134, 154, 30))
    pd.polygon([(0, 5820), (1950, 6220), (6400, 6120), (6400, 6800), (0, 6800)], fill=(33, 160, 166, 28))
    pd.polygon([(0, 0), (1440, 0), (0, 980)], fill=(255, 255, 255, 95))
    base.alpha_composite(plane)

    # Sparse CAD/survey lines.
    for i in range(7):
        x = 4350 + i * 260
        draw.arc([x - 980, 120 + i * 18, x + 980, 2080 + i * 18], 195, 335, fill=(76, 126, 150, 45), width=2)
    for x, y in [(4820, 290), (5260, 460), (5660, 700), (4480, 870), (5940, 1080)]:
        draw.ellipse([x - 8, y - 8, x + 8, y + 8], fill=(43, 166, 184, 80))
    draw.line([(330, 1235), (6070, 1235)], fill=COL["teal"], width=6)


def crop_whitespace(im):
    im = im.convert("RGB")
    px = im.load()
    w, h = im.size
    min_x, min_y, max_x, max_y = w, h, 0, 0
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if r < 246 or g < 246 or b < 246:
                min_x, min_y = min(min_x, x), min(min_y, y)
                max_x, max_y = max(max_x, x), max(max_y, y)
    if max_x <= min_x or max_y <= min_y:
        return im
    pad = 12
    return im.crop((max(0, min_x - pad), max(0, min_y - pad), min(w, max_x + pad), min(h, max_y + pad)))


def fit_contain(path, size, bg="#ffffff"):
    im = crop_whitespace(Image.open(path))
    canvas = Image.new("RGB", size, bg)
    im.thumbnail((size[0] - 28, size[1] - 28), Image.Resampling.LANCZOS)
    canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
    return canvas


def paste_rounded_image(base, im, box, radius=24):
    x1, y1, x2, y2 = map(int, box)
    im = im.resize((x2 - x1, y2 - y1), Image.Resampling.LANCZOS).convert("RGBA")
    mask = Image.new("L", (x2 - x1, y2 - y1), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, x2 - x1, y2 - y1], radius=radius, fill=255)
    base.paste(im, (x1, y1), mask)


def screenshot_card(base, draw, box, title, subtitle, path, accent=COL["teal"], large=False):
    x1, y1, x2, y2 = box
    add_shadow(base, box, radius=38, blur=34, offset=(0, 18), alpha=40)
    rounded(draw, box, radius=32, fill=(255, 255, 255, 245), outline="#cbdde5", width=3)

    # Slanted header strip echoing the AI poster but cleaner.
    strip_h = 116 if not large else 128
    header = Image.new("RGBA", base.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(header)
    hd.rounded_rectangle([x1 + 22, y1 + 22, x2 - 22, y1 + strip_h], radius=20, fill=accent)
    hd.polygon([(x1 + 22, y1 + 22), (x1 + 920, y1 + 22), (x1 + 760, y1 + strip_h), (x1 + 22, y1 + strip_h)], fill=accent)
    hd.rectangle([x1 + 760, y1 + 22, x2 - 22, y1 + strip_h], fill=(255, 255, 255, 0))
    base.alpha_composite(header)
    draw_text(draw, (x1 + 68, y1 + 46), title, F["body_bold"] if large else F["small_bold"], fill="#ffffff")
    draw_text(draw, (x1 + 70, y1 + strip_h + 22), subtitle, F["tiny"], fill=COL["muted"])

    img_box = [x1 + 54, y1 + strip_h + 88, x2 - 54, y2 - 56]
    rounded(draw, img_box, radius=22, fill="#fbfdfe", outline="#e4edf1", width=2)
    shot = fit_contain(path, (img_box[2] - img_box[0] - 28, img_box[3] - img_box[1] - 28))
    paste_rounded_image(base, shot, [img_box[0] + 14, img_box[1] + 14, img_box[2] - 14, img_box[3] - 14], radius=16)


def draw_header(draw):
    draw.rectangle([310, 245, 348, 745], fill=COL["teal"])
    draw.rectangle([362, 450, 386, 745], fill=COL["blue"])
    draw_text(draw, (430, 205), "桥路慧检", F["title"], fill="#06132c")
    draw_text(draw, (438, 650), "基于视觉识别与振动频谱分析的土木设施智能检测平台", F["subtitle"], fill=COL["ink"])

    chips_y = 870
    chips = [
        ("所在学校", "广州大学", 890),
        ("团队成员", "罗欢、陈晋艺、贾竞尧、谢卓群、黄冠华、周子懿、杨睿一", 3260),
        ("指导老师", "叶茂", 900),
    ]
    x = 350
    for label, value, width in chips:
        rounded(draw, [x, chips_y, x + width, chips_y + 142], radius=18, fill="#ffffff", outline="#d6e5eb", width=2)
        draw_text(draw, (x + 42, chips_y + 43), f"{label}：", F["small_bold"], fill=COL["teal"])
        draw_text(draw, (x + 260, chips_y + 43), value, F["small"], fill=COL["ink"])
        x += width + 120


def draw_process(base, draw):
    box = [330, 1360, 6070, 1710]
    add_shadow(base, box, radius=28, blur=22, offset=(0, 10), alpha=22)
    rounded(draw, box, radius=28, fill=(255, 255, 255, 235), outline="#c9dde4", width=2)
    steps = ["现场采集", "视觉识别", "振动频谱分析", "风险评估", "养护决策", "结果归档"]
    x = box[0] + 54
    w = 860
    gap = 75
    for i, step in enumerate(steps):
        y = box[1] + 95
        fill = COL["teal_soft"] if i < 3 else (COL["amber_soft"] if i == 3 else COL["blue_soft"])
        outline = COL["teal"] if i < 3 else (COL["amber"] if i == 3 else COL["blue"])
        draw.rounded_rectangle([x, y, x + w, y + 132], radius=18, fill=fill, outline=outline, width=2)
        draw_text(draw, (x + 34, y + 36), f"{i + 1:02d}", F["label"], fill=outline)
        draw_text(draw, (x + 158, y + 34), step, F["small_bold"], fill=COL["ink"])
        if i < len(steps) - 1:
            ax = x + w + 18
            ay = y + 66
            draw.line([(ax, ay), (ax + gap - 36, ay)], fill="#8aa0ae", width=4)
            draw.polygon([(ax + gap - 32, ay), (ax + gap - 52, ay - 12), (ax + gap - 52, ay + 12)], fill="#8aa0ae")
        x += w + gap


def module_panel(base, draw, box):
    x1, y1, x2, y2 = box
    add_shadow(base, box, radius=28, blur=26, offset=(0, 14), alpha=26)
    rounded(draw, box, radius=28, fill=(255, 255, 255, 238), outline="#d4e2e8", width=2)
    draw_text(draw, (x1 + 58, y1 + 48), "四大功能模块", F["h2"], fill=COL["ink"])
    modules = [
        ("检测人员工作台", "采集 · 检测 · 记录导出"),
        ("工程师分析平台", "桥梁/道路/索力综合分析"),
        ("管理员控制台", "模型 · 预算 · 风险阈值"),
        ("决策者仪表盘", "预警 · 方案 · 下发"),
    ]
    cell_w = (x2 - x1 - 150) // 4
    y = y1 + 175
    for i, (name, desc) in enumerate(modules):
        cx = x1 + 58 + i * (cell_w + 34)
        rounded(draw, [cx, y, cx + cell_w, y + 460], radius=22, fill="#fbfdfe", outline="#dce9ee", width=2)
        color = COL["teal"] if i % 2 == 0 else COL["blue"]
        draw.rounded_rectangle([cx + 36, y + 42, cx + 104, y + 110], radius=16, fill=color)
        draw_text(draw, (cx + 130, y + 48), name, F["small_bold"], fill=COL["ink"])
        for li, line in enumerate(wrap(draw, desc, F["tiny"], cell_w - 92)):
            draw_text(draw, (cx + 44, y + 178 + li * 54), line, F["tiny"], fill=COL["muted"])
        draw.line([(cx + 44, y + 360), (cx + cell_w - 44, y + 360)], fill="#e5eef2", width=2)
        draw_text(draw, (cx + 44, y + 385), f"0{i + 1}", F["small_bold"], fill=color)


def highlights_panel(base, draw, box):
    x1, y1, x2, y2 = box
    add_shadow(base, box, radius=28, blur=26, offset=(0, 14), alpha=26)
    rounded(draw, box, radius=28, fill=(255, 255, 255, 238), outline="#d4e2e8", width=2)
    draw_text(draw, (x1 + 58, y1 + 48), "应用场景与亮点", F["h2"], fill=COL["ink"])
    items = [
        ("桥梁识别", "裂缝、锈蚀、掉块识别"),
        ("道路病害识别", "裂缝、坑槽、破损定位"),
        ("索力频谱分析", "视频点选与频谱分解"),
        ("风险预警", "阈值化关注与告警"),
        ("养护方案", "预算约束下的方案辅助"),
        ("本地记录与导出", "SQLite 存储与报告记录"),
    ]
    col_w = (x2 - x1 - 160) // 2
    for i, (name, desc) in enumerate(items):
        cx = x1 + 58 + (i % 2) * (col_w + 44)
        cy = y1 + 170 + (i // 2) * 170
        rounded(draw, [cx, cy, cx + col_w, cy + 128], radius=18, fill="#fbfdfe", outline="#e0ebef", width=2)
        color = COL["teal"] if i % 2 == 0 else COL["blue"]
        draw.rectangle([cx + 28, cy + 30, cx + 42, cy + 98], fill=color)
        draw_text(draw, (cx + 70, cy + 26), name, F["small_bold"], fill=COL["ink"])
        draw_text(draw, (cx + 70, cy + 78), desc, F["tiny"], fill=COL["muted"])


def build():
    base = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    draw = ImageDraw.Draw(base, "RGBA")
    draw_background(base, draw)
    draw_header(draw)
    draw_process(base, draw)

    # Main screenshot evidence, premium but not rigid table.
    screenshot_card(
        base,
        draw,
        [330, 1880, 3900, 3710],
        "索力频谱分析",
        "频谱分量、峰值频率与分析结果",
        REFS / "cable_spectrum_analysis.jpg",
        COL["blue"],
        large=True,
    )
    screenshot_card(
        base,
        draw,
        [4110, 1880, 6070, 3710],
        "道路病害识别",
        "检测框、裂缝类型与风险等级",
        REFS / "road_detection_result.jpg",
        COL["teal"],
        large=True,
    )
    screenshot_card(
        base,
        draw,
        [330, 3935, 3100, 5100],
        "决策者仪表盘",
        "告警总线、养护方案与风险趋势",
        REFS / "decision_warning_trend.jpg",
        COL["teal"],
    )
    screenshot_card(
        base,
        draw,
        [3340, 3935, 6070, 5100],
        "检测人员工作台",
        "采集、检测、导出与本地记录",
        REFS / "inspector_workbench.jpg",
        COL["blue"],
    )

    module_panel(base, draw, [330, 5340, 3860, 6350])
    highlights_panel(base, draw, [4050, 5340, 6070, 6350])

    # Clean footer, no repeated team/teacher/QR/soundwave.
    draw.line([(330, 6520), (6070, 6520)], fill=COL["teal"], width=5)
    rounded(draw, [330, 6580, 6070, 6715], radius=18, fill=(255, 255, 255, 205), outline="#d4e2e8", width=2)
    draw_text(draw, (385, 6620), "检测闭环：采集 · 识别 · 分析 · 决策 · 归档", F["small_bold"], fill=COL["muted"])
    draw_text(draw, (6020, 6620), "2026年广东省大学生计算机设计大赛", F["small_bold"], fill=COL["muted"], anchor="ra")

    rgb = base.convert("RGB")
    rgb.save(OUT_PNG, dpi=DPI, optimize=True)
    rgb.save(OUT_PDF, "PDF", resolution=DPI[0])
    print(OUT_PNG)
    print(OUT_PDF)


if __name__ == "__main__":
    build()
