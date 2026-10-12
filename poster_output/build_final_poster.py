from pathlib import Path
import math

from PIL import Image, ImageDraw, ImageFont, ImageOps


ROOT = Path(__file__).resolve().parent
REFS = ROOT / "image2_clean_refs"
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
    "title": font(350, "bold"),
    "subtitle": font(118, "bold"),
    "h1": font(118, "bold"),
    "h2": font(88, "bold"),
    "body": font(62, "regular"),
    "body_bold": font(64, "bold"),
    "small": font(48, "regular"),
    "small_bold": font(50, "bold"),
    "tiny": font(40, "regular"),
}

COL = {
    "bg": "#f7fafb",
    "panel": "#ffffff",
    "panel2": "#f1f6f8",
    "ink": "#162332",
    "muted": "#657585",
    "line": "#d7e3e8",
    "teal": "#08796f",
    "teal2": "#e3f3f0",
    "blue": "#145cab",
    "blue2": "#e8f1fb",
    "orange": "#dc7a28",
    "red": "#c94a4a",
}


def draw_text(draw, xy, text, fill=COL["ink"], font_obj=None, anchor=None, **kwargs):
    draw.text(xy, text, fill=fill, font=font_obj or F["body"], anchor=anchor, **kwargs)


def text_size(draw, text, font_obj):
    b = draw.textbbox((0, 0), text, font=font_obj)
    return b[2] - b[0], b[3] - b[1]


def wrap_text(draw, text, font_obj, max_w):
    lines = []
    current = ""
    for ch in text:
        trial = current + ch
        if text_size(draw, trial, font_obj)[0] <= max_w:
            current = trial
        else:
            if current:
                lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines


def rounded(draw, box, radius=28, fill=COL["panel"], outline=COL["line"], width=3):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def section_title(draw, x, y, title, accent=COL["teal"]):
    draw.rectangle([x, y + 18, x + 16, y + 90], fill=accent)
    draw_text(draw, (x + 42, y), title, fill=COL["ink"], font_obj=F["h2"])


def fit_image(path, size, bg="#ffffff"):
    im = Image.open(path).convert("RGB")
    im = trim_outer_whitespace(im)
    canvas = Image.new("RGB", size, bg)
    im.thumbnail((size[0] - 28, size[1] - 28), Image.Resampling.LANCZOS)
    x = (size[0] - im.width) // 2
    y = (size[1] - im.height) // 2
    canvas.paste(im, (x, y))
    return canvas


def trim_outer_whitespace(im):
    px = im.convert("RGB")
    w, h = px.size
    pixels = px.load()
    min_x, min_y, max_x, max_y = w, h, 0, 0
    for y in range(h):
        for x in range(w):
            r, g, b = pixels[x, y]
            if r < 244 or g < 244 or b < 244:
                min_x = min(min_x, x)
                min_y = min(min_y, y)
                max_x = max(max_x, x)
                max_y = max(max_y, y)
    if max_x <= min_x or max_y <= min_y:
        return im
    pad = 18
    return im.crop((max(0, min_x - pad), max(0, min_y - pad), min(w, max_x + pad), min(h, max_y + pad)))


def paste_card_image(base, draw, box, title, path, accent=COL["teal"], caption=None):
    x1, y1, x2, y2 = box
    rounded(draw, box, radius=22, fill=COL["panel"], outline=COL["line"], width=3)
    draw.rectangle([x1, y1, x2, y1 + 112], fill=accent)
    draw_text(draw, (x1 + 56, y1 + 31), title, fill="#ffffff", font_obj=F["body_bold"])
    img_box = (x1 + 36, y1 + 142, x2 - 36, y2 - 96)
    draw.rounded_rectangle(img_box, radius=14, fill="#fbfdfe", outline="#e3ebef", width=2)
    im = fit_image(path, (img_box[2] - img_box[0] - 24, img_box[3] - img_box[1] - 24), "#ffffff")
    base.paste(im, (img_box[0] + 12, img_box[1] + 12))
    if caption:
        draw_text(draw, (x1 + 46, y2 - 70), caption, fill=COL["muted"], font_obj=F["small"])


def bullet_list(draw, x, y, items, color=COL["teal"], line_gap=82, font_obj=None):
    for i, item in enumerate(items):
        yy = y + i * line_gap
        draw.rounded_rectangle([x, yy + 20, x + 18, yy + 38], radius=9, fill=color)
        draw_text(draw, (x + 42, yy), item, fill=COL["ink"], font_obj=font_obj or F["small"])


