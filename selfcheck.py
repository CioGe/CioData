#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
CioData 核心逻辑自检（无需UI，秒级完成）。
运行: python selfcheck.py
全部通过会打印 ALL PASSED；任一失败以非零退出。
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd

import config
from sql_engine import execute_sql, validate_sql, get_schema_hint, apply_column_visibility
from data_loader import load_excel, load_csv, list_excel_sheets
from llm_client import LLMClient

_PROJECT = os.path.dirname(os.path.abspath(__file__))
_PASS, _FAIL = 0, 0


def check(name, cond, detail=""):
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print(f"  ✅ {name}")
    else:
        _FAIL += 1
        print(f"  ❌ {name}  {detail}")


def main():
    print("=" * 56)
    print("CioData 核心逻辑自检")
    print("=" * 56)

    # ---------- 1. SQL引擎 ----------
    print("\n[1] SQL 引擎（只读保护 + 执行）")
    df = pd.DataFrame({
        "城市": ["北京", "上海", "北京", "广州"],
        "销售额": [100, 200, 300, 400],
        "利润": [10, 20, 30, 40],
    })
    df_backup = df.copy()

    ok, msg = validate_sql("SELECT * FROM df")
    check("合法SELECT通过", ok, msg)
    for kw_sql in ["INSERT INTO df VALUES (1)", "UPDATE df SET x=1", "DELETE FROM df",
                   "DROP TABLE df", "ALTER TABLE df ADD c", "CREATE TABLE t (a)",
                   "TRUNCATE df", "REPLACE INTO df VALUES(1)", "ATTACH DATABASE 'x' AS y",
                   "PRAGMA journal_mode=WAL", "SELECT 1; DROP TABLE df",
                   "SELECT/*x*/1; DELETE FROM df"]:
        ok, _ = validate_sql(kw_sql)
        check(f"拦截写操作/堆叠: {kw_sql[:24]}", not ok)
    ok, _ = validate_sql("SELECT * FROM df WHERE 备注 = 'a;b -- DROP'")
    check("字符串内分号/关键字不误伤", ok)
    ok, _ = validate_sql("WITH t AS (SELECT 1 AS a) SELECT * FROM t")
    check("CTE(WITH)放行", ok)

    res, err = execute_sql(df, "SELECT 城市, SUM(销售额) AS 总 FROM df GROUP BY 城市 ORDER BY 总 DESC")
    check("分组聚合执行", not err and len(res) == 3 and res.iloc[0]["总"] == 400, err)
    res, err = execute_sql(df, "SELECT *, CASE WHEN 销售额>200 THEN '大' ELSE '小' END AS 类型 FROM df")
    check("CASE WHEN计算列", not err and res.iloc[0]["类型"] == "小", err)
    check("执行后原df不变", df.equals(df_backup))
    res, err = execute_sql(df, "SELECT * FROM df WHERE 城市 = '不存在的城市'")
    check("空结果正常返回", not err and len(res) == 0, err)
    res, err = execute_sql(df, "SELECT 不存在的列 FROM df")
    check("错误SQL返回错误信息", bool(err) and err.startswith("❌"), err)

    hint = get_schema_hint(df)
    check("schema提示包含表名和列", "df" in hint and "城市" in hint and "销售额" in hint)

    vis = apply_column_visibility(df, ["城市"])
    check("列可见性返回副本子集", list(vis.columns) == ["城市"] and len(df.columns) == 3)

    # ---------- 2. 数据加载 ----------
    print("\n[2] 数据加载（Excel / CSV）")
    sample = os.path.join(_PROJECT, "示例销售数据.xlsx")
    if os.path.exists(sample):
        sheets, err = load_excel(sample, sheet_name=0)
        check("加载示例Excel", not err and len(next(iter(sheets.values()))) == 500, err)
        names, err = list_excel_sheets(sample)
        check("读取sheet列表", not err and len(names) >= 1, err)
    else:
        print("  ⚠️ 示例文件不存在，跳过（可运行 generate_sample.py 生成）")

    csv_path = os.path.join(os.environ.get("TEMP", "/tmp"), "_CioData_selfcheck.csv")
    with open(csv_path, "w", encoding="gbk") as f:
        f.write("城市,销售额\n北京,100\n上海,200\n")
    df2, err = load_csv(csv_path)
    check("GBK编码CSV加载", not err and len(df2) == 2, err)
    try:
        os.remove(csv_path)
    except OSError:
        pass

    # ---------- 3. LLM输出清理 ----------
    print("\n[3] LLM 输出清理（SQL提取）")
    cases = [
        ("```sql\nSELECT * FROM df;\n```", "SELECT * FROM df"),
        ("SELECT * FROM df;", "SELECT * FROM df"),
        ("<think>我需要分析...</think>\nSELECT 城市 FROM df", "SELECT 城市 FROM df"),
        ("好的，这是您要的SQL：\nSELECT * FROM df WHERE 销售额 > 100\nLIMIT 10", "SELECT * FROM df WHERE 销售额 > 100\nLIMIT 10"),
        ("```\nSELECT 1\n```", "SELECT 1"),
    ]
    for raw, expect in cases:
        got = LLMClient._extract_sql(raw)
        check(f"提取: {raw[:22].replace(chr(10), ' ')}", got == expect, f"得到: {got!r}")

    # ---------- 4. i18n 与配置 ----------
    print("\n[4] i18n 与配置")
    import i18n
    zh_keys = set(i18n._STRINGS["zh"].keys())
    en_keys = set(i18n._STRINGS["en"].keys())
    check("中英键集合一致", zh_keys == en_keys,
          f"仅中文: {zh_keys - en_keys} / 仅英文: {en_keys - zh_keys}")
    i18n.set_language("zh")
    check("中文默认", i18n.t("ws.run") == "▶ RUN")
    i18n.set_language("en")
    check("英文切换", i18n.t("ws.prev") == "◀ Prev")
    _, err = validate_sql("DELETE FROM df")
    check("英文错误消息", err.startswith("❌") and "Write keyword" in err, err)
    i18n.set_language("zh")

    check("旧模板常量已删除",
          not hasattr(config, "PROMPT_TEMPLATES")
          and not hasattr(config, "DEFAULT_TEMPLATE"))
    check("INTENT_PROMPT 中英均含 {options}",
          "{options}" in config.INTENT_PROMPT_ZH
          and "{options}" in config.INTENT_PROMPT_EN)
    check("FALLBACK_SQL_PROMPT 中英均含 {schema}",
          "{schema}" in config.FALLBACK_SQL_PROMPT_ZH
          and "{schema}" in config.FALLBACK_SQL_PROMPT_EN)
    check("兜底提示词不含旧 custom_rules 占位符",
          "{custom_rules}" not in config.FALLBACK_SQL_PROMPT_ZH
          and "{custom_rules}" not in config.FALLBACK_SQL_PROMPT_EN)
    check("默认SQL表名为df", "df" in config.DEFAULT_SQL)
    check("后端含ollama", "ollama" in config.LLM_BACKENDS and "local" not in config.LLM_BACKENDS)
    check("后端只剩 openai / ollama",
          set(config.LLM_BACKENDS) == {"openai", "ollama"}, sorted(config.LLM_BACKENDS))
    check("Dify 后端已下线（i18n 无残留键）",
          not [k for k in zh_keys if "dify" in k.lower()],
          [k for k in zh_keys if "dify" in k.lower()])
    for v, k in config.ROW_LIMIT_OPTIONS:
        check(f"行数上限i18n键存在: {k}", k in zh_keys and k in en_keys)

    # UI 代码里写死的 i18n key 必须都在词表里（新增文案最容易只改中文）
    import re as _re
    ui_missing = []
    _here = os.path.dirname(os.path.abspath(__file__))
    for fn in ("ui/app.py", "ui/sidebar.py", "ui/chat_panel.py",
               "ui/run_log_view.py",
               "ui/data_table.py", "ui/workspace.py",
               "ui/dashboard_page.py", "ui/dashboard_dialogs.py"):
        path = os.path.join(_here, fn)
        if not os.path.exists(path):
            continue
        src = open(path, encoding="utf-8").read()
        for key in sorted(set(_re.findall(r'i18n\.t\(\s*["\']([^"\']+)["\']', src))):
            # 以 "." 结尾的是拼 key 的动态前缀（如 "dash.err." + code），
            # 下面用「前缀下所有 code 都配齐」来校验，这里跳过。
            if key.endswith("."):
                continue
            if key not in zh_keys or key not in en_keys:
                ui_missing.append(f"{fn}:{key}")
    check("UI 硬编码 i18n 键都已配置", not ui_missing, "；".join(ui_missing[:6]))

    # Dify 协议代码必须清干净，否则设置里换不回的后端还留着一条死路
    _dify_left = []
    for fn in ("llm_client.py", "ui/app.py", "ui/sidebar.py", "config.py"):
        path = os.path.join(_here, fn)
        if not os.path.exists(path):
            continue
        src = open(path, encoding="utf-8").read().lower()
        # settings.py 里保留 dify 只用于「旧配置回落 + 丢键」，不算残留
        if "dify" in src:
            _dify_left.append(fn)
    check("源码无 Dify 残留（settings 迁移除外）", not _dify_left, "；".join(_dify_left))

    # 动态拼接的展示页错误码：i18n 里必须有对应项，否则界面上会露出原始英文
    _err_codes = ("no_data", "no_column", "column_missing", "no_rows", "not_numeric",
                  "empty", "div_zero", "no_values", "agg_failed", "pivot_failed",
                  "too_many_cols", "scatter_need_axis", "scatter_need_numeric",
                  "pie_first_series", "categories_capped", "series_capped")
    _err_missing = [c for c in _err_codes
                    if f"dash.err.{c}" not in zh_keys or f"dash.err.{c}" not in en_keys]
    check("展示页错误码 i18n 齐全", not _err_missing, "；".join(_err_missing))

    # 图表类型/聚合/排序是拼 key 的，词表里不能缺项
    dyn_missing = []
    for fam, items in (("chart.type", ("bar", "line", "pie", "scatter")),
                       ("chart.agg", ("sum", "mean", "count", "max", "none")),
                       ("chart.sort", ("desc", "asc", "none"))):
        for it in items:
            k = f"{fam}.{it}"
            if k not in zh_keys or k not in en_keys:
                dyn_missing.append(k)
    check("图表动态 i18n 键齐全", not dyn_missing, "；".join(dyn_missing))

    # ---------- 5. Ollama 模型扫描（mock requests） ----------
    print("\n[5] Ollama 本地模型扫描")
    from llm_client import list_ollama_models
    import requests as _rq

    class _FakeResp:
        def __init__(self, data, status=200):
            self._data, self.status_code = data, status

        def json(self):
            return self._data

    orig_get = _rq.get
    try:
        _rq.get = lambda url, timeout=5: _FakeResp(
            {"models": [{"name": "qwen2.5:latest"}, {"name": "llama3:8b"}]})
        models, err = list_ollama_models("http://localhost:11434/v1")
        check("原生api/tags解析", not err and models == ["qwen2.5:latest", "llama3:8b"], f"{models} {err}")

        def _fallback(url, timeout=5):
            if url.endswith("/api/tags"):
                raise _rq.exceptions.ConnectionError("refused")
            return _FakeResp({"data": [{"id": "qwen2.5"}, {"id": "deepseek-r1"}]})
        _rq.get = _fallback
        models, err = list_ollama_models("http://localhost:11434/v1")
        check("回退/v1/models解析", not err and models == ["qwen2.5", "deepseek-r1"], f"{models} {err}")

        def _down(url, timeout=5):
            raise _rq.exceptions.ConnectionError("refused")
        _rq.get = _down
        models, err = list_ollama_models("http://localhost:11434/v1")
        check("服务不可用返回错误", not models and bool(err), f"{models} {err}")
    finally:
        _rq.get = orig_get

    # ---------- 6. 图表引擎 ----------
    print("\n[6] 图表引擎")
    charting = None
    try:
        import charting as _charting
        charting = _charting
        check("charting 可导入", True)
    except Exception as e:
        check("charting 可导入", False, e)

    if charting is not None:
        cdf = pd.DataFrame({
            "城市": ["北京", "上海", "北京", "广州", "上海", "北京"],
            "销售额": [100.0, 200.0, 150.0, 80.0, 120.0, 90.0],
            "利润": [10.0, 20.0, 15.0, 8.0, 12.0, 9.0],
            "日期": ["2024-01-01", "2024-01-02", "2024-01-03",
                     "2024-02-01", "2024-02-02", "2024-02-03"],
        })
        prof = charting.infer_profile(cdf)
        kinds = {c["name"]: c["kind"] for c in prof["columns"]}
        check("数值列识别", kinds.get("销售额") == "number", kinds)
        check("文本列识别", kinds.get("城市") == "text", kinds)
        check("字符串日期识别", kinds.get("日期") == "date", kinds)

        sp = charting.suggest(prof)
        check("智能出图选中销售额", sp.y == "销售额", sp)
        check("有日期列时默认折线", sp.ctype == "line", sp)

        # 四种图都必须能生成，且只有一个坐标区
        for ct, x, y, agg in (("bar", "城市", "销售额", "sum"),
                              ("line", "日期", "销售额", "sum"),
                              ("pie", "城市", "销售额", "sum"),
                              ("scatter", "销售额", "利润", "none")):
            try:
                fig, notes = charting.build_figure(
                    cdf, charting.ChartSpec(ct, x=x, y=y, agg=agg), theme="light")
                ok = fig is not None and len(fig.axes) == 1
                fig.clear()
            except Exception as e:
                ok, notes = False, str(e)
            check(f"{ct} 图可生成", ok, notes)

        # 空数据必须抛错，而不是画一张空图糊弄用户
        try:
            charting.build_figure(cdf.iloc[0:0],
                                  charting.ChartSpec("bar", x="城市", y="销售额"))
            empty_ok = False
        except ValueError:
            empty_ok = True
        check("空数据抛 ValueError", empty_ok)

        check("检测到中文字体", charting.ensure_fonts())

        big = pd.DataFrame({"x": range(20000), "y": range(20000)})
        sub, sampled = charting.sample_rows(big, 5000)
        check("散点大数据自动采样", sampled and len(sub) <= 5000, len(sub))

        # 配置可序列化（供 UI 记住上次选择）
        spec2 = charting.ChartSpec.from_dict(sp.as_dict())
        check("图表配置可往返序列化",
              spec2.ctype == sp.ctype and spec2.x == sp.x and spec2.y == sp.y, spec2)

    # ---------- 7. 设置分家与旧版迁移 ----------
    print("\n[7] 设置分家与迁移自愈")
    import json
    import tempfile
    from settings import Settings

    tmp = os.path.join(tempfile.gettempdir(), "_da_settings_test.json")
    try:
        # 模拟被 v3.1 bug 污染的 settings.json：ollama 后端但 base_url 是 openai 的
        polluted = {
            "llm_backend": "ollama",
            "llm_base_url": "https://api.openai.com/v1",
            "llm_api_key": "sk-old",
            "llm_model": "gpt-4o-mini",
        }
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(polluted, f, ensure_ascii=False)
        s = Settings(path=tmp)
        check("迁移后被污染的URL恢复", s.get("ollama_base_url") == "http://localhost:11434/v1",
              s.get("ollama_base_url"))
        check("迁移后不把gpt-4o-mini塞给ollama", s.get("ollama_model") != "gpt-4o-mini",
              s.get("ollama_model"))
        check("迁移后旧key搬到openai键", s.get("openai_api_key") == "sk-old")
        check("迁移后共享URL键恢复默认",
              s.get("llm_base_url") in ("", "https://api.openai.com/v1"))

        # 正常新配置：三套独立键互不影响
        s2 = Settings(path=tmp)
        s2.set_many({"llm_backend": "ollama", "ollama_base_url": "http://localhost:11434/v1",
                     "ollama_model": "qwen2.5:latest"})
        s2.save()
        s3 = Settings(path=tmp)
        check("ollama配置独立持久化", s3.get("ollama_model") == "qwen2.5:latest")
        check("openai配置默认值不受污染",
              s3.get("openai_base_url") == "https://api.openai.com/v1")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    # ---------- 8. 会话恢复 ----------
    print("\n[8] 会话恢复（快照校验 / 数据源探测 / 重新读取）")
    import session as _sess

    check("empty_session 可被 normalize 接受",
          _sess.normalize(_sess.empty_session()) is not None)
    for bad in (None, [], "junk", 3, {}, {"v": 999}):
        check(f"脏快照被丢弃: {str(bad)[:14]}", _sess.normalize(bad) is None)

    clamped = _sess.normalize({
        "v": _sess.SCHEMA_VERSION,
        "sql": "SELECT * FROM df -- " + "x" * 30000,
        "result_sql": "SELECT 1 FROM df", "has_result": True,
        "page": -5, "page_size": None,
        "visible_columns": ["城市", 123, None, "销售额"],
        "source": {"kind": "hacker", "path": "C:/x.xlsx"},
    })
    check("超长 SQL 被截断", len(clamped["sql"]) == _sess.MAX_SQL_LEN)
    check("非法页码回退为 1", clamped["page"] == 1)
    check("非法 source kind 被丢弃", clamped["source"] is None)
    check("勾选列只保留字符串", clamped["visible_columns"] == ["城市", "销售额"])
    check("has_result 需 result_sql 非空", clamped["has_result"] is True)
    check("result_sql 为空时 has_result 为假",
          _sess.normalize({"v": _sess.SCHEMA_VERSION, "result_sql": "",
                           "has_result": True})["has_result"] is False)
    check("page_size=None 保持 None",
          _sess.normalize({"v": _sess.SCHEMA_VERSION})["page_size"] is None)

    # v3.6：快照不再保存 AI 对话，旧 v1 快照仍能读但对话字段直接丢弃
    chat = _sess.normalize({
        "v": 2,
        "chat_log": [["user", "按城市汇总"], ("sql", "SELECT 城市 FROM df")],
        "chat_history": [{"role": "user", "content": "帮我写SQL"}],
        "sql": "SELECT 1",
    })
    check("v2 快照不含 chat_log", "chat_log" not in chat, sorted(chat))
    check("v2 快照不含 chat_history", "chat_history" not in chat, sorted(chat))
    legacy = _sess.normalize({"v": 1, "chat_log": [["user", "旧对话"]],
                              "sql": "SELECT 2", "page": 3})
    check("v1 快照仍可读取", legacy is not None and legacy["sql"] == "SELECT 2")
    check("v1 快照的对话被丢弃", "chat_log" not in legacy, sorted(legacy))
    check("读取 v1 后版本号升到 v2",
          legacy is not None and legacy["v"] == _sess.SCHEMA_VERSION, legacy)
    check("未知版本快照不恢复", _sess.normalize({"v": 99}) is None)

    check("source_status: 空数据源", _sess.source_status(None)[0] == "none")
    check("source_status: 云端不自动重连",
          _sess.source_status({"kind": "databricks"})[0] == "databricks")
    check("source_status: 文件不存在",
          _sess.source_status({"kind": "file", "path": "Z:/no/such.xlsx"})[0] == "missing")

    with tempfile.TemporaryDirectory(prefix="_ciodata_session_") as td:
        txt = os.path.join(td, "note.txt")
        with open(txt, "w", encoding="utf-8") as f:
            f.write("x")
        check("source_status: 扩展名不支持",
              _sess.source_status({"kind": "file", "path": txt})[0] == "unsupported")

        csv_ok = os.path.join(td, "data.csv")
        with open(csv_ok, "w", encoding="utf-8") as f:
            f.write("城市,销售额\n北京,100\n上海,200\n广州,300\n")
        csv_src = {"kind": "file", "path": csv_ok, "sheet": None,
                   "limit": 0, "name": "data.csv"}
        check("source_status: CSV 可用", _sess.source_status(csv_src)[0] == "ok")
        df_r, err = _sess.load_source(csv_src)
        check("CSV 可重新读取",
              not err and df_r is not None and len(df_r) == 3
              and list(df_r.columns) == ["城市", "销售额"], err)
        df_r2, err2 = _sess.load_source({**csv_src, "limit": 2})
        check("行数上限在重读时生效", not err2 and len(df_r2) == 2, err2)

        empty_csv = os.path.join(td, "empty.csv")
        with open(empty_csv, "w", encoding="utf-8") as f:
            f.write("城市,销售额\n")
        df_e, err_e = _sess.load_source({"kind": "file", "path": empty_csv})
        check("空文件识别为 empty", df_e is None and err_e == "empty", err_e)
        df_m, err_m = _sess.load_source({"kind": "file",
                                          "path": os.path.join(td, "gone.csv")})
        check("缺失文件识别为 missing", df_m is None and err_m == "missing", err_m)

        check("display_name 回退到文件名",
              _sess.display_name({"kind": "file", "path": csv_ok}) == "data.csv")
        check("display_name 优先用快照名",
              _sess.display_name({"kind": "file", "path": csv_ok,
                                  "name": "我的数据"}) == "我的数据")

        s0 = Settings(path=os.path.join(td, "brand_new.json"))
        check("默认开启会话恢复", s0.get("restore_session") is True)
        check("默认 session 为空字典", s0.get("session") == {})

    if os.path.exists(sample):
        src = {"kind": "sample", "path": sample, "sheet": None,
               "limit": 0, "name": os.path.basename(sample)}
        check("source_status: 示例 Excel 可用", _sess.source_status(src)[0] == "ok")
        df_s, err_s = _sess.load_source(src)
        check("示例 Excel 可重新读取",
              not err_s and df_s is not None and len(df_s) == 500, err_s)
        sheet_names, _ = list_excel_sheets(sample)
        if sheet_names:
            df_s2, err_s2 = _sess.load_source({**src, "sheet": sheet_names[0]})
            check("指定 sheet 可重新读取",
                  not err_s2 and df_s2 is not None and len(df_s2) == 500, err_s2)

    tmp_s = os.path.join(tempfile.gettempdir(), "_ciodata_session_settings.json")
    try:
        s = Settings(path=tmp_s)
        s.set("session", _sess.normalize({
            "v": 2, "sql": "SELECT * FROM df", "page": 3,
            "chat_log": [["user", "继续"], ["sql", "SELECT 1"]],
            "source": {"kind": "file", "path": sample, "name": "data.xlsx"}}))
        s.save()
        back = _sess.normalize(Settings(path=tmp_s).get("session", {}))
        check("快照写入 settings.json 并可读回",
              back is not None and back["sql"] == "SELECT * FROM df"
              and back["page"] == 3 and back["source"]["kind"] == "file")
        check("对话不随快照往返", "chat_log" not in back, sorted(back))
        check("对话不落盘（settings.json 无 chat_log）",
              "chat_log" not in open(tmp_s, encoding="utf-8").read())
    finally:
        if os.path.exists(tmp_s):
            os.remove(tmp_s)

    # 接线守卫：防止后续改动把「关闭时保存 / 启动时恢复」误删
    app_src = open(os.path.join(_PROJECT, "ui", "app.py"), encoding="utf-8").read()
    check("App 关闭时写会话快照", "_session_snapshot()" in app_src)
    check("App 启动时读会话快照", "restore_session" in app_src)
    check("App 有恢复流程入口", "_try_restore_session" in app_src)
    check("关闭快照不再写入 AI 对话",
          'snap["chat_log"]' not in app_src and "_restore_chat" not in app_src)
    check("默认开启会话恢复（进度跨重启保留）",
          Settings(path=os.path.join(tempfile.gettempdir(), "_ciodata_noexist.json")
                   ).get("restore_session") is True)

    # ---------- 9. 语义层 / Run Log / YAML 编辑器 ----------
    print("\n[9] 语义层 / Run Log / YAML 编辑器")
    import json as _json
    import re as _re2
    import yaml as _yaml
    import semantic_layer as _sl
    from sql_engine import validate_readonly_query as _vrq

    ypath = os.path.join(_PROJECT, "semantic_layer.example.yaml")
    check("YAML 骨架文件存在", os.path.isfile(ypath))
    _raw = None
    if os.path.isfile(ypath):
        try:
            with open(ypath, encoding="utf-8") as f:
                _raw = _yaml.safe_load(f)
        except Exception as e:
            check("YAML 骨架可被 safe_load 解析", False, str(e))
    check("YAML 骨架可被 safe_load 解析", isinstance(_raw, dict))
    check("YAML 骨架含四个必需分段",
          isinstance(_raw, dict) and all(
              k in _raw for k in ("meta", "metrics", "dimensions", "time_presets")))

    try:
        _layer = _sl.load_file(ypath)
        _mid = next(iter(_layer.metrics))
        _dim = next((k for k, v in _layer.dimensions.items()
                     if v.get("enum_values")), next(iter(_layer.dimensions)))
        _dim_value = (_layer.dimensions[_dim].get("enum_values") or ["X"])[0]
        _pid = next(iter(_layer.time_presets))
        _intent = {
            "metric": _mid,
            "filters": [{"dimension": _dim, "op": "=", "value": _dim_value}],
            "time_range": {"preset": _pid},
            "aggregation": "count",
        }
        _ok_i, _parsed = _layer.validate(_json.dumps(_intent, ensure_ascii=False))
        _sql = _layer.compile(_parsed) if _ok_i else ""
        check("骨架示例可编译出 SQL", _ok_i and bool(_sql), str(_parsed))
        check("编译 SQL 以 SELECT 开头", _sql.upper().startswith("SELECT"), _sql)
        check("编译 SQL 不含写关键字",
              _re2.search(r"\b(insert|update|delete|drop|alter|create|truncate)\b",
                          _sql, _re2.I) is None, _sql)
        check("只读校验放行编译结果", _vrq(_sql)[0], _sql)
        echo = _layer.echo_line(_parsed)
        check("口径回显包含 metric/维度/时间",
              "metric=" in echo and "时间=" in echo, echo)
        _miss = _json.dumps({
            "metric": _mid,
            "filters": [{"dimension": _dim, "op": "=",
                         "value": _sl.OUT_OF_LIST}],
        })
        check("OUT_OF_LIST 直接判失败并触发兜底",
              _layer.validate(_miss)[0] is False)
        _bad_metric = _json.dumps({"metric": "__NOT_EXIST__"})
        check("未知 metric 被校验拦截", _layer.validate(_bad_metric)[0] is False)
        _opt_text = _layer.build_prompt_options()
        _conds = [str(v.get("condition", "")) for v in _layer.metrics.values()
                  if v.get("condition")]
        _sqls = [str(v.get("sql", "")) for v in _layer.time_presets.values()
                 if v.get("sql")]
        for _d in _layer.dimensions.values():
            _vm = _d.get("value_map") or {}
            if isinstance(_vm, dict):
                _sqls.extend(str(x) for x in _vm.values() if x)
        check("prompt 选项不泄露 condition/sql/value_map 片段",
              all(c not in _opt_text for c in _conds)
              and all(x not in _opt_text for x in _sqls))

        def _compile_value(value):
            ok, intent = _layer.validate(_json.dumps({
                "metric": "active_count",
                "filters": [{"dimension": "wave", "op": "=", "value": value}],
            }, ensure_ascii=False))
            return _layer.compile(intent) if ok else str(intent)

        _mapped = _compile_value("Wave1")
        check("value_map 展开为前缀匹配", "wave LIKE 'Wave1%'" in _mapped, _mapped)
        check("value_map 不生成等值条件", "wave = 'Wave1'" not in _mapped, _mapped)
        _plain = _compile_value("Wave2")
        check("未映射值仍走精确匹配", "wave = 'Wave2'" in _plain, _plain)
        check("value_map 不绕过白名单",
              _layer.validate(_json.dumps({
                  "metric": "active_count",
                  "filters": [{"dimension": "wave", "op": "=", "value": "Wave9"}],
              }))[0] is False)
    except Exception as e:
        check("语义层骨架端到端编译", False, str(e))

    import tempfile as _tf
    _bad_yaml = ("meta:\n  name: x\n  table: df\n"
                 "metrics:\n  m:\n    name: M\n    condition: \"1=1\"\n"
                 "dimensions:\n  d:\n    name: D\n    column: c\n"
                 "    value_map: \"bad\"\n"
                 "time_presets:\n  all:\n    name: All\n    sql: \"\"\n")
    _fd, _bad_path = _tf.mkstemp(suffix=".yaml")
    try:
        os.write(_fd, _bad_yaml.encode("utf-8"))
        os.close(_fd)
        try:
            _sl.load_file(_bad_path)
            check("非法 value_map 结构被拒绝", False)
        except _sl.SemanticError:
            check("非法 value_map 结构被拒绝", True)
    finally:
        if os.path.exists(_bad_path):
            os.remove(_bad_path)

    # 指标-问题一致性护栏：防「问失败、答成功」的历史锚定错配
    _guard_yaml = ("meta:\n  name: g\n  table: df\n"
                   "metrics:\n"
                   "  success_count:\n    name: 成功数量\n"
                   "    synonyms: [刷写成功, 成功数]\n"
                   "    condition: \"1=1\"\n"
                   "  Fatal_Major:\n    name: 失败数\n"
                   "    synonyms: [刷写失败, 失败数, failed]\n"
                   "    condition: \"1=1\"\n"
                   "dimensions:\n  wave:\n    name: 波次\n    column: wave\n"
                   "time_presets:\n  all:\n    name: All\n    sql: \"\"\n")
    _fd2, _gpath = _tf.mkstemp(suffix=".yaml")
    try:
        os.write(_fd2, _guard_yaml.encode("utf-8"))
        os.close(_fd2)
        _g = _sl.load_file(_gpath)
        check("护栏：问失败选成功 → 拦截",
              _g.metric_match_error("wave8失败的车都是哪些", "success_count") != "")
        check("护栏：问失败选失败 → 放行",
              _g.metric_match_error("wave8失败的车都是哪些", "Fatal_Major") == "")
        check("护栏：问题无指标词 → 放行（不猜暗枪）",
              _g.metric_match_error("wave8的车有多少", "success_count") == "")
        check("护栏：英文同义词可拦截",
              _g.metric_match_error("how many failed in wave8", "success_count") != "")
        check("护栏：英文同义词正确选择 → 放行",
              _g.metric_match_error("how many failed in wave8", "Fatal_Major") == "")
    finally:
        if os.path.exists(_gpath):
            os.remove(_gpath)
    check("App 已接入指标-措辞护栏", "metric_match_error" in app_src)
    check("App 历史锚定强调包裹已接线", "【当前问题】" in app_src)

    _old_i18n = ("sidebar.prompts", "prompt.template", "prompt.rules",
                 "prompt.adv_show", "prompt.adv_hide", "prompt.adv_reset",
                 "prompt.custom_rules_header", "prompt.custom_rules_placeholder")
    check("旧提示词 i18n 键已清除",
          not any(k in zh_keys or k in en_keys for k in _old_i18n))
    check("语义层 i18n 键中英齐全",
          all(k in zh_keys and k in en_keys for k in (
              "chat.semantic_load", "chat.semantic_none", "chat.fallback_tag",
              "log.tab.chat", "log.tab.run", "log.step.0", "log.step.5",
              "log.step.fallback", "log.empty")))

    from llm_client import LLMClient as _LLMClient
    check("LLMClient.ask_json 已实现", hasattr(_LLMClient, "ask_json"))

    _ed = os.path.join(_PROJECT, "YAML编辑器.html")
    check("YAML 编辑器单文件存在", os.path.isfile(_ed))
    if os.path.isfile(_ed):
        _ed_src = open(_ed, encoding="utf-8").read()
        check("YAML 编辑器全程离线（无外链脚本）",
              "http://" not in _ed_src and "https://" not in _ed_src
              and "<script>" in _ed_src)
        check("YAML 编辑器有表单与保存机制",
              "showOpenFilePicker" in _ed_src and "createWritable" in _ed_src
              and "parseYAML" in _ed_src and "dumpYAML" in _ed_src)
        check("YAML 编辑器支持 value_map 表单与导出",
              "map:true" in _ed_src and "indexOf('=>')" in _ed_src
              and "k==='value_map'" in _ed_src)

    _cp = open(os.path.join(_PROJECT, "ui", "chat_panel.py"),
               encoding="utf-8").read()
    check("ChatPanel 有语义层与日志 API",
          all(x in _cp for x in ("def set_semantic_name", "def refresh_logs",
                                 "def get_tab", "def set_tab",
                                 "on_load_semantic", "def add_sql")))
    _rlv = open(os.path.join(_PROJECT, "ui", "run_log_view.py"),
                encoding="utf-8").read()
    check("RunLogView 折叠卡片已实现",
          "class RunLogView" in _rlv and "pack_forget" in _rlv
          and "def render" in _rlv)
    check("App 已删除旧提示词调用",
          "get_prompt_config" not in app_src
          and "PROMPT_TEMPLATES" not in app_src)
    check("App 有语义层加载与恢复入口",
          "_on_load_semantic" in app_src and "_restore_semantic" in app_src)
    check("App 有兜底标注与口径回显",
          "chat.fallback_tag" in app_src and "chat.echo" in app_src)
    # 日志改成「工作线程推快照 → 主线程 _pump_runs 入库」，行里不再直接 append(run)
    check("App 收集运行日志（队列泵入库）",
          "self.run_logs.append(snap)" in app_src)
    _st = open(os.path.join(_PROJECT, "settings.py"), encoding="utf-8").read()
    check("settings 有语义层路径键",
          "semantic_yaml_path" in _st and "semantic_yaml_name" in _st)
    check("settings 已删旧提示词键",
          "prompt_template" not in _st and "custom_rules" not in _st)

    # ---------- 10. 数据展示页 ----------
    print("\n[10] 数据展示页（网格吸附 / 数值卡 / 透视 / 图表系列）")
    import dashboard as _db

    # 网格几何：16:9 画布等分，格子数落在 500~1000 区间
    check("网格覆盖 16:9 且格子数合理",
          abs(_db.CELL_W * _db.GRID_COLS - _db.LOGIC_W) < 1e-6
          and abs(_db.CELL_H * _db.GRID_ROWS - _db.LOGIC_H) < 1e-6
          and 500 <= _db.GRID_COLS * _db.GRID_ROWS <= 1000,
          f"{_db.GRID_COLS}x{_db.GRID_ROWS}")
    check("逻辑画布严格 16:9",
          abs(_db.LOGIC_W / _db.LOGIC_H - 16 / 9) < 1e-9,
          _db.LOGIC_W / _db.LOGIC_H)

    # 坐标夹紧：越界回拉、小于最小尺寸撑起
    check("负坐标夹到左上角", _db.clamp_grid(-5, -5, 10, 6)[:2] == (0, 0))
    check("超尺寸夹到画布边界",
          _db.clamp_grid(0, 0, 999, 999) == (0, 0, _db.GRID_COLS, _db.GRID_ROWS),
          _db.clamp_grid(0, 0, 999, 999))
    check("右下越界被回拉",
          _db.clamp_grid(35, 20, 10, 6)[:2] == (_db.GRID_COLS - 10, _db.GRID_ROWS - 6),
          _db.clamp_grid(35, 20, 10, 6))
    check("小于最小尺寸被撑起",
          _db.clamp_grid(2, 2, 1, 1)[2:] == (_db.MIN_W, _db.MIN_H),
          _db.clamp_grid(2, 2, 1, 1))
    check("脏输入回退默认值", _db.clamp_grid("x", None, [], {}) == (0, 0, _db.MIN_W, _db.MIN_H),
          _db.clamp_grid("x", None, [], {}))

    # 吸附：逻辑像素 ↔ 格子必须往返一致（拖动 / 缩放都靠它）
    _lg = _db.grid_to_logic(3, 5, 10, 6)
    check("格子→逻辑像素", _lg["x"] == 120.0 and _lg["w"] == 400.0, _lg)
    check("逻辑像素→格子可往返",
          _db.logic_to_grid(_lg["x"], _lg["y"], _lg["w"], _lg["h"]) == (3, 5, 10, 6),
          _db.logic_to_grid(_lg["x"], _lg["y"], _lg["w"], _lg["h"]))
    check("半个格子四舍五入吸附",
          _db.logic_to_grid(_db.CELL_W * 3.6, _db.CELL_H * 5.4, _db.CELL_W * 10, _db.CELL_H * 6)[:2]
          == (4, 5),
          _db.logic_to_grid(_db.CELL_W * 3.6, _db.CELL_H * 5.4, _db.CELL_W * 10, _db.CELL_H * 6))
    check("snap 与 logic_to_grid 同语义",
          _db.snap(3.6, 5.4, 10.2, 5.8) == (4, 5, 10, 6), _db.snap(3.6, 5.4, 10.2, 5.8))

    # 空位查找：不重叠，画布塞满时退回居中叠放
    check("空画布落在左上角", _db.find_free_slot([], 8, 4) == (0, 0, 8, 4),
          _db.find_free_slot([], 8, 4))
    check("避开已占用区域",
          _db.find_free_slot([{"gx": 0, "gy": 0, "gw": 8, "gh": 4}], 8, 4) == (8, 0, 8, 4),
          _db.find_free_slot([{"gx": 0, "gy": 0, "gw": 8, "gh": 4}], 8, 4))
    _full = _db.find_free_slot([{"gx": 0, "gy": 0, "gw": _db.GRID_COLS, "gh": _db.GRID_ROWS}], 8, 4)
    check("画布占满时居中叠放",
          _full == ((_db.GRID_COLS - 8) // 2, (_db.GRID_ROWS - 4) // 2, 8, 4), _full)

    # 数字格式化：万/亿 紧凑单位与空值
    check("紧凑单位：万", _db.fmt_number(12345) == "1.23万", _db.fmt_number(12345))
    check("紧凑单位：亿", _db.fmt_number(123456789) == "1.23亿", _db.fmt_number(123456789))
    check("英文紧凑单位",
          _db.fmt_number(12345, lang="en") == "12.35K",
          _db.fmt_number(12345, lang="en"))
    check("英文百万单位",
          _db.fmt_number(1234567, lang="en") == "1.23M",
          _db.fmt_number(1234567, lang="en"))
    check("英文十亿单位",
          _db.fmt_number(1234567890, lang="en") == "1.23B",
          _db.fmt_number(1234567890, lang="en"))
    check("千分位（关闭紧凑）",
          _db.fmt_number(1234.5, compact=False) == "1,234.5",
          _db.fmt_number(1234.5, compact=False))
    check("负号保留", _db.fmt_number(-500, compact=False) == "-500",
          _db.fmt_number(-500, compact=False))
    check("空值/NaN 显示破折号",
          _db.fmt_number(None) == "—" and _db.fmt_number(float("nan")) == "—")
    check("百分比格式", _db.fmt_pct(0.8012) == "80.1%", _db.fmt_pct(0.8012))

    # 造一份可控数据，期望值手算得出
    ddf = pd.DataFrame({
        "城市": ["北京", "上海", "北京", "广州", "上海"],
        "渠道": ["线下", "线上", "线上", "线下", "线下"],
        "状态": ["完成", "完成", "进行中", "完成", "完成"],
        "销售额": [100.0, 200.0, 300.0, 400.0, 500.0],
        "数量": [1, 2, 3, 4, 5],
        "备注": ["优质客户", "普通", "优质客户", "流失", None],
    })

    # 条件筛选：六个比较符 + NaN 不满足 + 文本比较
    check("eq 数值", int(_db.compare_mask(ddf["销售额"], "eq", 300).sum()) == 1)
    check("gt 数值", int(_db.compare_mask(ddf["销售额"], "gt", 300).sum()) == 2)
    check("ge 含等号", int(_db.compare_mask(ddf["销售额"], "ge", 300).sum()) == 3)
    check("lt 数值", int(_db.compare_mask(ddf["销售额"], "lt", 300).sum()) == 2)
    check("le 含等号", int(_db.compare_mask(ddf["销售额"], "le", 300).sum()) == 3)
    check("ne 数值", int(_db.compare_mask(ddf["销售额"], "ne", 300).sum()) == 4)
    check("none 全为真", bool(_db.compare_mask(ddf["销售额"], "none", 0).all()))
    check("NaN 不满足任何条件",
          _db.compare_mask(pd.Series([1.0, None, 5.0]), "gt", 0).tolist() == [True, False, True],
          _db.compare_mask(pd.Series([1.0, None, 5.0]), "gt", 0).tolist())
    check("文本 eq 走字符串比较",
          int(_db.compare_mask(ddf["城市"], "eq", "北京").sum()) == 2)

    # 数值卡：先筛选再聚合（关键语义，不是只数行数）
    _k = _db.value_card(ddf, {"kind": "abs", "column": "销售额", "agg": "sum",
                              "op": "gt", "threshold": 200})
    check("数值卡先筛选再聚合", _k["ok"] and _k["value"] == 1200.0, _k)
    check("数值卡 rows 为筛选后行数", _k["rows"] == 3, _k.get("rows"))
    check("数值卡 hint 回显口径", "销售额 > 200" in _k["hint"], _k["hint"])
    check("无筛选时全量聚合",
          _db.value_card(ddf, {"column": "销售额", "agg": "sum"})["value"] == 1500.0)
    check("avg/max/min 均可算",
          _db.value_card(ddf, {"column": "销售额", "agg": "avg"})["value"] == 300.0
          and _db.value_card(ddf, {"column": "销售额", "agg": "max"})["value"] == 500.0
          and _db.value_card(ddf, {"column": "销售额", "agg": "min"})["value"] == 100.0)
    check("count 计筛选后行数",
          _db.value_card(ddf, {"column": "城市", "agg": "count",
                               "op": "eq", "threshold": "北京"})["value"] == 2.0)
    check("文字·包含字段",
          _db.value_card(ddf, {"column": "备注", "agg": "count",
                               "text_mode": "contains", "threshold": "优质"})["value"] == 2.0)
    check("文字·完全对应字段",
          _db.value_card(ddf, {"column": "备注", "agg": "count",
                               "text_mode": "exact", "threshold": "优质客户"})["value"] == 2.0)
    check("文字·不包括字段",
          _db.value_card(ddf, {"column": "备注", "agg": "count",
                               "text_mode": "not_contains", "threshold": "优质"})["value"] == 3.0)

    # 数值卡错误分支：宁可报错也不显示假数字
    check("缺列报 column_missing",
          _db.value_card(ddf, {"column": "不存在", "agg": "sum"})["error"] == "column_missing")
    check("无列报 no_column",
          _db.value_card(ddf, {"column": "", "agg": "sum"})["error"] == "no_column")
    check("筛选后无行报 no_rows",
          _db.value_card(ddf, {"column": "销售额", "agg": "sum",
                               "op": "gt", "threshold": 99999})["error"] == "no_rows")
    check("None 数据报 no_data", _db.value_card(None, {"column": "x"})["error"] == "no_data")

    # 百分比：左 ÷ 右，分母为 0 必须报 div_zero
    _p = _db.value_card(ddf, {"kind": "pct",
                              "left": {"column": "销售额", "agg": "sum",
                                       "op": "eq", "threshold": 100},
                              "right": {"column": "销售额", "agg": "sum"}})
    check("百分比 100÷1500 = 6.7%", _p["ok"] and _p["text"] == "6.7%", _p)
    _p2 = _db.value_card(ddf, {"kind": "pct",
                               "left": {"column": "销售额", "agg": "sum",
                                        "op": "eq", "threshold": 300},
                               "right": {"column": "销售额", "agg": "sum"}})
    check("百分比 300÷1500 = 20%", _p2["ok"] and _p2["text"] == "20.0%", _p2)
    _p3 = _db.value_card(ddf, {"kind": "pct",
                               "left": {"column": "销售额", "agg": "sum"},
                               "right": {"column": "城市", "agg": "count",
                                         "op": "gt", "threshold": 99999}})
    check("分母为 0 报 div_zero", _p3["error"] == "div_zero", _p3)
    check("百分比 hint 含除号",
          "÷" in _db.value_card(ddf, {"kind": "pct",
                                      "left": {"column": "销售额", "agg": "sum"},
                                      "right": {"column": "数量", "agg": "sum"}})["hint"])

    # 透视表：行分组 / 总计行 / 交叉表 / 无行字段不重复 TOTAL
    _pv = _db.pivot_frame(ddf, {"rows": ["城市"],
                                "values": [{"column": "销售额", "agg": "sum"}]})
    check("透视行列名", _pv["columns"] == ["城市", "销售额(sum)"], _pv["columns"])
    check("透视行数 = 3 组 + 总计", len(_pv["rows"]) == 4, _pv["rows"])
    check("透视含总计行（中文界面）", _pv["rows"][-1][0] == "总计", _pv["rows"][-1])
    _pvmap = {r[0]: r[1] for r in _pv["rows"][:-1]}
    check("分组值正确", _pvmap == {"北京": "400", "上海": "700", "广州": "400"}, _pvmap)
    check("总计值正确", _pv["rows"][-1][1] == "1,500", _pv["rows"][-1])
    _pve = _db.pivot_frame(ddf, {"rows": ["城市"],
                                 "values": [{"column": "销售额", "agg": "sum"}]},
                           lang="en")
    check("透视总计行随语言切换（英文 TOTAL）",
          _pve["rows"][-1][0] == "TOTAL", _pve["rows"][-1])

    _pvx = _db.pivot_frame(ddf, {"rows": ["城市"], "cols": "渠道",
                                 "values": [{"column": "销售额", "agg": "sum"}]})
    check("交叉表表头含列维度", all(" · " in c for c in _pvx["columns"][1:]),
          _pvx["columns"])
    check("交叉表未报错", _pvx["error"] == "", _pvx["error"])

    _pvn = _db.pivot_frame(ddf, {"rows": [],
                                 "values": [{"column": "销售额", "agg": "sum"}]})
    check("无行字段只有一行总计（不重复 TOTAL）", len(_pvn["rows"]) == 1, _pvn["rows"])

    check("透视无度量报 no_values",
          _db.pivot_frame(ddf, {"rows": ["城市"]})["error"] == "no_values")
    check("透视筛选后无行报 no_rows",
          _db.pivot_frame(ddf, {"rows": ["城市"],
                                "values": [{"column": "销售额"}],
                                "filters": [{"column": "城市", "values": ["火星"]}]})["error"]
          == "no_rows")
    _pvmiss = _db.pivot_frame(pd.DataFrame({"k": ["a", None], "v": [1.0, 2.0]}),
                              {"rows": ["k"], "values": [{"column": "v", "agg": "sum"}],
                               "show_totals": False})
    check("透视缺失维度用占位键",
          [r[0] for r in _pvmiss["rows"]] == ["a", _db.EMPTY_KEY], _pvmiss["rows"])

    # 图表系列：排序 / TopN / 图例分组 / 饼图只取首系列 / 散点需数值轴
    _cs = _db.chart_series(ddf, {"ctype": "bar", "axis": "渠道",
                                 "values": [{"column": "销售额", "agg": "sum"}]})
    check("柱状按降序排列", _cs["x"] == ["线下", "线上"], _cs["x"])
    check("柱状系列值正确", _cs["series"][0]["values"] == [1000.0, 500.0], _cs["series"])
    _cs2 = _db.chart_series(ddf, {"ctype": "bar", "axis": "渠道", "sort": "asc",
                                  "values": [{"column": "销售额", "agg": "sum"}]})
    check("升序排序", _cs2["x"] == ["线上", "线下"], _cs2["x"])
    _cs3 = _db.chart_series(ddf, {"ctype": "bar", "axis": "城市", "top_n": 2,
                                  "values": [{"column": "销售额", "agg": "sum"}]})
    check("TopN 截断", len(_cs3["x"]) == 2, _cs3["x"])
    _cs4 = _db.chart_series(ddf, {"ctype": "bar", "axis": "城市", "legend": "状态",
                                  "values": [{"column": "销售额", "agg": "sum"}]})
    check("图例拆成多系列", len(_cs4["series"]) == 2, [s["name"] for s in _cs4["series"]])
    _cs5 = _db.chart_series(ddf, {"ctype": "pie", "axis": "城市",
                                  "values": [{"column": "销售额", "agg": "sum"},
                                             {"column": "数量", "agg": "sum"}]})
    check("饼图只取第一系列",
          len(_cs5["series"]) == 1 and _cs5["note"] == "pie_first_series", _cs5["note"])
    _cs6 = _db.chart_series(ddf, {"ctype": "scatter", "axis": "城市",
                                  "values": [{"column": "数量", "agg": "sum"}]})
    check("散点需数值轴", _cs6["error"] == "scatter_need_numeric", _cs6["error"])
    _cs6b = _db.chart_series(ddf, {"ctype": "scatter", "axis": "销售额",
                                   "values": [{"column": "数量", "agg": "sum"}]})
    check("散点数值轴可用", _cs6b["error"] == "" and len(_cs6b["series"]) == 1, _cs6b)
    _cs7 = _db.chart_series(ddf, {"ctype": "bar", "axis": "城市",
                                  "values": [{"column": "销售额", "agg": "sum"}],
                                  "filters": [{"column": "渠道", "values": ["线下"]}]})
    check("图表筛选生效", sum(sum(s["values"] or [0]) or 0 for s in _cs7["series"]) == 1000.0,
          _cs7["series"])

    # 布局清洗：脏数据不能带崩渲染
    _lay = _db.sanitize_layout({
        "tiles": [
            {"id": "a", "kind": "value", "gx": 2, "gy": 2, "gw": 8, "gh": 4,
             "spec": {"kind": "abs"}},
            {"id": "b", "kind": "hacker", "gx": 0, "gy": 0, "gw": 4, "gh": 3},
            {"id": "c", "kind": "chart", "gx": -99, "gy": 999, "gw": 1, "gh": 1},
        ],
        "show_grid": "yes",
    })
    check("未知组件类型被丢弃", [t["id"] for t in _lay["tiles"]] == ["a", "c"],
          [t["id"] for t in _lay["tiles"]])
    check("布局坐标被夹紧",
          _lay["tiles"][1]["gx"] >= 0 and _lay["tiles"][1]["gy"] <= _db.GRID_ROWS
          and _lay["tiles"][1]["gw"] >= _db.MIN_W, _lay["tiles"][1])
    check("show_grid 非布尔时取默认", _lay["show_grid"] is True, _lay["show_grid"])
    check("坏布局兜底为空画板",
          _db.sanitize_layout("oops") == {"tiles": [], "show_grid": True},
          _db.sanitize_layout("oops"))

    # make_tile 默认配置齐备
    for _k2 in _db.TILE_KINDS:
        _t = _db.make_tile(_k2)
        check(f"make_tile({_k2}) 结构完整",
              _t["kind"] == _k2 and _t["gw"] >= _db.MIN_W and _t["gh"] >= _db.MIN_H
              and isinstance(_t["spec"], dict) and _t["id"], _t)

    check("列选项区分数值与文本",
          {o["name"]: o["numeric"] for o in _db.column_options(ddf)}["销售额"] is True
          and {o["name"]: o["numeric"] for o in _db.column_options(ddf)}["城市"] is False)
    check("去重值不带 NaN",
          None not in _db.unique_values(ddf, "备注"), _db.unique_values(ddf, "备注"))

    # i18n：展示页文案必须中英齐全（含拼 key 的动态项）
    _dash_keys = [k for k in zh_keys if k.startswith(("dash.", "status.page_"))]
    check("展示页 i18n 键已配置", len(_dash_keys) >= 60, len(_dash_keys))
    check("展示页 i18n 中英一致",
          all(k in zh_keys and k in en_keys for k in _dash_keys))
    check("页面切换 i18n 键齐全",
          all(k in zh_keys and k in en_keys for k in
              ("titlebar.to_dashboard", "titlebar.to_data",
               "status.page_data", "status.page_dashboard")))

    # 接线守卫：切页不重建、数据处理页已无出图入口
    _dash_page = os.path.join(_PROJECT, "ui", "dashboard_page.py")
    check("展示页模块存在", os.path.isfile(_dash_page))
    _dp_src = open(_dash_page, encoding="utf-8").read() if os.path.isfile(_dash_page) else ""
    check("展示页用原生 tk.Frame 承载组件（CTkFrame 禁止 place 传尺寸）",
          "class DashboardTile(tk.Frame)" in _dp_src)
    check("展示页有拖拽/缩放/吸附",
          all(x in _dp_src for x in
              ("_drag_move", "_resize_move", "DB.clamp_grid")))
    check("App 切页只 lift 不销毁",
          all(x in app_src for x in ("_switch_page", "_apply_page", ".lift()")))
    check("App 持久化当前页", '"last_page"' in app_src or "'last_page'" in app_src)
    check("App 持久化画布布局", "dashboard_layout" in app_src)
    # 语言切换靠销毁三块容器重建。两页都挂在 host 下，销毁的必须是 host 本身，
    # 否则只销毁 _data_body 会把 _dash_body 留在界面上（切完语言出现两套 UI）。
    check("App 重建时销毁的是页面宿主容器", "self._body = host" in app_src)
    _dt_src = open(os.path.join(_PROJECT, "ui", "data_table.py"), encoding="utf-8").read()
    check("数据处理页已移除出图入口",
          "chart_btn" not in _dt_src and "on_chart" not in _dt_src)
    check("settings 有展示页默认键",
          '"last_page"' in _st and '"dashboard_layout"' in _st)

    # ---------- 11. 展示页导出 PPT ----------
    print("\n[11] 展示页导出 PPT（原生对象，不是一张大图）")
    import tempfile as _tf2
    import pptx_export as _px

    check("pptx 依赖可导入", _px.available(), "缺少 python-pptx，导出按钮会提示安装")
    check("导出文件名带 .pptx 后缀", _px.default_filename().endswith(".pptx"),
          _px.default_filename())

    _ok_e, _msg_e = _px.export_deck(
        os.path.join(_tf2.gettempdir(), "_ciodata_empty.pptx"), {"tiles": []}, ddf, "zh")
    check("空画布拒绝导出", _ok_e is False and _msg_e == "empty", _msg_e)

    if _px.available():
        _tdir = _tf2.mkdtemp(prefix="_ciodata_pptx_")
        try:
            _out = os.path.join(_tdir, "deck.pptx")
            _lay = {"tiles": [
                _db.make_tile(_db.TILE_VALUE, {"kind": "abs", "label": "总销售额",
                                               "column": "销售额", "agg": "sum"},
                              0, 0, 13, 4),
                _db.make_tile(_db.TILE_CHART, {"ctype": "bar", "axis": "渠道",
                                               "values": [{"column": "销售额", "agg": "sum"}]},
                              0, 4, 20, 9),
                _db.make_tile(_db.TILE_PIVOT, {"rows": ["城市"],
                                               "values": [{"column": "销售额", "agg": "sum"}]},
                              20, 4, 20, 15),
            ]}
            _ok, _msg = _px.export_deck(_out, _lay, ddf, "zh")
            check("导出成功并落盘", _ok and os.path.isfile(_out), _msg)

            from pptx import Presentation as _Prs
            _prs = _Prs(_out)
            check("导出只有一页", len(_prs.slides) == 1, len(_prs.slides))
            check("导出是 16:9",
                  abs(_prs.slide_width / _prs.slide_height - 16 / 9) < 0.01,
                  _prs.slide_width / _prs.slide_height)

            _shapes = list(_prs.slides[0].shapes)
            check("含原生图表对象",
                  any(getattr(s, "has_chart", False) for s in _shapes))
            check("含原生表格对象",
                  any(getattr(s, "has_table", False) for s in _shapes))
            check("含文本框（KPI）",
                  any(s.has_text_frame and s.text_frame.text.strip() for s in _shapes))
            # 关键：整页不能是「拍一张图贴上去」，所以不允许出现图片对象
            check("不含图片对象（不是截图）",
                  not any(str(s.shape_type) == "PICTURE" for s in _shapes),
                  [str(s.shape_type).split()[0] for s in _shapes])

            _W, _H = _prs.slide_width, _prs.slide_height
            _out_of_page = [s for s in _shapes if s.left is not None and (
                s.left < -1000 or s.top < -1000
                or s.left + s.width > _W + 1000 or s.top + s.height > _H + 1000)]
            check("所有形状都在页面内", not _out_of_page, len(_out_of_page))

            _ch = [s for s in _shapes if getattr(s, "has_chart", False)][0]
            check("图表带数据系列", len(_ch.chart.plots[0].series) >= 1,
                  len(_ch.chart.plots[0].series))

            _tb = [s for s in _shapes if getattr(s, "has_table", False)][0]
            check("表格含表头与数据行",
                  len(_tb.table.rows) >= 2 and len(_tb.table.columns) == 2,
                  (len(_tb.table.rows), len(_tb.table.columns)))

            # 超长透视表必须按可用高度截断，否则 PowerPoint 里会撑出卡片
            _big = pd.DataFrame({"城市": ["城市%03d" % i for i in range(200)],
                                 "销售额": [float(i) for i in range(200)]})
            _out2 = os.path.join(_tdir, "big.pptx")
            _px.export_deck(_out2, {"tiles": [
                _db.make_tile(_db.TILE_PIVOT, {"rows": ["城市"],
                                               "values": [{"column": "销售额", "agg": "sum"}]},
                              0, 0, 14, 9)]}, _big, "zh")
            _t2 = [s for s in _Prs(_out2).slides[0].shapes
                   if getattr(s, "has_table", False)][0].table
            check("超长透视表被截断", len(_t2.rows) < 200, len(_t2.rows))
            check("截断行有省略号提示", _t2.cell(len(_t2.rows) - 1, 0).text == "…",
                  _t2.cell(len(_t2.rows) - 1, 0).text)

            # 列太多（多度量 × 多列值）会被挤成竖排文字，必须按最小可读列宽裁列
            _wide = pd.DataFrame({
                "城市": ["上海", "北京", "广州"],
                "渠道": ["c1", "c2", "c3"],
                "销售额": [1.0, 2.0, 3.0],
                "利润": [0.1, 0.2, 0.3],
            })
            _out3 = os.path.join(_tdir, "wide.pptx")
            _px.export_deck(_out3, {"tiles": [
                _db.make_tile(_db.TILE_PIVOT, {
                    "rows": ["城市"], "cols": "渠道",
                    "values": [{"column": "销售额", "agg": "sum"},
                               {"column": "利润", "agg": "sum"}]},
                    0, 0, 24, 9)]}, _wide, "zh")
            _t3 = [s for s in _Prs(_out3).slides[0].shapes
                   if getattr(s, "has_table", False)][0].table
            check("列数在上限内时不裁列",
                  len(_t3.columns) == 7 and _t3.cell(0, 6).text != "…",
                  [ _t3.cell(0, c).text for c in range(len(_t3.columns))])
            _minw = min(c.width / 914400 for c in _t3.columns)
            check("每列宽度不低于可读下限", _minw >= 0.6, round(_minw, 2))

            # 5 个渠道 × 2 个度量 = 11 列，超过可读上限，必须裁
            _rows = []
            for ct in ("上海", "北京", "广州"):
                for ch in ("c1", "c2", "c3", "c4", "c5"):
                    _rows.append({"城市": ct, "渠道": ch,
                                  "销售额": 1.0, "利润": 0.1})
            _wide2 = pd.DataFrame(_rows)
            _out4 = os.path.join(_tdir, "wide2.pptx")
            _px.export_deck(_out4, {"tiles": [
                _db.make_tile(_db.TILE_PIVOT, {
                    "rows": ["城市"], "cols": "渠道",
                    "values": [{"column": "销售额", "agg": "sum"},
                               {"column": "利润", "agg": "sum"}]},
                    0, 0, 24, 9)]}, _wide2, "zh")
            _t4 = [s for s in _Prs(_out4).slides[0].shapes
                   if getattr(s, "has_table", False)][0].table
            check("列过多按可读列宽裁列", len(_t4.columns) <= 9, len(_t4.columns))
            check("裁列后末列表头为省略号",
                  _t4.cell(0, len(_t4.columns) - 1).text == "…",
                  [ _t4.cell(0, c).text for c in range(len(_t4.columns))])
        finally:
            try:
                import shutil as _sh
                _sh.rmtree(_tdir, ignore_errors=True)
            except Exception:
                pass

    check("导出 UI 入口与 i18n 齐全",
          all(k in zh_keys and k in en_keys for k in (
              "dash.export_pptx", "dash.export_dialog", "dash.export_working",
              "dash.export_done", "dash.export_empty", "dash.export_failed",
              "dash.export_need_dep", "dash.export_locked")))
    check("展示页有导出入口", "def _export_pptx" in _dp_src and "dash.export_pptx" in _dp_src)

    # ---------- 12. 卡片选中态（默认无边框） ----------
    print("\n[12] 展示页卡片选中态")
    check("卡片默认不带边框（highlightthickness=0）",
          "highlightthickness=0" in _dp_src)
    check("卡片有选中态开关", "def set_selected" in _dp_src)
    check("点画布空白取消选中",
          "def deselect_all" in _dp_src and "deselect_all()" in _dp_src)
    check("选中时露出拖动/缩放/删除三个提示",
          all(_t in _dp_src for _t in ('"✥"', '"◢"', '"✕"')), "缺少某个提示图标")
    check("选中提示文案 i18n 齐全",
          "dash.tile_hint" in zh_keys and "dash.tile_hint" in en_keys)
    check("子控件点击也能选中卡片",
          "_bind_select" in _dp_src and 'add="+"' in _dp_src)

    _px_src = open(os.path.join(_PROJECT, "pptx_export.py"), encoding="utf-8").read()
    check("导出卡片无边框（line.fill.background）",
          "shp.line.fill.background()" in _px_src and "shp.line.width" not in _px_src)

    if _px.available():
        _tdir2 = _tf2.mkdtemp(prefix="_ciodata_noborder_")
        try:
            _o2 = os.path.join(_tdir2, "noborder.pptx")
            _px.export_deck(_o2, {"tiles": [
                _db.make_tile(_db.TILE_VALUE, {"kind": "abs", "column": "销售额",
                                               "agg": "sum"}, 0, 0, 13, 4),
                _db.make_tile(_db.TILE_CHART, {"ctype": "bar", "axis": "渠道",
                                               "values": [{"column": "销售额",
                                                           "agg": "sum"}]},
                              0, 4, 20, 9),
            ]}, ddf, "zh")
            from pptx import Presentation as _Prs2
            from pptx.enum.shapes import MSO_SHAPE_TYPE as _ST2
            from pptx.enum.dml import MSO_FILL as _MF2
            _sh2 = list(_Prs2(_o2).slides[0].shapes)
            _cards2 = [s for s in _sh2 if s.shape_type == _ST2.AUTO_SHAPE]
            check("导出里确实有卡片底", len(_cards2) >= 2, len(_cards2))
            _bordered = []
            for _s in _cards2:
                try:
                    if _s.line.fill.type != _MF2.BACKGROUND:
                        _bordered.append(_s.name)
                except Exception:
                    _bordered.append(_s.name)
            check("导出的卡片底全部无边框", not _bordered, _bordered)
        finally:
            try:
                import shutil as _sh3
                _sh3.rmtree(_tdir2, ignore_errors=True)
            except Exception:
                pass

    # ---------- 13. 样式（标题位置/字体/字号）与配置窗口预览 ----------
    print("\n[13] 展示页样式与配置窗口预览")
    from ui import dash_chart as _dc
    import matplotlib as _mpl
    _mpl.use("Agg", force=True)
    from matplotlib.figure import Figure as _MFig
    from matplotlib.colors import to_rgba as _rgba

    _fake = {"x": ["a", "b", "c"],
             "series": [{"name": "s", "values": [1.0, 2.0, 3.0]}]}
    _f1 = _MFig(figsize=(4, 3))
    _a1 = _f1.add_subplot(111)
    _ok_draw = True
    try:
        _dc.draw_chart(_a1, _f1, _fake, {"ctype": "bar"}, {"lang": "zh"})
    except Exception as _e:
        _ok_draw = False
        _draw_err = str(_e)
    check("draw_chart 能画柱状图", _ok_draw, "" if _ok_draw else _draw_err)
    check("柱子带可点选标记（gid）",
          bool(_a1.patches) and all(p.get_gid() for p in _a1.patches),
          [p.get_gid() for p in _a1.patches])

    _f2 = _MFig(figsize=(4, 3))
    _a2 = _f2.add_subplot(111)
    _dc.draw_chart(_a2, _f2, _fake, {"ctype": "bar", "colors": {"i0": "#EF4444"}}, {})
    check("元素自定义色生效",
          _a2.patches[0].get_facecolor() == _rgba("#EF4444"),
          _a2.patches[0].get_facecolor())
    check("没指定的元素仍走默认色板",
          _a2.patches[1].get_facecolor() != _rgba("#EF4444"))

    # ---------- 13.1 默认配色（单系列逐元素、多系列按系列） ----------
    check("单系列默认逐元素异色",
          _dc.default_item_color(1, 0, 0) != _dc.default_item_color(1, 0, 1),
          [_dc.default_item_color(1, 0, j) for j in range(3)])
    check("多系列同系列内保持同色",
          _dc.default_item_color(2, 0, 0) == _dc.default_item_color(2, 0, 3))
    check("多系列不同系列异色",
          _dc.default_item_color(2, 0, 0) != _dc.default_item_color(2, 1, 0))
    check("用户元素色优先于默认色板",
          _dc.item_color({"colors": {"i1": "#123456"}}, 0, 1, 1) == "#123456",
          _dc.item_color({"colors": {"i1": "#123456"}}, 0, 1, 1))
    _bar_colors = {p.get_facecolor() for p in _a1.patches}
    check("单系列柱状图默认就画出多种颜色",
          len(_bar_colors) >= 3, len(_bar_colors))

    # ---------- 13.2 数值标注 ----------
    _ls0 = _dc.label_spec({})
    check("labels 缺省为显示、字号跟随图内文字",
          _ls0["show"] is True and _ls0["size"] == 0, _ls0)
    check("labels 字号缺省 = 图内字号 - 1",
          _dc.label_size({}) == max(6, _dc.body_size({}) - 1),
          (_dc.label_size({}), _dc.body_size({})))
    check("labels 显式字号生效",
          _dc.label_size({"labels": {"size": 16}}) == 16)
    check("labels 越界字号被夹回",
          _dc.label_size({"labels": {"size": 99}}) <= 28)
    check("标注缺省位置在正上方",
          _dc.label_offset({}, "l0.0") == (0.0, float(_dc.DEFAULT_LABEL_PAD)),
          _dc.label_offset({}, "l0.0"))
    check("拖动后的标注位置能读回",
          _dc.label_offset({"labels": {"offsets": {"l0.1": [12, -5]}}}, "l0.1")
          == (12.0, -5.0))
    check("默认阈值内每个元素都有数值标注",
          len(_a1.texts) == 3, len(_a1.texts))
    check("数值标注带可拖动标记（gid）",
          all(t.get_gid() for t in _a1.texts),
          [t.get_gid() for t in _a1.texts])
    check("拖动后的标注位置在重画后保持",
          _dc.label_offset({"labels": {"offsets": {"l0.0": [9, -4]}}}, "l0.0")
          == (9.0, -4.0))
    _f3 = _MFig(figsize=(4, 3))
    _a3 = _f3.add_subplot(111)
    _dc.draw_chart(_a3, _f3, {"x": ["c%d" % i for i in range(_dc.MAX_LABELS + 3)],
                              "series": [{"name": "s",
                                          "values": [float(i + 1) for i in range(_dc.MAX_LABELS + 3)]}]},
                   {"ctype": "bar"}, {})
    check("元素太多时不画标注（避免糊成一团）",
          len(_a3.texts) == 0, len(_a3.texts))
    _f4 = _MFig(figsize=(4, 3))
    _a4 = _f4.add_subplot(111)
    _dc.draw_chart(_a4, _f4, _fake, {"ctype": "bar", "labels": {"show": False}}, {})
    check("关掉显示后不画标注", len(_a4.texts) == 0, len(_a4.texts))

    # ---------- 13.2b 饼图的百分比也要能拖（不能走 autopct） ----------
    # autopct 生成的文字既没有 gid、位置也由 matplotlib 自己算，用户拖不动；
    # 饼图必须和柱/折线用同一套 annotate 标注。
    _pdata = {"x": ["A", "B", "C"],
              "series": [{"name": "s", "values": [50.0, 30.0, 20.0]}]}
    _f5 = _MFig(figsize=(4, 3))
    _a5 = _f5.add_subplot(111)
    _dc.draw_chart(_a5, _f5, _pdata, {"ctype": "pie"}, {})
    _pgids = [t.get_gid() for t in _a5.texts
              if str(t.get_gid() or "").startswith("l")]
    check("饼图百分比标注带可拖动标记（gid）",
          _pgids == ["l0.0", "l0.1", "l0.2"], _pgids)
    check("饼图百分比文本是百分数",
          all(t.get_text().endswith("%") for t in _a5.texts
              if str(t.get_gid() or "").startswith("l")),
          [t.get_text() for t in _a5.texts
           if str(t.get_gid() or "").startswith("l")])
    check("饼图标注默认不额外上移（居扇区中心）",
          _dc.label_default_pad({"ctype": "pie"}) == 0.0
          and _dc.label_offset({"ctype": "pie"}, "l0.0") == (0.0, 0.0),
          (_dc.label_default_pad({"ctype": "pie"}),
           _dc.label_offset({"ctype": "pie"}, "l0.0")))
    check("柱状图标注默认上移 6pt（与饼图区分）",
          _dc.label_default_pad({"ctype": "bar"}) == 6.0)
    _f6 = _MFig(figsize=(4, 3))
    _a6 = _f6.add_subplot(111)
    _dc.draw_chart(_a6, _f6, _pdata,
                   {"ctype": "pie", "labels": {"offsets": {"l0.1": [18, -9]}}}, {})
    _p1 = [t for t in _a6.texts if t.get_gid() == "l0.1"]
    check("饼图拖动后的位置能应用",
          bool(_p1) and tuple(_p1[0].get_position()) == (18.0, -9.0),
          _p1[0].get_position() if _p1 else "无 l0.1")
    _f7 = _MFig(figsize=(4, 3))
    _a7 = _f7.add_subplot(111)
    _dc.draw_chart(_a7, _f7, _pdata, {"ctype": "pie", "labels": {"show": False}}, {})
    check("饼图关掉显示后不画百分比",
          not [t for t in _a7.texts if str(t.get_gid() or "").startswith("l")],
          [t.get_text() for t in _a7.texts])

    # ---------- 13.2c 分类文字（饼图外圈名 / x 轴分类名）也能拖、能调字号 ----------
    _cgids = [t.get_gid() for t in _a5.texts
              if str(t.get_gid() or "").startswith("c")]
    check("饼图外圈分类名带可拖动标记（gid）",
          _cgids == ["c0.0", "c0.1", "c0.2"], _cgids)

    _f8 = _MFig(figsize=(4, 3))
    _a8 = _f8.add_subplot(111)
    _dc.draw_chart(_a8, _f8, _fake, {"ctype": "bar"}, {})
    _bgids = [t.get_gid() for t in _a8.get_xticklabels()]
    check("柱状图 x 轴分类名带可拖动标记（gid）",
          _bgids == ["c0", "c1", "c2"], _bgids)

    check("分类字号缺省跟随图内文字字号",
          _dc.cat_size({}) == _dc.body_size({}),
          (_dc.cat_size({}), _dc.body_size({})))
    check("分类字号显式取值生效并夹回范围",
          _dc.cat_size({"cats": {"size": 13}}) == 13
          and _dc.cat_size({"cats": {"size": 99}}) <= 28)
    check("分类文字缺省不偏移",
          _dc.cat_offset({}, "c0") == (0.0, 0.0)
          and _dc.cat_offset({"cats": {"offsets": {"c0": [12, -5]}}}, "c0")
          == (12.0, -5.0))

    check("分类名缺省显示、可整体隐藏（cats.show）",
          _dc.cat_spec({})["show"] is True
          and _dc.cat_spec({"cats": {"show": False}})["show"] is False)
    _f12 = _MFig(figsize=(4, 3))
    _a12 = _f12.add_subplot(111)
    _dc.draw_chart(_a12, _f12, _fake,
                   {"ctype": "bar", "cats": {"show": False}}, {})
    _txts12 = [str(t.get_text()) for t in _a12.get_xticklabels()]
    check("隐藏分类后柱状图 x 轴刻度全部为空",
          all(not s.strip() for s in _txts12), _txts12)
    _f13 = _MFig(figsize=(4, 3))
    _a13 = _f13.add_subplot(111)
    _dc.draw_chart(_a13, _f13,
                   {"x": ["a", "b"], "series": [{"name": "s", "values": [3.0, 1.0]}]},
                   {"ctype": "pie", "cats": {"show": False}}, {})
    _pie_txts = [str(t.get_text()) for t in _a13.texts]
    check("隐藏分类后饼图外圈不再出现分类名",
          "a" not in _pie_txts and "b" not in _pie_txts, _pie_txts)

    _f9 = _MFig(figsize=(4, 3))
    _a9 = _f9.add_subplot(111)
    _dc.draw_chart(_a9, _f9, _fake,
                   {"ctype": "bar", "cats": {"offsets": {"c1": [14, -6]}}}, {})
    _f10 = _MFig(figsize=(4, 3))
    _a10 = _f10.add_subplot(111)
    _dc.draw_chart(_a10, _f10, _fake, {"ctype": "bar"}, {})
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg as _Agg
        _Agg(_f9).draw()
        _Agg(_f10).draw()
        _b9 = _a9.get_xticklabels()[1].get_window_extent()
        _b10 = _a10.get_xticklabels()[1].get_window_extent()
        _ddx, _ddy = _b9.x0 - _b10.x0, _b9.y0 - _b10.y0
    except Exception:
        _Agg = None
        _ddx = _ddy = None
    check("分类文字的拖动偏移真的改变了位置",
          _ddx is not None and abs(_ddx - 19.4) < 2.5 and abs(_ddy + 8.3) < 2.5,
          (_ddx, _ddy))

    _ok_acc = False
    if _Agg is not None:
        try:
            _f11 = _MFig(figsize=(4, 3))
            _Agg(_f11)
            _a11 = _f11.add_subplot(111)
            _dc.draw_chart(_a11, _f11, _fake, {"ctype": "bar"}, {})
            _f11.canvas.draw()
            _t11 = _a11.get_xticklabels()[1]
            _base11 = _t11.get_transform()
            _x0 = _t11.get_window_extent().x0
            _dc.cat_apply(_t11, 10, 0, _base11)
            _f11.canvas.draw()
            _x1 = _t11.get_window_extent().x0
            _dc.cat_apply(_t11, 10, 0, _base11)   # 同样的偏移再叠一次
            _f11.canvas.draw()
            _x2 = _t11.get_window_extent().x0
            _ok_acc = abs(_x1 - _x2) < 0.6
        except Exception:
            _ok_acc = False
    check("连续拖动不会把偏移越叠越远", _ok_acc)

    _px_src2 = open(os.path.join(_PROJECT, "pptx_export.py"), encoding="utf-8").read()
    check("PPT 导出与界面用同一套默认色板",
          "default_item_color" in _px_src2 and "DEFAULT_PALETTE" in _px_src2)
    check("PPT 导出不再「没挑过色就留主题蓝」",
          "DC.default_item_color" in _px_src2)

    # ---------- 13.3 界面：标注控制条 / 拖动 / 小屏输入区 / 实时日志 ----------
    _dd_src2 = open(os.path.join(_PROJECT, "ui", "dashboard_dialogs.py"),
                    encoding="utf-8").read()
    check("配置窗口有标注控制条（显示/字号/复位）",
          all(k in _dd_src2 for k in ("_build_label_bar", "label_size_menu",
                                      "_reset_label_pos")))
    check("控制条能单独调分类文字字号",
          "cat_size_menu" in _dd_src2 and "_on_cat_size" in _dd_src2)
    check("分类文字也能被按住拖动（c… 前缀放行）",
          'startswith("c")' in _dd_src2 and "_cats_dict" in _dd_src2)
    check("复位会同时清掉分类文字的偏移",
          '_labels_dict().pop("offsets", None)' in _dd_src2
          and 'cats.pop("offsets", None)' in _dd_src2)
    check("控制条能整体开关分类名（显示分类）",
          "_on_cat_toggle" in _dd_src2 and "dash.label.show_cat" in _dd_src2)
    check("配置弹窗可拉伸/最大化，且不超出屏幕（小屏截断修复）",
          "self.resizable(True, True)" in _dd_src2
          and "min(h, sh - 100)" in _dd_src2)
    check("配置弹窗的配色/预览/按钮全部在滚动区内（滚动条管整个窗口）",
          "self.footer(self._body, padx=0)" in _dd_src2
          and "ctk.CTkFrame(self._body, fg_color=T.SURFACE" in _dd_src2
          and "CTkLabel(self._body" in _dd_src2)
    check("数值 / 透视表弹窗同样把按钮放进滚动区（同一类截断 bug）",
          _dd_src2.count("self.footer(body, padx=0)") == 2,
          _dd_src2.count("self.footer(body, padx=0)"))
    check("按钮条落在滚动区时不再叠加内边距（否则比内容多缩进 18px）",
          "def footer(self, parent, padx=18)" in _dd_src2)
    check("预览里可以拖动数值标注",
          all(k in _dd_src2 for k in ("_hit_label", "_on_preview_press",
                                      "_on_preview_motion", "_on_preview_release")))
    check("拖动位置写回 spec 的 labels.offsets",
          '"offsets"' in _dd_src2 and "motion_notify_event" in _dd_src2)

    _cp_src = open(os.path.join(_PROJECT, "ui", "chat_panel.py"), encoding="utf-8").read()
    check("小屏优先保住输入区（side=bottom 先入队）",
          'side="bottom"' in _cp_src)
    check("Tab 切换用 lift/lower（ScrollableFrame 不代理 tkraise）",
          ".lift()" in _cp_src and ".lower()" in _cp_src
          and ".tkraise(" not in _cp_src)
    check("分段按钮建好后默认选中当前 Tab",
          "self.set_tab(self.current_tab)" in _cp_src)

    _app_src = open(os.path.join(_PROJECT, "ui", "app.py"), encoding="utf-8").read()
    check("运行日志边跑边推（队列 + 主线程泵）",
          "_run_queue" in _app_src and "def _pump_runs" in _app_src)
    check("右栏片段区按窗口高度分配（不再顶穿对话区）",
          "_fit_right_col" in _app_src and "pack_propagate(False)" in _app_src)
    check("日志里能看到候选口径原文",
          "build_prompt_options" in _app_src and "log.step.opts" in _app_src)
    _rlv_src = open(os.path.join(_PROJECT, "ui", "run_log_view.py"),
                    encoding="utf-8").read()
    check("运行日志有运行中状态（log.running）",
          "log.running" in _rlv_src)
    check("运行日志卡片可展开收起（_open）",
          "self._open" in _rlv_src)
    check("RunLogView 最新在最下（与对话一致）",
          "reversed(" not in _rlv_src and "_scroll_bottom" in _rlv_src)

    _lab_keys = ("dash.label.show", "dash.label.show_cat", "dash.label.size",
                  "dash.label.auto", "dash.label.reset", "dash.label.hint",
                  "dash.label.cat")
    _miss2 = [k for k in _lab_keys if k not in zh_keys or k not in en_keys]
    check("标注相关文案 i18n 齐全", not _miss2, _miss2)
    _log_keys = ("log.step.opts", "log.meta", "log.running")
    _miss3 = [k for k in _log_keys if k not in zh_keys or k not in en_keys]
    check("运行日志新文案 i18n 齐全", not _miss3, _miss3)

    # ---------- 13.4 深色表格的白边（vista 主题不认底色） ----------
    from ui import theme as _th
    check("表格用 clam 主题（vista 不认 background 配置）",
          'theme_use()' in open(os.path.join(_PROJECT, "ui", "theme.py"),
                                encoding="utf-8").read()
          and hasattr(_th, "use_flat_ttk"))
    check("深色行底色是浅黑、不是纯黑",
          _th.TREE_ROW[1].lower() not in ("#000000", "#0d0d0d")
          and _th.TREE_ROW[1].startswith("#2"),
          _th.TREE_ROW[1])
    check("深色表格文字是白色",
          _th.TREE_TEXT[1].upper() == "#FFFFFF", _th.TREE_TEXT[1])
    check("表头/滚动条各有独立深色",
          all(isinstance(getattr(_th, k, None), tuple)
              for k in ("TREE_HEAD", "TREE_TROUGH", "TREE_THUMB")))
    _dt_src = open(os.path.join(_PROJECT, "ui", "data_table.py"),
                   encoding="utf-8").read()
    check("表格样式走统一的 apply_ttk（不再各自配 SURFACE）",
          "T.apply_ttk" in _dt_src and "fieldbackground=T.SURFACE" not in _dt_src)
    check("滚动条槽/滑块也上色（右边那条白边）",
          "troughcolor" in open(os.path.join(_PROJECT, "ui", "theme.py"),
                                encoding="utf-8").read())

    # ---------- 13.5 透明文字块（Toplevel + 色键，子控件做不到像素透明） ----------
    from ui.text_overlay import TextOverlay as _TO, key_color as _kc
    _ov_src = open(os.path.join(_PROJECT, "ui", "text_overlay.py"),
                   encoding="utf-8").read()
    _pg_src = open(os.path.join(_PROJECT, "ui", "dashboard_page.py"),
                   encoding="utf-8").read()
    _app_src = open(os.path.join(_PROJECT, "ui", "app.py"), encoding="utf-8").read()
    _dd2 = open(os.path.join(_PROJECT, "ui", "dashboard_dialogs.py"),
                encoding="utf-8").read()

    check("默认文字 spec 带 transparent，默认不透明",
          _db.default_text_spec().get("transparent") is False,
          _db.default_text_spec().get("transparent"))
    check("透明走窗口级色键（Tk 子控件没有像素透明）",
          "-transparentcolor" in _ov_src and "overrideredirect(True)" in _ov_src)
    check("叠加层是独立 Toplevel，不是画布子控件",
          "tk.Toplevel(root)" in _ov_src and _TO is not None)
    check("不用 X11 才有的空底色写法（Windows 会报 unknown color name）",
          'bg=""' not in _ov_src and 'bg=""' not in _pg_src)

    _tcol = _th.resolve(_th.TEXT)
    _kcol = _kc()

    def _cdelta(a, b):
        try:
            return sum(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16))
                       for i in (1, 3, 5))
        except Exception:
            return -1

    check("色键贴着文字色（差 1）——品红会给字边镶粉边",
          _kcol.startswith("#") and len(_kcol) == 7
          and _cdelta(_kcol, _tcol) == 1, (_kcol, _tcol))
    check("色键不等于文字色（撞了整块字会被挖空）",
          _kcol.upper() != str(_tcol).upper(), (_kcol, _tcol))
    check("deiconify 之后必须 lift（否则窗口在主窗口下面，截图会骗人）",
          "self.win.deiconify()" in _ov_src
          and _ov_src.index("self.win.deiconify()") < _ov_src.index("self.win.lift()"))
    check("切回前台 / 切页时可以强制重新置顶", "def sync(self, force=False)" in _ov_src
          and "elif force or moved:" in _ov_src)
    check("拖窗口 / 拉边框时叠加层即时跟随",
          "_on_root_configure" in _pg_src and '"_conf_bind"' in _pg_src)
    # 回归护栏：Windows 的 wm state 在最大化时是 zoomed，写成 != "normal"
    # 会让透明文字一最大化就整块消失（用户报过的 bug）
    check("最大化（state=zoomed）不能让叠加层收起",
          'str(root.state()) in ("iconic", "withdrawn")' in _ov_src
          and "iconic" in _ov_src and "withdrawn" in _ov_src)
    check("位置 / 尺寸一变就强制重画（分层窗口内容不跟着走）",
          "moved = geom != self._geom" in _ov_src
          and _ov_src.count("self._sig = None") >= 2)
    check("位置 / 尺寸一变就重新置顶", "elif force or moved:" in _ov_src)

    check("透明块的骨架在画布上不留像素（place_forget）",
          "def reposition" in _pg_src and "place_forget()" in _pg_src)
    check("几何只算一份（canvas_rect 供 place 与叠加层共用）",
          "def canvas_rect" in _pg_src and "x, y, w, h = self.canvas_rect()" in _pg_src)
    check("透明时不建 Label（否则又是实心矩形）",
          "self._text = None\n            self.page.sync_overlay()" in _pg_src)
    check("透明块的选中态交给叠加层画（实心手柄才点得中）",
          "self._selected = on\n        if self.is_transparent():" in _pg_src)
    check("叠加层拖动复用基类几何（只靠 x_root/y_root）",
          "tile._drag_start(event)" in _ov_src and "tile._resize_move(event)" in _ov_src)
    check("拖动 / 缩放 / 删除三个手柄都在叠加层上",
          all(x in _ov_src for x in ('"grip"', '"del"', '"rs"')))
    check("有模态弹窗时让位（叠加层不参与 grab）",
          "_blocked_by_grab" in _ov_src and "grab_current" in _ov_src)
    check("切页时手动收起（独立窗口不跟着 lift）",
          "def set_active" in _pg_src
          and 'set_active(self.page == "dashboard")' in _app_src)
    check("窗口移动 / 缩放用低频轮询兜底", "_ov_tick" in _pg_src
          and "self.after(delay, self._ov_tick)" in _pg_src)
    check("页面销毁时清掉叠加层与轮询",
          "self._overlay.destroy()" in _pg_src and "after_cancel" in _pg_src)
    check("主题换了要按新文字色重建窗口", "key != self._key" in _ov_src
          and "self.destroy()" in _ov_src)
    check("页面不可见时只跳过、不 hide（主题切换瞬间 ismapped 会闪 0）",
          "if not page.canvas.winfo_ismapped():" in _ov_src
          and "self.hide()\n                return" not in _ov_src.split(
              "winfo_ismapped", 1)[1][:120])

    _tb_src = _dd2.split("class TextConfigDialog", 1)[-1].split("def ask_text")[0]
    check("文字配置框有「底色透明」勾选框",
          "self.transp_box" in _tb_src and "dash.txt.transparent" in _tb_src)
    check("勾选框挤在字体/字号同一行（小屏不能被撑高）",
          'self.transp_box.pack(side="left"' in _tb_src)
    check("不勾时不往存档里塞无用键",
          'spec.pop("transparent", None)' in _tb_src)
    check("文字块提示文案提到透明",
          "dash.txt.transparent" in zh_keys and "dash.txt.transparent" in en_keys
          and "透明" in i18n._STRINGS["zh"]["dash.txt.tip"]
          and "Transparent" in i18n._STRINGS["en"]["dash.txt.tip"])

    _px_src2 = open(os.path.join(_PROJECT, "pptx_export.py"), encoding="utf-8").read()
    _at_src = _px_src2.split("def _add_text", 1)[-1].split("\ndef ", 1)[0]
    check("PPT 里的文字块本来就没有卡片底（和屏幕透明一致）",
          "_card(" not in _at_src and len(_at_src) > 200)

    # ---------- 13.6 文字块的最小尺寸（能缩到 2x2 = 4 格） ----------
    # 用户报过：文字块缩到最小还占 4x3，压住底下的图。文字块没有表头 / 坐标轴，
    # 下限该由组件类型决定，而不是一刀切。
    check("文字块最小 2x2（共 4 格）",
          _db.min_size(_db.TILE_TEXT) == (2, 2)
          and _db.MIN_TEXT_W * _db.MIN_TEXT_H == 4,
          _db.min_size(_db.TILE_TEXT))
    check("图表 / 透视表 / KPI 仍守 4x3（要有地方放坐标轴和表头）",
          all(_db.min_size(k) == (_db.MIN_W, _db.MIN_H)
              for k in (_db.TILE_CHART, _db.TILE_PIVOT, _db.TILE_VALUE)))
    check("文字块缩到 2x2 不会被夹回去",
          _db.clamp_grid(3, 3, 2, 2, *_db.min_size(_db.TILE_TEXT))[2:] == (2, 2),
          _db.clamp_grid(3, 3, 2, 2, *_db.min_size(_db.TILE_TEXT)))
    check("不传下限时仍按 4x3 夹（旧调用点行为不变）",
          _db.clamp_grid(3, 3, 1, 1)[2:] == (_db.MIN_W, _db.MIN_H)
          and _db.clamp_grid(3, 3, 2, 2)[2:] == (_db.MIN_W, _db.MIN_H))
    _lay_txt = _db.sanitize_layout({"tiles": [
        {"id": "t1", "kind": "text", "gx": 3, "gy": 3, "gw": 2, "gh": 2, "spec": {}},
        {"id": "c1", "kind": "chart", "gx": 0, "gy": 0, "gw": 2, "gh": 2, "spec": {}},
    ], "show_grid": True})
    check("存档读回不把 2x2 的文字块涨回 4x3",
          (_lay_txt["tiles"][0]["gw"], _lay_txt["tiles"][0]["gh"]) == (2, 2),
          (_lay_txt["tiles"][0]["gw"], _lay_txt["tiles"][0]["gh"]))
    check("同一个存档里图表照样被撑到 4x3",
          (_lay_txt["tiles"][1]["gw"], _lay_txt["tiles"][1]["gh"]) == (_db.MIN_W, _db.MIN_H),
          (_lay_txt["tiles"][1]["gw"], _lay_txt["tiles"][1]["gh"]))
    _mk = _db.make_tile(_db.TILE_TEXT, _db.default_text_spec(), 1, 1, 1, 1)
    check("make_tile 按类型取下限（新建也能是 2x2）",
          (_mk["gw"], _mk["gh"]) == (2, 2), (_mk["gw"], _mk["gh"]))
    check("缩放走类型下限（否则文字块还是卡在 4 格宽）",
          "_resize_move" in _pg_src
          and _pg_src.split("def _resize_move", 1)[1][:600].count("DB.min_size") == 1)
    check("拖动夹紧也走类型下限（贴右边时不被撑宽）",
          "_drag_move" in _pg_src
          and _pg_src.split("def _drag_move", 1)[1][:600].count("DB.min_size") == 1)
    check("换行宽度按卡片自身宽度算（用 body 实测宽度会读到 1 而放弃折行）",
          "w = self.winfo_width()" in _pg_src
          and "def _fit_wrap(self, retry=0)" in _pg_src)
    check("小框里叠加层按钮跟着缩（20px 方块会占满 2x2 的框还压住字）",
          "btn = max(12, min(BTN" in _ov_src and '"grip", btn)' in _ov_src)

    # ---------- 13.7 侧栏卡片图标（PNG 线条画，随主题换墨色） ----------
    import inspect as _inspect
    from ui.widgets import (icon_image as _icon_img, ICON_SIZE as _icon_size,
                           Card as _Card)
    _icon_dir = os.path.join(_PROJECT, "assets", "icons")
    _icon_names = ("ai_model", "snippets", "project", "data_source")
    check("四个图标各有浅 / 深两版墨色（深色主题下黑线看不见）",
          all(os.path.exists(os.path.join(_icon_dir, "%s_%s.png" % (n, s)))
              for n in _icon_names for s in ("light", "dark")))
    try:
        from PIL import Image as _PImg
        _sizes = {_PImg.open(os.path.join(_icon_dir, "%s_light.png" % n)).size
                  for n in _icon_names}
    except Exception:
        _sizes = set()
    check("图标存的是 2 倍图（512→18 的极端下采样会把细线糊成灰）",
          _sizes == {(_icon_size * 2, _icon_size * 2)}, _sizes)
    check("icon_image 能造出双色图，缺文件时返回 None 而不是抛异常",
          _icon_img(_icon_names[0]) is not None and _icon_img("") is None
          and _icon_img("no_such_icon") is None)
    check("Card 支持 icon 参数（没有图标的卡片行为不变）",
          "icon" in _inspect.signature(_Card.__init__).parameters)
    _sn_src = open(os.path.join(_PROJECT, "ui", "sql_snippets.py"),
                   encoding="utf-8").read()
    check("片段面板标题走同一套图标", 'icon_image("snippets")' in _sn_src)
    check("片段面板不再读写 settings（只随项目文件走）",
          "_settings" not in _sn_src and "sql_snippets\"," not in _sn_src
          and "settings.save" not in _sn_src)
    _app_src = open(os.path.join(_PROJECT, "ui", "app.py"),
                    encoding="utf-8").read()
    check("加载项目时从 meta 还原片段（_apply_project 里执行）",
          'set_slots(meta.get("sql_snippets") or [])' in _app_src)
    check("切语言重建界面后片段不丢（_rebuild_ui 先把槽位快照出来）",
          "_snips = self.snippets.get_slots()" in _app_src
          and "self.snippets.set_slots(_snips)" in _app_src)
    _set_src = open(os.path.join(_PROJECT, "settings.py"),
                    encoding="utf-8").read()
    check("settings 默认值里没有片段键",
          '"sql_snippets"' not in _set_src.split("_DEFAULTS")[1].split("}")[0])
    check("旧 settings 里的片段残留键会被清掉（迁移不报错、不占体积）",
          'self._data.pop("sql_snippets", None)' in _set_src
          and 'self._data.pop("sql_snippet_slots", None)' in _set_src)

    # ---------- 关窗前的「保存项目」提示 ----------
    _wdg_src = open(os.path.join(_PROJECT, "ui", "widgets.py"),
                    encoding="utf-8").read()
    check("关窗确认框有三个出口（保存 / 不保存 / 取消）",
          "def ask_save_on_exit" in _wdg_src
          and all(('done("%s")' % v) in _wdg_src for v in ("save", "discard"))
          and "lambda: done(None)" in _wdg_src)
    check("关窗确认框按钮文案走 i18n，不用系统语言",
          'i18n.t("common.save")' in _wdg_src
          and 'i18n.t("common.dont_save")' in _wdg_src
          and 'i18n.t("project.close_dirty_body")' in _wdg_src)
    check("主窗只在校验 dirty 后弹确认框",
          "if self._dirty:" in _app_src
          and "ask_save_on_exit(self)" in _app_src)
    check("取消 / 保存失败时窗口不关（返回前先 return）",
          "if choice is None:" in _app_src
          and "if choice == \"save\" and not self._save_project_sync():" in _app_src)
    check("关窗保存走同步路径，不排后台任务",
          "def _save_project_sync" in _app_src
          and "self.tasks.run" not in
          _app_src.split("def _save_project_sync")[1].split("def _on_close")[0])
    check("片段编辑会置脏，还原不会（set_slots 不发通知）",
          "self._changed()" in _sn_src
          and "self._changed()" not in
          _sn_src.split("def set_slots")[1].split("def _changed")[0])
    check("切片数量减少不算改动（get_slots 结果不变，别误报）",
          "self._changed()" not in
          _sn_src.split("def _dec_slots")[1].split("def _")[0])
    check("保存成功 / 加载项目后清掉脏标记",
          _app_src.count("self._dirty = False") >= 3)
    check("两条保存路径复用同一份 ctx（不会各算一套）",
          _app_src.count("self._project_ctx()") == 2)
    check("关窗提示的三条文案中英齐全",
          all(k in i18n._STRINGS["zh"] and k in i18n._STRINGS["en"] for k in
              ("project.close_dirty_title", "project.close_dirty_body",
               "project.close_dirty_hint", "common.save", "common.dont_save")))

    _sb_src = open(os.path.join(_PROJECT, "ui", "sidebar.py"),
                   encoding="utf-8").read()
    check("侧栏三张卡片都挂上了图标",
          all(('icon="%s"' % n) in _sb_src for n in
              ("project", "data_source", "ai_model")))
    check("标题文案里不再带 emoji（图标已由图片提供，不能重复）",
          all(not any(ch in i18n._STRINGS[lang][k] for ch in "💾📁🤖🧩")
              for k in ("sidebar.project", "sidebar.data_source",
                        "sidebar.ai_model", "snippets.title")
              for lang in ("zh", "en")))

    check("style_of 接受字符串字号",
          _db.style_of({"body_size": "13"})["body_size"] == 13)
    check("style_of 丢弃非法对齐",
          _db.style_of({"title_align": "middle"})["title_align"] == "left")
    check("style_of 越界字号被夹回",
          _db.style_of({"title_size": 999})["title_size"] <= 40)
    check("默认图表 spec 带样式字段",
          all(k in _db.default_chart_spec()
              for k in ("title_align", "title_font", "title_size",
                        "body_font", "body_size")))
    check("默认透视表 spec 带样式字段",
          all(k in _db.default_pivot_spec()
              for k in ("title_align", "title_size", "body_font", "body_size")))

    _dd_src = open(os.path.join(_PROJECT, "ui", "dashboard_dialogs.py"),
                   encoding="utf-8").read()
    check("配置窗口有真图表预览", "_draw_preview" in _dd_src and "_pv_ax" in _dd_src)
    check("预览随尺寸变化重画", 'bind("<Configure>"' in _dd_src)
    check("点图元素可选中并上色",
          "_on_preview_click" in _dd_src and "_apply_color" in _dd_src)
    check("有取色器与色板",
          "colorchooser" in _dd_src and "_SWATCHES" in _dd_src)
    check("样式区块可设标题位置/字体/字号",
          "_StyleBlock" in _dd_src and "dash.style.align" in _dd_src)
    _style_keys = ("dash.style.title", "dash.style.align", "dash.style.left",
                   "dash.style.center", "dash.style.right", "dash.style.title_font",
                   "dash.style.chart_body", "dash.style.pivot_body",
                   "dash.color.hint", "dash.color.sel_item", "dash.color.sel_series",
                   "dash.color.reset", "dash.color.apply", "dash.color.pick",
                   "dash.color.bad")
    _miss = [k for k in _style_keys if k not in zh_keys or k not in en_keys]
    check("样式与颜色文案 i18n 齐全", not _miss, _miss)

    if _px.available():
        _tdir3 = _tf2.mkdtemp(prefix="_ciodata_style_")
        try:
            _o3 = os.path.join(_tdir3, "style.pptx")
            _px.export_deck(_o3, {"tiles": [
                _db.make_tile(_db.TILE_CHART, {
                    "ctype": "bar", "axis": "渠道", "title_align": "right",
                    "title_size": 14, "body_size": 11,
                    "colors": {"i0": "#10B981"},
                    "values": [{"column": "销售额", "agg": "sum"}]}, 0, 0, 20, 9),
                _db.make_tile(_db.TILE_PIVOT, {
                    "rows": ["城市"], "_x": 1, "body_size": 12,
                    "values": [{"column": "销售额", "agg": "sum"}]}, 20, 0, 20, 9),
            ]}, ddf, "zh")
            from pptx import Presentation as _Prs3
            _sh3 = list(_Prs3(_o3).slides[0].shapes)
            _titles = [s for s in _sh3
                       if getattr(s, "has_text_frame", False) and s.text_frame.text.strip()]
            check("PPT 标题右对齐生效",
                  bool(_titles) and 'algn="r"' in _titles[0].text_frame._txBody.xml,
                  _titles[0].text_frame._txBody.xml[:120] if _titles else "无标题框")
            check("PPT 标题字号跟配置（14pt）",
                  bool(_titles) and _titles[0].text_frame.paragraphs[0].runs[0].font.size.pt == 14,
                  _titles[0].text_frame.paragraphs[0].runs[0].font.size
                  if _titles else "无")
            _tbl = [s for s in _sh3 if getattr(s, "has_table", False)]
            _cell_run = None
            if _tbl:
                _tb = _tbl[0].table
                _cell_run = _tb.cell(1, 0).text_frame.paragraphs[0].runs[0]
            check("PPT 表格字号跟配置（12pt）",
                  _cell_run is not None and _cell_run.font.size.pt == 12,
                  _cell_run.font.size if _cell_run is not None else "无表格")
            check("PPT 表格字体跟配置（未指定时用默认族）",
                  _cell_run is not None and bool(_cell_run.font.name),
                  _cell_run.font.name if _cell_run is not None else "无表格")
        finally:
            try:
                import shutil as _sh4
                _sh4.rmtree(_tdir3, ignore_errors=True)
            except Exception:
                pass

    # ---------- 14. 窗口图标 ----------
    print("\n[14] 窗口图标（去掉 customtkinter 自带 logo）")
    from ui import appicon as _icon
    check("项目 icon.ico 存在", bool(_icon.icon_path()), _icon.icon_path() or "缺失")
    check("图标接管已安装", _icon.install() is True)
    try:
        import customtkinter as _ctk
        _patched = getattr(_ctk.CTk._windows_set_titlebar_icon, "__name__", "")
        _patched_top = getattr(_ctk.CTkToplevel._windows_set_titlebar_icon, "__name__", "")
    except Exception as _e:
        _patched = _patched_top = f"import失败:{_e}"
    check("主窗口贴图标逻辑已被替换", _patched == "_patched", _patched)
    check("弹窗贴图标逻辑已被替换", _patched_top == "_patched", _patched_top)
    _app_src = open(os.path.join(_PROJECT, "ui", "app.py"), encoding="utf-8").read()
    check("启动时先装图标再建窗口",
          _app_src.index("appicon.install()") < _app_src.index("class App("))

    # ---------- 15. 文字块与组件默认命名 ----------
    print("\n[15] 文字块与组件默认命名")
    import dash_ai as _dai

    check("文字块是合法组件类型",
          _db.TILE_TEXT in _db.TILE_KINDS and _db.TILE_TEXT == "text")
    _tspec = _db.default_text_spec()
    check("文字块默认 spec 带内容/名称/样式",
          all(k in _tspec for k in ("text", "label", "body_size", "body_font")))
    check("文字块默认字号比图表大",
          _tspec["body_size"] > _db.default_chart_spec()["body_size"],
          (_tspec["body_size"], _db.default_chart_spec()["body_size"]))

    check("默认名按类型起（中文）", _db.default_label("chart", []) == "图表1",
          _db.default_label("chart", []))
    _taken = [_db.make_tile("chart", {"label": "图表1"}, 0, 0, 6, 4)]
    check("已有同名就跳号", _db.default_label("chart", _taken) == "图表2",
          _db.default_label("chart", _taken))
    check("不同组件各自编号",
          _db.default_label("pivot", _taken) == "表格1"
          and _db.default_label("text", _taken) == "文字1")
    check("英文默认名带空格", _db.default_label("chart", [], "en") == "Chart 1",
          _db.default_label("chart", [], "en"))
    check("名字写进 spec.label 就优先显示",
          _db.tile_title({"kind": "text",
                          "spec": {"label": "结论", "text": "x"}}) == "结论")
    check("没名字时文字块用首行兜底",
          _db.tile_title({"kind": "text",
                          "spec": {"text": "第一行\n第二行"}}) == "第一行")
    _san = _db.sanitize_layout({"tiles": [
        {"id": "t1", "kind": "text", "gx": 0, "gy": 0, "gw": 8, "gh": 3,
         "spec": {"text": "hi", "label": "文字1"}}]})
    check("文字块能存进布局并读回",
          len(_san["tiles"]) == 1 and _san["tiles"][0]["spec"]["text"] == "hi")

    # AI 事实摘录：只摘真实数字，不调模型也能断言
    _ct = _db.make_tile("chart", {"ctype": "bar", "axis": "城市", "label": "图表1",
                                  "values": [{"column": "销售额", "agg": "sum"}]},
                        0, 0, 20, 9)
    _facts = _dai.tile_facts(ddf, _ct, "zh")
    check("AI 事实带组件名与合计",
          "图表1" in _facts and "合计" in _facts, _facts[:80])
    _sys, _usr = _dai.build_prompt(_facts, "图表1", "zh")
    check("提示词把事实原样带上", _facts[:40] in _usr and "编造" in _sys)
    check("英文提示词也能构造",
          isinstance(_dai.build_prompt(_facts, "Chart 1", "en")[0], str))
    _vt = _db.make_tile("value", {"kind": "abs", "column": "销售额", "agg": "sum",
                                  "label": "数值1"}, 0, 0, 8, 4)
    check("数值卡事实含当前值", "1,500" in _dai.tile_facts(ddf, _vt, "zh"),
          _dai.tile_facts(ddf, _vt, "zh"))
    check("没有数据不会炸", _dai.tile_facts(None, _ct, "zh") == "")

    # AI 解读的"逻辑性"守门：清单要给结论、校验要抓矛盾、兜底要自洽
    _m2 = _dai.tile_model(ddf, _ct, "zh")
    _f2 = _dai.render_facts(_m2, "zh")
    check("事实模型含度量与降序排名",
          bool(_m2["metrics"]) and _m2["metrics"][0]["items"][0][0] == "上海",
          _m2["metrics"][0]["items"][:3] if _m2["metrics"] else "无")
    check("清单给出极值归属（不是裸数字）", "最高=上海" in _f2, _f2[-160:])
    check("清单标明聚合口径", "聚合方式=求和" in _f2)
    check("清单用精确值而非紧凑单位", "= 700" in _f2 and "= 400" in _f2)
    check("清单点明并列", "并列" in _f2)

    _bad = ("· 北京的平均销售额最高，达到400元。\n"
            "· 上海的销售额最高，达到700元。")
    _probs = _dai.check_text(_bad, _m2, _f2, "zh")
    _codes = {p[0] for p in _probs}
    check("校验抓出极值判错", "wrong_extreme" in _codes, _probs)
    check("校验抓出偷换聚合口径", "mean_instead_of_sum" in _codes, _probs)
    check("校验抓出无端添加单位", "invented_unit" in _codes, _probs)
    check("校验抓出极值主体错配（上海最高 400）",
          "wrong_subject" in {p[0] for p in _dai.check_text(
              "· 广州的平均销售额最高，700。", _m2, _f2, "zh")},
          _dai.check_text("· 广州的平均销售额最高，700。", _m2, _f2, "zh"))

    _good = ("· 上海的销售额最高，700，占合计 46.7%。\n"
             "· 北京与广州并列最低，各 400。")
    check("正确的解读能通过校验", not _dai.check_text(_good, _m2, _f2, "zh"),
          _dai.check_text(_good, _m2, _f2, "zh"))

    _fb = _dai.fallback_text(_m2, "zh")
    check("兜底摘要自洽（能过自己的校验）",
          not _dai.check_text(_fb, _m2, _f2, "zh"), _fb)
    check("兜底摘要带极值归属", "最高" in _fb and "上海" in _fb, _fb)

    class _FakeLLM:
        def __init__(self, outs):
            self.outs = list(outs)

        def chat(self, _s, _u, **_k):
            return self.outs.pop(0) if self.outs else ""

    _out = _dai.generate(_FakeLLM([_bad, _bad]), _f2, "图表1", "zh", model=_m2)
    check("模型两版都不合格时回落到数据摘要", _out == _fb, _out[:60])
    _out2 = _dai.generate(_FakeLLM([_bad, _good]), _f2, "图表1", "zh", model=_m2)
    check("第二次改对就用模型自己的话", _out2 == _good.strip(), _out2[:60])

    _pv2 = _db.pivot_frame(ddf, {"rows": ["城市"],
                                 "values": [{"column": "销售额", "agg": "sum"}]}, "zh")
    check("透视表返回原始数值矩阵（AI 比较大小靠它）",
          len(_pv2["raw"]) == len(_pv2["rows"])
          and _pv2["raw"][0][1] is not None, _pv2["raw"][:2])
    check("原始数值与显示文本同源",
          abs(_pv2["raw"][-1][1] - 1500.0) < 1e-6, _pv2["raw"][-1])

    # 界面接线
    check("展示页有文字块类", "class TextTile" in _dp_src)
    check("文字块不显示标题栏", "head.pack_forget" in _dp_src)
    check("文字块永远置顶",
          "def lift_text_tiles" in _dp_src and "lift_text_tiles()" in _dp_src)
    check("拖图表也会把文字重新提上来",
          "def _raise" in _dp_src and "TILE_TEXT" in _dp_src)
    check("表格滚动条默认收起（grid_remove + 溢出才显示）",
          "grid_remove()" in _dp_src and "def _fit_bars" in _dp_src)

    _dd_src = open(os.path.join(_PROJECT, "ui", "dashboard_dialogs.py"),
                   encoding="utf-8").read()
    check("文字弹窗入口存在",
          "class TextConfigDialog" in _dd_src and "def ask_text" in _dd_src)
    check("弹窗有 AI 生成按钮与「基于：」下拉",
          "dash.txt.ai_gen" in _dd_src and "dash.txt.based_on" in _dd_src)
    _txt_body = _dd_src.split("class TextConfigDialog", 1)[-1].split("def ask_text")[0]
    check("AI 结果异步回填，弹窗不阻塞", "_ai_done" in _txt_body
          and "wait_window" not in _txt_body)

    _txt_keys = ("dash.insert_text", "dash.txt.dialog", "dash.txt.edit",
                 "dash.txt.content", "dash.txt.ai_gen", "dash.txt.based_on",
                 "dash.txt.none", "dash.txt.need_target", "dash.txt.generating",
                 "dash.txt.ai_done", "dash.txt.ai_failed", "dash.txt.empty",
                 "dash.txt.font", "dash.txt.size", "dash.txt.tip", "task.ai_text")
    _miss = [k for k in _txt_keys if k not in zh_keys or k not in en_keys]
    check("文字块文案 i18n 齐全", not _miss, _miss)

    _app_src = open(os.path.join(_PROJECT, "ui", "app.py"), encoding="utf-8").read()
    check("App 把 AI 出口注入展示页",
          "on_ai=self._dash_ai_text" in _app_src and "def _dash_ai_text" in _app_src)
    check("AI 生成走后台任务槽",
          "tasks.run(" in _app_src.split("def _dash_ai_text", 1)[-1][:1200])

    _px_src = open(os.path.join(_PROJECT, "pptx_export.py"), encoding="utf-8").read()
    check("导出支持文字块", "def _add_text" in _px_src and "TILE_TEXT" in _px_src)
    check("导出时文字块最后画（图层顺序）", "_place(tile)" in _px_src)

    if _px.available():
        _tdir4 = tempfile.mkdtemp(prefix="_ciodata_text_")
        try:
            _o4 = os.path.join(_tdir4, "text.pptx")
            _lay = {"tiles": [
                _db.make_tile(_db.TILE_TEXT, {"text": "结论：销售额 1500",
                                              "label": "文字1", "body_size": 16},
                              0, 0, 40, 6),
                _db.make_tile(_db.TILE_CHART, {"ctype": "bar", "axis": "城市",
                                               "values": [{"column": "销售额",
                                                           "agg": "sum"}]},
                              0, 6, 20, 10),
            ]}
            _ok4, _m4 = _px.export_deck(_o4, _lay, ddf, "zh")
            check("含文字块的看板能导出", _ok4, _m4)
            from pptx import Presentation as _Prs4
            from pptx.enum.shapes import MSO_SHAPE_TYPE as _ST4
            _sh4 = list(_Prs4(_o4).slides[0].shapes)
            _tb4 = [s for s in _sh4 if s.shape_type == _ST4.TEXT_BOX
                    and "结论" in s.text_frame.text]
            check("文字块导出为文本框", bool(_tb4),
                  [str(s.shape_type) for s in _sh4])
            check("文字块字号跟配置（16pt）",
                  bool(_tb4)
                  and _tb4[0].text_frame.paragraphs[0].runs[0].font.size.pt == 16)
            check("文字块排在图表之后（压在最上层）",
                  bool(_tb4) and _tb4[0] is _sh4[-1], _sh4[-1].name)
            check("文字块没有铺卡片底（不挡下面的图）",
                  len([s for s in _sh4 if s.shape_type == _ST4.AUTO_SHAPE]) == 1,
                  len([s for s in _sh4 if s.shape_type == _ST4.AUTO_SHAPE]))
        finally:
            try:
                import shutil as _sh5
                _sh5.rmtree(_tdir4, ignore_errors=True)
            except Exception:
                pass

    # ---------- 16. 项目存档 ----------
    print("\n[16] 项目存档（.cioproj 打包 / 还原）")
    import project as _pj
    import zipfile as _zf
    import shutil as _sh6

    _pdir = tempfile.mkdtemp(prefix="_ciodata_proj_")
    try:
        _pdf = pd.DataFrame({
            "城市": ["上海", "北京", "广州"],
            "销售额": [700, 400, 600],
            "单价": [12.5, None, 3.25],
            "日期": pd.to_datetime(["2026-01-01", "2026-02-02", "2026-03-03"]),
        })
        _lay = _db.sanitize_layout({"tiles": [
            _db.make_tile(_db.TILE_CHART,
                          {"ctype": "bar", "axis": "城市",
                           "values": [{"column": "销售额", "agg": "sum"}],
                           "label": "图表1"}, 0, 0, 20, 9)]})
        _ctx = _pj.collect(
            _pdf,
            source={"kind": "file", "path": "/nowhere/x.xlsx", "sheet": None,
                    "limit": 0, "name": "x.xlsx"},
            source_name="x.xlsx", sql="SELECT * FROM df",
            result_sql="SELECT 城市, 销售额 FROM df WHERE 销售额 > 500",
            visible_columns=["城市", "销售额"], page=3, page_size=50,
            layout=_lay, language="zh", theme="dark",
            semantic_name="demo", page_name="dashboard",
            sql_snippets=[{"name": "月销", "sql": "SELECT 城市 FROM df"}])
        _pp = os.path.join(_pdir, "demo.cioproj")
        check("能保存项目文件", _pj.save(_pp, _ctx) is True and os.path.getsize(_pp) > 0)
        check("项目是标准 zip（能解压查看）", _zf.is_zipfile(_pp))
        with _zf.ZipFile(_pp) as _z:
            _names = set(_z.namelist())
        check("包内 meta/布局/数据 三件齐全",
              {_pj._META, _pj._LAYOUT, _pj._DATA} <= _names, _names)
        check("保存后不留临时文件",
              not [f for f in os.listdir(_pdir) if f.endswith(".tmp")],
              os.listdir(_pdir))

        _got = _pj.load(_pp)
        _m2, _d2 = _got["meta"], _got["df"]
        check("行数与列名原样回来",
              len(_d2) == 3 and list(_d2.columns) == list(_pdf.columns),
              list(_d2.columns))
        check("整数列还原成整数（没变浮点）",
              str(_d2["销售额"].dtype) == "int64", dict(_d2.dtypes.astype(str)))
        check("浮点列保留缺失值", int(_d2["单价"].isna().sum()) == 1)
        check("日期列还原成时间类型", str(_d2["日期"].dtype).startswith("datetime64"),
              str(_d2["日期"].dtype))
        check("文本列内容不变", list(_d2["城市"]) == ["上海", "北京", "广州"])
        check("数值精确（不是被四舍五入）",
              list(_d2["销售额"]) == [700, 400, 600] and _d2["单价"][0] == 12.5)
        check("展示页布局跟着项目走",
              len(_got["layout"].get("tiles", [])) == 1
              and _got["layout"]["tiles"][0]["spec"]["label"] == "图表1")
        check("SQL / 勾选列 / 页码都在",
              _m2["sql"] == "SELECT * FROM df"
              and _m2["visible_columns"] == ["城市", "销售额"]
              and _m2["page"] == 3 and _m2["page_size"] == 50)
        check("数据源引用也存了（重启能接上）",
              (_m2["source"] or {}).get("path") == "/nowhere/x.xlsx")
        check("记住停在哪个页面", _m2["page_name"] == "dashboard")
        check("SQL 片段存储跟着项目走",
              _m2.get("sql_snippets") == [{"name": "月销", "sql": "SELECT 城市 FROM df"}],
              _m2.get("sql_snippets"))
        check("片段清洗丢弃坏数据（非 dict / 超长 / 非 list）",
              _pj._snippets([{"name": "a", "sql": "x"}, "bad", 3]) ==
              [{"name": "a", "sql": "x"}]
              and _pj._snippets(None) is None
              and _pj._snippets("nope") is None)
        check("一行摘要可读", "3 行" in _pj.describe(_m2), _pj.describe(_m2))
        check("默认文件名带扩展名",
              _pj.suggest_name("销售数据.xlsx", "") == "销售数据.cioproj",
              _pj.suggest_name("销售数据.xlsx", ""))
        check("默认文件名滤掉非法字符",
              _pj.suggest_name("a/b:c", "") == "abc.cioproj",
              _pj.suggest_name("a/b:c", ""))

        # 结果表不存，靠上次那条 SQL 在还原出的数据上重跑 —— 视图才不会和数据对不上
        _res2, _err2 = execute_sql(_d2, _m2["result_sql"])
        check("项目里的 SQL 能在还原数据上重跑",
              not _err2 and _res2 is not None and len(_res2) == 2, _err2)

        # 坏文件必须给明确原因，绝不半途而废
        _bad = os.path.join(_pdir, "bad.cioproj")
        with open(_bad, "wb") as _f:
            _f.write(b"not a zip at all")
        for _f2, _code in ((_bad, "bad_file"),
                           (os.path.join(_pdir, "nope.cioproj"), "not_found")):
            try:
                _pj.load(_f2)
                check("坏文件报 %s" % _code, False, "没有报错")
            except _pj.ProjectError as _e:
                check("坏文件报 %s" % _code, _e.code == _code, _e.code)
        _half = os.path.join(_pdir, "half.cioproj")
        with _zf.ZipFile(_half, "w") as _z:
            _z.writestr(_pj._META, json.dumps({"magic": _pj.MAGIC, "v": 1}))
        try:
            _pj.load(_half)
            check("缺数据的项目报 bad_data", False, "没有报错")
        except _pj.ProjectError as _e:
            check("缺数据的项目报 bad_data", _e.code == "bad_data", _e.code)
        _new = os.path.join(_pdir, "new.cioproj")
        with _zf.ZipFile(_new, "w") as _z:
            _z.writestr(_pj._META, json.dumps({"magic": _pj.MAGIC, "v": 99}))
        try:
            _pj.load(_new)
            check("更高版本要拦住", False, "没有报错")
        except _pj.ProjectError as _e:
            check("更高版本要拦住", _e.code == "newer", _e.code)
        try:
            _pj.save(os.path.join(_pdir, "x.cioproj"), {"df": None})
            check("没有数据不给存", False, "没有报错")
        except _pj.ProjectError as _e:
            check("没有数据不给存", _e.code == "need_data", _e.code)

        # 真实规模：2 万行中文列，往返不能丢行、不能串列
        _big = pd.DataFrame({"编号": range(20000),
                             "名称": ["城市%d" % i for i in range(20000)],
                             "金额": [i * 1.5 for i in range(20000)]})
        _bp = os.path.join(_pdir, "big.cioproj")
        _pj.save(_bp, _pj.collect(_big, source_name="big"))
        _bg = _pj.load(_bp)["df"]
        check("2 万行中文数据往返无损",
              len(_bg) == 20000 and list(_bg["金额"][:3]) == [0.0, 1.5, 3.0]
              and _bg["名称"][0] == "城市0" and str(_bg["编号"].dtype) == "int64",
              (len(_bg), list(_bg["金额"][:3])))
    finally:
        _sh6.rmtree(_pdir, ignore_errors=True)

    # 侧栏入口与接线（源码级断言；界面行为交给 Tk 冒烟）
    _sb_src = open(os.path.join(_PROJECT, "ui", "sidebar.py"), encoding="utf-8").read()
    check("侧栏有「项目」卡片",
          '"sidebar.project"' in _sb_src and "def _build_project" in _sb_src)
    check("项目卡片排在数据源上面",
          0 <= _sb_src.find("self._build_project(scroll)")
          < _sb_src.find("self._build_data_source(scroll)"))
    check("两个按钮都接出去了",
          "on_project_save" in _sb_src and "on_project_load" in _sb_src)

    _app2 = open(os.path.join(_PROJECT, "ui", "app.py"), encoding="utf-8").read()
    check("App 注入项目回调",
          '"on_project_save": self._project_save' in _app2
          and '"on_project_load": self._project_load' in _app2)
    check("另存为弹系统保存框",
          "asksaveasfilename" in _app2.split("def _project_save")[1][:1200])
    check("加载弹系统打开框",
          "askopenfilename" in _app2.split("def _project_load")[1][:1200])
    check("存/取都走后台任务槽",
          _app2.count("task.project_save") >= 1
          and _app2.count("task.project_load") >= 1)
    check("加载后恢复展示页布局",
          "load_layout(layout)" in _app2.split("def _apply_project")[1][:2000])

    _pk = ("sidebar.project", "project.save_as", "project.load", "project.none",
           "project.saved", "project.loaded", "project.loaded_partial",
           "project.save_failed", "project.load_failed", "project.not_found",
           "project.bad_file", "project.bad_data", "project.newer",
           "project.empty", "project.need_data", "project.save_title",
           "project.load_title", "project.filetype",
           "task.project_save", "task.project_load")
    _pmiss = [k for k in _pk if k not in zh_keys or k not in en_keys]
    check("项目相关文案 i18n 齐全", not _pmiss, _pmiss)
    _codes = ("need_data", "save_failed", "bad_file", "bad_data", "not_found",
              "newer", "empty")
    check("ProjectError 的 code 都有对应文案",
          not [c for c in _codes if ("project." + c) not in zh_keys],
          [c for c in _codes if ("project." + c) not in zh_keys])

    # ---------- 17. AI 事实对齐（交叉表 / 多度量）与 value_map 语义 ----------
    print("\n[17] AI 事实对齐与 value_map 语义")
    _dx = pd.DataFrame({
        "城市": ["上海", "上海", "北京", "北京", "广州", "广州"],
        "渠道": ["线上", "线下", "线上", "线下", "线上", "线下"],
        "销售额": [700.0, 300.0, 400.0, 100.0, 600.0, 50.0],
        "成本": [500.0, 200.0, 250.0, 80.0, 400.0, 30.0],
    })
    _pspec = {"rows": ["城市"], "cols": ["渠道"],
              "values": [{"column": "销售额", "agg": "sum"},
                         {"column": "成本", "agg": "sum"}],
              "show_totals": True}
    _pf = _db.pivot_frame(_dx, _pspec, "zh")
    check("交叉表返回数值列元数据",
          len(_pf.get("raw_columns") or []) == len(_pf["columns"]) - 1,
          _pf.get("raw_columns"))

    # 每个单元格都要和手工账对得上：旧代码按 values 顺序硬对齐，交叉表会串列
    _man = {}
    for _c, _ch, _v, _k in (
            _dx.groupby(["城市", "渠道"])[["销售额", "成本"]].sum()
            .reset_index().itertuples(index=False, name=None)):
        _man[(_c, _ch)] = (_v, _k)
    _mis = []
    for _row, _rawrow in zip(_pf["rows"], _pf["raw"]):
        for _j, _m in enumerate(_pf["raw_columns"]):
            _want = _man.get((_row[0], _m["category"]), (None, None))
            _w = _want[0] if _m["column"] == "销售额" else _want[1]
            if _rawrow[1 + _j] != _w:
                _mis.append((_row[0], _m["category"], _m["column"],
                             _rawrow[1 + _j], _w))
    check("交叉表 raw 与度量一一对应（不串列）", not _mis, _mis)

    _pm = _dai.tile_model(_dx, _db.make_tile("pivot", _pspec, 0, 0, 20, 10), "zh")
    _pnames = [m["name"] for m in _pm["metrics"]]
    check("交叉表按度量分组（两个度量各一条）",
          sorted(_pnames) == ["成本", "销售额"], _pnames)
    _money = next(m for m in _pm["metrics"] if m["name"] == "销售额")
    check("交叉表每个度量取到自己的值",
          dict(_money["items"]).get("上海 / 线上") == 700.0, _money["items"][:3])
    check("交叉表保留全部列值（不只第一个）",
          len(_money["items"]) == 6, len(_money["items"]))
    _pfacts = _dai.render_facts(_pm, "zh")
    check("交叉表清单保留口径与单位提示",
          "聚合方式=求和" in _pfacts and "单位" in _pfacts)

    # 图例 × 多度量：系列自带 column/agg，不能靠序号去对 spec.values
    _cspec = {"ctype": "bar", "axis": "城市", "legend": "渠道", "label": "图表1",
              "values": [{"column": "销售额", "agg": "sum"},
                         {"column": "成本", "agg": "sum"}]}
    _cs = _db.chart_series(_dx, _cspec, "zh")
    check("图例展开后每个系列都带度量元数据",
          bool(_cs["series"]) and all(s.get("column") for s in _cs["series"]),
          [(s["name"], s.get("column")) for s in _cs["series"]])
    _cm = _dai.tile_model(_dx, _db.make_tile("chart", _cspec, 0, 0, 20, 9), "zh")
    _cmap = {m["name"]: dict(m["items"]) for m in _cm["metrics"]}
    check("图例系列不把成本算到销售额名下",
          _cmap.get("线上 · 销售额", {}).get("上海") == 700.0
          and _cmap.get("线上 · 成本", {}).get("上海") == 500.0, _cmap)
    _cfacts = _dai.render_facts(_cm, "zh")
    check("多度量清单不超长、尾部提示不被截断",
          len(_cfacts) <= _dai.MAX_FACTS_CHARS and "[注意" in _cfacts, len(_cfacts))

    # 没有行字段：唯一那行就是合计，不能当成「名为 TOTAL 的分类」，更不能崩
    _fspec = {"rows": [], "values": [{"column": "销售额", "agg": "sum"}],
              "show_totals": True}
    _fm = _dai.tile_model(_dx, _db.make_tile("pivot", _fspec, 0, 0, 10, 5), "zh")
    _ffacts = _dai.render_facts(_fm, "zh")
    check("无行字段时识别为合计而不是分类",
          "[合计" in _ffacts and "唯一分类" not in _ffacts,
          _ffacts.replace("\n", " | "))
    check("空分类不会让渲染崩掉（只有合计行）",
          "合计" in _dai.render_facts(
              {"ok": True, "label": "x", "kind": "透视表",
               "metrics": [{"name": "销售额", "agg": "sum", "items": [],
                            "total": 100.0, "head": ""}]}, "zh"))

    # value_map 在 != / IN / NOT IN 下的语义（片段自身带比较符，不能照抄）
    import semantic_layer as _sl3
    from sql_engine import validate_readonly_query as _rov

    _ymap = ("meta:\n  name: t\n  table: df\n"
             "metrics:\n  m:\n    name: M\n    condition: \"1=1\"\n"
             "dimensions:\n  wave:\n    name: W\n    column: wave\n"
             "    enum_values: [\"Wave1\", \"Wave2\", \"Wave3\"]\n"
             "    value_map:\n"
             "      Wave1: \"wave LIKE 'Wave1%'\"\n"
             "      Wave2: \"wave LIKE 'Wave2%'\"\n"
             "time_presets:\n  all:\n    name: All\n    sql: \"\"\n")
    _fd9, _p9 = tempfile.mkstemp(suffix=".yaml")
    try:
        os.write(_fd9, _ymap.encode("utf-8"))
        os.close(_fd9)
        _lay3 = _sl3.load_file(_p9)

        def _c3(op, val):
            _ok3, _it3 = _lay3.validate(json.dumps(
                {"metric": "m",
                 "filters": [{"dimension": "wave", "op": op, "value": val}]},
                ensure_ascii=False))
            return _lay3.compile(_it3) if _ok3 else ""

        _eq3 = _c3("=", "Wave1")
        _ne3 = _c3("!=", "Wave1")
        _in3 = _c3("IN", ["Wave1", "Wave3"])
        _nin3 = _c3("NOT IN", ["Wave1", "Wave2"])
        check("value_map 等值仍展开为片段", "wave LIKE 'Wave1%'" in _eq3, _eq3)
        check("value_map 用于 != 时整体取反",
              "NOT (wave LIKE 'Wave1%')" in _ne3 and "wave != 'Wave1'" not in _ne3,
              _ne3)
        check("value_map 用于 IN 时 OR 展开、未映射值仍精确匹配",
              " OR " in _in3 and "wave IN ('Wave3')" in _in3, _in3)
        check("value_map 用于 NOT IN 时整体取反",
              "NOT (" in _nin3 and "wave NOT IN" not in _nin3, _nin3)
        check("映射展开后的 SQL 仍通过只读校验",
              all(_rov(x)[0] for x in (_eq3, _ne3, _in3, _nin3) if x))
    finally:
        if os.path.exists(_p9):
            os.remove(_p9)

    # 映射 key 必须在枚举白名单里，否则 LLM 永远填不到它（静默失效）
    _ybad = _ymap.replace('      Wave2: "wave LIKE \'Wave2%\'"',
                          '      Wave9: "wave LIKE \'Wave9%\'"')
    _fd10, _p10 = tempfile.mkstemp(suffix=".yaml")
    try:
        os.write(_fd10, _ybad.encode("utf-8"))
        os.close(_fd10)
        try:
            _sl3.load_file(_p10)
            check("value_map 的 key 必须在 enum_values 里", False, "没有报错")
        except _sl3.SemanticError as _e10:
            check("value_map 的 key 必须在 enum_values 里",
                  "enum_values" in str(_e10), _e10)
    finally:
        if os.path.exists(_p10):
            os.remove(_p10)

    _yno = ("meta:\n  name: t\n  table: df\n"
            "metrics:\n  m:\n    name: M\n    condition: \"1=1\"\n"
            "dimensions:\n  wave:\n    name: W\n    column: wave\n"
            "    value_map:\n      Wave1: \"wave LIKE 'Wave1%'\"\n"
            "time_presets:\n  all:\n    name: All\n    sql: \"\"\n")
    _fd11, _p11 = tempfile.mkstemp(suffix=".yaml")
    try:
        os.write(_fd11, _yno.encode("utf-8"))
        os.close(_fd11)
        try:
            _sl3.load_file(_p11)
            check("没有 enum_values 时 value_map 不被误拦", True)
        except _sl3.SemanticError as _e11:
            check("没有 enum_values 时 value_map 不被误拦", False, _e11)
    finally:
        if os.path.exists(_p11):
            os.remove(_p11)

    # 复杂组件正文会超预算：[注意] 行是硬约束，不能被截断掉
    _bigdf = pd.DataFrame({
        "城市": ["城%d" % (i % 7) for i in range(200)],
        "渠道": ["渠%d" % (i % 3) for i in range(200)],
        "额": [float(i) for i in range(200)],
        "本": [float(i) * 0.5 for i in range(200)],
    })
    _bspec = {"ctype": "bar", "axis": "城市", "legend": "渠道", "label": "图表9",
              "values": [{"column": "额", "agg": "sum"},
                         {"column": "本", "agg": "sum"}]}
    _bfacts = _dai.tile_facts(_bigdf, _db.make_tile("chart", _bspec, 0, 0, 20, 9), "zh")
    check("正文超预算时仍保留注意行（护栏不能被截掉）", "[注意" in _bfacts, len(_bfacts))
    check("截断会明说已省略（不让模型当全量）",
          "省略" in _bfacts or "过长" in _bfacts, _bfacts[-100:])
    check("截断后总长仍受控",
          len(_bfacts) <= _dai.MAX_FACTS_CHARS + 240, len(_bfacts))

    # ---------- 18. 计算列 + 语义层 expression 派生指标 ----------
    print("\n[18] 计算列（字母代号公式 / SQL 物化）+ expression 派生指标")
    import calc_columns as _cc
    import semantic_layer as _sl4

    check("字母代号：0→A, 25→Z, 26→AA, 701→ZZ",
          _cc.letter_for_index(0) == "A" and _cc.letter_for_index(25) == "Z"
          and _cc.letter_for_index(26) == "AA" and _cc.letter_for_index(701) == "ZZ",
          _cc.letter_for_index(701))

    _cdf = pd.DataFrame({"城市": ["京", "沪", "穗"], "额": [10.0, 20.0, 30.0],
                         "本": [1.0, 2.0, 3.0]})
    _lm = _cc.letters_for_columns(_cdf.columns)
    check("letters_for_columns 按位置生成", _lm == {"城市": "A", "额": "B", "本": "C"},
          _lm)

    for _bad, _why in [
        ("A +", "悬空运算符"),
        ("(A + B", "括号不匹配"),
        ("A + B)", "括号不匹配"),
        ("A; DROP TABLE df", "分号"),
        ("A = B", "比较符"),
        ("A < B", "比较符"),
        ("FOO(A)", "未知函数"),
        ("SUM(A", "括号不匹配"),
        ("1.2.3 + A", "非法小数点"),
        ("A.B + 1", "标识符带点"),
        ("A || 'x'", "非法字符 |"),
        ("A + 'b", "未闭合字符串"),
        ("123", "纯数字无列引用"),
        ("'甲' + '乙'", "只有字面量无列引用"),
        ("SELECT A FROM df", "子查询/标识符白名单外"),
    ]:
        _okf, _errf = _cc.validate_formula(_bad, _lm)
        check(f"拒绝公式（{_why}）", not _okf, _errf)

    for _good in ["A", "A + B", "(A - B) * 2", "ROUND(A / B * 100, 1)",
                  "COALESCE(A, 0) + B", "SUM(A) + MAX(B)", "A + '常数'"]:
        _okg, _errg = _cc.validate_formula(_good, _lm)
        check(f"接受公式（{_good}）", _okg, _errg)

    # 翻译：代号 → 引用列名（中文列名加引号）
    _sqlt, _errt = _cc.formula_to_sql("ROUND((B - C) / B * 100, 1)", _lm)
    check("公式翻译成 SQL（中文列名安全引用）",
          _errt == "" and _sqlt == 'ROUND((“额” - “本”) / “额” * 100, 1)'.replace("“", '"').replace("”", '"'),
          _sqlt)
    _okv2, _ = validate_sql("SELECT %s FROM df" % _sqlt)
    check("翻译结果仍通过只读校验", _okv2)

    # 注入负载：分号留在字面量里，只读校验两道都不误伤、也拦得住
    _sqlp, _errp = _cc.formula_to_sql("B + '); DROP TABLE df; --'", _lm)
    _okp, _ = validate_sql("SELECT *, (%s) AS x FROM df" % _sqlp)
    _resp, _errp2 = execute_sql(_cdf, "SELECT *, (%s) AS x FROM df" % _sqlp)
    check("注入负载被锁进字符串字面量（表没被 DROP，行数不变）",
          _errp == "" and _okp and _errp2 == "" and len(_resp) == 3,
          (_errp, _okp, _errp2))

    # 物化：行内表达式 + 聚合常量列
    _sql1, _e1 = _cc.build_add_column_sql("B - C", _lm, "毛利")
    _r1, _e1b = execute_sql(_cdf, _sql1)
    check("行内计算列物化（每行各自的值）",
          _e1 == "" and _e1b == "" and _r1["毛利"].tolist() == [9.0, 18.0, 27.0],
          (_e1, _e1b))
    _sql2, _e2 = _cc.build_add_column_sql("SUM(B) + MAX(C)", _lm, "总量")
    _r2, _e2b = execute_sql(_cdf, _sql2)
    check("聚合公式物化成常量列（不折叠行数）",
          _e2 == "" and _e2b == "" and len(_r2) == 3
          and _r2["总量"].tolist() == [63.0, 63.0, 63.0],
          (_e2, _e2b))

    # 列名校验：空 / 重名 / 危险字符
    _okn, _ = _cc.validate_new_column_name("", ["a"])
    _okn2, _ = _cc.validate_new_column_name("额", _cdf.columns)
    _okn3, _ = _cc.validate_new_column_name('x"; DROP', _cdf.columns)
    _okn4, _ = _cc.validate_new_column_name("新列", _cdf.columns)
    check("新列名：空/重名/引号一律拒绝，正常名通过",
          (not _okn) and (not _okn2) and (not _okn3) and _okn4)

    # 语义层 expression 派生指标
    _yex = ("meta:\n  name: t\n  table: df\n"
            "metrics:\n  gm:\n    name: 毛利\n    condition: \"1=1\"\n"
            "    aggregation: sum\n    expression: sale - cost\n"
            "dimensions:\n  city:\n    name: 城市\n    column: city\n"
            "time_presets:\n  all:\n    name: All\n    sql: \"\"\n")
    _fdx, _px = tempfile.mkstemp(suffix=".yaml")
    try:
        os.write(_fdx, _yex.encode("utf-8"))
        os.close(_fdx)
        _slx = _sl4.load_file(_px)
        _cs = _slx.compile({"metric": "gm", "filters": [], "time_range": {"preset": "all"},
                            "group_by": ["city"]},
                           known_columns=["city", "sale", "cost"])
        check("expression 指标编译：SUM((sale - cost))",
              "SUM((sale - cost))" in _cs, _cs)
        # 编译期真实列名校验：引用不存在的列必须拦下
        try:
            _slx.compile({"metric": "gm", "filters": [], "time_range": {"preset": "all"}},
                         known_columns=["city", "sale"])
            check("expression 引用不存在的列在编译期被拦", False, "没有报错")
        except _sl4.SemanticError as _ex:
            check("expression 引用不存在的列在编译期被拦", "不存在" in str(_ex), _ex)
    finally:
        if os.path.exists(_px):
            os.remove(_px)

    # expression 的加载期护栏
    for _ybad2, _why2 in [
        ("expression: sale - cost\n    value_column: sale\n", "与 value_column 互斥"),
        ("expression: SUM(sale)\n", "表达式里不允许聚合"),
        ("expression: sale - cost; DROP\n", "只读关键字"),
    ]:
        _yb = _yex.replace("    expression: sale - cost\n", "    " + _ybad2.strip("\n") + "\n")
        _fdy, _py = tempfile.mkstemp(suffix=".yaml")
        try:
            os.write(_fdy, _yb.encode("utf-8"))
            os.close(_fdy)
            try:
                _sl4.load_file(_py)
                check(f"拒绝 expression（{_why2}）", False, "没有报错")
            except _sl4.SemanticError:
                check(f"拒绝 expression（{_why2}）", True)
        finally:
            if os.path.exists(_py):
                os.remove(_py)

    # meta.columns 声明时，加载期即校验未知标识符
    _ymc = _yex.replace("  table: df\n", "  table: df\n  columns:\n    - city\n    - sale\n    - cost\n")
    _ymc_bad = _yex.replace("  table: df\n", "  table: df\n  columns:\n    - city\n    - sale\n")
    _fdm, _pm = tempfile.mkstemp(suffix=".yaml")
    try:
        os.write(_fdm, _ymc.encode("utf-8"))
        os.close(_fdm)
        _sl4.load_file(_pm)
        check("meta.columns 与 expression 一致时加载通过", True)
    except _sl4.SemanticError as _em:
        check("meta.columns 与 expression 一致时加载通过", False, _em)
    finally:
        if os.path.exists(_pm):
            os.remove(_pm)
    _fdn, _pn = tempfile.mkstemp(suffix=".yaml")
    try:
        os.write(_fdn, _ymc_bad.encode("utf-8"))
        os.close(_fdn)
        try:
            _sl4.load_file(_pn)
            check("meta.columns 缺列时加载期拒绝", False, "没有报错")
        except _sl4.SemanticError as _en:
            check("meta.columns 缺列时加载期拒绝", "cost" in str(_en), _en)
    finally:
        if os.path.exists(_pn):
            os.remove(_pn)

    print("\n" + "=" * 56)
    if _FAIL == 0:
        print(f"ALL PASSED ✅  ({_PASS} 项通过)")
        return 0
    print(f"存在失败项 ❌  ({_PASS} 通过 / {_FAIL} 失败)")
    return 1


if __name__ == "__main__":
    sys.exit(main())
