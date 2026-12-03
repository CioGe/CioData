# -*- coding: utf-8 -*-
"""
展示页图表画法（卡片 + 配置窗口预览共用一套）

抽出来的原因：展示页卡片和配置对话框里的预览必须画得**一模一样**，
否则用户配好颜色/字号后，卡片上又是另一个样子。这里只做「拿到数据 → 画到
给定的 Axes 上」，不创建窗口、不读全局状态，可被 selfcheck 直接调用。

spec 里与外观相关的字段（都可缺省）：
  title_align  "left" | "center" | "right"   标题对齐（由调用方的标题控件负责）
  title_font / title_size                    标题字体字号（同上）
  body_font / body_size                      图内文字字体字号（刻度 / 图例 / 轴名）
  colors       {"s0": "#RRGGBB", "i3": "#RRGGBB"}
               s{i} = 第 i 个系列的默认色；i{j} = 第 j 个元素的色（盖过系列色）
  labels       {"show": bool, "size": 0|5..28, "offsets": {"l0.2": [dx, dy]}}
               数值标注：是否显示 / 字号（0 = 跟随图内文字 −1）/ 拖动后的位置（pt）
  cats         {"show": bool, "size": 0|5..28, "offsets": {"c0.2": [dx, dy]}}
               分类文字（饼图外圈标签、柱折线的 x 轴分类名）：是否显示 / 字号
               （0 = 跟随图内文字）/ 拖动后的位置（pt，叠在 transform 上，不改布局）
"""

from __future__ import annotations

import math

DEFAULT_PALETTE = ["#5254E8", "#0EA5E9", "#10B981", "#F59E0B", "#EF4444",
                   "#8B5CF6", "#14B8A6", "#EC4899", "#84CC16", "#F97316"]

TITLE_ALIGNS = ("left", "center", "right")
DEFAULT_BODY_SIZE = 9
DEFAULT_TITLE_SIZE = 10


def _hex(color, fallback):
    """只接受 #RRGGBB；脏数据（空串 / None / 拼错）一律回退，画图不能因为配色崩掉。"""
    if not isinstance(color, str):
        return fallback
    c = color.strip()
    if len(c) == 7 and c.startswith("#"):
        try:
            int(c[1:], 16)
            return c.upper()
        except ValueError:
            return fallback
    if len(c) == 4 and c.startswith("#"):        # #abc → #AABBCC
        try:
            int(c[1:], 16)
            return "#" + "".join(ch * 2 for ch in c[1:]).upper()
        except ValueError:
            return fallback
    return fallback


def series_color(spec, i):
    colors = spec.get("colors") or {}
    return _hex(colors.get(f"s{i}"), DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)])


def default_item_color(k, i, j):
    """没有用户配色时，第 i 个系列第 j 个元素该用什么颜色。

    k = 系列数。**单系列按元素走色板**（一根柱子一个颜色），否则整张图
    会是一片同色靛蓝，读不出「哪个分类是哪个」；多系列时按系列取色，
    同一系列内部保持同色、靠图例区分——多系列再逐元素乱配才真的看不懂。
    """
    if k <= 1:
        return DEFAULT_PALETTE[j % len(DEFAULT_PALETTE)]
    return DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)]


def item_color(spec, i, j, k=1):
    """第 i 个系列第 j 个元素的颜色：元素色 > 系列色 > 默认（按 k 判断）。"""
    colors = spec.get("colors") or {}
    return _hex(colors.get(f"i{j}"), default_item_color(k, i, j))


def body_size(spec):
    try:
        return max(5, min(28, int(spec.get("body_size") or DEFAULT_BODY_SIZE)))
    except Exception:
        return DEFAULT_BODY_SIZE


# ---------- 数据标注（数值标签） ----------
DEFAULT_LABEL_PAD = 6      # 默认离柱子顶端 6pt
MAX_LABELS = 40            # 超过就不画：宁可没有，也不要糊成一团


def label_spec(spec):
    """把 spec["labels"] 洗成可靠结构。

    show     是否画数值标注
    size     标注字号（0 = 跟随图内文字字号 - 1）
    offsets  {"i{j}": [dx, dy]} —— 拖动过的位置，单位是 pt（偏移点）
    """
    raw = spec.get("labels")
    raw = raw if isinstance(raw, dict) else {}
    offsets = raw.get("offsets")
    if not isinstance(offsets, dict):
        offsets = {}
    try:
        size = int(raw.get("size") or 0)
    except Exception:
        size = 0
    return {"show": bool(raw.get("show", True)), "size": size, "offsets": offsets}


