# -*- coding: utf-8 -*-
"""
看板文字块的「AI 解读」：把某个组件背后的数字整理成**结构化事实**，再让模型写成通顺的解读。

分四步是刻意的，因为"模型胡说"几乎都出在前两步：

1. `tile_model()` 只做确定性计算（不调模型）：从 `pivot_frame` 的 raw 数值矩阵 /
   `chart_series` / `value_card` 里取出排名、极值归属、合计、并列关系。**极值必须带
   归属**（"最高=深圳 37,400"），只给一个裸数字模型就会自己乱点给谁。
2. `render_facts()` 把上面这份模型渲染成一段**量级统一**（一律精确值，不用 "1.22万"）、
   口径写清（求和 / 平均照抄，不写就会被模型偷换成"平均"）、明确"合计行不是分类、
   单位未知"的清单文本。
3. `check_text()` 对模型输出做确定性校验：数字必须能在清单里找到、极值后面跟的数字
   必须等于清单里的全局极值、"求和"不能被说成"平均"、清单没说单位就不许加"元"。
   不过关就把违规点当纠正提示重试一次。
4. 仍然不过关 → `fallback_text()` 用数据直接拼 2–4 句**一定正确**的摘要，
   绝不把矛盾的文本交到用户手里。

本模块不 import Tk，抛 TaskFailed 交给调用方的后台任务显示。
"""

from __future__ import annotations

import re

import dashboard as DB

MAX_FACTS_CHARS = 2400
TOP_N = 8

# ---------- 聚合口径的说法 ----------
_AGG_WORD = {
    "zh": {"sum": "求和", "avg": "平均", "max": "最大值", "min": "最小值",
           "count": "计数"},
    "en": {"sum": "sum", "avg": "average", "max": "max", "min": "min",
           "count": "count"},
}
# 会被模型"偷换口径"的词
_MEAN_WORDS = ("平均", "均值", "均价", "average", "mean", "avg")
# 常见货币/单位词（长词在前，避免"美元"被"元"抢先命中）
_UNIT_WORDS = ("美元", "欧元", "人民币", "USD", "EUR", "RMB", "¥", "$", "€", "元")


def _agg_word(agg, lang="zh"):
    return _AGG_WORD.get(lang, _AGG_WORD["zh"]).get(agg or "sum", agg or "sum")


def _num(v):
    try:
        f = float(v)
    except Exception:
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f


def _exact(v, lang="zh"):
    """精确值（千分位，不用 万/亿 这类紧凑单位）。

    清单里混着 "7,759.23" 和 "1.22万" 时，模型比较大小会直接算错——这是
    "上海最高 7759" 这类胡话的主要来源之一，所以统一成精确写法。
    """
    f = _num(v)
    if f is None:
        return "—"
    return DB.fmt_number(f, 2, lang, compact=False)


def _share(v, total):
    f, t = _num(v), _num(total)
    if f is None or not t:
        return None
    return f / t


def _tie_groups(items):
    """把数值相同的项归成一组（并列），返回 [(值, [名字...])]，按值降序。"""
    groups = {}
    order = []
    for name, v in items:
        f = _num(v)
        if f is None:
            continue
        key = round(f, 2)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(str(name))
    out = [(k, groups[k]) for k in order if len(groups[k]) > 1]
    out.sort(key=lambda t: -t[0])
    return out


# ============================================================
# 1. 结构化事实
# ============================================================
def _metric(name, agg, items, total=None, head=""):
    """一个度量：名字、聚合口径、[(分类, 数值)]（已按值降序）、合计、分类轴名。"""
    clean = []
    for lab, v in items:
        f = _num(v)
        if f is None:
            continue
        clean.append((str(lab), f))
    clean.sort(key=lambda t: t[1], reverse=True)
    # 只有「求和」才有"合计"的概念；平均 / 最大值相加没有意义，宁可留空
    if total is None and clean and (agg or "sum") == "sum":
        total = sum(v for _, v in clean)
    return {"name": str(name or ""), "agg": agg or "sum",
            "items": clean, "total": _num(total), "head": str(head or "")}


