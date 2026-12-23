# -*- coding: utf-8 -*-
"""
数据展示页 · 纯逻辑层

职责：网格坐标换算与吸附、数值卡计算、透视表聚合、图表系列构造、布局序列化。
刻意不 import Tk / matplotlib / i18n，便于 selfcheck 直接调用，也便于单元测试。
UI 层（ui/dashboard_page.py）只负责画出来和收事件。
"""

from __future__ import annotations

import math

import pandas as pd

# ---------- 画布坐标系 ----------
# 逻辑坐标固定 1600x900（16:9）。窗口缩放时只改渲染缩放比例，
# 组件位置/尺寸永远以逻辑单位与格子数存储，天然自适应。
GRID_COLS = 40
GRID_ROWS = 22
LOGIC_W = 1600.0
LOGIC_H = 900.0
CELL_W = LOGIC_W / GRID_COLS       # 40.0
CELL_H = LOGIC_H / GRID_ROWS       # 40.909...

MIN_W = 4          # 组件最小宽度（格）——图表 / 表格 / KPI 要有位置放坐标轴和表头
MIN_H = 3          # 组件最小高度（格）

# 文字块不是数据卡片：没有表头、没有坐标轴，缩小到 2×2（共 4 格）仍然是一块
# 能看清的标注。用户常把它当图上的小注记用，卡在 4×3 会白白盖住底下的图。
MIN_TEXT_W = 2     # 文字块最小宽度（格）
MIN_TEXT_H = 2     # 文字块最小高度（格）

# ---------- 组件类型 ----------
TILE_VALUE = "value"
TILE_CHART = "chart"
TILE_PIVOT = "pivot"
TILE_TEXT = "text"
TILE_KINDS = (TILE_VALUE, TILE_CHART, TILE_PIVOT, TILE_TEXT)

# ---------- 取数方式 ----------
AGG_OPS = ("sum", "avg", "max", "min", "count")
COND_OPS = ("none", "eq", "gt", "ge", "lt", "le", "ne")
TEXT_MODES = ("exact", "contains", "not_contains")

CHART_TYPES = ("bar", "line", "pie", "scatter")

_PANDAS_AGG = {"sum": "sum", "avg": "mean", "max": "max", "min": "min", "count": "count"}

# 维度缺失值的展示键。pandas 3 的 astype(str) 会保留 NaN 而不是转成 "nan"，
# 若不显式填充，分组索引里会混入 NaN，与显示文本、.loc 查找全部对不上。
EMPTY_KEY = "—"


def _as_key(s: pd.Series) -> pd.Series:
    """维度列 → 分组/显示统一使用的字符串键（缺失值统一成 EMPTY_KEY）。"""
    out = s.astype(str)
    try:
        out = out.where(s.notna(), EMPTY_KEY)
    except Exception:
        pass
    return out


# ============================================================
# 网格 / 坐标
# ============================================================
def _i(v, default=0):
    try:
        return int(round(float(v)))
    except Exception:
        return default


def min_size(kind):
    """某类组件的最小尺寸（格）。

    文字块可以比图表小得多——它是标注，不是带坐标轴的卡片。夹紧、缩放、
    落盘清洗都必须走这一处，否则存档里的 2 格文字块会被读回时悄悄涨回 4 格。
    """
    if kind == TILE_TEXT:
        return MIN_TEXT_W, MIN_TEXT_H
    return MIN_W, MIN_H


def clamp_grid(gx, gy, gw, gh, min_w=None, min_h=None):
    """把格子坐标夹回画布内，并保证最小尺寸。返回 (gx, gy, gw, gh)。

    min_w / min_h 不传时用全局下限；调用方知道组件类型时应传 min_size(kind)，
    这样文字块才能缩到 2×2。
    """
    mw = MIN_W if min_w is None else max(1, _i(min_w, MIN_W))
    mh = MIN_H if min_h is None else max(1, _i(min_h, MIN_H))
    gw = max(mw, min(GRID_COLS, _i(gw, mw)))
    gh = max(mh, min(GRID_ROWS, _i(gh, mh)))
    gx = max(0, min(GRID_COLS - gw, _i(gx)))
    gy = max(0, min(GRID_ROWS - gh, _i(gy)))
    return gx, gy, gw, gh


def grid_to_logic(gx, gy, gw, gh):
    """格子 → 逻辑像素（画布左上为原点）。"""
    gx, gy, gw, gh = clamp_grid(gx, gy, gw, gh)
    return {
        "x": round(gx * CELL_W, 2),
        "y": round(gy * CELL_H, 2),
        "w": round(gw * CELL_W, 2),
        "h": round(gh * CELL_H, 2),
    }