def label_size(spec):
    ls = label_spec(spec)
    if ls["size"] > 0:
        return max(5, min(28, ls["size"]))
    return max(6, body_size(spec) - 1)


def label_offset(spec, key):
    """某个标注的偏移（pt）；没拖过就用默认位置。

    柱/折线的标注画在图形上方，默认再往上让 6pt 免得压住线；饼图的百分比本来
    就落在扇区里，默认偏移必须是 0 —— 否则一打开图，所有百分比都会整体上移。
    """
    val = label_spec(spec)["offsets"].get(key)
    try:
        return float(val[0]), float(val[1])
    except Exception:
        return 0.0, label_default_pad(spec)


def label_default_pad(spec):
    """没拖动过时，标注相对锚点的默认偏移（pt）。饼图为 0，其余 6。"""
    try:
        if str(spec.get("ctype") or "") == "pie":
            return 0.0
    except Exception:
        pass
    return float(DEFAULT_LABEL_PAD)


def _draw_labels(ax, items, spec, color, va="bottom"):
    """画数值标注；items = [(x, y, 文本, 键)]，键形如 i3（第 0 系列第 3 个元素）。

    饼图的锚点就在扇区中间，文字要以锚点为中心（va="center"），不然会往上顶。
    """
    if not items or len(items) > MAX_LABELS:
        return []
    ls = label_size(spec)
    out = []
    for xv, yv, txt, key in items:
        dx, dy = label_offset(spec, key)
        try:
            t = ax.annotate(
                txt, xy=(xv, yv), xytext=(dx, dy), textcoords="offset points",
                ha="center", va=va, fontsize=ls, color=color,
                annotation_clip=False,
            )
            t.set_gid(key)
            out.append(t)
        except Exception:
            pass
    return out


# ---------- 分类文字（饼图外圈标签 / 柱折线的 x 轴分类名） ----------
# 和数值标注是两套东西：数值标注是我们自己 annotate 出来的，动 set_position 就行；
# 分类文字由 matplotlib 自己摆（饼图 labeldistance、轴刻度），动 set_position 没用，
# 下次 draw 还会被拉回去。所以这里改成「叠一个 pt 偏移 transform」——位置照旧由
# matplotlib 算，抬手只改偏移量，既不破坏布局也不会跟坐标系脱节。
def cat_spec(spec):
    """spec["cats"] 洗成 {"show": bool, "size": int, "offsets": {}}；size=0 表示跟随图内字号。"""
    raw = spec.get("cats")
    raw = raw if isinstance(raw, dict) else {}
    offs = raw.get("offsets")
    if not isinstance(offs, dict):
        offs = {}
    try:
        size = int(raw.get("size") or 0)
    except Exception:
        size = 0
    show = raw.get("show")
    return {"show": True if show is None else bool(show),
            "size": size, "offsets": offs}


def cat_size(spec):
    cs = cat_spec(spec)
    if cs["size"] > 0:
        return max(5, min(28, cs["size"]))
    return body_size(spec)


def cat_offset(spec, key):
    val = cat_spec(spec)["offsets"].get(key)
    try:
        return float(val[0]), float(val[1])
    except Exception:
        return 0.0, 0.0


def cat_apply(text, dx, dy, base=None):
    """把 pt 偏移叠加到分类文字的 transform 上；返回它原本的 transform。

    base 传进来时可以避免「连续拖动把偏移累加」——调用方在按下时记一次原始
    transform，之后每次移动都从它重新叠。
    """
    from matplotlib.transforms import ScaledTranslation
    b = base if base is not None else text.get_transform()
    try:
        text.set_transform(b + ScaledTranslation(
            dx / 72.0, dy / 72.0, text.figure.dpi_scale_trans))
    except Exception:
        pass
    return b


def apply_cat_offset(text, spec, key, base=None):
    """按 spec["cats"]["offsets"] 给分类文字归位（每次重画时调一次）。"""
    dx, dy = cat_offset(spec, key)
    return cat_apply(text, dx, dy, base)


def title_size(spec):
    try:
        return max(6, min(40, int(spec.get("title_size") or DEFAULT_TITLE_SIZE)))
    except Exception:
        return DEFAULT_TITLE_SIZE


