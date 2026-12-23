# -*- coding: utf-8 -*-
"""
SQL引擎模块：Python标准库 sqlite3 内存引擎（零C扩展依赖）。
对外接口与 v2.0 完全一致：execute_sql(df, sql) -> (DataFrame, 错误信息)
所有操作都是只读视图，不修改传入的 df。
"""

import re
import sqlite3
import threading
import pandas as pd
from typing import Tuple

from config import SQL_TIMEOUT_SECONDS
import i18n

# ---------- SQL安全校验（只读保护） ----------
# 只列「一旦出现就一定是写操作/危险操作」的词，避免误伤正常查询。
# 注意：不要放 SHOW/DESCRIBE/CACHE 这类本身只读的命令，
# 也不要放 SET/USE（它们常出现在字符串或列名里，会误判）。
# REPLACE / CONVERT / TRUNCATE 不在这里：它们同时也是常见只读函数
# （REPLACE(col,'a','b') / CONVERT(x, type) / TRUNCATE(x, d)），词边界
# 分不开「函数」和「写命令」，只能进 _FORBIDDEN_PATTERNS 按短语精确拦写形态。
_FORBIDDEN_KEYWORDS = [
    # 标准 DML / DDL
    "INSERT", "UPDATE", "DELETE", "DROP",
    "ALTER", "CREATE",
    "MERGE", "UPSERT",
    # 权限与库级运维
    "ATTACH", "DETACH", "VACUUM", "PRAGMA",
    "GRANT", "REVOKE", "ANALYZE", "REINDEX",
    # Databricks / Spark SQL 特有写操作
    "OPTIMIZE", "ZORDER", "FSCK", "REPAIR", "MSCK",
    "RESTORE", "EXPORT", "COPY", "OVERWRITE", "LOAD",
]

# 同名「函数 + 写命令」的词，按短语拦写形态：
#   REPLACE INTO ...     SQLite / MySQL 写入（CREATE OR REPLACE 已被 CREATE 覆盖）
#   CONVERT TO ...       Databricks 表格式转换（CONVERT TO DELTA/PARQUET）
#   TRUNCATE TABLE ...   截断表（SQLite 不支持 TRUNCATE；语句又必须 SELECT/WITH
#                        开头，省略 TABLE 的写法实际进不来，短语够用）
_FORBIDDEN_PATTERNS = [
    r"\bREPLACE\s+INTO\b",
    r"\bCONVERT\s+TO\b",
    r"\bTRUNCATE\s+TABLE\b",
]

# validate_sql（本地 SQLite）允许的语句前缀；validate_readonly_query 更严，只认 SELECT/WITH
_ALLOWED_PREFIX = ("SELECT", "WITH", "EXPLAIN")


def _find_forbidden(s_upper: str) -> str:
    """返回命中的写操作关键字/短语（供错误信息展示），未命中返回空串。"""
    for kw in _FORBIDDEN_KEYWORDS:
        if re.search(r"\b" + kw + r"\b", s_upper):
            return kw
    for pat in _FORBIDDEN_PATTERNS:
        m = re.search(pat, s_upper)
        if m:
            return re.sub(r"\s+", " ", m.group(0))
    return ""


def _strip_comments(sql: str) -> str:
    """去掉 -- 行注释和 /* */ 块注释（不破坏字符串字面量中的内容）。"""
    literals = []

    def _protect(m):
        literals.append(m.group(0))
        return f"\x00{len(literals) - 1}\x00"

    sql = re.sub(r"'(?:[^']|'')*'", _protect, sql)
    sql = re.sub(r'"(?:[^"]|"")*"', _protect, sql)
    sql = re.sub(r"`[^`]*`", _protect, sql)   # Databricks/MySQL 风格标识符
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)
    sql = re.sub(r"\x00(\d+)\x00", lambda m: literals[int(m.group(1))], sql)
    return sql


def _mask_literals(sql: str) -> str:
    """把字符串/标识符字面量替换为空串，避免字面量内容干扰安全校验。

    双引号和反引号都是标识符引用（SQLite / Databricks / MySQL 方言），
    一并遮蔽：列名叫 `update` 不应触发写关键字误报（fail-closed 但误伤）。
    """
    masked = re.sub(r"'(?:[^']|'')*'", "''", sql)
    masked = re.sub(r'"(?:[^"]|"")*"', '""', masked)
    masked = re.sub(r"`[^`]*`", "``", masked)
    return masked


def check_fragment_readonly(fragment: str) -> Tuple[bool, str]:
    """校验语义层 YAML 里的原始 SQL 片段（condition / time sql / value_map）。

    片段不是完整语句，套不了 validate_readonly_query 的 SELECT 前缀检查；
    这里只做「剥注释 + 遮蔽字面量（含反引号标识符）+ 写关键字」检查。
    供语义层**加载期** fail-fast：管理员一保存就能发现片段写错，
    而不是等到某次提问编译出 SQL 才被最后一道只读校验拦下。
    编译后的完整 SQL 仍会过 validate_readonly_query，这里是前移不是替代。
    """
    if not fragment or not str(fragment).strip():
        return True, ""
    masked = _mask_literals(_strip_comments(str(fragment)))
    hit = _find_forbidden(masked.upper())
    if hit:
        return False, i18n.t("err.forbidden_kw", kw=hit)
    return True, ""


