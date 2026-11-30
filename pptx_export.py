# -*- coding: utf-8 -*-
"""
数据展示页 → PowerPoint（.pptx）导出

设计约束：这里**不 import Tk / customtkinter**，只吃 `dashboard.py` 的纯数据结果，
所以能被 selfcheck 直接调用，也不会把界面依赖带进导出链路。

每类组件都落成 PowerPoint **原生对象**，不是一张大图：
    数值卡 → 文本框（大数字 + 口径说明）
    透视表 → 原生表格
    图表   → 原生图表（粘到别的 PPT 里还能右键「编辑数据」）
    文字块 → 纯文本框（不铺卡片底，叠在图表上也不会挡住图）
所以在 PPT 里每个卡片、每段文字、每个柱子都能单独选中、改字、改颜色。

坐标映射：画布逻辑坐标 1600×900 直接等比映射到 16:9 幻灯片（13.333×7.5 英寸），
每个组件再向内缩 0.04 英寸，避免边框贴边或相邻组件粘在一起。
"""

from __future__ import annotations

import os
from datetime import datetime

import dashboard as DB

# ---------- 幻灯片尺寸 ----------
SLIDE_W_IN = 13.333
SLIDE_H_IN = 7.5

# 组件四周内缩（英寸）：相邻两块之间因此有 0.08in 的缝，贴边的一块也有 0.04in 留白
TILE_PAD = 0.04
# 卡片内边距
CARD_PAD = 0.12
# 卡片标题行高
HEAD_H = 0.30

# ---------- 颜色（固定浅色：PPT 通常白底，不跟随 App 暗色模式） ----------
C_TEXT = (0x23, 0x23, 0x2B)
C_TEXT_2 = (0x6E, 0x6E, 0x78)
C_TEXT_3 = (0xA8, 0xA8, 0xB2)
C_BORDER = (0xE5, 0xE5, 0xEA)
C_WHITE = (0xFF, 0xFF, 0xFF)
C_ACCENT = (0x52, 0x54, 0xE8)
C_ACCENT_SOFT = (0xEE, 0xEE, 0xFC)

# 组件标题字号 / 正文基准字号
PT_TITLE = 9.0
PT_MIN = 7.5
PT_MAX = 32.0

FONT = "Microsoft YaHei"

_CHART_KIND = {
    "bar": "COLUMN_CLUSTERED",
    "line": "LINE_MARKERS",
    "pie": "PIE",
    "scatter": "XY_SCATTER",
}


# ============================================================
# 可用性
# ============================================================
def available():
    """python-pptx 是否可用（缺了不影响 App 其它功能，导出时再提示）。"""
    try:
        import pptx  # noqa: F401
        return True
    except Exception:
        return False


def install_hint():
    return "pip install python-pptx"


# ============================================================
# 坐标与颜色小工具
# ============================================================
def _inches(gx, gy, gw, gh):
    """格子坐标 → (left, top, width, height) 英寸。"""
    kx = SLIDE_W_IN / float(DB.GRID_COLS)
    ky = SLIDE_H_IN / float(DB.GRID_ROWS)
    left = gx * kx + TILE_PAD
    top = gy * ky + TILE_PAD
    width = max(0.3, gw * kx - TILE_PAD * 2)
    height = max(0.25, gh * ky - TILE_PAD * 2)
    return left, top, width, height


def _rgb(t):
    from pptx.dml.color import RGBColor
    return RGBColor(t[0], t[1], t[2])


def _set_font(run, size, bold=False, color=C_TEXT, font=None):
    """设置字号 / 字体 / 颜色，并把中文（东亚）字形也指到同一套字体。

    python-pptx 的 font.name 只写 a:latin，中文会掉回宋体；
    必须补一个 a:ea（且要排在 a:latin 之后，否则 XML 架构顺序不合法）。
    """
    from pptx.util import Pt
    from pptx.oxml.ns import qn

    face = (font or "").strip() or FONT
    f = run.font
    f.size = Pt(max(PT_MIN, min(PT_MAX, size)))
    f.bold = bold
    f.name = face
    f.color.rgb = _rgb(color)

    rPr = run._r.get_or_add_rPr()
    latin = rPr.find(qn("a:latin"))
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        if latin is not None:
            latin.addnext(ea)
        else:
            rPr.append(ea)
    ea.set("typeface", face)