def _short(v, lang="zh"):
    try:
        a = abs(v)
        if lang == "zh":
            if a >= 1e8:
                return f"{v / 1e8:.1f}亿"
            if a >= 1e4:
                return f"{v / 1e4:.1f}万"
        else:
            if a >= 1e9:
                return f"{v / 1e9:.1f}B"
            if a >= 1e6:
                return f"{v / 1e6:.1f}M"
            if a >= 1e3:
                return f"{v / 1e3:.1f}K"
        if a >= 1000:
            return f"{v:,.0f}"
        return f"{v:g}"
    except Exception:
        return str(v)


def draw_chart(ax, fig, data, spec, style=None):
    """把 DB.chart_series() 的结果画到 ax 上。

    style: {"surface": "#fff", "text": "#23232B", "muted": "#6E6E78",
            "grid": "#E9E9EF", "lang": "zh"}
    出错时抛 ValueError，由调用方翻译成界面文案。
    """
    import matplotlib.ticker as mticker

    st = style or {}
    fg = st.get("text", "#23232B")
    muted = st.get("muted", "#6E6E78")
    grid_c = st.get("grid", "#E9E9EF")
    surface = st.get("surface", "#FFFFFF")
    lang = st.get("lang", "zh")
    fs = body_size(spec)
    font = spec.get("body_font") or None

    x = data.get("x") or []
    series = data.get("series") or []
    ctype = spec.get("ctype", "bar")
    if not series:
        raise ValueError("no series")
    _cat = cat_spec(spec)

    # 统一文字族：body_font 只影响图内文字，不影响窗口
    if font:
        for target in (ax.xaxis.label, ax.yaxis.label):
            target.set_fontfamily(font)

    ax.set_facecolor(surface)
    for spine in ("top", "right"):
        if spine in ax.spines:
            ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        if spine in ax.spines:
            ax.spines[spine].set_color(grid_c)
    tick_kw = {"colors": fg, "labelsize": fs}
    if font:
        tick_kw["labelfontfamily"] = font
    ax.tick_params(**tick_kw)
    ax.grid(axis="y", color=grid_c, linestyle=":", linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)

    if ctype == "pie":
        pairs = [(i, v) for i, v in enumerate(series[0]["values"]) if v and v > 0]
        if not pairs:
            raise ValueError("pie needs positive values")
        pairs = pairs[:12]
        vals = [v for _i, v in pairs]
        labels = [x[i] if i < len(x) else str(i) for i, _v in pairs]
        cols = [item_color(spec, 0, i) for i, _v in pairs]
        show = label_spec(spec)["show"]
        ax.grid(False)
        # 百分比不走 autopct：autopct 生成的文字没有 gid、位置也由 matplotlib
        # 自己算，用户拖不动。这里改成自己的 annotate，和柱/折线同一套标注机制。
        _before = list(ax.texts)
        _res = ax.pie(
            vals, labels=labels if _cat["show"] else None, autopct=None,
            textprops={"fontsize": fs, "color": fg,
                       **({"family": font} if font else {})},
            colors=cols, startangle=90, counterclock=False)
        wedges = getattr(_res, "wedges", None)
        if wedges is None:      # 老版本返回元组 (wedges, texts[, autotexts])
            wedges = _res[0]
        # pie 的标签文字各版本归属不一样（3.11 的 PieContainer.texts 是空壳，
        # 真正的 Text 直接进了 ax.texts），用「调用前后差集」最稳。
        cat_texts = [t for t in ax.texts if t not in _before]
        # 扇区按顺序打上标记，配置窗口据此知道用户点的是哪一块
        for j, wedge in enumerate(ax.patches):
            wedge.set_gid(f"s0|i{j}")
        # 分类名（外圈文字）：可单独调字号、可拖动
        _csz = cat_size(spec)
        for j, t in enumerate(cat_texts):
            try:
                t.set_gid(f"c0.{j}")
                t.set_fontsize(_csz)
                apply_cat_offset(t, spec, f"c0.{j}")
            except Exception:
                pass
        ax.axis("equal")
        if show:
            total = float(sum(vals)) or 1.0
            items = []
            for j, (_idx, v) in enumerate(pairs):
                try:
                    w = wedges[j]
                    # 扇区角度中点 → 扇区内的百分比位置（与 autopct 的
                    # pctdistance=0.6 一致），拖动偏移直接叠在这个锚点上
                    mid = math.radians((w.theta1 + w.theta2) / 2.0)
                    items.append((0.6 * math.cos(mid), 0.6 * math.sin(mid),
                                  "%1.0f%%" % (100.0 * v / total), f"l0.{j}"))
                except Exception:
                    continue
            _draw_labels(ax, items, spec, fg, va="center")
        return ax

    if ctype == "scatter":
        legend_kw = {"fontsize": max(5, fs - 1), "frameon": False, "labelcolor": fg}
        if font:
            legend_kw["prop"] = {"family": font, "size": max(5, fs - 1)}
            legend_kw.pop("fontsize", None)
        for i, s in enumerate(series):
            coll = ax.scatter(s.get("x") or [], s["values"], s=max(6, fs * 1.6),
                              color=series_color(spec, i), alpha=0.75,
                              label=s["name"], edgecolors="none")
            coll.set_gid(f"s{i}")
        if len(series) > 1:
            ax.legend(**legend_kw)
        ax.grid(True, color=grid_c, linestyle=":", linewidth=0.7, alpha=0.8)
        return ax

    n = len(x)
    if n == 0:
        raise ValueError("no categories")

    # 数值标注：柱/折线都画，位置可被用户在预览里拖开（spec.labels.offsets）
    show_labels = label_spec(spec)["show"]
    label_items = []          # [(x, y, 文本, 键)]

    if ctype == "line":
        for i, s in enumerate(series):
            ln, = ax.plot(range(n), s["values"], marker="o",
                          markersize=max(2, fs / 2.6),
                          linewidth=1.6, color=series_color(spec, i),
                          label=s["name"])
            ln.set_gid(f"s{i}")
            for j, v in enumerate(s["values"]):
                if v is None or v != v:
                    continue
                # 标注的键带系列号：多系列时 i{j} 会重复，位置就串了
                label_items.append((j, v, _short(v, lang), f"l{i}.{j}"))
        ax.set_xticks(range(n))
    else:  # bar
        import numpy as np
        k = len(series)
        width = 0.8 / max(1, k)
        base = np.arange(n)
        for i, s in enumerate(series):
            vals = [0 if v is None else v for v in s["values"]]
            cols = [item_color(spec, i, j, k) for j in range(len(vals))]
            xpos = base + (i - (k - 1) / 2) * width
            bars = ax.bar(xpos, vals, width=width * 0.92,
                          color=cols, label=s["name"])
            for j, bar in enumerate(bars):
                bar.set_gid(f"s{i}|i{j}")
            for j, v in enumerate(s["values"]):
                if v is None or v != v:
                    continue
                label_items.append((float(xpos[j]), v, _short(v, lang),
                                    f"l{i}.{j}"))
        ax.set_xticks(base)

    if show_labels and label_items:
        _draw_labels(ax, label_items, spec, fg)
        # 顶到框顶的那根柱子，标注会顶出坐标区；给顶部留一成余量
        try:
            lo, hi = ax.get_ylim()
            if lo >= 0:
                ax.set_ylim(lo, hi + (hi - lo) * 0.10)
        except Exception:
            pass

    labels = [str(v) for v in x]
    rot = 35 if len(labels) > 10 else 0
    if _cat["show"]:
        ax.set_xticklabels(labels, rotation=rot, ha="right" if rot else "center",
                           fontsize=max(5, fs - (1 if rot else 0)))
    else:
        # 分类名隐藏：刻度必须显式置空，否则 matplotlib 会掉出数字刻度
        ax.set_xticklabels([""] * len(labels))
    if font:
        for lb in ax.get_xticklabels():
            lb.set_fontfamily(font)

    if len(series) > 1:
        legend_kw = {"fontsize": max(5, fs - 1), "frameon": False,
                     "labelcolor": fg, "ncol": min(3, len(series))}
        if font:
            legend_kw["prop"] = {"family": font, "size": max(5, fs - 1)}
            legend_kw.pop("fontsize", None)
        ax.legend(**legend_kw)
    ax.yaxis.set_major_formatter(
        mticker.FuncFormatter(lambda v, _p: _short(v, lang)))
    try:
        fig.tight_layout(pad=0.6)
    except Exception:
        pass

    # x 轴分类名：可单独调字号、可拖动（位置仍由 axis 摆，只叠一个 pt 偏移）
    for j, lb in enumerate(ax.get_xticklabels()):
        try:
            key = f"c{j}"
            lb.set_gid(key)
            if _cat["size"] > 0:
                lb.set_fontsize(cat_size(spec))
            apply_cat_offset(lb, spec, key)
        except Exception:
            pass
    return ax
