# -*- coding: utf-8 -*-
"""
会话恢复：关掉应用再打开，接着上次的数据和查询进度。

刻意**不序列化 DataFrame**：
  - 10 万行存下来是几十 MB，而且源文件更新后快照立刻过期；
  - 只存「数据源引用（路径 / sheet / 行数上限）」+ 视图状态，
    重开时按引用重新读取，再回放上次那条 SQL 还原结果表。

本模块只做纯逻辑（校验 / 探测 / 读取），不碰 Tk，可被 selfcheck 直接测试。

快照结构 v1：
  {
    "v": 1,
    "source": {"kind": "file|sample|databricks",
               "path": "...", "sheet": "...", "limit": 100000, "name": "..."},
    "sql": "编辑器里的文本（哪怕没运行也保留）",
    "result_sql": "上次成功执行的 SQL（用于回放）",
    "has_result": bool,
    "visible_columns": [...],
    "page": 1,
    "page_size": 100,
    "chat_log": [["user", "..."], ["sql", "SELECT ...", ""]],
    "chat_history": [{"role": "user", "content": "..."}]
  }
"""

import os

from data_loader import load_excel, load_csv

SCHEMA_VERSION = 1
MAX_SQL_LEN = 20000
MAX_COLS = 500
MAX_PATH_LEN = 2000
SUPPORTED_EXT = (".xlsx", ".xls", ".csv")
VALID_KINDS = ("file", "sample", "databricks")
CHAT_KINDS = ("user", "text", "error", "sql")
MAX_CHAT_ITEMS = 200
MAX_HISTORY_ITEMS = 100
MAX_CHAT_TEXT = 20000
MAX_TAG_TEXT = 200


def _chat_items(raw):
    """聊天渲染日志：[(kind, str)] 或 [(kind, str, tag)]。

    旧二元组自动升级为三元组（tag=""），保证语言切换重放时不丢兜底标注。
    """
    if not isinstance(raw, list):
        return []
    out = []
    for it in raw[:MAX_CHAT_ITEMS]:
        if isinstance(it, (list, tuple)) and len(it) in (2, 3):
            kind, text = it[0], it[1]
            if kind in CHAT_KINDS and isinstance(text, str):
                tag = it[2] if len(it) == 3 and isinstance(it[2], str) else ""
                out.append([kind, text[:MAX_CHAT_TEXT], tag[:MAX_TAG_TEXT]])
    return out


def _history_items(raw):
    """LLM 对话上下文：只允许 [{role, content}]。"""
    if not isinstance(raw, list):
        return []
    out = []
    for it in raw[:MAX_HISTORY_ITEMS]:
        if isinstance(it, dict) and it.get("role") in ("user", "assistant"):
            content = it.get("content")
            if isinstance(content, str):
                out.append({"role": it["role"], "content": content[:MAX_CHAT_TEXT]})
    return out


def _str(value, limit=500):
    return value if isinstance(value, str) and len(value) <= limit else (
        value[:limit] if isinstance(value, str) else "")


def _int(value, default, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if low <= value <= high else default


def empty_session():
    """首次运行 / 快照损坏时的空快照。"""
    return {
        "v": SCHEMA_VERSION,
        "source": None,
        "sql": "",
        "result_sql": "",
        "has_result": False,
        "visible_columns": [],
        "page": 1,
        "page_size": None,
        "chat_log": [],
        "chat_history": [],
    }


def normalize(raw):
    """把任意来源的快照洗成可用 dict；版本不认识或结构损坏就返回 None。

    settings.json 可能被手工改坏、被旧版本写过、或被截断，
    这里必须保证「脏数据 = 不恢复」，绝不能让启动流程崩掉。
    """
    if not isinstance(raw, dict) or raw.get("v") != SCHEMA_VERSION:
        return None

    out = empty_session()
    src = raw.get("source")
    if isinstance(src, dict) and src.get("kind") in VALID_KINDS:
        sheet = _str(src.get("sheet"), 300)
        out["source"] = {
            "kind": src["kind"],
            "path": _str(src.get("path"), MAX_PATH_LEN),
            "sheet": sheet or None,
            "limit": _int(src.get("limit"), 0, 0, 10000000),
            "name": _str(src.get("name"), 500),
        }

    out["sql"] = _str(raw.get("sql"), MAX_SQL_LEN)
    out["result_sql"] = _str(raw.get("result_sql"), MAX_SQL_LEN)
    out["has_result"] = bool(raw.get("has_result")) and bool(out["result_sql"])
    cols = raw.get("visible_columns")
    if isinstance(cols, list):
        out["visible_columns"] = [c for c in cols[:MAX_COLS]
                                  if isinstance(c, str) and len(c) <= 300]
    out["page"] = _int(raw.get("page"), 1, 1, 1000000)
    out["page_size"] = (None if raw.get("page_size") is None
                        else _int(raw.get("page_size"), 100, 1, 1000000))
    out["chat_log"] = _chat_items(raw.get("chat_log"))
    out["chat_history"] = _history_items(raw.get("chat_history"))
    return out


def source_status(source):
    """数据源还能不能读。返回 (code, path)；code ∈ ok/missing/unsupported/databricks/none。"""
    if not isinstance(source, dict) or not source:
        return "none", ""
    if source.get("kind") == "databricks":
        # 云端数据源不自动重连：需要 token/网络，且可能把启动拖死
        return "databricks", ""
    path = source.get("path") or ""
    if not path or not os.path.isfile(path):
        return "missing", path
    if not path.lower().endswith(SUPPORTED_EXT):
        return "unsupported", path
    return "ok", path


def load_source(source):
    """按引用重新读取数据。返回 (df, err)；err 为空表示成功。"""
    code, path = source_status(source)
    if code != "ok":
        return None, code

    sheet = source.get("sheet")
    limit = source.get("limit") or None
    if path.lower().endswith((".xlsx", ".xls")):
        sheets, err = load_excel(path, sheet_name=sheet or None, nrows=limit)
        if err:
            return None, err
        df = sheets.get(sheet) if (sheet and sheet in sheets) else next(
            iter(sheets.values()), None)
    else:
        df, err = load_csv(path, nrows=limit)
        if err:
            return None, err

    if df is None or len(df.columns) == 0:
        return None, "empty"
    if len(df) == 0:
        return None, "empty"
    return df, ""


def display_name(source):
    """快照里数据源的展示名（缺失时退化成文件名）。"""
    if not isinstance(source, dict):
        return ""
    name = source.get("name") or ""
    if not name and source.get("path"):
        name = os.path.basename(source["path"])
    return name