def _textbox(slide, left, top, width, height, anchor_middle=False):
    from pptx.util import Inches
    from pptx.enum.text import MSO_ANCHOR
    from pptx.enum.text import MSO_AUTO_SIZE

    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    if anchor_middle:
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    return box


def _write(tf, lines, first=True, font=None, align=None):
    """lines: [(text, size, bold, color)]，第一行复用已有的空段落。"""
    for i, (text, size, bold, color) in enumerate(lines):
        p = tf.paragraphs[0] if (first and i == 0) else tf.add_paragraph()
        if align is not None:
            try:
                p.alignment = align
            except Exception:
                pass
        run = p.add_run()
        run.text = str(text)
        _set_font(run, size, bold, color, font)


def _pp_align(key):
    from pptx.enum.text import PP_ALIGN
    return {"center": PP_ALIGN.CENTER,
            "right": PP_ALIGN.RIGHT}.get(key, PP_ALIGN.LEFT)


def _hex_rgb(color):
    """'#RRGGBB' → RGBColor；脏值返回 None（不设颜色就用主题色）。"""
    if not isinstance(color, str):
        return None
    c = color.strip()
    if len(c) != 7 or not c.startswith("#"):
        return None
    try:
        int(c[1:], 16)
    except ValueError:
        return None
    return _rgb((int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)))


def _card(slide, left, top, width, height):
    """卡片底：白底、无边框、小圆角，用来承载图表 / 表格 / 数值。

    刻意不画边框（v3.6）：界面里卡片默认也是无边框的，导出要和屏幕一致，
    白色底只是为了让图表 / 表格落在纯白背景上，不是为了框住内容。
    """
    from pptx.util import Inches
    from pptx.enum.shapes import MSO_SHAPE

    shp = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(left), Inches(top), Inches(width), Inches(height))
    try:
        shp.adjustments[0] = 0.04
    except Exception:
        pass
    shp.fill.solid()
    shp.fill.fore_color.rgb = _rgb(C_WHITE)
    shp.line.fill.background()
    shp.shadow.inherit = False
    if shp.has_text_frame:
        shp.text_frame.text = ""
    return shp


def _card_title(slide, left, top, width, text, spec=None):
    """卡片标题：位置（居左/中/右）、字体、字号都跟配置走。"""
    st = DB.style_of(spec)
    box = _textbox(slide, left + CARD_PAD, top + 0.08,
                   max(0.6, width - CARD_PAD * 2), HEAD_H - 0.08)
    _write(box.text_frame, [(text, st["title_size"], False, C_TEXT_2)],
           font=st["title_font"], align=_pp_align(st["title_align"]))
    return box


def _center_notice(slide, left, top, width, height, text):
    """组件画不出内容时，卡片里给一句人话，而不是让整份导出失败。"""
    box = _textbox(slide, left + CARD_PAD, top + HEAD_H,
                   max(0.6, width - CARD_PAD * 2),
                   max(0.3, height - HEAD_H - CARD_PAD), anchor_middle=True)
    _write(box.text_frame, [(text, 9, False, C_TEXT_3)])


def _err_text(code, lang):
    code = str(code or "no_data")
    if lang == "zh":
        return {
            "no_data": "没有数据",
            "no_column": "还没选统计列",
            "column_missing": "列已不存在",
            "no_rows": "筛选后没有数据",
            "not_numeric": "这一列不是数值，无法聚合",
            "empty": "没有可用的值",
            "div_zero": "分母为 0",
            "no_values": "还没选度量",
            "agg_failed": "聚合失败",
            "pivot_failed": "透视表生成失败",
            "too_many_cols": "列字段只能选一个",
            "scatter_need_axis": "散点图需要数值分类轴",
            "scatter_need_numeric": "散点图的两轴都必须是数值列",
            "categories_capped": "类别过多已截断",
            "series_capped": "系列过多已截断",
            "pie_first_series": "饼图只画第一个系列",
        }.get(code, code)
    return {
        "no_data": "No data",
        "no_column": "No column selected",
        "column_missing": "Column no longer exists",
        "no_rows": "No rows after filtering",
        "not_numeric": "Not a numeric column",
        "empty": "No usable value",
        "div_zero": "Denominator is zero",
        "no_values": "No measure selected",
        "agg_failed": "Aggregation failed",
        "pivot_failed": "Could not build the pivot",
        "too_many_cols": "Only one column field is allowed",
        "scatter_need_axis": "Scatter needs a numeric category axis",
        "scatter_need_numeric": "Scatter needs two numeric columns",
        "categories_capped": "Too many categories, truncated",
        "series_capped": "Too many series, truncated",
        "pie_first_series": "Pie shows only the first series",
    }.get(code, code)