def _model_from_chart(df, tile, lang):
    spec = tile.get("spec") or {}
    r = DB.chart_series(df, spec, lang)
    ctype = str(spec.get("ctype", "bar"))
    kind = {"bar": "柱状图", "line": "折线图", "pie": "饼图", "scatter": "散点图"}
    kind_en = {"bar": "bar chart", "line": "line chart", "pie": "pie chart",
               "scatter": "scatter plot"}
    model = {
        "ok": True, "kind": (kind if lang == "zh" else kind_en).get(ctype, ctype),
        "metrics": [], "notes": [], "scatter": None,
    }
    if r.get("error"):
        return {"ok": False, "error": r["error"], "kind": model["kind"],
                "metrics": [], "notes": [], "scatter": None}

    series = r.get("series") or []
    x = r.get("x") or []
    values_spec = [v for v in (spec.get("values") or []) if isinstance(v, dict)]

    if ctype == "scatter":
        pts = []
        for s in series[:4]:
            xs = s.get("x") or []
            ys = s.get("values") or []
            pts.extend([(_num(a), _num(b)) for a, b in zip(xs, ys)])
        pts = [(a, b) for a, b in pts if a is not None and b is not None]
        if pts:
            xv = [p[0] for p in pts]
            yv = [p[1] for p in pts]
            y_col = (str(series[0].get("column") or "") if series else "") or \
                    str(values_spec[0].get("column") if values_spec else "")
            model["scatter"] = {
                "points": len(pts),
                "x_name": str(spec.get("axis") or ""),
                "y_name": y_col,
                "x_min": min(xv), "x_max": max(xv),
                "y_min": min(yv), "y_max": max(yv),
            }
        return model

    for i, s in enumerate(series[:8]):
        vals = [_num(v) for v in (s.get("values") or [])]
        labels = x if len(x) == len(vals) else [f"#{j + 1}" for j in range(len(vals))]
        # 有图例时 series 按「图例值 × 度量」展开，column/agg 由逻辑层随系列
        # 一起返回；旧代码按序号对齐 values_spec，会把口径和列名张冠李戴。
        col = str(s.get("column") or
                  (values_spec[i].get("column") if i < len(values_spec) else "") or
                  s.get("name") or "")
        agg = s.get("agg") or (values_spec[i].get("agg", "sum")
                               if i < len(values_spec) else "sum")
        nm = str(s.get("name") or "").strip()
        if nm == f"{col}({agg})":
            nm = col
        model["metrics"].append(
            _metric(nm or col, agg, list(zip(labels, vals)),
                    head=str(spec.get("axis") or "")))
    return model


def _model_from_pivot(df, tile, lang):
    spec = tile.get("spec") or {}
    r = DB.pivot_frame(df, spec, lang)
    model = {"ok": True, "kind": "透视表" if lang == "zh" else "pivot table",
             "metrics": [], "notes": [], "scatter": None}
    if r.get("error"):
        return {"ok": False, "error": r["error"], "kind": model["kind"],
                "metrics": [], "notes": [], "scatter": None}

    cols = [str(c) for c in (r.get("columns") or [])]
    rows = r.get("rows") or []
    raw = r.get("raw") or []
    head_cols = [c for c in (spec.get("rows") or []) if c in (df.columns if df is not None else [])]
    n_head = len(head_cols)
    values = [v for v in (spec.get("values") or []) if isinstance(v, dict)]
    if not raw or not cols or len(cols) <= n_head:
        return model

    # raw 的每个数值列由逻辑层标注「度量 / 列字段取值」，不再按 values 顺序硬对齐：
    # 交叉表实际是「列值 × 度量」展开，且 pandas 会按度量列名排序，
    # 旧做法会把销售额的值挂到成本名下，还丢掉除第一个列值以外的所有单元格。
    meta = r.get("raw_columns") or []
    if len(meta) != len(cols) - n_head:
        meta = []
        for label in cols[n_head:]:
            parts = str(label).rsplit(" · ", 1)
            meta.append({"column": parts[1], "category": parts[0]}
                        if len(parts) == 2
                        else {"column": parts[0], "category": ""})

    agg_of = {}
    for v in values:
        agg_of.setdefault(str(v.get("column") or ""), v.get("agg", "sum"))

    buckets = {}
    order = []
    for i, line in enumerate(raw):
        key = rows[i] if i < len(rows) else []
        # 只看首列文本判断是不是合计行：没有行字段时（n_head=0）唯一那行
        # 本身就是总计，此时 head_cols 为空，不能因此把它当成普通分类。
        is_total = (bool(key)
                    and str(key[0]).strip().upper() in ("TOTAL", "总计", "合计"))
        row_label = " ".join(str(x) for x in key[:max(1, n_head)]).strip()
        if not row_label and key:
            row_label = str(key[0])
        if not row_label:
            row_label = "全部" if lang == "zh" else "All"
        for j, m in enumerate(meta):
            pos = n_head + j
            if pos >= len(line):
                continue
            col = str(m.get("column") or "")
            if col not in agg_of:
                continue
            b = buckets.setdefault(col, {"items": [], "total": None})
            if col not in order:
                order.append(col)
            if is_total:
                b["total"] = line[pos]
                continue
            cat = str(m.get("category") or "")
            b["items"].append((f"{row_label} / {cat}" if cat else row_label, line[pos]))

    for col in order:
        b = buckets[col]
        if not b["items"] and b["total"] is None:
            continue
        model["metrics"].append(
            _metric(col, agg_of.get(col, "sum"), b["items"],
                    total=b["total"], head=" / ".join(head_cols)))
    return model