def validate_readonly_query(sql: str) -> Tuple[bool, str]:
    """
    严格的只读校验，专用于 Databricks 远程查询。

    比 validate_sql() 更严的地方：
      1. 只允许 SELECT / WITH 开头（不允许 EXPLAIN，远程库上没必要）
      2. 分号堆叠一律拒绝（Databricks 协议支持多语句，分号后会被执行）
      3. 先剥注释再校验，防 /* */ 绕过
      4. 引号内的字符串不参与关键字匹配，防 'DELETE' 这类字面量误伤

    返回 (是否通过, 错误信息)。通过时错误信息为 ""。
    """
    if not sql or not sql.strip():
        return False, i18n.t("err.empty_sql")

    # 去掉结尾多余分号（单个结尾分号是合法的）
    s = sql.strip()
    while s.endswith(";"):
        s = s[:-1].rstrip()
    if not s:
        return False, i18n.t("err.empty_sql")

    # 剥注释 → 遮蔽字面量，两步都在副本上做，不影响原语句
    check_src = _strip_comments(s)
    masked = _mask_literals(check_src)
    s_upper = masked.upper().strip()

    # 1) 必须是只读开头
    if not s_upper.startswith(("SELECT", "WITH")):
        return False, i18n.t("err.only_select")

    # 2) 任何位置出现写操作关键字都拒绝
    hit = _find_forbidden(s_upper)
    if hit:
        return False, i18n.t("err.forbidden_kw", kw=hit)

    # 3) 禁止堆叠语句：遮蔽后的语句中间不允许再有分号
    if ";" in masked:
        return False, i18n.t("err.multi_stmt")

    return True, ""


def validate_sql(sql: str) -> Tuple[bool, str]:
    """校验SQL是否为只读查询。"""
    if not sql or not sql.strip():
        return False, i18n.t("err.empty_sql")
    s = sql.strip().rstrip(";").strip()
    if not s:
        return False, i18n.t("err.empty_sql")
    check_src = _strip_comments(s)
    # 关键字与堆叠语句检查都在遮蔽字面量后的副本上进行，防止误伤
    masked = _mask_literals(check_src)
    s_upper = masked.upper()
    hit = _find_forbidden(s_upper)
    if hit:
        return False, i18n.t("err.forbidden_kw", kw=hit)
    if ";" in masked:
        return False, i18n.t("err.multi_stmt")
    if not s_upper.startswith(_ALLOWED_PREFIX):
        return False, i18n.t("err.only_select")
    return True, ""


def execute_sql(df: pd.DataFrame, sql: str) -> Tuple[pd.DataFrame, str]:
    """
    在 df 上执行SQL，返回（结果DataFrame, 错误信息）。
    df 会被注册到内存SQLite中名为 "df" 的临时表，不修改原df。
    带执行超时保护（默认60秒）， watchdog 线程 interrupt 中断慢查询。
    """
    ok, msg = validate_sql(sql)
    if not ok:
        return df, msg

    conn = sqlite3.connect(":memory:")
    watchdog = None

    def _arm_watchdog():
        def _fire():
            try:
                conn.interrupt()  # 中断正在执行的SQL，抛出 OperationalError: interrupted
            except Exception:
                pass
        timer = threading.Timer(SQL_TIMEOUT_SECONDS, _fire)
        timer.daemon = True
        timer.start()
        return timer

    try:
        watchdog = _arm_watchdog()
        df.to_sql("df", conn, index=False, if_exists="replace")
        result = pd.read_sql_query(sql, conn)
        return result, ""
    except sqlite3.OperationalError as e:
        if "interrupt" in str(e).lower():
            return df, i18n.t("err.sql_timeout", sec=SQL_TIMEOUT_SECONDS)
        return df, i18n.t("err.sql_error", e=e)
    except Exception as e:
        return df, i18n.t("err.sql_error", e=e)
    finally:
        if watchdog is not None:
            watchdog.cancel()
        conn.close()


def get_schema_hint(df: pd.DataFrame, sample_rows: int = 3) -> str:
    """
    生成表结构提示给LLM：列名+类型+示例值+总行数。
    SQLite方言提示，帮助LLM生成正确的SQLite语法。
    """
    lines = []
    for col in df.columns:
        dtype = str(df[col].dtype)
        sample_vals = df[col].dropna().head(sample_rows).tolist()
        sample_str = ", ".join([repr(v) for v in sample_vals]) if sample_vals else "(无数据)"
        lines.append(f"  - `{col}` ({dtype}) 示例值: {sample_str}")
    hint = (
        f"表名: `df` (SQLite数据库，共 {len(df):,} 行)\n"
        "字段列表：\n" + "\n".join(lines) + "\n\n"
        "SQL语法提示：使用SQLite方言，支持标准SELECT/WHERE/GROUP BY/ORDER BY/LIMIT，"
        "支持CASE WHEN/CAST/COALESCE/字符串函数/聚合函数(SUM/AVG/COUNT/MAX/MIN)；"
        "不支持方括号[]列名，请用反引号或双引号包裹含空格的列名；"
        "字符串拼接用 || 而非 CONCAT；"
        "当前日期函数可用 date('now') / datetime('now')。"
    )
    return hint


def apply_column_visibility(df: pd.DataFrame, visible_cols) -> pd.DataFrame:
    """根据勾选列返回视图DataFrame（副本子集），不影响原数据。非法列名自动忽略。"""
    if not visible_cols:
        return df.copy()
    valid = [c for c in visible_cols if c in df.columns]
    if not valid:
        return df.copy()
    return df[valid].copy()