def logic_to_grid(x, y, w, h):
    """逻辑像素 → 最近的格子（四舍五入 = 吸附）。"""
    gx = _i(float(x or 0) / CELL_W)
    gy = _i(float(y or 0) / CELL_H)
    gw = _i(float(w or 0) / CELL_W)
    gh = _i(float(h or 0) / CELL_H)
    return clamp_grid(gx, gy, gw, gh)


def snap(gx, gy, gw, gh):
    """拖动/缩放落点吸附：输入可能是小数格，四舍五入后夹紧。"""
    return clamp_grid(_i(gx), _i(gy), _i(gw), _i(gh))


def find_free_slot(tiles, gw, gh):
    """从左上扫到右下，找第一块不重叠的空位（逐格扫描，880 格以内很快）。"""
    gw, gh = max(MIN_W, _i(gw)), max(MIN_H, _i(gh))
    occupied = [[False] * GRID_COLS for _ in range(GRID_ROWS)]
    for t in tiles or []:
        gx, gy, tw, th = clamp_grid(t.get("gx", 0), t.get("gy", 0),
                                    t.get("gw", MIN_W), t.get("gh", MIN_H))
        for r in range(gy, min(GRID_ROWS, gy + th)):
            row = occupied[r]
            for c in range(gx, min(GRID_COLS, gx + tw)):
                row[c] = True
    for r in range(0, GRID_ROWS - gh + 1):
        for c in range(0, GRID_COLS - gw + 1):
            if not _block_free(occupied, c, r, gw, gh):
                continue
            return c, r, gw, gh
    # 画布已满：叠放在中心（允许重叠，总比拒绝插入好）
    return ((GRID_COLS - gw) // 2, (GRID_ROWS - gh) // 2, gw, gh)


def _block_free(occupied, c, r, gw, gh):
    for rr in range(r, r + gh):
        row = occupied[rr]
        for cc in range(c, c + gw):
            if row[cc]:
                return False
    return True


# ============================================================
# 数值格式化
# ============================================================
def _as_float(v):
    try:
        f = float(v.iloc[0]) if hasattr(v, "iloc") else float(v)
    except Exception:
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f


def _trim(f, decimals):
    s = f"{f:,.{decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def fmt_number(v, decimals=2, lang="zh", compact=True):
    """千分位 + 可选紧凑单位（万/亿 或 K/M/B）。空值返回破折号。"""
    f = _as_float(v)
    if f is None:
        return "—"
    neg = f < 0
    a = abs(f)
    sign = "-" if neg else ""
    if compact:
        if lang == "zh":
            # 中文习惯：万 / 亿（两位一进，没有「十亿」这种中间档）
            if a >= 1e8:
                return sign + _trim(a / 1e8, 2) + "亿"
            if a >= 1e4:
                return sign + _trim(a / 1e4, 2) + "万"
        else:
            # 英文习惯：K / M / B，三位一进。除数必须与后缀对应，
            # 否则 12345 会被算成 1.23K（用的是万的除数却贴了 K）。
            if a >= 1e9:
                return sign + _trim(a / 1e9, 2) + "B"
            if a >= 1e6:
                return sign + _trim(a / 1e6, 2) + "M"
            if a >= 1e3:
                return sign + _trim(a / 1e3, 2) + "K"
    return sign + _trim(a, decimals)


def fmt_pct(v, decimals=1):
    f = _as_float(v)
    if f is None:
        return "—"
    return f"{f * 100:.{max(0, _i(decimals, 1))}f}%"


# ============================================================
# 条件筛选（数值卡用：先筛选，再聚合）
# ============================================================
_CMP = {
    "eq": lambda a, b: a == b,
    "ne": lambda a, b: a != b,
    "gt": lambda a, b: a > b,
    "ge": lambda a, b: a >= b,
    "lt": lambda a, b: a < b,
    "le": lambda a, b: a <= b,
}


def compare_mask(s: pd.Series, op: str, threshold) -> pd.Series:
    """按操作符生成布尔掩码。

    数值列优先按数值比较（阈值也能转成数字时）；否则退回字符串比较。
    NaN 一律视为不满足条件（Excel 的筛选直觉也是如此）。
    """
    if op not in _CMP or op == "none":
        return pd.Series(True, index=s.index)
    num = pd.to_numeric(s, errors="coerce")
    thr_num = _as_float(threshold)
    if thr_num is not None and num.notna().any():
        return _CMP[op](num, thr_num).fillna(False)
    txt = s.astype(str)
    return _CMP[op](txt, str(threshold if threshold is not None else ""))


def apply_filters(df, filters):
    """展示页通用筛选：每项 {column, values:[...]}，语义是 IN。"""
    out = df
    for f in filters or []:
        if not isinstance(f, dict):
            continue
        col = str(f.get("column", "") or "")
        vals = f.get("values") or []
        if not col or col not in out.columns or not vals:
            continue
        wanted = {str(v) for v in vals}
        out = out[out[col].astype(str).isin(wanted)]
    return out


# ============================================================
# 数值卡
# ============================================================
def _numeric_series(s: pd.Series):
    """尽量把列转成数值；整列都转不了则返回 None。"""
    if pd.api.types.is_numeric_dtype(s):
        return s
    num = pd.to_numeric(s, errors="coerce")
    if num.notna().any():
        return num
    return None


def _agg_one(s: pd.Series, agg="sum"):
    """单列聚合，非数值列返回 NaN（而不是抛异常）。"""
    num = _numeric_series(s)
    if num is None or not len(num):
        return float("nan")
    if agg == "sum":
        return num.sum()
    if agg == "avg":
        return num.mean()
    if agg == "max":
        return num.max() if num.notna().any() else float("nan")
    if agg == "min":
        return num.min() if num.notna().any() else float("nan")
    return num.count()


def _abs_spec_default(spec=None):
    spec = dict(spec or {})
    return {
        "column": str(spec.get("column", "") or ""),
        "agg": spec.get("agg") if spec.get("agg") in AGG_OPS else "sum",
        "op": spec.get("op") if spec.get("op") in COND_OPS else "none",
        "threshold": spec.get("threshold", ""),
        "text_mode": (spec.get("text_mode") if spec.get("text_mode") in TEXT_MODES
                      else "contains"),
        "decimals": _i(spec.get("decimals", 2), 2),
    }


def _abs_value(df, spec, lang="zh"):
    """单项计算：返回 {ok, value, text, error, hint, rows}。"""
    if df is None:
        return {"ok": False, "value": None, "text": "—", "error": "no_data",
                "hint": "", "rows": 0}
    col = spec.get("column", "")
    agg = spec.get("agg", "sum")
    op = spec.get("op", "none")
    if not col:
        return {"ok": False, "value": None, "text": "—", "error": "no_column",
                "hint": "", "rows": 0}
    if col not in df.columns:
        return {"ok": False, "value": None, "text": "—", "error": "column_missing",
                "hint": col, "rows": 0}

    s = df[col]
    # 文本统计：按字符串匹配数行
    if agg == "count" and spec.get("text_mode"):
        thr = str(spec.get("threshold", "") or "")
        if thr:
            txt = s.astype(str)
            mode = spec["text_mode"]
            if mode == "exact":
                mask = txt == thr
            elif mode == "not_contains":
                mask = ~txt.str.contains(thr, regex=False, na=False)
            else:
                mask = txt.str.contains(thr, regex=False, na=False)
            n = int(mask.fillna(False).sum())
            hint = f"COUNT · {col} {'contains' if mode != 'not_contains' else 'not contains'} '{thr}'"
            return {"ok": True, "value": float(n), "text": fmt_number(n, 0, lang, False),
                    "error": "", "hint": hint, "rows": n}
        # 没填阈值 → 退化为行数
        n = int(len(df))
        return {"ok": True, "value": float(n), "text": fmt_number(n, 0, lang, False),
                "error": "", "hint": f"COUNT · {col}", "rows": n}

    # 先按条件筛选行，再聚合
    mask = compare_mask(s, op, spec.get("threshold"))
    d = df[mask.fillna(False)] if op != "none" else df

    if agg == "count":
        n = int(len(d))
        hint = _hint(col, "COUNT", op, spec.get("threshold"))
        return {"ok": True, "value": float(n), "text": fmt_number(n, 0, lang, False),
                "error": "", "hint": hint, "rows": n}

    if col not in d.columns or len(d) == 0:
        return {"ok": False, "value": None, "text": "—", "error": "no_rows",
                "hint": _hint(col, agg, op, spec.get("threshold")), "rows": 0}

    num = _numeric_series(d[col])
    if num is None:
        return {"ok": False, "value": None, "text": "—", "error": "not_numeric",
                "hint": _hint(col, agg, op, spec.get("threshold")), "rows": len(d)}

    if agg == "sum":
        val = float(num.sum())
    elif agg == "avg":
        val = float(num.mean()) if num.notna().any() else None
    elif agg == "max":
        val = float(num.max()) if num.notna().any() else None
    elif agg == "min":
        val = float(num.min()) if num.notna().any() else None
    else:
        val = float(num.count())

    if val is None or val != val:
        return {"ok": False, "value": None, "text": "—", "error": "empty",
                "hint": _hint(col, agg, op, spec.get("threshold")), "rows": len(d)}
    return {
        "ok": True, "value": val,
        "text": fmt_number(val, spec.get("decimals", 2), lang),
        "error": "", "hint": _hint(col, agg, op, spec.get("threshold")),
        "rows": int(len(d)),
    }


def _hint(col, agg, op, threshold):
    label = {"sum": "SUM", "avg": "AVG", "max": "MAX", "min": "MIN", "count": "COUNT"}.get(agg, agg)
    sign = {"eq": "=", "ne": "≠", "gt": ">", "ge": "≥", "lt": "<", "le": "≤"}.get(op, "")
    base = f"{label}({col})"
    if op and op != "none" and sign:
        return f"{base} · {col} {sign} {threshold}"
    return base


def value_card(df, spec, lang="zh"):
    """数值卡入口：绝对数值 / 百分比（左 ÷ 右）。

    返回 {ok, value, text, error, hint, kind, decimals}
    """
    spec = dict(spec or {})
    kind = spec.get("kind", "abs")

    if kind == "pct":
        left = _abs_value(df, _abs_spec_default(spec.get("left")), lang)
        right = _abs_value(df, _abs_spec_default(spec.get("right")), lang)
        err = left["error"] or right["error"]
        if err:
            return {"ok": False, "value": None, "text": "—", "error": err,
                    "hint": f"{left['hint']} ÷ {right['hint']}", "kind": "pct",
                    "decimals": _i(spec.get("decimals", 1), 1)}
        denom = right["value"]
        if not denom:
            return {"ok": False, "value": None, "text": "—", "error": "div_zero",
                    "hint": f"{left['hint']} ÷ {right['hint']}", "kind": "pct",
                    "decimals": _i(spec.get("decimals", 1), 1)}
        v = (left["value"] or 0.0) / denom
        dec = _i(spec.get("decimals", 1), 1)
        return {"ok": True, "value": v, "text": fmt_pct(v, dec), "error": "",
                "hint": f"{left['hint']} ÷ {right['hint']}", "kind": "pct",
                "decimals": dec}

    r = _abs_value(df, _abs_spec_default(spec), lang)
    r["kind"] = "abs"
    r["decimals"] = _i(spec.get("decimals", 2), 2)
    return r


# ============================================================
# 透视表
# ============================================================
def pivot_frame(df, spec, lang="zh"):
    """透视表聚合。

    spec: {rows:[col], cols:[col]|col, values:[{column,agg}], filters:[...],
           show_totals: bool}
    返回 {columns:[表头], rows:[[单元格文本]], raw:[[数值|None]], error}

    rows 是给人看的格式化文本，raw 是同一份数据的原始数值（维度列填 None，
    总计行的数值照填）。AI 解读要做"谁最高/占比多少"这类比较，必须用 raw，
    解析 "1.22万" 这种紧凑文本会直接把排名算错。
    """
    values = [v for v in (spec.get("values") or [])
              if isinstance(v, dict) and v.get("column") in (df.columns if df is not None else [])]
    if df is None or len(df.columns) == 0:
        return {"columns": [], "rows": [], "raw": [], "error": "no_data"}
    if not values:
        return {"columns": [], "rows": [], "raw": [], "error": "no_values"}

    rows_cols = [c for c in (spec.get("rows") or []) if c in df.columns]
    raw_cols = spec.get("cols") or []
    if isinstance(raw_cols, str):
        raw_cols = [raw_cols]
    cols_cols = [c for c in raw_cols if c in df.columns]

    d = apply_filters(df, spec.get("filters"))
    if len(d) == 0:
        return {"columns": [], "rows": [], "raw": [], "error": "no_rows"}

    # 维度转字符串：让分组键与显示文本完全一致，缺失值用统一占位
    for c in list(rows_cols) + list(cols_cols):
        d = d.assign(**{c: _as_key(d[c])})

    head = list(rows_cols)
    vlabels = [f"{v['column']}({v.get('agg', 'sum')})" for v in values]

    if not cols_cols:
        g = _group_agg(d, rows_cols, values)
        if g is None:
            return {"columns": [], "rows": [], "raw": [], "error": "agg_failed"}
        columns = head + vlabels
        data, raw = [], []
        for idx, row in g.iterrows():
            key = list(idx) if isinstance(idx, tuple) else [idx]
            data.append([_cell_text(k, lang) for k in key] +
                        [fmt_number(row[f"v{i}"], 2, lang)
                         for i in range(len(values))])
            raw.append([None] * len(head) +
                       [_as_float(row[f"v{i}"]) for i in range(len(values))])
        # 没有行字段时，唯一那行本身就是总计，不再追加，避免出现两条 TOTAL
        if rows_cols and spec.get("show_totals", True):
            cells, nums = _total_row(rows_cols, d, values, lang)
            data.append(cells)
            raw.append([None] * len(head) + nums)
        meta_cols = [{"column": str(v["column"]), "category": ""} for v in values]
        return {"columns": columns, "rows": data, "raw": raw,
                "raw_columns": meta_cols, "error": ""}

    # 有列字段：单列字段做交叉，多列字段拼接
    ckey = cols_cols[0] if len(cols_cols) == 1 else None
    if ckey:
        try:
            pt = pd.pivot_table(
                d, index=rows_cols or None, columns=ckey,
                values=[v["column"] for v in values],
                aggfunc={v["column"]: _PANDAS_AGG.get(v.get("agg", "sum"), "sum")
                         for v in values},
                dropna=False, observed=False,
            )
        except Exception:
            return {"columns": [], "rows": [], "raw": [], "error": "pivot_failed"}
        return _flatten_pivot(pt, rows_cols, values, lang)
    return {"columns": [], "rows": [], "raw": [], "error": "too_many_cols"}


def _cell_text(v, lang="zh"):
    if v is None:
        return ""
    try:
        if v != v:
            return ""
    except Exception:
        pass
    return str(v)


def total_label(lang="zh"):
    """总计行的标签。dash_ai 的事实清单认 TOTAL / 总计 / 合计 三种写法，改这里要同步。"""
    return "TOTAL" if lang == "en" else "总计"


def _total_row(head_labels, d, values, lang):
    """总计行：第一格 TOTAL / 总计，其余行字段列留空，后面接各度量的总计。

    返回 (显示单元格, 原始数值)；两者一一对应，AI 解读要用数值那份。
    """
    cells = [total_label(lang)] + [""] * max(0, len(head_labels) - 1)
    nums = []
    for v in values:
        x = _agg_one(d[v["column"]], v.get("agg", "sum"))
        nums.append(_as_float(x))
        cells.append(fmt_number(x, 2, lang))
    return cells, nums


def _group_agg(d, keys, values):
    """按 keys 聚合，返回以 keys 为索引、v0..vn 为列的 DataFrame。"""
    aggs = {}
    for i, v in enumerate(values):
        aggs[f"v{i}"] = pd.NamedAgg(
            column=v["column"],
            aggfunc=_PANDAS_AGG.get(v.get("agg", "sum"), "sum"))
    try:
        if not keys:
            row = {f"v{i}": _agg_one(d[v["column"]], v.get("agg", "sum"))
                   for i, v in enumerate(values)}
            return pd.DataFrame([row], index=pd.Index(["TOTAL"]))
        return d.groupby(keys, dropna=False, observed=False).agg(**aggs)
    except Exception:
        return None


def _flatten_pivot(pt, rows_cols, values, lang):
    """把多级列（度量, 列值）压平成单行表头。"""
    columns = [str(c) for c in rows_cols]
    col_labels = []
    col_meta = []
    for top in pt.columns:
        # top 是 (value列, 列值) 或 (value列,) 视 pandas 版本而定
        if isinstance(top, tuple):
            vcol, cval = top[0], top[-1]
        else:
            vcol, cval = top, ""
        col_labels.append(f"{cval} · {vcol}")
        # AI 解读靠这份元数据把 raw 数值列对回度量，不能从展示文本反推
        col_meta.append({"column": str(vcol), "category": str(cval)})
    columns += col_labels
    data, raw = [], []
    for idx, values_row in pt.iterrows():
        key = list(idx) if isinstance(idx, tuple) else [idx]
        cells = [_cell_text(k, lang) for k in key]
        nums = [_as_float(x) for x in values_row.tolist()]
        for x in values_row.tolist():
            cells.append(fmt_number(x, 2, lang))
        data.append(cells)
        raw.append([None] * len(rows_cols) + nums)
    return {"columns": columns, "rows": data, "raw": raw,
            "raw_columns": col_meta, "error": ""}


# ============================================================
# 图表系列
# ============================================================
def chart_series(df, spec, lang="zh", max_categories=60, max_series=24):
    """把透视配置转成绘图用的系列数据。

    spec: {ctype, axis, legend, values:[{column,agg}], filters, sort, top_n}
    返回 {x:[标签], series:[{name, values:[..], column, agg}], note, error}
    column/agg 跟着系列一起返回：有图例时 series 是「图例值 × 度量」展开，
    调用方不能拿序号去对齐 spec["values"]。
    """
    if df is None or len(df.columns) == 0:
        return {"x": [], "series": [], "note": "", "error": "no_data"}
    values = [v for v in (spec.get("values") or [])
              if isinstance(v, dict) and v.get("column") in df.columns]
    if not values:
        return {"x": [], "series": [], "note": "", "error": "no_values"}

    ctype = spec.get("ctype", "bar")
    axis = spec.get("axis") or ""
    legend = spec.get("legend") or ""
    if axis and axis not in df.columns:
        axis = ""
    if legend and (legend not in df.columns or legend == axis):
        legend = ""

    d = apply_filters(df, spec.get("filters"))
    if len(d) == 0:
        return {"x": [], "series": [], "note": "", "error": "no_rows"}

    # ---------- 散点：axis 必须是数值列（必须在转字符串之前处理） ----------
    if ctype == "scatter":
        if not axis:
            return {"x": [], "series": [], "note": "", "error": "scatter_need_axis"}
        xnum = _numeric_series(d[axis])
        if xnum is None:
            return {"x": [], "series": [], "note": "", "error": "scatter_need_numeric"}
        out_series = []
        for v in values[:4]:
            ynum = _numeric_series(d[v["column"]])
            if ynum is None:
                continue
            pts = pd.DataFrame({"x": xnum, "y": ynum}).dropna()
            if len(pts) > 5000:
                pts = pts.sample(5000, random_state=0)
            out_series.append({
                "name": f"{v['column']} vs {axis}",
                "x": [float(t) for t in pts["x"].tolist()],
                "values": [float(t) for t in pts["y"].tolist()],
                "column": v["column"], "agg": v.get("agg", "sum"),
            })
        if not out_series:
            return {"x": [], "series": [], "note": "", "error": "not_numeric"}
        return {"x": [], "series": out_series, "note": "", "error": ""}

    # 维度统一转字符串：分组索引必须与 x 轴标签完全一致，
    # 否则 NaN / 数字键会和显示文本对不上。
    if axis:
        d = d.assign(**{axis: _as_key(d[axis])})
    if legend:
        d = d.assign(**{legend: _as_key(d[legend])})

    keys = [axis] if axis else []
    if legend:
        keys = keys + [legend]

    g = _series_agg(d, keys, values)
    if g is None:
        return {"x": [], "series": [], "note": "", "error": "agg_failed"}

    # ---------- x 轴类别 ----------
    if axis:
        x_labels = list(dict.fromkeys(d[axis].tolist()))
    else:
        x_labels = [total_label(lang)]

    # ---------- 组装系列 ----------
    series = []
    note = ""
    if not legend:
        for i, v in enumerate(values):
            col = f"v{i}"
            if col not in g.columns:
                continue
            if axis:
                try:
                    vals = [g.loc[x, col] if x in g.index else float("nan") for x in x_labels]
                except Exception:
                    vals = []
            else:
                vals = [g.iloc[0][col]] if len(g) else []
            series.append({"name": f"{v['column']}({v.get('agg', 'sum')})",
                           "values": _nums(vals), "column": v["column"],
                           "agg": v.get("agg", "sum")})
    else:
        legend_vals = list(dict.fromkeys(d[legend].tolist()))
        if len(legend_vals) * len(values) > max_series:
            note = f"series_capped:{max_series}"
            legend_vals = legend_vals[:max(1, max_series // max(1, len(values)))]
        for lv in legend_vals:
            for i, v in enumerate(values):
                col = f"v{i}"
                if col not in g.columns:
                    continue
                vals = []
                for x in x_labels:
                    try:
                        vals.append(g.loc[(x, lv), col])
                    except Exception:
                        try:
                            vals.append(g.loc[x, col])
                        except Exception:
                            vals.append(float("nan"))
                series.append({
                    "name": (f"{lv} · {v['column']}" if len(values) > 1 else f"{lv}"),
                    "values": _nums(vals),
                    "column": v["column"], "agg": v.get("agg", "sum"),
                })

    # ---------- 排序 / 截断 ----------
    if series and axis and spec.get("sort", "desc") in ("desc", "asc"):
        desc = spec.get("sort", "desc") == "desc"
        order = sorted(range(len(x_labels)),
                       key=lambda i: _sort_key(series[0]["values"], i),
                       reverse=desc)
        x_labels = [x_labels[i] for i in order]
        for s in series:
            s["values"] = [s["values"][i] if i < len(s["values"]) else None for i in order]

    top_n = _i(spec.get("top_n", 0), 0)
    limit = min(top_n if top_n > 0 else max_categories, max_categories)
    if len(x_labels) > limit:
        x_labels = x_labels[:limit]
        for s in series:
            s["values"] = s["values"][:limit]
        note = note or f"categories_capped:{limit}"

    # ---------- 饼图只保留第一个系列 ----------
    if ctype == "pie" and len(series) > 1:
        series = series[:1]
        note = note or "pie_first_series"

    return {"x": x_labels, "series": series, "note": note, "error": ""}


def _series_agg(d, keys, values):
    """多度量各自聚合：每个 value 可以带自己的 agg 方式。"""
    aggs = {}
    for i, v in enumerate(values):
        aggs[f"v{i}"] = pd.NamedAgg(
            column=v["column"],
            aggfunc=_PANDAS_AGG.get(v.get("agg", "sum"), "sum"))
    try:
        if not keys:
            row = {f"v{i}": _agg_one(d[v["column"]], v.get("agg", "sum"))
                   for i, v in enumerate(values)}
            return pd.DataFrame([row])
        return d.groupby(keys, dropna=False, observed=False).agg(**aggs)
    except Exception:
        return None


def _nums(vals):
    out = []
    for v in vals:
        f = _as_float(v)
        out.append(f)
    return out


def _sort_key(values, i):
    if i < len(values) and values[i] is not None:
        return values[i]
    return float("-inf")


# ============================================================
# 组件模型 / 布局
# ============================================================
def _style_defaults():
    """图表 / 透视表共用的外观默认值（v3.6 起可配置）。"""
    return {
        "title_align": "left",   # left / center / right
        "title_font": "",        # "" = 跟随界面字体
        "title_size": 10,
        "body_font": "",         # 图内文字 / 表格文字
        "body_size": 9,
    }


TITLE_ALIGNS = ("left", "center", "right")
_FONT_KEYS = ("title_font", "body_font")


def style_of(spec):
    """把 spec 里的外观字段洗成可靠值（界面、预览、PPT 导出都读这一份）。"""
    spec = spec if isinstance(spec, dict) else {}
    align = spec.get("title_align")
    out = {
        "title_align": align if align in TITLE_ALIGNS else "left",
        "title_font": "",
        "body_font": "",
        "title_size": 10,
        "body_size": 9,
    }
    for k in _FONT_KEYS:
        v = spec.get(k)
        if isinstance(v, str) and 0 < len(v) <= 64:
            out[k] = v
    for k in ("title_size", "body_size"):
        try:
            out[k] = max(6, min(40, int(spec.get(k))))
        except Exception:
            pass
    return out


def default_value_spec():
    return {
        "kind": "abs",
        "label": "",
        "column": "",
        "agg": "sum",
        "op": "none",
        "threshold": "",
        "text_mode": "contains",
        "decimals": 2,
        "left": _abs_spec_default(),
        "right": _abs_spec_default(),
    }


def default_chart_spec():
    return {
        "ctype": "bar",
        "axis": "",
        "legend": "",
        "values": [],
        "filters": [],
        "sort": "desc",
        "top_n": 0,
        **_style_defaults(),
    }


def default_pivot_spec():
    return {
        "rows": [],
        "cols": [],
        "values": [],
        "filters": [],
        "show_totals": True,
        **_style_defaults(),
    }


def default_text_spec():
    """自由文字块：汇报页上的说明 / 结论 / 注解。

    body_size 默认比图表大（文字块是给人读的正文），其余样式键与图表共用。
    transparent 勾上后不画卡片底，文字直接浮在图表上方（画布上看不到那块矩形）。
    """
    spec = _style_defaults()
    spec.update({
        "text": "",
        "label": "",
        "body_size": 14,
        "based_on": "",       # 上次 AI 生成所基于的组件 id，纯记录用
        "transparent": False,  # 底色透明：只在屏幕上有意义，PPT 里的文字本来就没有底
    })
    return spec


_LABEL_NOUN = {
    "zh": {"chart": "图表", "pivot": "表格", "value": "数值", "text": "文字"},
    "en": {"chart": "Chart", "pivot": "Table", "value": "Number", "text": "Text"},
}


def default_label(kind, existing=None, lang="zh"):
    """给新组件起一个默认名字：图表 1 / 图表 2 / 文字 3 …

    名字同时是「AI 生成·基于」下拉里的选项，所以必须唯一且稳定，
    用户不改就一直用它，改了也不影响别的组件。
    """
    nouns = _LABEL_NOUN.get(lang, _LABEL_NOUN["zh"])
    noun = nouns.get(kind, nouns["value"])
    used = set()
    for t in existing or []:
        if not isinstance(t, dict):
            continue
        lab = str((t.get("spec") or {}).get("label") or "").strip()
        if lab:
            used.add(lab)
    n = 1
    while True:
        cand = f"{noun}{n}" if lang == "zh" else f"{noun} {n}"
        if cand not in used:
            return cand
        n += 1


def default_spec(kind):
    if kind == TILE_CHART:
        return default_chart_spec()
    if kind == TILE_PIVOT:
        return default_pivot_spec()
    if kind == TILE_TEXT:
        return default_text_spec()
    return default_value_spec()


def make_tile(kind, spec=None, gx=2, gy=2, gw=10, gh=6, tile_id=None):
    kind = kind if kind in TILE_KINDS else TILE_VALUE
    gx, gy, gw, gh = clamp_grid(gx, gy, gw, gh, *min_size(kind))
    return {
        "id": tile_id or f"{kind}_{_next_id()}",
        "kind": kind,
        "gx": gx, "gy": gy, "gw": gw, "gh": gh,
        "spec": spec if isinstance(spec, dict) else default_spec(kind),
    }


_ID_COUNTER = [0]


def _next_id():
    _ID_COUNTER[0] += 1
    return f"{int(pd.Timestamp.now().timestamp() * 1000) % 10 ** 8}{_ID_COUNTER[0]}"


_CHART_TYPE_LABEL = {
    "zh": {"bar": "柱状图", "line": "折线图", "pie": "饼图", "scatter": "散点图"},
    "en": {"bar": "Bar", "line": "Line", "pie": "Pie", "scatter": "Scatter"},
}


def tile_title(tile, lang="zh"):
    spec = tile.get("spec") or {}
    label = str(spec.get("label", "") or "").strip()
    if label:
        return label
    kind = tile.get("kind")
    if kind == TILE_CHART:
        v = (spec.get("values") or [{}])[0]
        col = str(v.get("column", "") or "")
        ctype = str(spec.get("ctype", "bar"))
        # 用可读的类型名（柱状图 / 折线图…），而不是内部标识 bar / line
        tname = _CHART_TYPE_LABEL.get(lang, _CHART_TYPE_LABEL["zh"]).get(ctype, ctype)
        return f"{tname} · {col}" if col else tname
    if kind == TILE_PIVOT:
        cols = spec.get("rows") or []
        return " · ".join(str(c) for c in cols) if cols else ("pivot" if lang == "en" else "透视表")
    if kind == TILE_TEXT:
        first = str(spec.get("text") or "").strip().splitlines()
        if first and first[0].strip():
            return first[0].strip()[:24]
        return "Text" if lang == "en" else "文字"
    return "KPI" if lang == "en" else "数值"


def sanitize_layout(raw):
    """把 settings 里读回的布局洗成安全结构（坏数据一律丢弃，不抛异常）。"""
    if not isinstance(raw, dict):
        return {"tiles": [], "show_grid": True}
    tiles = []
    seen = set()
    for t in raw.get("tiles") or []:
        if not isinstance(t, dict):
            continue
        kind = t.get("kind")
        if kind not in TILE_KINDS:
            continue
        tid = str(t.get("id") or "")
        if not tid or tid in seen:
            tid = f"{kind}_{_next_id()}"
        seen.add(tid)
        spec = t.get("spec") if isinstance(t.get("spec"), dict) else default_spec(kind)
        try:
            gx, gy, gw, gh = clamp_grid(t.get("gx", 0), t.get("gy", 0),
                                        t.get("gw", 10), t.get("gh", 6),
                                        *min_size(kind))
        except Exception:
            gx, gy, gw, gh = 0, 0, 10, 6
        tiles.append({"id": tid, "kind": kind, "gx": gx, "gy": gy,
                      "gw": gw, "gh": gh, "spec": spec})
    return {"tiles": tiles, "show_grid": bool(raw.get("show_grid", True))}


def column_options(df, numeric_only=False, max_unique=500):
    """返回可选列清单；数值列会标记出来，供 UI 排序/过滤。"""
    if df is None:
        return []
    out = []
    for c in df.columns:
        name = str(c)
        num = pd.api.types.is_numeric_dtype(df[c])
        if numeric_only and not num:
            continue
        try:
            nunique = int(df[c].nunique(dropna=True))
        except Exception:
            nunique = 0
        out.append({"name": name, "numeric": bool(num), "nunique": nunique,
                    "usable_filter": nunique <= max_unique})
    return out


def unique_values(df, column, limit=300):
    """某列的去重值（按出现频次降序），供 Filter 勾选。"""
    if df is None or column not in df.columns:
        return []
    try:
        vc = df[column].astype(str).value_counts(dropna=True)
        return [str(k) for k in vc.index.tolist()[:limit]]
    except Exception:
        return []