# ============================================================
# 三类组件
# ============================================================
def _add_value(slide, tile, df, lang, left, top, width, height):
    spec = tile.get("spec") or {}
    r = DB.value_card(df, spec, lang)

    usable = max(0.3, height - HEAD_H - CARD_PAD)
    big_pt = max(14.0, min(36.0, usable * 72 * 0.42))

    box = _textbox(slide, left + CARD_PAD, top + HEAD_H,
                   max(0.6, width - CARD_PAD * 2), usable, anchor_middle=True)
    text = r.get("text") or "—"
    hint = r.get("hint") or ""
    if not r.get("ok"):
        hint = _err_text(r.get("error"), lang)

    tf = box.text_frame
    p0 = tf.paragraphs[0]
    run = p0.add_run()
    run.text = str(text)
    _set_font(run, big_pt, True, C_TEXT if r.get("ok") else C_TEXT_3)

    if hint:
        p1 = tf.add_paragraph()
        p1.space_before = 0
        run = p1.add_run()
        run.text = str(hint)
        _set_font(run, 7.5, False, C_TEXT_3)


def _add_pivot(slide, tile, df, lang, left, top, width, height):
    from pptx.util import Inches, Pt

    spec = tile.get("spec") or {}
    pv = DB.pivot_frame(df, spec, lang)
    if pv.get("error"):
        _center_notice(slide, left, top, width, height, _err_text(pv["error"], lang))
        return

    cols = pv.get("columns") or []
    rows = pv.get("rows") or []
    if not cols:
        _center_notice(slide, left, top, width, height, _err_text("no_values", lang))
        return

    body_h = max(0.4, height - HEAD_H - CARD_PAD / 2)
    total_w = max(0.6, width - CARD_PAD * 2)

    # 列太多会被挤成一条条竖排文字（2 个度量 × 5 个渠道就有 10 列），
    # 所以先按「最小可读列宽」截列，最后一列留个「…」说明还有更多。
    FIRST_MIN, VAL_MIN = 0.95, 0.82
    max_cols = 1 + max(1, int((total_w - FIRST_MIN) / VAL_MIN))
    if len(cols) > max_cols:
        keep = max_cols - 1
        cols = [str(c) for c in cols[:keep]] + ["…"]
        rows = [list(r[:keep]) + [""] for r in rows]

    # 表头文字过长同样会把表头折成竖条，截一下
    cols = [str(c) if len(str(c)) <= 14 else str(c)[:13] + "…" for c in cols]

    # PowerPoint 的表格行高是「下限」：内容换行会把行撑高，行数多了整张表会溢出卡片。
    # 按可用高度先截断，末尾留一行省略号说明「还有更多」。
    # 字号由配置决定，行高下限跟着字号走，否则大字号会被压掉半截。
    st = DB.style_of(spec)
    body_pt = max(PT_MIN, min(PT_MAX, float(st["body_size"])))
    HDR_H = max(0.34, body_pt * 1.6 / 72 + 0.06)
    MIN_ROW_H = max(0.20, body_pt * 1.5 / 72 + 0.04)
    avail_h = max(0.4, body_h - HDR_H)
    max_body = max(1, int(avail_h / MIN_ROW_H))
    if len(rows) > max_body:
        rows = rows[:max(0, max_body - 1)] + [["…"] + [""] * (len(cols) - 1)]

    n_body = len(rows)
    n_rows = n_body + 1
    # 行少时把行高提到 0.34in 撑一撑，再多就保持紧凑
    row_h_in = min(max(0.34, MIN_ROW_H), max(MIN_ROW_H, avail_h / max(1, n_body)))
    # 表格整体在卡片里垂直居中，避免小表顶着上边、下方空一大片
    top_off = max(0.0, (body_h - (HDR_H + row_h_in * n_body)) / 2)
    pt = body_pt
    face = st["body_font"]

    shape = slide.shapes.add_table(
        n_rows, len(cols),
        Inches(left + CARD_PAD), Inches(top + HEAD_H + top_off),
        Inches(total_w), Inches(HDR_H + row_h_in * n_body))
    table = shape.table
    try:
        table.first_row = True
        table.horz_banding = False
    except Exception:
        pass

    # 列宽：先给每列一个保底宽度，剩下的按内容长度分；否则按纯比例分配时
    # 短列会被压到 0.4in，8pt 的数字都挤成两三行。
    MIN_COL_W = 0.68
    weights = []
    for i, c in enumerate(cols):
        longest = len(str(c))
        for r in rows[:40]:
            if i < len(r):
                longest = max(longest, len(str(r[i])))
        weights.append(max(4, min(24, longest)))
    wsum = float(sum(weights)) or 1.0

    floor_w = min(MIN_COL_W, total_w / max(1, len(cols)))
    extra = max(0.0, total_w - floor_w * len(cols))
    widths = [floor_w + extra * w / wsum for w in weights]
    scale = total_w / max(0.01, sum(widths))
    for i, w in enumerate(widths):
        try:
            table.columns[i].width = Inches(w * scale)
        except Exception:
            pass
    try:
        table.rows[0].height = Inches(HDR_H)
        for ri in range(1, n_rows):
            table.rows[ri].height = Inches(row_h_in)
    except Exception:
        pass

    # 表头
    for ci, name in enumerate(cols):
        cell = table.cell(0, ci)
        cell.fill.solid()
        cell.fill.fore_color.rgb = _rgb(C_ACCENT_SOFT)
        cell.margin_left = cell.margin_right = Inches(0.05)
        cell.margin_top = cell.margin_bottom = Inches(0.01)
        cell.text = ""
        p = cell.text_frame.paragraphs[0]
        run = p.add_run()
        run.text = str(name)
        _set_font(run, pt, True, C_TEXT, face)

    # 数据行
    for ri, row in enumerate(rows, start=1):
        # 总计行：中英文标签都算（dashboard.total_label 决定第一格写什么）
        is_total = bool(row) and str(row[0]).strip().upper() in ("TOTAL", "总计", "合计")
        for ci in range(len(cols)):
            cell = table.cell(ri, ci)
            cell.fill.solid()
            cell.fill.fore_color.rgb = _rgb((0xFA, 0xFA, 0xFB) if is_total else C_WHITE)
            cell.margin_left = cell.margin_right = Inches(0.05)
            cell.margin_top = cell.margin_bottom = Inches(0.01)
            cell.text = ""
            p = cell.text_frame.paragraphs[0]
            run = p.add_run()
            run.text = str(row[ci]) if ci < len(row) else ""
            _set_font(run, pt, is_total, C_TEXT if not is_total else C_TEXT_2, face)