def _model_from_value(df, tile, lang):
    spec = tile.get("spec") or {}
    r = DB.value_card(df, spec, lang)
    model = {"ok": True, "kind": "数值卡" if lang == "zh" else "KPI",
             "metrics": [], "notes": [], "scatter": None, "single": None}
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error") or "no_data",
                "kind": model["kind"], "metrics": [], "notes": [], "scatter": None}
    model["single"] = {"value": _num(r.get("value")), "text": r.get("text"),
                       "hint": r.get("hint") or ""}
    return model


def tile_model(df, tile, lang="zh"):
    """把某个组件背后的数字整理成结构化事实（纯计算，不调模型）。"""
    if not isinstance(tile, dict):
        return {"ok": False, "error": "no_tile", "metrics": [], "notes": [],
                "kind": "", "label": ""}
    if df is None:
        return {"ok": False, "error": "no_data", "metrics": [], "notes": [],
                "kind": "", "label": DB.tile_title(tile, lang)}
    kind = tile.get("kind")
    try:
        if kind == DB.TILE_CHART:
            model = _model_from_chart(df, tile, lang)
        elif kind == DB.TILE_PIVOT:
            model = _model_from_pivot(df, tile, lang)
        elif kind == DB.TILE_VALUE:
            model = _model_from_value(df, tile, lang)
        else:
            model = {"ok": False, "error": "not_readable", "metrics": [],
                     "notes": [], "kind": ""}
    except Exception as e:
        model = {"ok": False, "error": str(e), "metrics": [], "notes": [],
                 "kind": ""}
    model["label"] = DB.tile_title(tile, lang)
    model["tile_id"] = tile.get("id")
    return model


# ============================================================
# 2. 渲染成清单文本
# ============================================================
def _note_keys(model, lang):
    """清单末尾的"注意"行——每一条都对应模型最容易犯的一类错。"""
    keys = []
    metrics = model.get("metrics") or []
    sc = model.get("scatter")
    if metrics:
        if all(m["agg"] != "avg" for m in metrics):
            keys.append("sum_not_mean")
        if any(m.get("total") is not None for m in metrics):
            keys.append("total_not_category")
    if metrics or sc:
        keys.append("unit_unknown")
    if sc:
        keys.append("scatter_no_cause")
    return keys


_NOTES = {
    "zh": {
        "sum_not_mean": "上面的数字是各分类的【{agg}】值，不是平均值，不要写成「平均/均价」。",
        "unit_unknown": "清单没有给出单位，不要自行添加「元 / 万元 / 美元」之类的单位。",
        "total_not_category": "「合计」是所有分类相加的结果，不是一个分类，不要拿它跟分类比高低。",
        "scatter_no_cause": "散点只描述点的分布，不要断言趋势、因果或相关系数（清单没有给）。",
        "only_one": "只有一个分类，不足以谈趋势或排名。",
        "capped": "清单只列出前 {n} 名，其余 {rest} 个分类未列出。",
    },
    "en": {
        "sum_not_mean": "The numbers above are [{agg}] per category, not averages — do not call them \"average\".",
        "unit_unknown": "No unit is given; do not invent currency or unit words.",
        "total_not_category": "\"Total\" is the sum of all categories, not a category itself.",
        "scatter_no_cause": "A scatter only shows the spread of points — do not claim a trend, causation or a correlation coefficient.",
        "only_one": "Only one category — no ranking or trend can be inferred.",
        "capped": "Only the top {n} are listed; {rest} more categories are omitted.",
    },
}


