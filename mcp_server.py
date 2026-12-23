# -*- coding: utf-8 -*-
"""
CioData MCP 服务器（stdio 传输，零第三方依赖）。

把 CioData 的核心能力暴露给 MCP 客户端（opencode / Claude Desktop 等）：
    load_data      加载 CSV/Excel 数据（或沿用 settings.json 里上次的数据源）
    load_semantic  加载语义层 YAML（或沿用 settings.json 里上次的路径）
    list_options   列出候选口径（指标/维度/时间预设）—— MCP 客户端模型据此填 intent
    compile_sql    intent JSON -> 白名单校验 + 指标-措辞护栏 + SQL 编译
    execute_sql    只读校验 + 执行，返回 JSON 行
    get_schema     数据列/类型/样本值（写兜底 SQL 前先看这个）

设计要点：MCP 调用方本身就是 LLM，所以应用内的「ask_json 意图识别」环节
由客户端模型完成（看 list_options -> 填 intent -> compile_sql），
服务端只保留确定性的校验/编译/只读防线，链路与桌面版完全一致。

协议：JSON-RPC 2.0，按行分帧（每行一个消息），UTF-8。
"""

import json
import os
import sys
import traceback
import warnings

warnings.filterwarnings("ignore")

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

try:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import semantic_layer
from data_loader import load_csv, load_excel
from sql_engine import execute_sql, validate_readonly_query

_STATE = {"df": None, "lay": None, "data_name": "", "sem_path": ""}

PROTOCOL_VERSION = "2025-06-18"
MAX_ROWS_CAP = 1000


def _settings():
    """读 settings.json（容错：不存在/损坏返回空 dict）。"""
    try:
        with open(os.path.join(_HERE, "settings.json"), encoding="utf-8") as f:
            s = json.load(f)
            return s if isinstance(s, dict) else {}
    except Exception:
        return {}


def _records(df, limit):
    """DataFrame -> (records, truncated)，NaN 转 None 保证 JSON 合法。"""
    import pandas as pd
    out = df.head(limit + 1)
    truncated = len(out) > limit
    out = out.head(limit)
    out = out.astype(object).where(pd.notnull(out), None)
    recs = out.to_dict(orient="records")
    for r in recs:
        for k, v in list(r.items()):
            if hasattr(v, "isoformat"):
                r[k] = v.isoformat()
            elif not isinstance(v, (str, int, float, bool, type(None), list, dict)):
                r[k] = str(v)
    return recs, truncated


# ---------------- 工具实现 ----------------

def tool_load_data(path: str = "", sheet: str = "", max_rows: int = 100) -> str:
    if not path:
        src = (_settings().get("session") or {}).get("source") or {}
        path = src.get("path", "") if src.get("kind") == "file" else ""
    if not path:
        return "错误：未提供 path，且 settings.json 里没有可沿用的上次数据源。"
    if not os.path.isfile(path):
        return "错误：文件不存在：%s" % path
    if path.lower().endswith((".xlsx", ".xls")):
        if sheet:
            sheets, err = load_excel(path, sheet_name=sheet)
        else:
            sheets, err = load_excel(path)
            if isinstance(sheets, dict) and sheets:
                first = next(iter(sheets))
                sheets, _ = {first: sheets[first]}, ""
        if err:
            return "错误：" + err
        if not sheets:
            return "错误：Excel 里没有可读的 sheet。"
        name, df = next(iter(sheets.items()))
        _STATE["df"], _STATE["data_name"] = df, "%s / %s" % (os.path.basename(path), name)
        info = {"loaded_sheet": name}
    else:
        df, err = load_csv(path)
        if err:
            return "错误：" + err
        _STATE["df"], _STATE["data_name"] = df, os.path.basename(path)
        info = {}
    cols = [{"name": c, "dtype": str(t)}
            for c, t in zip(_STATE["df"].columns, _STATE["df"].dtypes)]
    recs, _ = _records(_STATE["df"], 3)
    return json.dumps({
        "ok": True, "rows": len(_STATE["df"]), "columns": cols,
        "preview_3_rows": recs, **info,
        "hint": "数据已注册为表 df。可调用 get_schema 看样本值，"
                "或 load_semantic + list_options 走语义层。",
    }, ensure_ascii=False)