def _add_chart(slide, tile, df, lang, left, top, width, height):
    from pptx.util import Inches, Pt
    from pptx.chart.data import CategoryChartData, XyChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION

    spec = tile.get("spec") or {}
    ctype = str(spec.get("ctype", "bar"))
    data = DB.chart_series(df, spec, lang)
    if data.get("error"):
        _center_notice(slide, left, top, width, height, _err_text(data["error"], lang))
        return

    series = data.get("series") or []
    x_labels = data.get("x") or []
    if not series:
        _center_notice(slide, left, top, width, height, _err_text("no_values", lang))
        return

    body_left = left + CARD_PAD * 0.5
    body_top = top + HEAD_H
    body_w = max(0.8, width - CARD_PAD)
    body_h = max(0.6, height - HEAD_H - CARD_PAD * 0.5)

    kind_name = _CHART_KIND.get(ctype, "COLUMN_CLUSTERED")
    chart_type = getattr(XL_CHART_TYPE, kind_name, XL_CHART_TYPE.COLUMN_CLUSTERED)

    try:
        if ctype == "scatter":
            cd = XyChartData()
            for s in series[:6]:
                xs = s.get("x") or []
                ys = s.get("values") or []
                ser = cd.add_series(str(s.get("name", "")))
                for xv, yv in zip(xs, ys):
                    if xv is None or yv is None:
                        continue
                    ser.add_data_point(float(xv), float(yv))
        else:
            cd = CategoryChartData()
            cd.categories = [str(c) for c in x_labels] or ["TOTAL"]
            for s in series[:8]:
                vals = [float(v) if v is not None else None for v in (s.get("values") or [])]
                cd.add_series(str(s.get("name", "")), vals)

        gf = slide.shapes.add_chart(chart_type, Inches(body_left), Inches(body_top),
                                    Inches(body_w), Inches(body_h), cd)
    except Exception as e:
        _center_notice(slide, left, top, width, height, str(e)[:120])
        return

    chart = gf.chart
    st = DB.style_of(spec)
    face = st["body_font"] or FONT
    fs = max(PT_MIN, min(PT_MAX, float(st["body_size"])))
    small = max(PT_MIN, fs - 1)
    try:
        chart.has_title = False
        chart.font.size = Pt(small)
        chart.font.name = face
        chart.font.color.rgb = _rgb(C_TEXT_2)
    except Exception:
        pass

    multi = len(series) > 1 and ctype != "pie"
    try:
        chart.has_legend = bool(multi)
        if multi:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
            chart.legend.font.size = Pt(small)
            chart.legend.font.name = face
    except Exception:
        pass

    try:
        plot = chart.plots[0]
        if ctype == "bar":
            plot.gap_width = 60
            plot.has_data_labels = len(series) == 1 and len(x_labels) <= 12
            if plot.has_data_labels:
                plot.data_labels.font.size = Pt(small)
                plot.data_labels.font.name = face
                plot.data_labels.number_format = "0.##"
                plot.data_labels.number_format_is_linked = False
        elif ctype == "pie":
            plot.has_data_labels = True
            plot.data_labels.show_percentage = True
            plot.data_labels.show_value = False
            plot.data_labels.font.size = Pt(small)
            plot.data_labels.font.name = face
    except Exception:
        pass

    _apply_chart_colors(chart, spec, ctype)