def render_facts(model, lang="zh"):
    """把结构化事实渲染成给模型看的清单（单调、量级统一、极值带归属）。

    读不出数据时返回空串——调用方据此判断"没有可解读的内容"，
    而不是把一句"读不出数据"喂给模型让它硬写。
    """
    if not isinstance(model, dict) or not model.get("ok"):
        return ""
    label = str(model.get("label") or "")
    kind = str(model.get("kind") or "")

    zh = lang == "zh"
    lines = [f"[组件 / Tile] {label}（{kind}）" if zh else f"[Tile] {label} ({kind})"]

    sc = model.get("scatter")
    if sc:
        lines.append(
            (f"[散点] {sc['points']} 个点；X={sc['x_name'] or '—'} 范围 "
             f"{_exact(sc['x_min'], lang)} ~ {_exact(sc['x_max'], lang)}；"
             f"Y={sc['y_name'] or '—'} 范围 {_exact(sc['y_min'], lang)} ~ "
             f"{_exact(sc['y_max'], lang)}") if zh else
            (f"[Scatter] {sc['points']} points; X={sc['x_name'] or '—'} range "
             f"{_exact(sc['x_min'], lang)} to {_exact(sc['x_max'], lang)}; "
             f"Y={sc['y_name'] or '—'} range {_exact(sc['y_min'], lang)} to "
             f"{_exact(sc['y_max'], lang)}"))

    single = model.get("single")
    if single:
        lines.append(f"[当前值 / Value] {_exact(single.get('value'), lang)}")
        if single.get("hint"):
            lines.append(f"[口径 / Definition] {single['hint']}")

    metrics = model.get("metrics") or []
    for idx, m in enumerate(metrics):
        items = m.get("items") or []
        total = m.get("total")
        agg = _agg_word(m.get("agg"), lang)
        head = m.get("head") or ""
        tag = "" if idx == 0 else f" #{idx + 1}"
        if zh:
            title = (f"[度量 / Measure{tag}] {m.get('name') or '—'}"
                     f" · 聚合方式={agg}（{m.get('agg')}）")
        else:
            title = (f"[Measure{tag}] {m.get('name') or '—'}"
                     f" · aggregation={m.get('agg')}")
        lines.append(title)
        if head:
            lines.append(f"[分类轴 / Axis] {head}")
        lines.append(f"[分类数 / Categories] {len(items)}")
        if total is not None:
            lines.append((f"[合计 / Total] {_exact(total, lang)}（全部分类相加，不是分类）"
                          if zh else
                          f"[Total] {_exact(total, lang)} (sum of all categories, not a category)"))

        if not items:
            # 只有总计行、没有分类时不能取 items[0]（没有极值可报）
            continue
        if len(items) == 1:
            lab, val = items[0]
            lines.append(f"[唯一分类] {lab} = {_exact(val, lang)}")
            continue

        shown = items[:TOP_N]
        lines.append("[降序排名 / Ranked desc]" if zh else "[Ranked desc]")
        for i, (lab, val) in enumerate(shown, 1):
            sh = _share(val, total)
            tail = f" · 占合计 {sh * 100:.1f}%" if (zh and sh is not None) else \
                   (f" · {sh * 100:.1f}% of total" if sh is not None else "")
            lines.append(f"  {i}. {lab} = {_exact(val, lang)}{tail}")
        if len(items) > len(shown):
            lines.append("  … " + (f"其余 {len(items) - len(shown)} 个分类未列出"
                                   if zh else
                                   f"{len(items) - len(shown)} more not listed"))

        hi_lab, hi_val = items[0]
        lo_lab, lo_val = items[-1]
        hi_sh = _share(hi_val, total)
        lo_sh = _share(lo_val, total)
        if zh:
            lines.append(f"[极值 / Extremes] 最高={hi_lab} {_exact(hi_val, lang)}"
                         + (f"（占合计 {hi_sh * 100:.1f}%）" if hi_sh is not None else "")
                         + f"；最低={lo_lab} {_exact(lo_val, lang)}"
                         + (f"（占合计 {lo_sh * 100:.1f}%）" if lo_sh is not None else ""))
        else:
            lines.append(f"[Extremes] max={hi_lab} {_exact(hi_val, lang)}; "
                         f"min={lo_lab} {_exact(lo_val, lang)}")
        ties = _tie_groups(items)
        if ties:
            body = "；".join(f"{' / '.join(names)} 同为 {_exact(v, lang)}"
                            for v, names in ties[:3])
            lines.append(("[并列 / Ties] " + body) if zh else ("[Ties] " + body))

    notes = []
    for key in dict.fromkeys(_note_keys(model, lang) + list(model.get("notes") or [])):
        text = _NOTES.get(lang, _NOTES["zh"]).get(key)
        if not text:
            continue
        metrics_agg = _agg_word(metrics[0]["agg"], lang) if metrics else ""
        notes.append("[注意 / Note] " + text.replace("{agg}", metrics_agg))

    if len(lines) == 1:
        lines.append("[状态] 这个组件暂时没有可解读的数字。" if zh
                     else "[Status] No numbers to interpret.")
    return _fit_facts(lines, notes, MAX_FACTS_CHARS, lang)


def _fit_facts(lines, notes, limit, lang="zh"):
    """正文按**整行**装进预算内，[注意] 行永远保留。

    以前是整段 `[:limit]` 硬切，复杂组件（多度量 / 图例展开）正文一长就把尾部
    的注意行切掉 —— 恰恰是最需要「这不是平均、别加单位」的时候提示没了，
    等于把护栏拆了。所以正文可以少几行，约束不能少。
    """
    tail = "\n" + "\n".join(notes) if notes else ""
    budget = max(240, limit - len(tail))
    body, used, cut = [], 0, False
    for ln in lines:
        need = len(ln) + (1 if body else 0)
        if used + need > budget:
            cut = True
            break
        body.append(ln)
        used += need
    if cut:
        body.append("[注意 / Note] 清单过长，后面的度量已省略，不要据此推断全局排名。"
                    if lang == "zh" else
                    "[Note] The sheet was truncated; do not infer a global ranking.")
    return "\n".join(body) + tail


