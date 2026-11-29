# -*- coding: utf-8 -*-
"""
语义层：YAML 定义业务口径 → LLM 只填意图槽位 → 代码确定性编译 SQL。

设计要点（对应 CR）：
  1. LLM 永远看不到 condition / column / sql 片段，只看到「名字 + 同义词 + 说明 + 可选值」；
     它输出的是意图 JSON，不是 SQL。
  2. 所有真实列名、业务过滤条件、时间片段都来自 YAML，由本模块拼装，不经过模型自由发挥。
  3. 三道防注入闸：枚举白名单 → 值转义 → validate_readonly_query 只读兜底。
  4. __OUT_OF_LIST__ 是「用户问的值超出白名单」的硬信号：出现即校验失败 → 兜底，
     绝不替换成清单里的近似值后放行（防静默错配）。

本模块纯逻辑、不碰 Tk，可被 selfcheck 直接测试。只用 yaml.safe_load。
"""

import json
import os
import re
from typing import Tuple

import yaml

import config
from sql_engine import validate_readonly_query

SCHEMA_VERSION = 1
REQUIRED_SECTIONS = ("meta", "metrics", "dimensions", "time_presets")
ALLOWED_OPS = ("=", "!=", ">", ">=", "<", "<=", "IN", "NOT IN", "LIKE")
ALLOWED_AGGS = ("count", "count_distinct", "sum", "avg", "max", "min")
OUT_OF_LIST = "__OUT_OF_LIST__"


class SemanticError(Exception):
    """语义层加载 / 校验 / 编译失败的可预期错误，消息可直接展示给用户。"""


# ---------- 内部工具 ----------
def _extract_json(text: str) -> str:
    """从模型原始输出里取 JSON：去 <think> → 代码块 → 首个 { 到末个 }。"""
    if not text:
        return ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = text.strip()
    m = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    i, j = text.find("{"), text.rfind("}")
    if i >= 0 and j > i:
        return text[i:j + 1].strip()
    return text