def _apply_chart_colors(chart, spec, ctype):
    """把配色应用到 PPT 原生图表上，和应用里的默认配色保持一致。

    以前只在用户手动挑过色时才上色，没挑就留 PowerPoint 主题色 —— 于是
    应用里一张彩色柱状图导到 PPT 变成一片蓝。现在默认也走 dash_chart 的
    同一套色板：单系列（柱状/饼图）按元素一色，多系列按系列一色。
    """
    # dash_chart 住在 ui/ 里：应用内是包内导入，selfcheck 里是顶层导入，
    # 两种路径都要能拿到（这里只取纯函数与色板，不会把 Tk 带进来）。
    try:
        from ui import dash_chart as DC
    except Exception:
        try:
            import dash_chart as DC
        except Exception:
            return

    colors = spec.get("colors") or {}
    if not isinstance(colors, dict):
        colors = {}
    try:
        nser = len(list(chart.series))
    except Exception:
        return
    for i in range(nser):
        try:
            s = chart.series[i]
        except Exception:
            continue
        s_rgb = _hex_rgb(colors.get(f"s{i}")) or _hex_rgb(
            DC.DEFAULT_PALETTE[i % len(DC.DEFAULT_PALETTE)])
        if s_rgb is not None and not (ctype in ("bar", "pie") and nser <= 1):
            # 单系列柱/饼要逐元素上色，系列整体色留给逐元素循环决定
            try:
                if ctype == "line":
                    s.format.line.color.rgb = s_rgb
                else:
                    s.format.fill.solid()
                    s.format.fill.fore_color.rgb = s_rgb
            except Exception:
                pass
        # 单系列时逐元素上色（柱子 / 扇区）
        if ctype in ("bar", "pie") and nser <= 1:
            try:
                npts = len(list(s.points))
            except Exception:
                npts = 0
            for j in range(npts):
                rgb = _hex_rgb(colors.get(f"i{j}")) or _hex_rgb(
                    DC.default_item_color(1, 0, j))
                if rgb is None:
                    continue
                try:
                    pt = s.points[j]
                    pt.format.fill.solid()
                    pt.format.fill.fore_color.rgb = rgb
                except Exception:
                    pass