def tile_facts(df, tile, lang="zh"):
    """把某个组件背后的数字摘成一段清单文本（保留旧签名，供界面与自检调用）。"""
    return render_facts(tile_model(df, tile, lang), lang)


# ============================================================
# 3. 提示词
# ============================================================
_SYSTEM_ZH = (
    "你是数据分析师，负责把一份「事实清单」写成看板旁边的一段解读。"
    "这份解读会被直接放进汇报页，所以宁可少写，也绝不编造。\n"
    "必须遵守：\n"
    "① 只能使用清单里出现过的名称和数字；不得新增数字、不得换算量级、不得推断单位"
    "（清单说单位未知，就不要写「元 / 万元」）。\n"
    "② 聚合口径照抄清单：清单写「求和」，就不能说成「平均 / 均价」；反之亦然。\n"
    "③ 「最高 / 最大 / 最低 / 最小」这类极值判断，全篇各只能出现一次，"
    "而且必须与清单里 [极值] 那一行完全一致（同一个主体、同一个数字）；"
    "不要对同一指标给出两个不同的「最高」。\n"
    "④ 只写有信息量的观察：头部集中度、并列、离群值、与合计的关系；"
    "不要逐行复述表格，不要罗列全部分类。\n"
    "⑤ 2–4 条，每条一句话，先给结论再说数字，以「· 」开头；"
    "不要标题、不要表格、不要加粗、不要 Markdown。\n"
    "⑥ 不要用「约四成 / 一半 / 三分之一」这类模糊比例，要写就写清单里给出的百分比。\n"
    "⑦ 清单数据不足以得出结论时，就只写一条说明卡在哪里，不要凑字数。\n"
    "全文控制在 180 字以内。"
)
_SYSTEM_EN = (
    "You are a data analyst writing a short dashboard caption from a FACT SHEET. "
    "It goes straight onto a reporting slide, so write less rather than invent. "
    "Rules: "
    "(1) use only the names and numbers in the sheet — never add numbers, rescale "
    "values or invent units (if the sheet says the unit is unknown, do not write "
    "currency or unit words); "
    "(2) copy the aggregation from the sheet — if it says \"sum\", never call it "
    "\"average\"; "
    "(3) superlatives (highest / lowest / max / min) may each appear once and must "
    "match the [Extremes] line exactly — never give two different \"highest\" for "
    "the same measure; "
    "(4) only write observations with information value (concentration, ties, "
    "outliers, share of total) — do not restate the table row by row; "
    "(5) 2-4 bullets, one sentence each, insight first then the number, prefixed "
    "with \"· \"; no headings, tables, bold or markdown; "
    "(6) no vague ratios like \"about a third\" or \"half\" — use the sheet's "
    "percentages; "
    "(7) if the data is not enough for a conclusion, say so in one bullet instead "
    "of padding. Under 110 words."
)


def build_prompt(facts, tile_label="", lang="zh"):
    """返回 (system, user)。"""
    if lang == "zh":
        user = (f"事实清单（组件「{tile_label or '该组件'}」）：\n\n{facts}\n\n"
                "请只依据上面的清单写 2–4 条解读。")
    else:
        user = (f"Fact sheet for \"{tile_label or 'this tile'}\":\n\n{facts}\n\n"
                "Write 2-4 bullets using only the sheet above.")
    return (_SYSTEM_ZH if lang == "zh" else _SYSTEM_EN), user


# ============================================================
# 4. 生成后校验
# ============================================================
_NUM_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(%|万|亿|[KkMmBb])?")
_MULT = {"万": 1e4, "亿": 1e8, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6,
         "b": 1e9, "B": 1e9}
# 极值后面跟的数字有时是"占合计 21.6%"，那是占比不是指标值，不能拿它跟极值比
_TAIL = r"\s*(%|万|亿|[KkMmBb])?"
_TOP_RE = re.compile(r"最(?:高|大)[^\d\n]{0,16}?(\d[\d,]*(?:\.\d+)?)" + _TAIL)
_LOW_RE = re.compile(r"最(?:低|小)[^\d\n]{0,16}?(\d[\d,]*(?:\.\d+)?)" + _TAIL)
# 「A、B、C 均为 X」这类并列断言：(?<![平]) 避免把"平均为"误认成"均为"
_TIE_ZH = re.compile(r"(?:(?<![平])均|都|同)为?\s*(\d[\d,]*(?:\.\d+)?)")
_TIE_EN = re.compile(r"(?:all|each)\s+(?:at\s+|of\s+|is\s+)?(\d[\d,]*(?:\.\d+)?)",
                     re.I)


