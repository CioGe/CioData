# -*- coding: utf-8 -*-
"""
看板文字块的「AI 解读」：把某个组件背后的数字整理成事实清单，再交给模型写成通顺的解读。

分两步是刻意的：
1. `tile_facts()` 只做确定性的数字摘录（不调模型），所以能直接被 selfcheck 断言，
   也保证模型不会因为看不到真实数据而瞎编；
2. `generate()` 才去请求模型，提示词里明确「只能用给定事实，不要编造」。

本模块不 import Tk，抛 TaskFailed 交给调用方的后台任务显示。
"""

from __future__ import annotations

import dashboard as DB

MAX_FACTS_CHARS = 1800
TOP_N = 6


def _n(v, lang="zh", dec=2):
    try:
        return DB.fmt_number(float(v), dec, lang)
    except Exception:
        return str(v)


def _top_pairs(labels, values, n=TOP_N):
    pairs = [(str(l), v) for l, v in zip(labels, values)]
    pairs = [p for p in pairs if p[1] is not None]
    pairs.sort(key=lambda p: p[1], reverse=True)
    return pairs[:n]


def _chart_facts(df, tile, lang):
    spec = tile.get("spec") or {}
    r = DB.chart_series(df, spec, lang)
    if r.get("error"):
        return (f"- 组件：{DB.tile_title(tile, lang)}\n"
                f"- 当前无法出图（{r['error']}），没有可解读的数字。")
    x = r.get("x") or []
    series = r.get("series") or []
    ctype = str(spec.get("ctype", "bar"))
    kind_zh = {"bar": "柱状图", "line": "折线图", "pie": "饼图", "scatter": "散点图"}
    kind_en = {"bar": "bar chart", "line": "line chart", "pie": "pie", "scatter": "scatter"}
    kind = (kind_zh if lang == "zh" else kind_en).get(ctype, ctype)

    lines = [f"- 组件：{DB.tile_title(tile, lang)}（{kind}）",
             f"- 分类数：{len(x)}；系列数：{len(series)}"]
    for s in series[:4]:
        vals = [v for v in (s.get("values") or []) if v is not None]
        if not vals:
            continue
        total = sum(vals)
        labels = x if ctype != "scatter" else (s.get("x") or [])
        tops = _top_pairs(labels, s.get("values") or [])
        name = str(s.get("name") or "值")
        lines.append(f"- 系列「{name}」：合计 {_n(total, lang)}，"
                     f"最大 {_n(max(vals), lang)}，最小 {_n(min(vals), lang)}")
        if tops:
            shown = "，".join(f"{lab} {_n(v, lang)}" for lab, v in tops)
            lines.append(f"  数值最高的几项：{shown}")
        if ctype == "pie" and total:
            shares = "，".join(f"{lab} {v / total * 100:.1f}%" for lab, v in tops[:4])
            lines.append(f"  占比：{shares}")
    return "\n".join(lines)


def _pivot_facts(df, tile, lang):
    spec = tile.get("spec") or {}
    r = DB.pivot_frame(df, spec, lang)
    if r.get("error"):
        return (f"- 组件：{DB.tile_title(tile, lang)}\n"
                f"- 当前无法生成表格（{r['error']}）。")
    cols = r.get("columns") or []
    rows = r.get("rows") or []
    lines = [f"- 组件：{DB.tile_title(tile, lang)}（透视表）",
             f"- 列：{' | '.join(str(c) for c in cols[:8])}",
             f"- 数据行数：{max(0, len(rows) - 1)}"]
    for row in rows[:8]:
        lines.append("  " + " | ".join(str(v) for v in row[:8]))
    if len(rows) > 8:
        lines.append(f"  …（其余 {len(rows) - 8} 行略）")
    return "\n".join(lines)


def _value_facts(df, tile, lang):
    spec = tile.get("spec") or {}
    r = DB.value_card(df, spec, lang)
    lines = [f"- 组件：{DB.tile_title(tile, lang)}（数值卡）"]
    if r.get("ok"):
        lines.append(f"- 当前值：{r.get('text')}")
        if r.get("hint"):
            lines.append(f"- 口径：{r['hint']}")
    else:
        lines.append(f"- 当前无法计算（{r.get('error') or 'no_data'}）。")
    return "\n".join(lines)


def tile_facts(df, tile, lang="zh"):
    """把某个组件背后的数字摘成一段事实清单（纯文本，可直接塞进提示词）。"""
    if not isinstance(tile, dict) or df is None:
        return ""
    kind = tile.get("kind")
    try:
        if kind == DB.TILE_CHART:
            text = _chart_facts(df, tile, lang)
        elif kind == DB.TILE_PIVOT:
            text = _pivot_facts(df, tile, lang)
        elif kind == DB.TILE_VALUE:
            text = _value_facts(df, tile, lang)
        else:
            text = f"- 组件：{DB.tile_title(tile, lang)}"
    except Exception as e:
        text = f"- 读取组件数据失败：{e}"
    return text[:MAX_FACTS_CHARS]


_SYSTEM_ZH = (
    "你是数据分析师，负责把一组真实的统计数字写成给业务同事看的解读。"
    "要求：① 只能使用给定事实里的数字，绝不编造；② 用简体中文，3–5 条，"
    "每条一句话，先给结论再说数字；③ 不要用 Markdown 标题、不要用表格、"
    "不要加粗，每条前面用「· 」开头；④ 全文控制在 200 字以内。"
)
_SYSTEM_EN = (
    "You are a data analyst writing a short interpretation of real numbers for "
    "business readers. Rules: (1) use only the numbers given, never invent any; "
    "(2) 3-5 bullets, one sentence each, lead with the insight then the number; "
    "(3) no markdown headings, tables or bold, prefix each line with \"· \"; "
    "(4) keep it under 120 words."
)


def build_prompt(facts, tile_label="", lang="zh"):
    """返回 (system, user)。"""
    if lang == "zh":
        system = _SYSTEM_ZH
        user = (f"下面是「{tile_label or '该组件'}」当前的数据事实：\n\n{facts}\n\n"
                "请据此写出这段看板文字。")
    else:
        system = _SYSTEM_EN
        user = (f"Here are the current figures for \"{tile_label or 'this tile'}\":\n\n"
                f"{facts}\n\nWrite the dashboard caption from them.")
    return system, user


def generate(client, facts, tile_label="", lang="zh"):
    """请求模型生成解读。失败抛 TaskFailed（由后台任务转成界面提示）。

    消息直接给人看，所以用自然语言而不是错误码——它会被原样显示在弹窗里。
    """
    from ui.tasks import TaskFailed

    if not facts.strip():
        raise TaskFailed("这里没有可解读的数据" if lang == "zh"
                         else "There is no data to read")
    system, user = build_prompt(facts, tile_label, lang)
    text = client.chat(system, user)
    text = (text or "").strip()
    if not text:
        raise TaskFailed("模型没有返回内容，请重试" if lang == "zh"
                         else "The model returned nothing — try again")
    if text.startswith("❌"):
        raise TaskFailed(text.lstrip("❌ ").strip() or "llm_failed")
    return text