def _add_text(slide, tile, left, top, width, height, lang="zh"):
    """文字块 → 纯文本框（不铺卡片底）。

    不画白底是刻意的：文字块在画布上经常叠在图表上，PPT 里也必须透出下面的图，
    否则一块白板会把图盖掉一半。
    """
    from pptx.enum.text import PP_ALIGN

    spec = tile.get("spec") or {}
    st = DB.style_of(spec)
    text = str(spec.get("text") or "")
    if not text.strip():
        return

    pad = CARD_PAD * 0.5
    box = _textbox(slide, left + pad, top + pad,
                   max(0.4, width - pad * 2), max(0.3, height - pad * 2))
    lines = [(ln, st["body_size"], False, C_TEXT) for ln in text.splitlines()]
    if not lines:
        return
    _write(box.text_frame, lines, font=st["body_font"], align=PP_ALIGN.LEFT)


# ============================================================
# 入口
# ============================================================
def export_deck(path, layout, df, lang="zh", title=None):
    """把整张画布导出成一页 16:9 的 .pptx。

    path:    目标文件路径（目录不存在会尝试创建）
    layout:  {"tiles": [...], "show_grid": bool}，即 DashboardPage.get_layout()
    df:      数据处理页当前视图（SQL 结果 ∩ 字段勾选）
    返回 (ok, msg)：成功时 msg 是文件路径，失败时是错误说明。
    """
    if not available():
        return False, "missing_dependency"

    tiles = [t for t in ((layout or {}).get("tiles") or []) if isinstance(t, dict)]
    if not tiles:
        return False, "empty"

    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
    except Exception as e:
        return False, str(e)

    try:
        prs = Presentation()
        prs.slide_width = Inches(SLIDE_W_IN)
        prs.slide_height = Inches(SLIDE_H_IN)
        slide = prs.slides.add_slide(prs.slide_layouts[6])   # 6 = 空白版式

        # 背景：纯白（PPT 默认主题可能是灰底）
        try:
            bg = slide.background
            bg.fill.solid()
            bg.fill.fore_color.rgb = _rgb(C_WHITE)
        except Exception:
            pass

        def _place(tile):
            kind = tile.get("kind")
            left, top, width, height = _inches(
                DB._i(tile.get("gx", 0)), DB._i(tile.get("gy", 0)),
                DB._i(tile.get("gw", DB.MIN_W)), DB._i(tile.get("gh", DB.MIN_H)))

            # 文字块：纯文本框、无卡片底，永远最后画（= 落在最上层）
            if kind == DB.TILE_TEXT:
                _add_text(slide, tile, left, top, width, height, lang)
                return

            _card(slide, left, top, width, height)
            _card_title(slide, left, top, width, DB.tile_title(tile, lang),
                        tile.get("spec"))

            if kind == DB.TILE_VALUE:
                _add_value(slide, tile, df, lang, left, top, width, height)
            elif kind == DB.TILE_PIVOT:
                _add_pivot(slide, tile, df, lang, left, top, width, height)
            else:
                _add_chart(slide, tile, df, lang, left, top, width, height)

        # 两轮：先图表 / 表格 / 数值，再文字块。
        # PowerPoint 的形状顺序就是图层顺序，这样文字和屏幕上一样压在最上面。
        for tile in [t for t in tiles if t.get("kind") != DB.TILE_TEXT]:
            _place(tile)
        for tile in [t for t in tiles if t.get("kind") == DB.TILE_TEXT]:
            _place(tile)

        folder = os.path.dirname(os.path.abspath(path))
        if folder and not os.path.isdir(folder):
            os.makedirs(folder, exist_ok=True)
        prs.save(path)
        return True, path
    except PermissionError:
        return False, "permission_denied"
    except Exception as e:
        return False, str(e)


def default_filename():
    return "CioData-看板-%s.pptx" % datetime.now().strftime("%Y%m%d")