def _parse_num(tok, suffix=None):
    try:
        v = float(str(tok).replace(",", ""))
    except Exception:
        return None
    if suffix:
        v *= _MULT.get(suffix, 1)
    return v


_ROUND_MANTISSA = (1, 2, 2.5, 3, 4, 5, 6, 8, 10, 15, 20, 25, 30, 50, 100)


def _looks_threshold(tok, suffix):
    """「超过 1 万元」「3 万以上」这类整齐阈值不算编数——它们不是引用具体数据点。

    没有这一步，"都在 3 万以下"（其实是对的）会被误判成编造，白白触发兜底。
    """
    if not suffix:
        return False
    try:
        m = float(str(tok).replace(",", ""))
    except Exception:
        return False
    if abs(m - round(m)) > 1e-9:
        return False
    return m in _ROUND_MANTISSA or m % 10 == 0


def _allowed_numbers(model):
    """清单里所有合法数字（含占比与分类数），供"编数"检查用。"""
    out = set()

    def add(v):
        f = _num(v)
        if f is not None:
            out.add(round(f, 4))

    for m in model.get("metrics") or []:
        items = m.get("items") or []
        add(m.get("total"))
        add(len(items))
        for _, v in items:
            add(v)
        total = m.get("total")
        for _, v in items:
            sh = _share(v, total)
            if sh is not None:
                add(sh * 100)
        # 「前 N 名占 52%」这类合理推算也算合法，否则会被误判成编数
        for n in range(1, min(len(items), 5) + 1):
            add(n)
            sub = sum(v for _, v in items[:n])
            sh = _share(sub, total)
            if sh is not None:
                add(sh * 100)
            add(sub)
    sc = model.get("scatter")
    if sc:
        for k in ("points", "x_min", "x_max", "y_min", "y_max"):
            add(sc.get(k))
    single = model.get("single")
    if single:
        add(single.get("value"))
    return out


def _close(v, pool):
    for a in pool:
        if abs(v - a) <= max(1.0, abs(a) * 0.012):
            return True
    return False


def _subject_re(names, tail):
    """「某分类 + 最高/最低」的匹配器（名字按长度降序，避免"北京"抢先匹配"北京朝阳"）。"""
    uniq = sorted({str(n) for n in names if str(n).strip()}, key=len, reverse=True)
    if not uniq:
        return None
    body = "|".join(re.escape(n) for n in uniq[:30])
    return re.compile("(" + body + r")[^。；\n\d]{0,12}?" + tail)