def _contains_out_of_list(obj) -> bool:
    """递归检查任意层是否出现 __OUT_OF_LIST__（含 key 与 value）。"""
    if isinstance(obj, str):
        return OUT_OF_LIST in obj
    if isinstance(obj, dict):
        return any(_contains_out_of_list(k) or _contains_out_of_list(v)
                   for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return any(_contains_out_of_list(v) for v in obj)
    return False


def _ident(name: str) -> str:
    """YAML 提供的列名：常规标识符直接用，含空格/中文/符号才加双引号。"""
    name = str(name)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        return name
    return '"' + name.replace('"', '""') + '"'


def _literal(value) -> str:
    """单个字面量：数字直出，其余一律加单引号并转义内部单引号。"""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _sql_value(op: str, value) -> str:
    op = str(op).upper()
    if op in ("IN", "NOT IN"):
        vals = value if isinstance(value, (list, tuple)) else [value]
        if not vals:
            raise SemanticError("IN / NOT IN 的值列表不能为空")
        return "(" + ", ".join(_literal(v) for v in vals) + ")"
    return _literal(value)


def _as_str_list(value) -> list:
    if not isinstance(value, list):
        return []
    return [str(v) for v in value]


# ---------- 加载 ----------
def load_file(path: str) -> "SemanticLayer":
    """读取并校验 YAML。失败抛 SemanticError（消息可直接展示）。"""
    if not path or not os.path.isfile(path):
        raise SemanticError(f"语义层文件不存在：{path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)
    except (yaml.YAMLError, UnicodeDecodeError, OSError) as e:
        raise SemanticError(f"YAML 解析失败：{e}")
    if not isinstance(raw, dict):
        raise SemanticError("YAML 顶层必须是映射（key: value）结构")

    missing = [s for s in REQUIRED_SECTIONS if s not in raw]
    if missing:
        raise SemanticError("缺少必需分段：" + "、".join(missing))

    meta = raw.get("meta")
    if not isinstance(meta, dict):
        raise SemanticError("meta 必须是映射")
    for key in ("name", "table"):
        if not str(meta.get(key, "")).strip():
            raise SemanticError(f"meta.{key} 不能为空")

    metrics = raw.get("metrics")
    if not isinstance(metrics, dict) or not metrics:
        raise SemanticError("metrics 至少要定义一个指标")
    for mid, m in metrics.items():
        if not isinstance(m, dict):
            raise SemanticError(f"metrics.{mid} 必须是映射")
        if not str(m.get("name", "")).strip():
            raise SemanticError(f"metrics.{mid}.name 不能为空")
        if not str(m.get("condition", "")).strip():
            raise SemanticError(f"metrics.{mid}.condition 不能为空")
        agg = m.get("aggregation")
        if agg is not None and str(agg).lower() not in ALLOWED_AGGS:
            raise SemanticError(f"metrics.{mid}.aggregation 不支持：{agg}")
        if agg and str(agg).lower() != "count" and not str(m.get("value_column", "")).strip():
            raise SemanticError(f"metrics.{mid} 选了 {agg}，必须填 value_column")

    dimensions = raw.get("dimensions")
    if not isinstance(dimensions, dict):
        raise SemanticError("dimensions 必须是映射")
    for did, d in dimensions.items():
        if not isinstance(d, dict):
            raise SemanticError(f"dimensions.{did} 必须是映射")
        if not str(d.get("name", "")).strip():
            raise SemanticError(f"dimensions.{did}.name 不能为空")
        if not str(d.get("column", "")).strip():
            raise SemanticError(f"dimensions.{did}.column 不能为空")
        vm = d.get("value_map")
        if vm is not None:
            if not isinstance(vm, dict):
                raise SemanticError(f"dimensions.{did}.value_map 必须是映射")
            for key, frag in vm.items():
                if not str(key).strip() or not isinstance(frag, str) or not frag.strip():
                    raise SemanticError(
                        f"dimensions.{did}.value_map 的每项都必须是 非空key: 非空SQL片段")
            # key 必须是枚举白名单里的逻辑组名，否则 LLM 永远不会填它，
            # 映射静默失效；与 YAML 编辑器前端的校验口径保持一致。
            enum = _as_str_list(d.get("enum_values"))
            if enum:
                for key in vm:
                    if str(key) not in enum:
                        raise SemanticError(
                            f"dimensions.{did}.value_map 的 key {key} 不在 enum_values 白名单里")

    presets = raw.get("time_presets")
    if not isinstance(presets, dict) or "all" not in presets:
        raise SemanticError("time_presets 必须包含 all（不限时间）")
    for pid, p in presets.items():
        if not isinstance(p, dict):
            raise SemanticError(f"time_presets.{pid} 必须是映射")
        if "sql" not in p or not isinstance(p["sql"], str):
            raise SemanticError(f"time_presets.{pid}.sql 必须是字符串（空串=不限时间）")

    return SemanticLayer(path, meta, metrics, dimensions, presets)


class SemanticLayer:
    """已加载的语义层：提供 prompt 可选项渲染、意图校验、确定性 SQL 编译。"""

    def __init__(self, path, meta, metrics, dimensions, time_presets):
        self.path = path
        self.meta = meta
        self.metrics = metrics
        self.dimensions = dimensions
        self.time_presets = time_presets

    def summary(self) -> str:
        """给 Run Log Step 0 用的快照文本。"""
        return (f"meta.name={self.meta.get('name', '')} · "
                f"metrics={len(self.metrics)} · dimensions={len(self.dimensions)} · "
                f"time_presets={len(self.time_presets)}")

    # ---------- Step 1：只暴露可选值，绝不暴露实现细节 ----------
    def build_prompt_options(self) -> str:
        lines = []
        lines.append("【可用指标 metrics】（metric 只能填下面的 ID）")
        for mid, m in self.metrics.items():
            lines.append(f"- ID={mid} | 名称={m.get('name', '')}")
            syn = _as_str_list(m.get("synonyms"))
            if syn:
                lines.append(f"  同义词：{', '.join(syn)}")
            if m.get("description"):
                lines.append(f"  说明：{m['description']}")

        lines.append("\n【可用维度 dimensions】（dimension 只能填下面的 ID）")
        for did, d in self.dimensions.items():
            lines.append(f"- ID={did} | 名称={d.get('name', '')}")
            syn = _as_str_list(d.get("synonyms"))
            if syn:
                lines.append(f"  同义词：{', '.join(syn)}")
            enum = _as_str_list(d.get("enum_values"))
            if enum:
                lines.append(f"  可选值：{', '.join(enum)}")
            else:
                lines.append("  可选值：开放（任意值，但必须如实填写）")

        lines.append("\n【可用时间预设 time_presets】（preset 只能填下面的 ID）")
        for pid, p in self.time_presets.items():
            lines.append(f"- ID={pid} | 名称={p.get('name', '')}")
            syn = _as_str_list(p.get("synonyms"))
            if syn:
                lines.append(f"  同义词：{', '.join(syn)}")

        lines.append(
            "\n【硬性规则】"
            f"\n- 用户问的维度值若不在该维度的「可选值」里，该字段一律填 {OUT_OF_LIST}，"
            "禁止挑一个看起来相近的值顶替。"
            "\n- 只输出 JSON，不要解释、不要 SQL、不要 markdown 以外的内容。"
        )
        return "\n".join(lines)

    # ---------- Step 3：意图 JSON 校验 ----------
    def validate(self, raw_text: str) -> Tuple[bool, dict]:
        """返回 (是否合法, 规范化后的 intent 或 可读错误串)。"""
        raw = _extract_json(raw_text)
        if OUT_OF_LIST in raw_text or _contains_out_of_list(raw):
            return False, "用户问的值超出 YAML 白名单，已标记 OUT_OF_LIST，请走兜底"

        try:
            intent = json.loads(raw)
        except Exception as e:
            return False, f"JSON 解析失败：{e}；请只输出一个合法 JSON 对象"

        if not isinstance(intent, dict):
            return False, "JSON 顶层必须是对象"

        mid = str(intent.get("metric", "")).strip()
        if not mid:
            return False, "缺少必填字段 metric"
        if mid not in self.metrics:
            return False, f"metric={mid} 不在可用指标中，合法值：{', '.join(self.metrics)}"

        filters = intent.get("filters", [])
        if not isinstance(filters, list):
            return False, "filters 必须是数组"

        for i, f in enumerate(filters):
            if not isinstance(f, dict):
                return False, f"filters[{i}] 必须是对象"
            did = str(f.get("dimension", "")).strip()
            if did not in self.dimensions:
                return False, f"filters[{i}].dimension={did} 不在可用维度中，合法值：{', '.join(self.dimensions)}"
            op = str(f.get("op", "")).strip().upper()
            if op not in ALLOWED_OPS:
                return False, f"filters[{i}].op={op} 不支持，合法值：{', '.join(ALLOWED_OPS)}"
            if "value" not in f:
                return False, f"filters[{i}] 缺少 value"
            enum = _as_str_list(self.dimensions[did].get("enum_values"))
            if enum:
                vals = f["value"] if isinstance(f["value"], list) else [f["value"]]
                for v in vals:
                    if str(v) not in enum:
                        return False, (
                            f"filters[{i}].value={v} 不在 {did} 的可选值里，"
                            f"合法值：{', '.join(enum)}；若用户确实问的是范围外的值，"
                            f"请填 {OUT_OF_LIST}"
                        )

        tr = intent.get("time_range", {})
        if tr is None:
            tr = {}
        if not isinstance(tr, dict):
            return False, "time_range 必须是对象"
        preset = str(tr.get("preset", "all") or "all").strip()
        if preset not in self.time_presets:
            return False, f"time_range.preset={preset} 不在可用时间预设中，合法值：{', '.join(self.time_presets)}"

        agg = intent.get("aggregation")
        if agg is not None and str(agg).lower() not in ALLOWED_AGGS:
            return False, f"aggregation={agg} 不支持，合法值：{', '.join(ALLOWED_AGGS)}"

        gb = intent.get("group_by", [])
        if not isinstance(gb, list):
            return False, "group_by 必须是数组"
        for did in gb:
            if str(did) not in self.dimensions:
                return False, f"group_by 里的 {did} 不在可用维度中，合法值：{', '.join(self.dimensions)}"

        # 规范化：metric.aggregation 优先于 LLM 输出；缺省 count / all
        metric = self.metrics[mid]
        norm = dict(intent)
        norm["metric"] = mid
        norm["filters"] = filters
        norm["time_range"] = {**tr, "preset": preset}
        norm["aggregation"] = str(
            metric.get("aggregation") or agg or "count").lower()
        norm["group_by"] = [str(x) for x in gb]
        return True, norm

    # ---------- Step 4：确定性编译（纯代码，无 LLM） ----------
    def compile(self, intent: dict) -> str:
        if not isinstance(intent, dict):
            raise SemanticError("intent 必须是对象")
        mid = str(intent.get("metric", "")).strip()
        if mid not in self.metrics:
            raise SemanticError(f"未知 metric：{mid}")
        metric = self.metrics[mid]

        agg = str(metric.get("aggregation") or intent.get("aggregation") or "count").lower()
        if agg not in ALLOWED_AGGS:
            raise SemanticError(f"不支持的聚合方式：{agg}")
        value_col = metric.get("value_column") or ""

        if agg == "count":
            select_expr = "COUNT(*)"
        elif agg == "count_distinct":
            if not value_col:
                raise SemanticError(f"metric {mid} 用 count_distinct 但缺 value_column")
            select_expr = f"COUNT(DISTINCT {_ident(value_col)})"
        else:
            if not value_col:
                raise SemanticError(f"metric {mid} 用 {agg} 但缺 value_column")
            select_expr = f"{agg.upper()}({_ident(value_col)})"

        table = str(self.meta.get("table", "df")).strip() or "df"
        sql = f"SELECT {select_expr} AS {_ident(mid)} FROM {table}"

        conds = []
        condition = str(metric.get("condition", "")).strip()
        if condition:
            conds.append(f"({condition})")

        tr = intent.get("time_range") or {}
        preset = str(tr.get("preset", "all") or "all").strip()
        if preset not in self.time_presets:
            raise SemanticError(f"未知时间预设：{preset}")
        preset_sql = str(self.time_presets[preset].get("sql", "") or "").strip()
        if preset_sql:
            conds.append(f"({preset_sql})")

        for i, f in enumerate(intent.get("filters", []) or []):
            did = str(f.get("dimension", "")).strip()
            if did not in self.dimensions:
                raise SemanticError(f"filters[{i}] 未知维度：{did}")
            dim = self.dimensions[did]
            col = dim["column"]
            op = str(f.get("op", "")).strip().upper()
            if op not in ALLOWED_OPS:
                raise SemanticError(f"filters[{i}] 不支持的操作符：{op}")
            value = f.get("value")

            # value_map：逻辑值 → SQL 片段（来自 YAML，管理员可信）。
            # 片段本身已含比较符，所以只适用于 = / != / IN / NOT IN：
            #   =      → (片段)
            #   !=     → NOT (片段)     ← 照抄片段会让条件语义反转
            #   IN     → 命中的片段 OR 起来，未命中的值仍走转义
            #   NOT IN → NOT (上述 OR 表达式)
            # > >= < <= LIKE 不套映射，免得片段里的 LIKE 跟外层比较符打架。
            # LLM 看不到映射表；展开后的整条 SQL 仍过 validate_readonly_query。
            vm = dim.get("value_map") or {}
            use_map = isinstance(vm, dict) and op in ("=", "!=", "IN", "NOT IN")
            if use_map and op in ("IN", "NOT IN"):
                vals = value if isinstance(value, (list, tuple)) else [value]
                parts, plain = [], []
                for v in vals:
                    frag = str(vm.get(str(v), "")).strip()
                    if frag:
                        parts.append(f"({frag})")
                    else:
                        plain.append(v)
                if plain:
                    parts.append(f"{_ident(col)} IN {_sql_value('IN', plain)}")
                if parts:
                    expr = "(" + " OR ".join(parts) + ")"
                    conds.append(f"NOT {expr}" if op == "NOT IN" else expr)
                else:
                    conds.append(f"{_ident(col)} {op} {_sql_value(op, value)}")
            elif use_map:
                frag = str(vm.get(str(value), "")).strip()
                if frag:
                    expr = f"({frag})"
                    conds.append(f"NOT {expr}" if op == "!=" else expr)
                else:
                    conds.append(f"{_ident(col)} {op} {_sql_value(op, value)}")
            else:
                conds.append(f"{_ident(col)} {op} {_sql_value(op, value)}")

        if conds:
            sql += " WHERE " + " AND ".join(conds)

        gb = intent.get("group_by", []) or []
        if gb:
            cols = []
            for did in gb:
                if str(did) not in self.dimensions:
                    raise SemanticError(f"group_by 未知维度：{did}")
                cols.append(_ident(self.dimensions[str(did)]["column"]))
            sql += " GROUP BY " + ", ".join(cols)

        limit = int(getattr(config, "DEFAULT_ROW_LIMIT", 0) or 0)
        if limit > 0:
            sql += f" LIMIT {limit}"

        ok, err = validate_readonly_query(sql)
        if not ok:
            raise SemanticError(f"编译出的 SQL 未通过只读校验：{err}")
        return sql

    # ---------- 气泡口径回显 ----------
    def echo_line(self, intent: dict) -> str:
        """命中口径回显内容（不含前缀）；前缀由 i18n chat.echo 按语言提供。"""
        mid = str(intent.get("metric", ""))
        mname = str(self.metrics.get(mid, {}).get("name", mid))
        parts = [f"metric={mname}"]
        for f in intent.get("filters", []) or []:
            did = str(f.get("dimension", ""))
            dname = str(self.dimensions.get(did, {}).get("name", did))
            parts.append(f"{dname}={f.get('value')}")
        tr = intent.get("time_range") or {}
        pid = str(tr.get("preset", "all") or "all")
        parts.append(f"时间={self.time_presets.get(pid, {}).get('name', pid)}")
        return " · ".join(parts)