def tool_load_semantic(path: str = "") -> str:
    if not path:
        path = _settings().get("semantic_yaml_path", "")
    if not path:
        return "错误：未提供 path，且 settings.json 里没有可沿用的语义层路径。"
    if not os.path.isfile(path):
        return "错误：文件不存在：%s" % path
    try:
        lay = semantic_layer.load_file(path)
    except Exception as e:
        return "错误：YAML 加载/校验失败：%s" % e
    _STATE["lay"], _STATE["sem_path"] = lay, path
    return json.dumps({"ok": True, "summary": lay.summary(), "path": path,
                       "hint": "下一步调用 list_options 查看候选口径。"},
                      ensure_ascii=False)


def tool_list_options() -> str:
    if _STATE["lay"] is None:
        return "错误：先调用 load_semantic 加载语义层。"
    return _STATE["lay"].build_prompt_options()


def tool_compile_sql(intent) -> str:
    if _STATE["lay"] is None:
        return "错误：先调用 load_semantic 加载语义层。"
    if isinstance(intent, dict):
        raw = json.dumps(intent, ensure_ascii=False)
    elif isinstance(intent, str):
        raw = intent.strip()
        try:
            json.loads(raw)
        except Exception:
            return "错误：intent 不是合法 JSON。"
    else:
        return "错误：intent 必须是 JSON 对象。"
    lay = _STATE["lay"]
    ok, result = lay.validate(raw)
    if not ok:
        return json.dumps({"ok": False, "stage": "validate", "error": str(result)},
                          ensure_ascii=False)
    q = str(result.get("_question", "") or "")
    mismatch = lay.metric_match_error(q, str(result.get("metric", ""))) if q else ""
    if mismatch:
        return json.dumps({"ok": False, "stage": "guard", "error": mismatch},
                          ensure_ascii=False)
    try:
        sql = lay.compile(result)
    except Exception as e:
        return json.dumps({"ok": False, "stage": "compile", "error": str(e)},
                          ensure_ascii=False)
    return json.dumps({"ok": True, "sql": sql, "intent": result,
                       "echo": lay.echo_line(result)}, ensure_ascii=False)


def tool_execute_sql(sql: str, max_rows: int = 100) -> str:
    if _STATE["df"] is None:
        return "错误：先调用 load_data 加载数据。"
    sql = (sql or "").strip()
    if not sql:
        return "错误：sql 为空。"
    ok, err = validate_readonly_query(sql)
    if not ok:
        return json.dumps({"ok": False, "stage": "readonly", "error": err},
                          ensure_ascii=False)
    res, err = execute_sql(_STATE["df"], sql)
    if err:
        return json.dumps({"ok": False, "stage": "execute", "error": err},
                          ensure_ascii=False)
    limit = max(1, min(int(max_rows or 100), MAX_ROWS_CAP))
    recs, truncated = _records(res, limit)
    return json.dumps({
        "ok": True, "columns": list(map(str, res.columns)),
        "total_rows": len(res), "returned_rows": len(recs),
        "truncated": truncated, "rows": recs,
    }, ensure_ascii=False)


def tool_get_schema(max_samples: int = 5) -> str:
    if _STATE["df"] is None:
        return "错误：先调用 load_data 加载数据。"
    df = _STATE["df"]
    cols = []
    for c in df.columns:
        try:
            nun = int(df[c].nunique(dropna=True))
        except Exception:
            nun = -1
        col = {"name": str(c), "dtype": str(df[c].dtype), "n_unique": nun}
        if 0 < nun <= 50:
            vals = [str(v) for v in df[c].dropna().unique()[:max_samples]]
            col["sample_values"] = vals
        cols.append(col)
    return json.dumps({"ok": True, "rows": len(df), "columns": cols},
                      ensure_ascii=False)


# ---------------- MCP 协议层 ----------------