def check_text(text, model, facts="", lang="zh"):
    """校验模型输出与事实是否自相矛盾。返回违规说明列表（空 = 通过）。

    这里只查"能被确定性判定"的四类错，都是实测中模型真犯过的：
    编数 / 极值归属错 / 偷换聚合口径 / 无端添加单位。
    """
    problems = []
    body = (text or "").strip()
    if not body:
        return ["empty"]

    metrics = model.get("metrics") or []
    pool = _allowed_numbers(model)

    # (1) 编造数字
    bogus = []
    for tok, suf in _NUM_RE.findall(body):
        v = _parse_num(tok, suf)
        if v is None:
            continue
        if v == int(v) and abs(v) <= 20:      # 「3 个分类」「前 5 名」这类，放行
            continue
        if _looks_threshold(tok, suf):        # 「超过 1 万元」这类整齐阈值，放行
            continue
        if not _close(v, pool):
            bogus.append(f"{tok}{suf or ''}")
    if bogus:
        problems.append(("bogus_numbers", ", ".join(bogus[:4])))

    # (2) 极值必须等于全局极值，且主体必须是真正的极值主体
    if metrics and (metrics[0].get("items") or []):
        items = metrics[0]["items"]
        hi_val = items[0][1]
        lo_val = items[-1][1]
        # 并列时多个主体都算"最高/最低"，不算错
        hi_names = {str(n) for n, v in items if _close(v, [hi_val])}
        lo_names = {str(n) for n, v in items if _close(v, [lo_val])}
        for regex, want, name in ((_TOP_RE, hi_val, "max"), (_LOW_RE, lo_val, "min")):
            for tok, suf in regex.findall(body):
                if suf == "%":        # 「最高，占合计 21.6%」——占比不参与极值比较
                    continue
                v = _parse_num(tok, suf)
                if v is None:
                    continue
                if not _close(v, [want]) and not (v == int(v) and abs(v) <= 20):
                    problems.append(("wrong_extreme", name))
        if len(items) > 1:
            cand = [n for n, _ in items[:16]] + [n for n, _ in items[-8:]]
            for tail, allowed, which in ((r"最(?:高|大)", hi_names, "max"),
                                         (r"最(?:低|小)", lo_names, "min")):
                rx = _subject_re(cand, tail)
                if not rx:
                    continue
                for mm in rx.finditer(body):
                    if mm.group(1) not in allowed:
                        problems.append(("wrong_subject", mm.group(1)))

            # 「深圳、广州、西安均为 23,600」：列出的每个主体都得真的等于这个数。
            # 实测模型会把三个不同的值说成"并列"，光看数字合法是抓不出来的。
            vals = {str(n): v for n, v in items}
            for rx in (_TIE_ZH, _TIE_EN):
                for mm in rx.finditer(body):
                    v = _parse_num(mm.group(1))
                    if v is None:
                        continue
                    seg = body[max(0, mm.start() - 48):mm.start()]
                    # 只看同一句：否则上一句的「上海最低」会被拽进来当成并列主体
                    seg = re.split(r"[。；;！!？?\n]", seg)[-1]
                    named = [n for n in vals if n in seg]
                    if len(named) < 2:
                        continue
                    bad = [n for n in named if not _close(vals[n], [v])]
                    if bad:
                        problems.append(("wrong_tie", "、".join(bad[:3])))

    # (3) 偷换聚合口径（双向都查：求和不能说成平均，平均也不能说成求和）
    aggs = {m.get("agg") for m in metrics}
    low = body.lower()
    mean_hit = any(w in low for w in (w.lower() for w in _MEAN_WORDS))
    sum_hit = any(w in low for w in ("求和", "合计值", "总和", "summed", "sum of"))
    if metrics and "avg" not in aggs and mean_hit:
        problems.append(("mean_instead_of_sum", metrics[0].get("agg") or "sum"))
    if aggs == {"avg"} and sum_hit and not mean_hit:
        problems.append(("sum_instead_of_mean", "avg"))

    # (4) 清单没说单位就不许加单位
    # 注意：不能拿 facts 文本判断——里面的 [注意] 行本身就写着"不要写元"，
    # 拿它当依据等于永远放行。只认列名 / 口径说明这类真正的来源字段。
    unit_src = " ".join(
        [str(m.get("name") or "") for m in metrics]
        + [str(m.get("head") or "") for m in metrics]
        + [str(model.get("label") or ""),
           str((model.get("single") or {}).get("hint") or "")]
    ).lower()
    have_units = [u.lower() for u in _UNIT_WORDS if u.lower() in unit_src]
    for u in _UNIT_WORDS:
        if u.lower() in body.lower() and u.lower() not in have_units:
            problems.append(("invented_unit", u))
            break

    return problems


# ============================================================
# 5. 兜底摘要（数据直接拼，一定自洽）
# ============================================================
def fallback_text(model, lang="zh"):
    """模型输出过不了校验时的兜底：直接按数据结构拼 2–4 句，保证逻辑正确。"""
    zh = lang == "zh"
    lines = []
    metrics = model.get("metrics") or []
    for m in metrics[:1]:
        items = m.get("items") or []
        total = m.get("total")
        name = m.get("name") or ("数值" if zh else "value")
        if len(items) == 1:
            lab, val = items[0]
            lines.append(f"· {lab}：{_exact(val, lang)}"
                         if zh else f"· {lab}: {_exact(val, lang)}")
            break
        if not items:
            continue
        hi_lab, hi_val = items[0]
        lo_lab, lo_val = items[-1]
        hi_sh = _share(hi_val, total)
        lo_sh = _share(lo_val, total)
        if zh:
            lines.append(f"· {hi_lab}的{name}最高，{_exact(hi_val, lang)}"
                         + (f"，占合计 {hi_sh * 100:.1f}%" if hi_sh is not None else "") + "。")
            lines.append(f"· {lo_lab}最低，{_exact(lo_val, lang)}"
                         + (f"，占合计 {lo_sh * 100:.1f}%" if lo_sh is not None else "") + "。")
        else:
            lines.append(f"· {hi_lab} is highest on {name} at {_exact(hi_val, lang)}"
                         + (f" ({hi_sh * 100:.1f}% of total)" if hi_sh is not None else "") + ".")
            lines.append(f"· {lo_lab} is lowest at {_exact(lo_val, lang)}"
                         + (f" ({lo_sh * 100:.1f}% of total)" if lo_sh is not None else "") + ".")
        # 只有 3 个以上分类时"前 3 名占比"才有信息量，否则等于 100%
        if len(items) > 3 and total:
            top3 = sum(v for _, v in items[:3])
            sh = _share(top3, total)
            if sh is not None:
                lines.append(f"· 前 3 名合计占 {sh * 100:.1f}%，"
                             f"共 {len(items)} 个分类。"
                             if zh else
                             f"· Top 3 account for {sh * 100:.1f}% of the total "
                             f"across {len(items)} categories.")
        ties = _tie_groups(items)
        for v, names in ties[:2]:
            lines.append(f"· {'、'.join(names)} 并列，均为 {_exact(v, lang)}。"
                         if zh else
                         f"· {', '.join(names)} are tied at {_exact(v, lang)}.")
        break

    sc = model.get("scatter")
    if sc and not lines:
        lines.append(
            (f"· 共 {sc['points']} 个点，X 在 {_exact(sc['x_min'], lang)} ~ "
             f"{_exact(sc['x_max'], lang)} 之间，Y 在 {_exact(sc['y_min'], lang)} ~ "
             f"{_exact(sc['y_max'], lang)} 之间。") if zh else
            (f"· {sc['points']} points; X spans {_exact(sc['x_min'], lang)} to "
             f"{_exact(sc['x_max'], lang)}, Y spans {_exact(sc['y_min'], lang)} to "
             f"{_exact(sc['y_max'], lang)}."))

    single = model.get("single")
    if single and not lines:
        lines.append(f"· 当前值 {_exact(single.get('value'), lang)}"
                     + (f"（{single['hint']}）" if single.get("hint") else "") + "。"
                     if zh else
                     f"· Current value {_exact(single.get('value'), lang)}.")

    if not lines:
        lines.append("· 这个组件暂时没有可解读的数字。"
                     if zh else "· No numbers to interpret here.")
    return "\n".join(lines[:5])


