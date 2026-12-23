# -*- coding: utf-8 -*-
"""
计算列引擎：列字母代号 + 公式校验 + SQL 物化。纯逻辑模块，不碰 Tk。

设计要点（与语义层同一信任模型）：
  1. 公式里的列一律用字母代号（A、B、…、AA）引用，用户从头到尾输入不了
     真实列名——想通过公式注入 SQL 文本也没有入口。
  2. 校验 fail-closed：未知字母、未知函数、非法字符、括号不平衡一律拒绝。
  3. 物化复用 execute_sql（SELECT *, (expr) AS "新列" FROM df）：
     只读校验、超时看门狗、异常兜底全部走既有链路，不另起炉灶。
  4. 聚合函数（SUM/AVG/COUNT/单参 MIN/MAX）包在标量子查询里，物化成
     「整列统计常量列」——不会把结果表折叠成一行。
"""

import re

# 允许的函数：SQLite 内建安全集（标量 + 聚合）。
# 刻意不放 SQRT/POWER 等「数学扩展」——它们取决于 sqlite 编译选项，不可移植。
SCALAR_FUNCTIONS = (
    "ABS", "ROUND", "COALESCE", "IFNULL", "NULLIF", "CAST",
    "LENGTH", "UPPER", "LOWER", "SUBSTR", "REPLACE", "TRIM", "LTRIM", "RTRIM",
    "MIN", "MAX",
)
AGGREGATE_FUNCTIONS = ("SUM", "AVG", "COUNT", "MIN", "MAX")
ALL_FUNCTIONS = tuple(dict.fromkeys(SCALAR_FUNCTIONS + AGGREGATE_FUNCTIONS))

MAX_FORMULA_LEN = 200
MAX_NAME_LEN = 60
MAX_COLUMNS = 500

_LITERAL_RE = re.compile(r"'(?:[^']|'')*'")
_IDENT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_ALLOWED_CHARS_RE = re.compile(r"^[A-Za-z0-9_+\-*/%(),.\s\x00]+$")
# 词法：字面量占位符 / 标识符 / 数字（含小数）/ 运算符与括号逗号
_TOKEN_RE = re.compile(r"\x00\d+\x00|[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|[-+*/%(),]")
# 聚合调用：SUM/AVG/COUNT 任何形态都算；MIN/MAX 单参数（列或数字）算聚合，
# 多参数（MIN(a,b)）是行内标量函数，不算。
_AGG_CALL_RE = re.compile(r"\b(?:SUM|AVG|COUNT)\s*\(")
_MINMAX_AGG_RE = re.compile(r"\b(?:MIN|MAX)\s*\(\s*(?:\"[^\"]+\"|\d+(?:\.\d+)?)\s*\)")


# ---------- 列字母代号（Excel 风格：A..Z, AA..） ----------
def letter_for_index(i: int) -> str:
    """0 → A，25 → Z，26 → AA。"""
    if i < 0:
        raise ValueError("index must be >= 0")
    s = ""
    n = i + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def letters_for_columns(columns) -> dict:
    """{列名: 字母代号}。重名列只有第一个有代号（重名列本就不被支持）。"""
    out = {}
    for i, c in enumerate(list(columns)[:MAX_COLUMNS]):
        c = str(c)
        if c not in out:
            out[c] = letter_for_index(i)
    return out


# ---------- 表达式结构校验（计算列 / 语义层共用） ----------
def _mask_literals(s: str):
    """把 '...' 字符串字面量换成占位符，避免内容干扰校验。"""
    lits = []

    def _keep(m):
        lits.append(m.group(0))
        return "\x00%d\x00" % (len(lits) - 1)

    return _LITERAL_RE.sub(_keep, s), lits


def _tokenize(masked):
    """把遮蔽字面量后的表达式切成 token；有任何覆盖不到的字符返回 None。"""
    pos = 0
    out = []
    for m in _TOKEN_RE.finditer(masked):
        if masked[pos:m.start()].strip():
            return None
        out.append(m.group(0))
        pos = m.end()
    if masked[pos:].strip():
        return None
    return out


def _check_token_flow(toks, ident_ok, allow_aggregates):
    """运算符/括号/逗号的顺序校验（状态机）。

    expect_operand=True 表示下一个 token 必须是操作数（或一元负号/左括号）；
    False 表示必须是运算符/右括号/逗号/结尾。函数调用的 "(" 标成 "F" 压栈，
    逗号只允许出现在函数参数里。
    """
    expect_operand = True
    prev = None
    stack = []
    i = 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if t == "(":
            if not expect_operand:
                return "缺少运算符"
            stack.append("(")
        elif t == ")":
            if expect_operand or not stack:
                return "括号不匹配"
            stack.pop()
            expect_operand = False
        elif t == ",":
            if expect_operand or not stack or stack[-1] != "F":
                return "逗号只能出现在函数参数里"
            expect_operand = True
        elif t in ("+", "-", "*", "/", "%"):
            if expect_operand:
                if t != "-":
                    return "运算符位置不对"
                if prev == "-":
                    return "不允许连续负号（-- 在 SQL 里是注释）"
                # 一元负号：继续等操作数
            else:
                expect_operand = True
        else:
            # 操作数：字面量占位 / 数字 / 标识符（变量或函数）
            if not expect_operand:
                return "缺少运算符"
            if t.startswith("\x00") or t[0].isdigit():
                expect_operand = False
            elif nxt == "(":
                # 函数调用：白名单 + 聚合限制在这里查
                up = t.upper()
                if up not in ALL_FUNCTIONS:
                    return "未知函数：%s（可用：%s）" % (t, "、".join(ALL_FUNCTIONS))
                if up in AGGREGATE_FUNCTIONS and not allow_aggregates:
                    return "表达式里不允许聚合函数 %s" % up
                stack.append("F")
                i += 1          # 把 "(" 一起吃掉
                expect_operand = True
            else:
                if ident_ok is not None and not ident_ok(t):
                    return "未知标识符：%s" % t
                expect_operand = False
        prev = t
        i += 1
    if expect_operand:
        return "表达式不完整"
    if stack:
        return "括号不匹配"
    return ""


