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
"""

from __future__ import annotations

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


def item_color(spec, i, j):
    """第 i 个系列第 j 个元素的颜色：元素色 > 系列色 > 色板。"""
    colors = spec.get("colors") or {}
    return _hex(colors.get(f"i{j}"), series_color(spec, i))


def body_size(spec):
    try:
        return max(5, min(28, int(spec.get("body_size") or DEFAULT_BODY_SIZE)))
    except Exception:
        return DEFAULT_BODY_SIZE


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
        ax.grid(False)
        ax.pie(
            vals, labels=labels, autopct="%1.0f%%",
            textprops={"fontsize": fs, "color": fg,
                       **({"family": font} if font else {})},
            colors=cols, startangle=90, counterclock=False)
        # 扇区按顺序打上标记，配置窗口据此知道用户点的是哪一块
        for j, wedge in enumerate(ax.patches):
            wedge.set_gid(f"s0|i{j}")
        ax.axis("equal")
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

    if ctype == "line":
        for i, s in enumerate(series):
            ln, = ax.plot(range(n), s["values"], marker="o",
                          markersize=max(2, fs / 2.6),
                          linewidth=1.6, color=series_color(spec, i),
                          label=s["name"])
            ln.set_gid(f"s{i}")
        ax.set_xticks(range(n))
    else:  # bar
        import numpy as np
        k = len(series)
        width = 0.8 / max(1, k)
        base = np.arange(n)
        for i, s in enumerate(series):
            vals = [0 if v is None else v for v in s["values"]]
            cols = [item_color(spec, i, j) for j in range(len(vals))]
            bars = ax.bar(base + (i - (k - 1) / 2) * width, vals, width=width * 0.92,
                          color=cols, label=s["name"])
            for j, bar in enumerate(bars):
                bar.set_gid(f"s{i}|i{j}")
        ax.set_xticks(base)

    labels = [str(v) for v in x]
    rot = 35 if len(labels) > 10 else 0
    ax.set_xticklabels(labels, rotation=rot, ha="right" if rot else "center",
                       fontsize=max(5, fs - (1 if rot else 0)))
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
    return ax