# ============================================================
# 6. 入口
# ============================================================
def generate(client, facts, tile_label="", lang="zh", model=None):
    """请求模型生成解读；输出与事实冲突时重写一次，仍冲突则用数据摘要兜底。

    失败（网络 / 未配置 / 模型返回空）抛 TaskFailed，消息直接给人看。
    """
    from ui.tasks import TaskFailed

    if not (facts or "").strip():
        raise TaskFailed("这里没有可解读的数据" if lang == "zh"
                         else "There is no data to read")

    system, user = build_prompt(facts, tile_label, lang)
    problems = []
    for attempt in (1, 2):
        text = client.chat(system, user)
        text = (text or "").strip()
        if not text:
            if attempt == 1:
                continue
            raise TaskFailed("模型没有返回内容，请重试" if lang == "zh"
                             else "The model returned nothing — try again")
        if text.startswith("❌"):
            # 网络 / 鉴权这类硬失败：没有内容可校验，直接如实上报
            raise TaskFailed(text.lstrip("❌ ").strip() or "llm_failed")
        problems = check_text(text, model or {}, facts, lang)
        if not problems:
            return text
        if attempt == 1 and model:
            # 把违规点作为纠正提示重来一次，比直接兜底更有可能拿到漂亮的文字
            hint = _retry_hint(problems, lang)
            system, user = build_prompt(facts, tile_label, lang)
            user = user + "\n\n" + hint

    if model:
        return fallback_text(model, lang)
    raise TaskFailed("模型输出与数据不一致，请重试" if lang == "zh"
                     else "The answer contradicted the data — try again")


def _retry_hint(problems, lang="zh"):
    zh = lang == "zh"
    rows = []
    for code, detail in problems:
        if code == "bogus_numbers":
            rows.append(("上一版里这些数字在清单中找不到，不要使用：%s" % detail) if zh
                        else ("These numbers are not in the sheet: %s" % detail))
        elif code == "wrong_extreme":
            rows.append(("上一版把「最高/最低」判错了，请严格照抄清单的 [极值] 行") if zh
                        else "The superlative was wrong — copy the [Extremes] line exactly")
        elif code == "wrong_subject":
            rows.append(("「%s」并不是该指标的极值主体，请照抄清单 [极值] 行里的名称" % detail) if zh
                        else ("\"%s\" is not the extreme of that measure — copy the "
                              "[Extremes] line" % detail))
        elif code == "wrong_tie":
            rows.append(("「%s」的数值并不相同，不能写成并列/均等" % detail) if zh
                        else ("\"%s\" do not share the same value — do not call them a tie"
                              % detail))
        elif code == "mean_instead_of_sum":
            rows.append(("上一版把「%s」说成了平均，口径必须照抄清单" % detail) if zh
                        else ("You called [%s] an average; copy the sheet's aggregation"
                              % detail))
        elif code == "sum_instead_of_mean":
            rows.append("上一版把平均说成了求和，口径必须照抄清单" if zh
                        else "You called the average a sum; copy the sheet's aggregation")
        elif code == "invented_unit":
            rows.append(("清单没有单位，上一版却加了「%s」" % detail) if zh
                        else ("The sheet gives no unit, but you added \"%s\"" % detail))
    if not rows:
        rows.append("上一版的数字或结论与清单不一致，请严格照清单重写" if zh
                    else "The numbers contradicted the sheet — rewrite strictly from it")
    head = "上一版有以下问题，请逐条修正后重写：" if zh else \
           "The previous answer had these problems — fix each and rewrite:"
    return head + "\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(rows, 1))
