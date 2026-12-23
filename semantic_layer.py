# -*- coding: utf-8 -*-
"""
语义层：YAML 定义业务口径 → LLM 只填意图槽位 → 代码确定性编译 SQL。

设计要点（对应 CR）：
  1. LLM 永远看不到 condition / column / sql 片段，只看到「名字 + 同义词 + 说明 + 可选值」；
     它输出的是意图 JSON，不是 SQL。
  2. 所有真实列名、业务过滤条件、时间片段都来自 YAML，由本模块拼装，不经过模型自由发挥。
  3. 四道防注入闸：加载期片段检查 → 枚举白名单 → 值转义 → validate_readonly_query 只读兜底。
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
import calc_columns
from sql_engine import validate_readonly_query, check_fragment_readonly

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
    # meta.columns（可选）：声明数据源的全部列名，用于校验 expression 里
    # 引用的列是否真实存在。没声明则推迟到编译期（调用方传入真实列）再校验。
    meta_columns = []
    _mc = meta.get("columns")
    if _mc is not None:
        if not isinstance(_mc, list) or not _mc:
            raise SemanticError("meta.columns 必须是非空列名列表（可省略）")
        for c in _mc:
            if not isinstance(c, str) or not c.strip():
                raise SemanticError("meta.columns 里的每一项都必须是非空列名")
            meta_columns.append(c.strip())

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
        # 加载期即检查原始 SQL 片段：写关键字在这里发现，而不是查询时才炸
        ok_frag, err_frag = check_fragment_readonly(m.get("condition", ""))
        if not ok_frag:
            raise SemanticError(
                f"metrics.{mid}.condition 含不允许的关键字：{err_frag}")
        agg = m.get("aggregation")
        if agg is not None and str(agg).lower() not in ALLOWED_AGGS:
            raise SemanticError(f"metrics.{mid}.aggregation 不支持：{agg}")
        # expression（可选）：派生指标的行级表达式，如 "salePrice - unitCost"。
        # 与 value_column 互斥；结构、函数白名单、标识符白名单全部加载期检查。
        expr = str(m.get("expression", "") or "").strip()
        if expr:
            if str(m.get("value_column", "") or "").strip():
                raise SemanticError(
                    f"metrics.{mid} 的 expression 与 value_column 只能填一个")
            ok_frag, err_frag = check_fragment_readonly(expr)
            if not ok_frag:
                raise SemanticError(
                    f"metrics.{mid}.expression 含不允许的关键字：{err_frag}")
            ident_ok = ((lambda t: t in set(meta_columns))
                        if meta_columns else None)
            serr = calc_columns.check_expression_structure(
                expr, ident_ok=ident_ok, allow_aggregates=False)
            if serr:
                raise SemanticError(f"metrics.{mid}.expression：{serr}")
        elif agg and str(agg).lower() != "count" and not str(m.get("value_column", "")).strip():
            raise SemanticError(f"metrics.{mid} 选了 {agg}，必须填 value_column 或 expression")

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
                ok_frag, err_frag = check_fragment_readonly(frag)
                if not ok_frag:
                    raise SemanticError(
                        f"dimensions.{did}.value_map[{key}] 含不允许的关键字：{err_frag}")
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
        ok_frag, err_frag = check_fragment_readonly(p.get("sql", ""))
        if not ok_frag:
            raise SemanticError(
                f"time_presets.{pid}.sql 含不允许的关键字：{err_frag}")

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
            # 错误串以 OUT_OF_LIST 开头是给调用方的硬信号：用户问的值确实
            # 不在白名单里。此时把错误回喂重试，模型很可能"改填一个白名单
            # 里的相近值"让校验通过——恰好违反「绝不近似放行」的设计原则，
            # 所以调用方（app.py）看到该前缀应立即走兜底，不再重试。
            return False, (OUT_OF_LIST + "：用户问的值超出 YAML 白名单，"
                           "已确认走兜底（不重试）")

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

        seen_dims = set()
        for i, f in enumerate(filters):
            if not isinstance(f, dict):
                return False, f"filters[{i}] 必须是对象"
            did = str(f.get("dimension", "")).strip()
            if did not in self.dimensions:
                return False, f"filters[{i}].dimension={did} 不在可用维度中，合法值：{', '.join(self.dimensions)}"
            if did in seen_dims:
                # 同维度两条 = / IN 用 AND 连接几乎必出空结果（模型分两次填槽的
                # 典型事故），排除类条件也可合并成一条 NOT IN，所以一律要求合并。
                return False, (f"filters[{i}] 里维度 {did} 出现多次；"
                               "同一维度请合并为一条（多个值用 IN / NOT IN）")
            seen_dims.add(did)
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
    def compile(self, intent: dict, known_columns=None) -> str:
        """把意图 JSON 编译成只读 SQL。

        known_columns：当前数据的真实列名（可选）。提供时用于最终校验
        expression 派生指标引用的列确实存在——加载期只能对着 YAML 里声明的
        meta.columns 校验，两者不一致在这里以真实数据为准。
        """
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
        expr = str(metric.get("expression", "") or "").strip()
        if expr and known_columns is not None:
            # 编译期兜底校验：加载期没有 meta.columns 时在这里补上
            known = {str(c) for c in known_columns}
            serr = calc_columns.check_expression_structure(
                expr, ident_ok=lambda t: t in known, allow_aggregates=False)
            if serr:
                raise SemanticError(
                    f"metrics.{mid}.expression 引用了当前数据不存在的列：{serr}")

        if agg == "count" and not expr:
            select_expr = "COUNT(*)"
        elif agg == "count_distinct":
            src = _ident(value_col) if value_col else f"({expr})"
            select_expr = f"COUNT(DISTINCT {src})"
        elif value_col:
            select_expr = f"{agg.upper()}({_ident(value_col)})"
        elif expr:
            select_expr = f"{agg.upper()}(({expr}))"
        else:
            raise SemanticError(f"metric {mid} 用 {agg} 但缺 value_column / expression")

        table = str(self.meta.get("table", "df")).strip() or "df"

        # group_by 的分组列必须进 SELECT：只输出一列数字，用户（和后续图表）
        # 都不知道每行是谁。有分组时同时按指标降序——Top N 类问题的默认期待。
        gb = intent.get("group_by", []) or []
        gb_cols = []
        for did in gb:
            if str(did) not in self.dimensions:
                raise SemanticError(f"group_by 未知维度：{did}")
            gb_cols.append(_ident(self.dimensions[str(did)]["column"]))
        select_list = ", ".join(gb_cols + [f"{select_expr} AS {_ident(mid)}"])
        sql = f"SELECT {select_list} FROM {table}"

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

        if gb_cols:
            sql += " GROUP BY " + ", ".join(gb_cols)
            sql += f" ORDER BY {_ident(mid)} DESC"

        limit = int(getattr(config, "DEFAULT_ROW_LIMIT", 0) or 0)
        if limit > 0:
            sql += f" LIMIT {limit}"

        ok, err = validate_readonly_query(sql)
        if not ok:
            raise SemanticError(f"编译出的 SQL 未通过只读校验：{err}")
        return sql

    # ---------- 气泡口径回显 ----------
    _AGG_LABEL = {
        "count": "计数", "count_distinct": "去重计数", "sum": "求和",
        "avg": "平均", "max": "最大值", "min": "最小值",
    }

    def echo_line(self, intent: dict) -> str:
        """命中口径回显内容（不含前缀）；前缀由 i18n chat.echo 按语言提供。

        聚合方式必须回显：YAML 的 metric.aggregation 会覆盖 LLM 输出，
        用户问「平均」而口径是「求和」时，只有回显能让他看出来口径没被偷换。
        """
        mid = str(intent.get("metric", ""))
        mname = str(self.metrics.get(mid, {}).get("name", mid))
        agg = str(intent.get("aggregation") or "count").lower()
        parts = [f"metric={mname}（{self._AGG_LABEL.get(agg, agg)}）"]
        for f in intent.get("filters", []) or []:
            did = str(f.get("dimension", ""))
            dname = str(self.dimensions.get(did, {}).get("name", did))
            parts.append(f"{dname}={f.get('value')}")
        tr = intent.get("time_range") or {}
        pid = str(tr.get("preset", "all") or "all")
        parts.append(f"时间={self.time_presets.get(pid, {}).get('name', pid)}")
        return " · ".join(parts)

    # ---------- 指标-问题一致性护栏（确定性，不依赖模型自觉） ----------

    @staticmethod
    def _vocab_tokens(s):
        """口径词的匹配单元：英文/数字串（>=3字符，小写）+ 中文二元组。

        同义词是完整词（如「刷写失败」），用户问题里往往只出现片段（如
        「失败」），所以把词拆成二元组做子串级匹配。
        """
        toks = set()
        for run in re.findall(r"[A-Za-z0-9_]{3,}", (s or "").lower()):
            toks.add(run)
        for seg in re.findall(r"[\u4e00-\u9fff]+", s or ""):
            if len(seg) == 1:
                toks.add(seg)
            for i in range(len(seg) - 1):
                toks.add(seg[i:i + 2])
        return toks

    def metric_match_error(self, question: str, mid: str) -> str:
        """问题措辞指向别的指标、却没提所选指标时返回错误信息；"" 表示通过。

        场景：小模型被对话历史锚定——上一轮问「成功」、本轮问「失败」，
        模型照抄上轮的 metric。白名单校验拦不住这种错（success_count 本来
        就在白名单里），这里用措辞交叉检查兜住：问题里能匹配到其他指标的
        词汇、却匹配不到所选指标的任何词汇，就打回重试。两边都匹配不到
        （问题太泛或用词不同）时放行——只拦明枪，不猜暗枪。
        """
        if not question or mid not in self.metrics:
            return ""
        q = self._vocab_tokens(question)
        if not q:
            return ""

        def hit(m):
            words = [str(m.get("name", ""))] + [str(s) for s in (m.get("synonyms") or [])]
            return bool(q & self._vocab_tokens(" ".join(words)))

        if hit(self.metrics[mid]):
            return ""
        others = [str(m.get("name", k))
                  for k, m in self.metrics.items() if k != mid and hit(m)]
        if not others:
            return ""
        return (f"问题措辞指向指标「{'、'.join(others)}」，但选择了"
                f"「{self.metrics[mid].get('name', mid)}」。"
                f"metric 必须只根据本轮问题选择，禁止沿用历史对话里的指标。")