def check_expression_structure(expr, ident_ok=None, allow_aggregates=True) -> str:
    """校验算术表达式结构。返回 "" 表示通过，否则返回错误说明。

    expr             原始表达式
    ident_ok         标识符校验函数（None = 不校验标识符）
    allow_aggregates 是否允许聚合函数（计算列允许；语义层指标自身声明聚合，
                     表达式里再出现会双重聚合，必须拒绝）
    """
    if not expr or not str(expr).strip():
        return "表达式为空"
    s = str(expr).strip()
    if len(s) > MAX_FORMULA_LEN:
        return "表达式过长（最多 %d 字符）" % MAX_FORMULA_LEN
    masked, _lits = _mask_literals(s)
    if not _ALLOWED_CHARS_RE.match(masked):
        return "含不允许的字符（只允许列代号、数字、+ - * / % ( ) , 和字符串）"
    for bad in (";", "=", "<", ">"):
        if bad in masked:
            return "不允许出现符号「%s」" % bad
    toks = _tokenize(masked)
    if toks is None:
        return "表达式格式不对（数字或标识符写法有误）"
    return _check_token_flow(toks, ident_ok, allow_aggregates)


# ---------- 计算列公式（字母代号 → SQL） ----------
def validate_formula(formula, letter_map) -> tuple:
    """校验计算列公式。返回 (是否通过, 错误说明)。"""
    letters = {str(v).upper() for v in (letter_map or {}).values()}
    if not letters:
        return False, "当前没有可用列"
    err = check_expression_structure(
        formula, ident_ok=lambda t: t.upper() in letters, allow_aggregates=True)
    if err:
        return False, err
    # 公式至少要引用一个列代号（纯数字公式没有业务意义）
    masked, _ = _mask_literals(str(formula).strip())
    hit = False
    for m in _IDENT_RE.finditer(masked):
        if (not masked[m.end():].lstrip().startswith("(")
                and m.group(1).upper() in letters):
            hit = True
            break
    if not hit:
        return False, "公式里至少要引用一个列代号（如 A）"
    return True, ""


def _qident(name: str) -> str:
    """标识符引用：常规名直出，含空格/中文的加双引号（与语义层同口径）。"""
    name = str(name)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        return name
    return '"' + name.replace('"', '""') + '"'


def formula_to_sql(formula, letter_map) -> tuple:
    """把字母代号公式翻译成 SQL 表达式。返回 (sql, 错误说明)。"""
    ok, err = validate_formula(formula, letter_map)
    if not ok:
        return "", err
    up_map = {str(v).upper(): _qident(k) for k, v in letter_map.items()}
    masked, lits = _mask_literals(str(formula).strip())

    def _repl(m):
        tok = m.group(1)
        if masked[m.end():].lstrip().startswith("("):
            return tok.upper()          # 函数名统一大写（大小写不敏感）
        return up_map.get(tok.upper(), tok)

    translated = _IDENT_RE.sub(_repl, masked)

    def _restore(m):
        # 字面量还原时重新转义内部单引号（双保险，防构造越界字符串）
        raw = lits[int(m.group(1))]
        return "'" + raw[1:-1].replace("'", "''") + "'"

    translated = re.sub(r"\x00(\d+)\x00", _restore, translated)
    return translated, ""


def _has_aggregate(sql_expr: str) -> bool:
    return bool(_AGG_CALL_RE.search(sql_expr) or _MINMAX_AGG_RE.search(sql_expr))


def validate_new_column_name(name, existing_columns) -> tuple:
    name = str(name or "").strip()
    if not name:
        return False, "列名不能为空"
    if len(name) > MAX_NAME_LEN:
        return False, "列名过长（最多 %d 字符）" % MAX_NAME_LEN
    for ch in "\"'`;:\n\r":
        if ch in name:
            return False, "列名不能包含引号、分号、冒号或换行"
    existing = existing_columns if existing_columns is not None else []
    if name in [str(c) for c in existing]:
        return False, "列名已存在：%s" % name
    return True, ""


def build_add_column_sql(formula, letter_map, name, existing_columns=None,
                         table="df") -> tuple:
    """构造「物化计算列」SQL。返回 (sql, 错误说明)。

    行内表达式：SELECT *, (A + B) AS "新列" FROM df
    含聚合时：  SELECT *, (SELECT SUM(A) FROM df) AS "新列" FROM df
                —— 标量子查询让每行都拿到同一个统计值，不折叠行数。
    """
    if existing_columns is None:
        existing_columns = list(letter_map)
    ok, err = validate_new_column_name(name, existing_columns)
    if not ok:
        return "", err
    expr, err = formula_to_sql(formula, letter_map)
    if err:
        return "", err
    if _has_aggregate(expr):
        value = "(SELECT (%s) FROM %s)" % (expr, table)
    else:
        value = "(%s)" % expr
    return "SELECT *, %s AS %s FROM %s" % (value, _qident(name.strip()), table), ""