def build():
    im = Image.new("RGB", (W, H), COL["bg"])
    draw = ImageDraw.Draw(im)

    # Background grid and quiet engineering cues.
    for gx in range(0, W, 320):
        draw.line([(gx, 0), (gx, H)], fill="#f0f4f6", width=1)
    for gy in range(0, H, 320):
        draw.line([(0, gy), (W, gy)], fill="#f0f4f6", width=1)
    draw.line([(220, 648), (6180, 648)], fill=COL["teal"], width=6)
    draw.line([(220, 6380), (6180, 6380)], fill=COL["teal"], width=6)

    # Header.
    draw.rectangle([210, 210, 246, 590], fill=COL["teal"])
    draw.rectangle([256, 360, 286, 590], fill=COL["blue"])
    draw_text(draw, (340, 130), "桥路慧检", fill="#06122d", font_obj=F["title"])
    draw_text(draw, (350, 505), "基于视觉识别与振动频谱分析的土木设施智能检测平台", fill=COL["ink"], font_obj=F["subtitle"])

    info_y = 735
    info = [
        ("所在学校", "广州大学"),
        ("团队成员", "罗欢、陈晋艺、贾竞尧、谢卓群、黄冠华、周子懿、杨睿一"),
        ("指导老师", "叶茂"),
    ]
    info_x = [250, 1250, 4840]
    info_w = [870, 3450, 1030]
    for (label, value), x, w in zip(info, info_x, info_w):
        rounded(draw, [x, info_y, x + w, info_y + 150], radius=14, fill="#ffffff", outline=COL["line"], width=2)
        draw_text(draw, (x + 38, info_y + 43), f"{label}：", fill=COL["teal"], font_obj=F["small_bold"])
        draw_text(draw, (x + 245, info_y + 43), value, fill=COL["ink"], font_obj=F["small"])

    intro_box = [250, 945, 6150, 1253]
    rounded(draw, intro_box, radius=20, fill="#ffffff", outline=COL["line"], width=2)
    draw_text(draw, (intro_box[0] + 42, intro_box[1] + 42), "作品简介", fill=COL["teal"], font_obj=F["body_bold"])
    intro = "桥路慧检是一款面向桥梁、道路与索力场景的土木设施智能检测平台，集成视觉识别、振动频谱分析、结果管理与辅助决策，实现检测、分析、存储到应用的闭环。"
    for i, line in enumerate(wrap_text(draw, intro, F["body"], intro_box[2] - intro_box[0] - 330)):
        draw_text(draw, (intro_box[0] + 330, intro_box[1] + 43 + i * 80), line, fill=COL["ink"], font_obj=F["body"])

    # Workflow: deliberately flat, text-led, no large AI-like icons.
    wf = [250, 1345, 6150, 1865]
    rounded(draw, wf, radius=18, fill="#ffffff", outline=COL["line"], width=2)
    section_title(draw, wf[0] + 44, wf[1] + 42, "系统闭环流程")
    steps = ["现场采集", "视觉识别", "振动频谱分析", "风险评估", "养护决策", "结果归档"]
    node_y = wf[1] + 230
    node_w, node_h = 760, 150
    gap = (wf[2] - wf[0] - 120 - node_w * 6) / 5
    for i, step in enumerate(steps):
        x = int(wf[0] + 60 + i * (node_w + gap))
        fill = COL["teal2"] if i < 3 else (COL["blue2"] if i in (4, 5) else "#fff2e8")
        outline = COL["teal"] if i < 3 else (COL["blue"] if i in (4, 5) else COL["orange"])
        rounded(draw, [x, node_y, x + node_w, node_y + node_h], radius=12, fill=fill, outline=outline, width=3)
        draw_text(draw, (x + 36, node_y + 44), f"{i + 1:02d}", fill=outline, font_obj=F["body_bold"])
        draw_text(draw, (x + 160, node_y + 45), step, fill=COL["ink"], font_obj=F["body_bold"])
        if i < len(steps) - 1:
            ax1 = x + node_w + 24
            ax2 = int(x + node_w + gap - 28)
            ay = node_y + node_h // 2
            draw.line([(ax1, ay), (ax2, ay)], fill="#8799a6", width=5)
            draw.polygon([(ax2, ay), (ax2 - 22, ay - 14), (ax2 - 22, ay + 14)], fill="#8799a6")

    # Evidence screenshots.
    sec_y = 1990
    section_title(draw, 250, sec_y, "真机截图证据链", COL["blue"])
    card_w = 2870
    card_h = 1040
    gx = 160
    gy = 145
    x_left = 250
    x_right = x_left + card_w + gx
    y1 = sec_y + 150
    y2 = y1 + card_h + gy
    paste_card_image(
        im,
        draw,
        [x_left, y1, x_left + card_w, y1 + card_h],
        "道路病害识别",
        REFS / "road_detection_result.jpg",
        COL["teal"],
        "检测框、裂缝类型与风险等级",
    )
    paste_card_image(
        im,
        draw,
        [x_right, y1, x_right + card_w, y1 + card_h],
        "索力频谱分析",
        REFS / "cable_spectrum_analysis.jpg",
        COL["blue"],
        "频谱分量、峰值频率与分析结果",
    )
    paste_card_image(
        im,
        draw,
        [x_left, y2, x_left + card_w, y2 + card_h],
        "决策者仪表盘",
        REFS / "decision_warning_trend.jpg",
        COL["teal"],
        "告警总线、养护方案与风险趋势",
    )
    paste_card_image(
        im,
        draw,
        [x_right, y2, x_right + card_w, y2 + card_h],
        "检测人员工作台",
        REFS / "inspector_workbench.jpg",
        COL["blue"],
        "采集、检测、导出与本地记录",
    )

    # Function modules and highlights.
    lower_y = 4460
    left = [250, lower_y, 3150, 6260]
    right = [3350, lower_y, 6150, 6260]
    rounded(draw, left, radius=18, fill="#ffffff", outline=COL["line"], width=2)
    rounded(draw, right, radius=18, fill="#ffffff", outline=COL["line"], width=2)
    section_title(draw, left[0] + 44, left[1] + 42, "四大功能模块")
    modules = [
        ("检测人员工作台", ["图像/视频采集", "检测记录导出"]),
        ("工程师分析平台", ["桥梁、道路、索力识别", "频谱分量分析"]),
        ("管理员控制台", ["本地模型配置", "预算与风险阈值管理"]),
        ("决策者仪表盘", ["风险预警", "养护方案辅助下发"]),
    ]
    mx, my = left[0] + 70, left[1] + 190
    mw, mh = 1320, 650
    for idx, (name, bullets) in enumerate(modules):
        cx = mx + (idx % 2) * (mw + 90)
        cy = my + (idx // 2) * (mh + 88)
        rounded(draw, [cx, cy, cx + mw, cy + mh], radius=14, fill="#fbfdfe", outline=COL["line"], width=2)
        draw_text(draw, (cx + 48, cy + 42), name, fill=COL["ink"], font_obj=F["body_bold"])
        bullet_list(draw, cx + 58, cy + 175, bullets, color=COL["teal"] if idx % 2 == 0 else COL["blue"], line_gap=92, font_obj=F["small"])

    section_title(draw, right[0] + 44, right[1] + 42, "应用场景与亮点", COL["blue"])
    highlight_cols = [
        ("工程场景", ["桥梁结构巡检", "道路裂缝与坑槽识别", "索力/缆索振动分析"]),
        ("平台亮点", ["本地 SQLite 记录", "阈值化风险关注", "养护方案与预算约束"]),
    ]
    hx = right[0] + 78
    for col, (head, items) in enumerate(highlight_cols):
        cx = hx + col * 1350
        draw_text(draw, (cx, right[1] + 230), head, fill=COL["teal"] if col == 0 else COL["blue"], font_obj=F["body_bold"])
        bullet_list(draw, cx + 6, right[1] + 365, items, color=COL["teal"] if col == 0 else COL["blue"], line_gap=112, font_obj=F["small"])
    rounded(draw, [right[0] + 78, right[1] + 980, right[2] - 78, right[1] + 1600], radius=14, fill=COL["panel2"], outline="#e0eaee", width=2)
    draw_text(draw, (right[0] + 130, right[1] + 1038), "核心闭环", fill=COL["ink"], font_obj=F["body_bold"])
    loop_text = "检测数据从现场采集进入识别与频谱分析，经风险评估形成养护建议，最终归档为可追溯记录。"
    for i, line in enumerate(wrap_text(draw, loop_text, F["small"], right[2] - right[0] - 280)):
        draw_text(draw, (right[0] + 130, right[1] + 1155 + i * 68), line, fill=COL["ink"], font_obj=F["small"])

    # Clean footer: no repeated team/teacher/QR/waveform.
    footer = [250, 6410, 6150, 6610]
    rounded(draw, footer, radius=14, fill="#ffffff", outline=COL["line"], width=2)
    draw_text(draw, (footer[0] + 50, footer[1] + 58), "检测闭环：采集 · 识别 · 分析 · 决策 · 归档", fill=COL["muted"], font_obj=F["small_bold"])
    draw_text(draw, (footer[2] - 50, footer[1] + 58), "2026年广东省大学生计算机设计大赛", fill=COL["muted"], font_obj=F["small_bold"], anchor="ra")

    im.save(OUT_PNG, dpi=DPI, optimize=True)
    im.save(OUT_PDF, "PDF", resolution=DPI[0])
    print(OUT_PNG)
    print(OUT_PDF)


if __name__ == "__main__":
    build()
