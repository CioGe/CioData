# -*- coding: utf-8 -*-
"""
全局配置中心：应用元信息 + 提示词模板库 + 默认设置。
提示词模板沿用 v2.0 的 5 套行业模板，SQL 方言为 SQLite。
"""

APP_TITLE = "CioData"
APP_SUBTITLE = "AI 辅助数据筛选器"
APP_VERSION = "v3.4"

SETTINGS_FILE = "settings.json"   # 保存在项目目录，本地明文（见使用手册说明）

# ---------- 固化提示词（两段链路，语言跟随 i18n） ----------
# 主链路：LLM 只做意图识别 + 槽位填充，输出 JSON，绝不输出 SQL。
# 可选项清单由 semantic_layer.build_prompt_options() 生成并塞进 {options}；
# 刻意不注入表结构，避免 LLM 绕开槽位直接写 SQL。
INTENT_PROMPT_ZH = (
    "你是意图识别助手。把用户的自然语言问题转换成一个 JSON 对象，"
    "从给定的可选项中选出指标、维度和时间范围。\n\n"
    "【铁律】\n"
    "1. 只输出一个合法 JSON 对象，不要解释、不要 SQL、不要 markdown 代码块标记。\n"
    "2. metric / dimension / preset 只能填可选项清单里的 ID，禁止自造。\n"
    "3. filters[].value 必须来自该维度的「可选值」。如果用户问的值不在可选值里，"
    "该字段填字符串 \"__OUT_OF_LIST__\"，绝对禁止挑一个相近的值顶替。\n"
    "4. 不确定就少填，不要猜。\n\n"
    "【输出字段】\n"
    "{\n"
    "  \"metric\": \"指标ID\",\n"
    "  \"filters\": [{\"dimension\": \"维度ID\", \"op\": \"=|!=|>|>=|<|<=|IN|NOT IN|LIKE\", \"value\": \"值或数组\"}],\n"
    "  \"time_range\": {\"preset\": \"时间预设ID\"},\n"
    "  \"aggregation\": \"count|count_distinct|sum|avg|max|min\",\n"
    "  \"group_by\": [\"维度ID\"]\n"
    "}\n"
    "说明：filters / time_range / aggregation / group_by 都可省略；"
    "op 为 IN / NOT IN 时 value 用数组。\n\n"
    "【可选项清单】\n{options}"
)

INTENT_PROMPT_EN = (
    "You are an intent-recognition assistant. Convert the user question into ONE JSON object "
    "that selects a metric, dimensions and a time preset from the options provided.\n\n"
    "[Hard rules]\n"
    "1. Output ONLY one valid JSON object. No explanation, no SQL, no markdown code fences.\n"
    "2. metric / dimension / preset must be an ID from the option list. Never invent one.\n"
    "3. filters[].value must come from that dimension's allowed values. If the user asks for a "
    "value outside the list, set the field to the string \"__OUT_OF_LIST__\". "
    "NEVER substitute a similar-looking value.\n"
    "4. When unsure, omit fields instead of guessing.\n\n"
    "[Output fields]\n"
    "{\n"
    "  \"metric\": \"metric_id\",\n"
    "  \"filters\": [{\"dimension\": \"dimension_id\", \"op\": \"=|!=|>|>=|<|<=|IN|NOT IN|LIKE\", \"value\": \"value or array\"}],\n"
    "  \"time_range\": {\"preset\": \"preset_id\"},\n"
    "  \"aggregation\": \"count|count_distinct|sum|avg|max|min\",\n"
    "  \"group_by\": [\"dimension_id\"]\n"
    "}\n"
    "Note: filters / time_range / aggregation / group_by are optional; "
    "for IN / NOT IN use an array as value.\n\n"
    "[Options]\n{options}"
)

# 兜底链路：未加载 YAML 或校验两次失败时使用，LLM 需要列名才能写 SQL。
FALLBACK_SQL_PROMPT_ZH = (
    "你是一名资深数据分析SQL专家，把用户的自然语言需求转换成可直接执行的 SQLite SELECT 语句。\n\n"
    "【核心要求】\n"
    "1. 只输出一条合法的 SQLite SELECT 语句，不要解释、注释、markdown 代码块标记。\n"
    "2. 禁止 INSERT/UPDATE/DELETE/DROP/ALTER/CREATE 等任何写操作，只能 SELECT。\n"
    "3. 表名固定为 `df`；列名严格参照下方字段列表，不要捏造列名。\n"
    "4. 含空格或中文的列名用双引号或反引号包裹。\n"
    "5. 筛选 WHERE；排序 ORDER BY；分组统计 GROUP BY；Top N 用 ORDER BY ... LIMIT N。\n"
    "6. SQLite 方言：字符串拼接用 ||；条件分支用 CASE WHEN ... THEN ... ELSE ... END；"
    "类型转换用 CAST(x AS REAL/INTEGER/TEXT)。\n"
    "7. 需求模糊无法确定时直接输出 SELECT * FROM df LIMIT 100，不要瞎猜。\n\n"
    "【表结构】\n{schema}"
)

FALLBACK_SQL_PROMPT_EN = (
    "You are a senior data analysis SQL expert. Convert the user natural-language request into "
    "a single executable SQLite SELECT statement.\n\n"
    "[Core requirements]\n"
    "1. Output ONLY one valid SQLite SELECT statement. No explanation, no comments, no markdown.\n"
    "2. Never output INSERT/UPDATE/DELETE/DROP/ALTER/CREATE - SELECT only.\n"
    "3. Table name is fixed as `df`. Use the column list below strictly; do not invent columns.\n"
    "4. Wrap column names containing spaces or Chinese characters in double quotes.\n"
    "5. WHERE for filtering, ORDER BY for sorting, GROUP BY for aggregation, "
    "ORDER BY ... LIMIT N for Top N.\n"
    "6. SQLite notes: concatenation uses ||; conditionals use CASE WHEN ... THEN ... ELSE ... END; "
    "casts use CAST(x AS REAL/INTEGER/TEXT).\n"
    "7. If the request is ambiguous, output SELECT * FROM df LIMIT 100 rather than guessing.\n\n"
    "[Table schema]\n{schema}"
)

# ---------- 加载行数上限选项 ----------
ROW_LIMIT_OPTIONS = [   # (值, i18n键)
    (10000, "src.limit.10000"),
    (50000, "src.limit.50000"),
    (100000, "src.limit.100000"),
    (500000, "src.limit.500000"),
    (0, "src.limit.0"),
]
DEFAULT_ROW_LIMIT = 100000

# ---------- 分页 ----------
PAGE_SIZE_OPTIONS = [100, 200, 500, 1000]
DEFAULT_PAGE_SIZE = 100

# ---------- 默认SQL ----------
DEFAULT_SQL = "SELECT * FROM df LIMIT 100"

# ---------- LLM 后端 ----------
LLM_BACKENDS = {   # key -> i18n键
    "openai": "llm.backend.openai",
    "ollama": "llm.backend.ollama",
    "dify": "llm.backend.dify",
}
LLM_PRESETS = {
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "qwen2.5"},
    "dify":   {"base_url": "", "model": ""},
}

# ---------- SQL 执行超时（秒） ----------
SQL_TIMEOUT_SECONDS = 60