_TOOLS = [
    {
        "name": "load_data",
        "description": "加载 CSV/Excel 为可查询数据（注册为表 df）。path 留空则沿用 "
                       "CioData settings.json 里上次的数据源。sheet 仅 Excel 有效，留空取第一个。",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "CSV/XLSX 文件路径"},
            "sheet": {"type": "string", "description": "Excel sheet 名（可选）"},
            "max_rows": {"type": "integer", "description": "预览行数，默认 3"},
        }},
    },
    {
        "name": "load_semantic",
        "description": "加载语义层 YAML（业务口径词汇库：指标/维度/时间预设）。"
                       "path 留空则沿用 settings.json 里上次的语义层。",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "YAML 文件路径"},
        }},
    },
    {
        "name": "list_options",
        "description": "列出语义层候选口径（指标 ID/名称/同义词、维度枚举、时间预设）。"
                       "客户端模型据此为 compile_sql 填 intent。不泄露列名和 SQL 片段。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "compile_sql",
        "description": "把 intent JSON 编译成 SQL（与桌面版同链路：白名单校验 -> "
                       "指标-措辞护栏 -> SQL 编译）。intent 字段：metric(必填)、"
                       "filters[{dimension,op,value}]、time_range{preset}、group_by[]。"
                       "可选 _question 填用户原话，用于护栏交叉校验。",
        "inputSchema": {"type": "object", "properties": {
            "intent": {"type": "object", "description": "意图对象（见 list_options）"},
        }, "required": ["intent"]},
    },
    {
        "name": "execute_sql",
        "description": "只读校验并执行 SELECT（只允许查询，写操作会被拦截）。"
                       "返回 JSON 行，默认最多 100 行（可调，上限 1000）。",
        "inputSchema": {"type": "object", "properties": {
            "sql": {"type": "string", "description": "SELECT 语句"},
            "max_rows": {"type": "integer", "description": "返回行数上限，默认 100"},
        }, "required": ["sql"]},
    },
    {
        "name": "get_schema",
        "description": "查看当前数据的列名/类型/唯一值数/低基数列样本值（写 SQL 前先看）。",
        "inputSchema": {"type": "object", "properties": {
            "max_samples": {"type": "integer", "description": "样本值个数，默认 5"},
        }},
    },
]

_IMPL = {
    "load_data": tool_load_data,
    "load_semantic": tool_load_semantic,
    "list_options": tool_list_options,
    "compile_sql": tool_compile_sql,
    "execute_sql": tool_execute_sql,
    "get_schema": tool_get_schema,
}


def _send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _result(req_id, result):
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id, code, message):
    _send({"jsonrpc": "2.0", "id": req_id,
           "error": {"code": code, "message": message}})


def _handle(msg):
    if not isinstance(msg, dict):
        return
    method = str(msg.get("method", ""))
    req_id = msg.get("id")
    if req_id is None:
        return  # 通知（如 notifications/initialized）：不回应

    if method == "initialize":
        pv = str((msg.get("params") or {}).get("protocolVersion") or
                 PROTOCOL_VERSION)
        _result(req_id, {
            "protocolVersion": pv,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ciodata", "version": "1.0.0"},
        })
    elif method == "ping":
        _result(req_id, {})
    elif method == "tools/list":
        _result(req_id, {"tools": _TOOLS})
    elif method == "tools/call":
        params = msg.get("params") or {}
        name = str(params.get("name", ""))
        args = params.get("arguments") or {}
        if name not in _IMPL:
            _error(req_id, -32602, "未知工具：%s" % name)
            return
        try:
            if isinstance(args, dict):
                text = _IMPL[name](**args)
            else:
                text = _IMPL[name]()
            # isError 判定：纯文本以「错误」开头，或 JSON 带 ok=False（如
            # 只读拦截/白名单拦截/护栏拦截，这类失败对客户端是有效信息，
            # 走 tool 级错误而非协议错误，客户端模型可读内容自行纠正）
            is_err = isinstance(text, str) and text.startswith("错误")
            if not is_err:
                try:
                    parsed = json.loads(text)
                    is_err = isinstance(parsed, dict) and parsed.get("ok") is False
                except Exception:
                    pass
            _result(req_id, {"content": [{"type": "text", "text": text}],
                             "isError": is_err})
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            _result(req_id, {"content": [{"type": "text",
                                          "text": "错误：%s" % e}],
                             "isError": True})
    else:
        _error(req_id, -32601, "未知方法：%s" % method)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            _handle(json.loads(line))
        except Exception as e:
            traceback.print_exc(file=sys.stderr)


if __name__ == "__main__":
    main()
