# -*- coding: utf-8 -*-
"""
CioData 主窗口：标题栏 + 三区布局 + 状态栏。
编排所有业务流程：数据加载 / SQL执行 / AI对话 / 导出 / 主题 / 语言切换。
所有耗时操作走 TaskRunner 后台线程，UI 不卡；Tk 控件只在主线程访问。
"""

import os
import json
import time
from datetime import datetime
import tkinter.filedialog as filedialog
import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder, Fonts, GhostButton
from .tasks import TaskRunner, TaskFailed
from .sidebar import Sidebar
from .workspace import Workspace
from .chat_panel import ChatPanel
from .sql_snippets import SqlSnippetsPanel

import config
import i18n
import session
import semantic_layer
from settings import Settings
from data_loader import load_excel, load_csv, load_from_databricks, list_excel_sheets
from sql_engine import (execute_sql, get_schema_hint,
                        apply_column_visibility, validate_readonly_query)
from llm_client import LLMClient, list_ollama_models

_PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_FILE = os.path.join(_PROJECT_DIR, "示例销售数据.xlsx")


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.settings = Settings()
        i18n.set_language(self.settings.get("language", "zh"))
        FontsHolder.set(Fonts())
        self._fonts = FontsHolder.get()

        ctk.set_appearance_mode(self.settings.get("theme", "light"))

        # ---------- 窗口 ----------
        self.title(f"{i18n.t('app.title')} · {i18n.t('app.subtitle')}")
        geo = self.settings.get("window_geometry", "1280x800")
        try:
            self.geometry(geo)
        except Exception:
            self.geometry("1280x800")
        self.minsize(1100, 680)

        # ---------- 窗口图标（assets/，缺失时静默跳过） ----------
        # 注意：必须用 iconbitmap（而非 iconphoto）。CTk 会在启动 200ms 后检查
        # _iconbitmap_method_called，若为 False 会用 CustomTkinter 默认蓝图标覆盖 iconphoto。
        try:
            _ico = os.path.join(_PROJECT_DIR, "assets", "icon.ico")
            _png = os.path.join(_PROJECT_DIR, "assets", "icon.png")
            if os.path.exists(_ico):
                self.iconbitmap(_ico)          # CTk 记录已调用，200ms 后不再覆盖
            elif os.path.exists(_png):
                from PIL import Image, ImageTk
                self._icon_img = ImageTk.PhotoImage(Image.open(_png))
                self.iconphoto(True, self._icon_img)
        except Exception:
            pass

        # ---------- 状态 ----------
        self.loaded_df = None      # 原始加载数据（只读副本）
        self.result_df = None      # 最近一次SQL执行结果（含全部列）
        self.source_name = ""
        self.chat_history = []     # LLM 对话上下文 [{"role","content"}]
        self.chat_log = []         # 聊天面板渲染日志（语言切换后重放）
        self._last_checked = None  # 最近一次字段勾选状态
        self._last_status = ""     # 状态栏最近文案
        # ---------- 页面：data（数据处理页）/ dashboard（数据展示页） ----------
        self.page = str(self.settings.get("last_page", "data") or "data")
        if self.page not in ("data", "dashboard"):
            self.page = "data"
        self._dashboard_layout = self.settings.get("dashboard_layout", {}) or {}
        self.dashboard = None      # DashboardPage（_build_body 中创建）
        # 语义层：YAML 定义口径 → LLM 只填槽位 → 代码确定性编译 SQL
        self.semantic = None           # semantic_layer.SemanticLayer 实例
        self.semantic_path = ""        # 当前 YAML 路径
        self.semantic_name = ""        # 当前语义层显示名
        self.run_logs = []             # Run Log：仅内存，关闭即清空
        self._chat_tab = "chat"        # 语言重建时保留 Tab 状态
        self._restore_semantic()

        # ---------- 会话恢复 ----------
        # 只保存「数据源引用 + 视图进度」，绝不序列化 DataFrame，详见 session.py
        self._session_source = None    # {"kind","path","sheet","limit","name"}
        self._result_sql = ""          # 上次成功执行的 SQL（重开时回放）
        self._restore_done = False
        self._restore_snapshot = None
        if self.settings.get("restore_session", True):
            try:
                self._restore_snapshot = session.normalize(
                    self.settings.get("session", {}))
            except Exception:
                self._restore_snapshot = None

        # ---------- 任务器 ----------
        self.tasks = TaskRunner(self)

        # ---------- Tk 回调异常不再静默：弹窗提示并保持运行 ----------
        self.report_callback_exception = self._on_tk_error

        self._build_titlebar()
        self._build_body()
        self._build_statusbar()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._set_status(i18n.t("status.ready"))

        # Ollama 后端：延迟自动扫描本地模型（等界面就绪）
        if self.sidebar._current_backend() == "ollama":
            self.after(600, self._scan_ollama)
        # 会话恢复：等界面映射完成再跑。TaskRunner 只有单任务槽，
        # _try_restore_session / _scan_ollama 两侧都做 busy 让位，谁先谁后都不冲突。
        if self._restore_snapshot:
            self.after(350, self._try_restore_session)
    # ==================== 布局 ====================
    def _build_titlebar(self):
        # 工具条：OS 标题栏已有应用名，这里只放数据源 chip / 页面切换 / 语言 / 主题
        bar = ctk.CTkFrame(self, fg_color=T.SURFACE, height=T.TITLEBAR_H, corner_radius=0)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self.source_chip = ctk.CTkLabel(bar, text="", font=self._fonts.small,
                                        text_color=T.TEXT_2, fg_color=T.SURFACE_2,
                                        corner_radius=12, padx=10, pady=2)
        # 页面切换：同一按钮，文案随当前页变化
        self.page_btn = GhostButton(bar, text="", command=self._switch_page,
                                    width=132, height=28)
        self.page_btn.pack(side="left", padx=(16, 0))
        self._refresh_page_btn()
        # 空文字不 pack：空 chip 带底色会像一块浅色残影
        self.lang_btn = GhostButton(bar, text=i18n.t("titlebar.lang_btn"),
                                    command=self._switch_language, width=52, height=28)
        self.lang_btn.pack(side="right", padx=(0, 8))
        self.theme_btn = GhostButton(bar, text="", command=self._toggle_theme,
                                     width=84, height=28)
        self.theme_btn.pack(side="right", padx=16)
        self._refresh_theme_btn()
        self._titlebar = bar

    def _show_source_chip(self, text):
        """数据源 chip：有文字才显示，空则隐藏（避免空底色残影）。"""
        if not text:
            self.source_chip.pack_forget()
            return
        self.source_chip.configure(text=text)
        if not self.source_chip.winfo_ismapped() and not self.source_chip.winfo_manager():
            self.source_chip.pack(side="left", padx=(16, 0))

    def _build_body(self):
        host = ctk.CTkFrame(self, fg_color=T.BG, corner_radius=0)
        host.pack(fill="both", expand=True)
        self._page_host = host
        # 语言切换重建时销毁的必须是这个外层容器：两页都是它的子控件，
        # 只销毁 _data_body 会把 _dash_body 留在界面上（切语言后出现两套 UI）。
        self._body = host

        # 两页常驻、用 place 叠放，切换只 lift：数据页控件不销毁，
        # 表格页码、SQL 文本、字段勾选全部原样保留，切换零成本。
        self._data_body = ctk.CTkFrame(host, fg_color=T.BG, corner_radius=0)
        self._dash_body = ctk.CTkFrame(host, fg_color=T.BG, corner_radius=0)
        for w in (self._data_body, self._dash_body):
            w.place(x=0, y=0, relwidth=1, relheight=1)

        body = self._data_body

        # 用 grid 而不是 pack：pack 的 expand=True 会让 workspace 抢占
        # 后声明的 chat 面板，加载数据后表格变宽就把 AI 对话框盖掉。
        # grid 按列权分配空间，chat 列是固定宽度，永远不会被挤没。
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=0, minsize=T.SIDEBAR_W)  # 左：字段区
        body.grid_columnconfigure(1, weight=1, minsize=420)          # 中：工作区（吸收多余宽度）
        body.grid_columnconfigure(2, weight=0, minsize=T.CHAT_W)     # 右：AI 对话（固定宽）

        self.sidebar = Sidebar(body, self.settings, callbacks={
            "on_load_file": self._load_file,
            "on_load_databricks": self._load_databricks,
            "on_load_sample": self._load_sample,
            "on_file_picked": self._file_picked,
            "on_columns_changed": self._on_columns_changed,
            "on_test_llm": self._test_llm,
            "on_backend_changed": self._on_backend_changed,
        })
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        # 字段区推迟到窗口完成映射后再构建（pack 后同步创建时 Tk 尚未映射，
        # 该批 CTkLabel/CTkButton 不会被绘制）
        self.after(50, self.sidebar.build_fields)

        self.workspace = Workspace(body, callbacks={
            "on_run": self._run_sql,
            "on_export": self._export_csv,
            "on_reset_sql": self._reset_view,
            "on_page_size": self._on_page_size,
        })
        self.workspace.grid(row=0, column=1, sticky="nsew")

        # 右侧：上下一分二 —— 上半=SQL 片段存储，下半=AI 对话（固定宽）
        right = ctk.CTkFrame(body, fg_color=T.BG, corner_radius=0)
        right.grid(row=0, column=2, sticky="nsew")
        right.grid_rowconfigure(0, weight=0, minsize=220)   # 上：片段存储（固定高，内部滚动）
        right.grid_rowconfigure(1, weight=1, minsize=280)   # 下：AI 对话（吸收剩余高）
        right.grid_columnconfigure(0, weight=1)

        self.snippets = SqlSnippetsPanel(
            right, self.settings,
            on_adopt=self._adopt_sql_only,
            on_status=self._set_status,
        )
        self.snippets.grid(row=0, column=0, sticky="nsew", padx=8, pady=(8, 4))

        self.chat = ChatPanel(
            right, width=T.CHAT_W, log=self.chat_log,
            on_send=self._on_chat_send,
            on_adopt_run=self._adopt_sql_run,
            on_adopt_only=self._adopt_sql_only,
            on_clear=self._on_chat_clear,
            on_load_semantic=self._on_load_semantic,
            on_tab_changed=self._on_tab_changed,
            runs=self.run_logs,
            semantic_name=self.semantic_name,
            tab=self._chat_tab,
        )
        self.chat.grid(row=1, column=0, sticky="nsew", padx=8, pady=(4, 8))
        self.chat.grid_propagate(False)

        self._build_dashboard()
        self._apply_page()

    # ==================== 数据展示页 ====================
    def _build_dashboard(self):
        from .dashboard_page import DashboardPage
        self.dashboard = DashboardPage(
            self._dash_body,
            on_change=self._on_dashboard_change,
            on_status=self._set_status,
        )
        self.dashboard.pack(fill="both", expand=True)
        if self._dashboard_layout:
            self.dashboard.load_layout(self._dashboard_layout)
        if self.result_df is not None:
            self.dashboard.set_data(self._current_view())

    def _current_view(self):
        """数据处理页当前视图：SQL 结果再经左侧字段勾选。展示页的唯一数据源。"""
        if self.result_df is None:
            return None
        try:
            return apply_column_visibility(self.result_df,
                                           self.sidebar.get_visible_columns())
        except Exception:
            return self.result_df

    def _notify_dashboard(self, df=None):
        if getattr(self, "dashboard", None) is None:
            return
        try:
            self.dashboard.set_data(df if df is not None else self._current_view())
        except Exception:
            pass

    def _on_dashboard_change(self, layout):
        self._dashboard_layout = layout

    def _refresh_page_btn(self):
        if not hasattr(self, "page_btn"):
            return
        key = "titlebar.to_data" if self.page == "dashboard" else "titlebar.to_dashboard"
        try:
            self.page_btn.configure(text=i18n.t(key))
        except Exception:
            pass

    def _apply_page(self):
        """切换可见页：只 lift，不销毁，数据页状态零丢失。"""
        if not hasattr(self, "_data_body"):
            return
        target = self._dash_body if self.page == "dashboard" else self._data_body
        try:
            target.lift()
        except Exception:
            pass
        self._refresh_page_btn()
        if self.page == "dashboard" and self.dashboard is not None:
            self.dashboard.set_data(self._current_view())
            # 页面刚显示时 canvas 尺寸才是真实值，补一次布局
            self.dashboard.canvas.after(60, self.dashboard.canvas.relayout)

    def _switch_page(self):
        self.page = "dashboard" if self.page == "data" else "data"
        self._apply_page()
        self.settings.set("last_page", self.page)
        self.settings.save()
        self._set_status(i18n.t("status.page_dashboard" if self.page == "dashboard"
                                else "status.page_data"))

    def _build_statusbar(self):
        bar = ctk.CTkFrame(self, fg_color=T.SURFACE, height=T.STATUSBAR_H, corner_radius=0)
        bar.pack(fill="x", side="bottom")
        bar.pack_propagate(False)
        self.status_label = ctk.CTkLabel(bar, text="", font=self._fonts.tiny,
                                         text_color=T.TEXT_2, anchor="w")
        self.status_label.pack(side="left", padx=16)
        self.task_label = ctk.CTkLabel(bar, text="", font=self._fonts.tiny,
                                       text_color=T.ACCENT, anchor="e")
        self.task_label.pack(side="right", padx=16)
        self._statusbar = bar

    # ==================== 语言切换（重建界面并恢复状态） ====================
    def _switch_language(self):
        if self.tasks.busy:
            self._set_status(i18n.t("msg.wait_task"))
            return
        lang = "en" if i18n.current() == "zh" else "zh"
        i18n.set_language(lang)
        self.settings.set("language", lang)
        self.settings.save()
        self._rebuild_ui()

    def _rebuild_ui(self):
        """销毁并重建布局，从 App 状态完整恢复（数据/SQL/聊天/来源/展示页布局）。"""
        # 1. 快照
        sql_text = self.workspace.get_sql() if hasattr(self, "workspace") else config.DEFAULT_SQL
        chat_tab = self.chat.get_tab() if hasattr(self, "chat") else "chat"
        # 展示页的组件配置与位置都存内存，重建后原样还回去
        if getattr(self, "dashboard", None) is not None:
            try:
                self._dashboard_layout = self.dashboard.get_layout()
            except Exception:
                pass
        # 2. 销毁（_data_body / _dash_body 挂在 _body 下，一起销毁）
        for attr in ("_titlebar", "_body", "_statusbar"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
        self.dashboard = None
        # 3. 重建
        self.title(f"{i18n.t('app.title')} · {i18n.t('app.subtitle')}")
        self._build_titlebar()
        self._build_body()
        self._build_statusbar()
        # 4. 恢复数据视图
        if self.loaded_df is not None:
            checked = self._last_checked or list(self.result_df.columns)
            self.sidebar.set_columns(list(self.result_df.columns), checked=checked)
            self.workspace.set_data(apply_column_visibility(self.result_df, checked),
                                    page_size=self.settings.get("page_size", config.DEFAULT_PAGE_SIZE))
            self.sidebar.set_source_status(i18n.t(
                "src.loaded", name=self.source_name,
                rows=f"{len(self.loaded_df):,}", cols=len(self.loaded_df.columns)))
            self._show_source_chip(i18n.t("titlebar.source", name=self.source_name))
        # 5. 恢复 SQL 与状态栏
        self.workspace.set_sql(sql_text)
        self._chat_tab = chat_tab
        if hasattr(self, "chat"):
            self.chat.set_tab(chat_tab)
            self.chat.refresh_logs(self.run_logs)
        if self._last_status:
            self._set_status(self._last_status)

    # ==================== 状态栏 ====================
    def _set_status(self, text):
        self._last_status = text
        if hasattr(self, "status_label"):
            self.status_label.configure(text=text)

    def _set_task(self, text):
        if hasattr(self, "task_label"):
            self.task_label.configure(text=text)

    # ==================== 数据加载 ====================
    def _file_picked(self, path):
        """选中文件后自动读取 sheet 列表。"""
        self.sidebar.set_source_status(i18n.t("src.reading", name=os.path.basename(path)), ok=True)

        def work():
            if path.lower().endswith((".xlsx", ".xls")):
                sheets, err = list_excel_sheets(path)
                if err:
                    raise TaskFailed(err)
                return sheets
            return ["(CSV)"]

        self.tasks.run(
            "读取结构", work,
            on_success=lambda sheets: (
                self.sidebar.set_sheets(sheets),
                self.sidebar.set_source_status(i18n.t("src.picked", name=os.path.basename(path))),
            ),
            on_error=lambda err: self.sidebar.set_source_status(err, ok=False),
        )

    def _load_file(self, path, sheet, limit):
        if not os.path.exists(path):
            self.workspace.show_msg(i18n.t("err.file_missing", path=path), "error")
            return
        nrows = limit if limit and limit > 0 else None

        def work():
            if path.lower().endswith((".xlsx", ".xls")):
                sheets, err = load_excel(path, sheet_name=sheet, nrows=nrows)
                if err:
                    raise TaskFailed(err)
                df = sheets[sheet] if sheet in sheets else next(iter(sheets.values()))
            elif path.lower().endswith(".csv"):
                df, err = load_csv(path, nrows=nrows)
                if err:
                    raise TaskFailed(err)
            else:
                raise TaskFailed(i18n.t("err.only_xlsx"))
            return df

        source = {
            "kind": "file",
            "path": os.path.abspath(path),
            "sheet": sheet,
            "limit": int(limit or 0),
            "name": os.path.basename(path) + (f" / {sheet}" if sheet else ""),
        }
        self._run_load_task(work, source["name"], source=source)

    def _load_sample(self):
        if not os.path.exists(SAMPLE_FILE):
            self.workspace.show_msg(i18n.t("err.sample_missing"), "error")
            return
        source = {
            "kind": "sample",
            "path": os.path.abspath(SAMPLE_FILE),
            "sheet": None,
            "limit": 0,
            "name": os.path.basename(SAMPLE_FILE),
        }
        self._run_load_task(self._load_sample_df, source["name"], source=source)

    def _load_sample_df(self):
        sheets, err = load_excel(SAMPLE_FILE, sheet_name=0)
        if err:
            raise TaskFailed(err)
        return next(iter(sheets.values()))

    def _load_databricks(self, cfg):
        def work():
            df, err = load_from_databricks(
                cfg.get("db_host", ""), cfg.get("db_http_path", ""), cfg.get("db_token", ""),
                cfg.get("db_catalog", ""), cfg.get("db_schema", ""), cfg.get("query", ""),
            )
            if err:
                raise TaskFailed(err)
            return df

        # 云端数据源只记「类型 + 展示名」，不把 host / token / query 写进会话快照
        # （凭据本来就由 settings 单独保存，没必要再复制一份）
        source = {
            "kind": "databricks",
            "path": "",
            "sheet": None,
            "limit": 0,
            "name": f"Databricks: {cfg.get('db_catalog', '')}.{cfg.get('db_schema', '')}",
        }
        self._run_load_task(work, source["name"], source=source)

    def _run_load_task(self, work, source_name, source=None):
        self._set_task(i18n.t("task.loading"))

        def on_start():
            self.sidebar.set_source_status(i18n.t("src.loading"), ok=True)

        def on_success(df):
            # 只有真正加载成功才提交数据源引用，失败时保留上一次的引用
            self._on_data_loaded(df, source_name, source=source)

        def on_error(err):
            self.sidebar.set_source_status(err, ok=False)
            self.workspace.show_msg(err, "error")
            self._set_task("")

        def on_finish():
            self._set_task("")

        self.tasks.run(i18n.t("task.loading"), work, on_success=on_success,
                       on_error=on_error, on_start=on_start, on_finish=on_finish)

    def _on_data_loaded(self, df, source_name, source=None):
        if df is None or len(df) == 0:
            self.workspace.show_msg(i18n.t("ws.empty_result"), "warn")
            return
        self.loaded_df = df.copy()
        self.result_df = df.copy()
        self.source_name = source_name
        self._session_source = source          # 新数据源 → 引用换成新的
        self._result_sql = ""                  # 换了数据，旧的 SQL 结果不再可回放
        self.sidebar.set_columns(list(df.columns))
        self.sidebar.set_source_status(i18n.t("src.loaded", name=source_name,
                                              rows=f"{len(df):,}", cols=len(df.columns)))
        self._show_source_chip(i18n.t("titlebar.source", name=source_name))
        self.workspace.set_data(apply_column_visibility(self.result_df, self.sidebar.get_visible_columns()),
                                page_size=self.settings.get("page_size", config.DEFAULT_PAGE_SIZE))
        self.workspace.set_sql(config.DEFAULT_SQL)
        self.workspace.show_msg(i18n.t("msg.loaded_ok", rows=f"{len(df):,}", cols=len(df.columns)), "ok")
        self._set_status(i18n.t("status.loaded", name=source_name,
                                rows=f"{len(df):,}", cols=len(df.columns)))
        self._notify_dashboard()
        self.chat.reset()

    # ==================== SQL 执行 ====================
    def _run_sql(self, sql, on_success_extra=None, on_error_extra=None):
        if self.loaded_df is None:
            self.workspace.show_msg(i18n.t("ws.need_data"), "warn")
            return

        def work():
            result, err = execute_sql(self.loaded_df, sql)
            if err:
                raise TaskFailed(err)
            return result

        def on_start():
            self._set_task(i18n.t("task.sql"))

        def on_success(result):
            self.result_df = result
            self._result_sql = sql        # 记下「上次成功执行的 SQL」供会话恢复回放
            # 保留用户对原始列的勾选状态，新增列自动勾选
            old_vis = set(self.sidebar.get_visible_columns())
            checked = [c for c in result.columns
                       if (c in old_vis) or (c not in self.loaded_df.columns)]
            self.sidebar.set_columns(list(result.columns), checked=checked)
            view = apply_column_visibility(result, checked)
            self.workspace.set_data(view,
                                    page_size=self.settings.get("page_size", config.DEFAULT_PAGE_SIZE))
            self._notify_dashboard(view)
            self.workspace.show_msg(i18n.t("msg.sql_ok", rows=f"{len(result):,}",
                                           cols=len(result.columns)), "ok")
            self._set_status(i18n.t("status.sql_ok", rows=f"{len(result):,}",
                                    cols=len(result.columns)))
            if on_success_extra:
                on_success_extra(result)

        def on_error(err):
            self.workspace.show_msg(err, "error")
            self._set_status(i18n.t("status.sql_fail"))
            if on_error_extra:
                on_error_extra(err)

        def on_finish():
            self._set_task("")

        self.tasks.run(i18n.t("task.sql"), work, on_success=on_success, on_error=on_error,
                       on_start=on_start, on_finish=on_finish)

    def _reset_view(self):
        if self.loaded_df is None:
            return
        self.result_df = self.loaded_df.copy()
        self._result_sql = ""        # 回到原始视图，没有需要回放的 SQL
        self.sidebar.set_columns(list(self.loaded_df.columns))
        view = apply_column_visibility(self.result_df, self.sidebar.get_visible_columns())
        self.workspace.set_data(view,
                                page_size=self.settings.get("page_size", config.DEFAULT_PAGE_SIZE))
        self._notify_dashboard(view)
        self._set_status(i18n.t("status.view_reset"))

    def _on_columns_changed(self, cols):
        if self.result_df is None:
            return
        self._last_checked = cols
        view = apply_column_visibility(self.result_df, cols)
        self.workspace.set_data(view,
                                page_size=self.settings.get("page_size", config.DEFAULT_PAGE_SIZE),
                                keep_page=True)
        self._notify_dashboard(view)

    def _on_page_size(self, n):
        self.settings.set("page_size", n)
        self.settings.save()

    # ==================== 导出 ====================
    def _export_csv(self, df):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(
            title=i18n.t("dialog.export_title"),
            defaultextension=".csv",
            initialfile=f"data_view_{ts}.csv",
            filetypes=[(i18n.t("dialog.csv_file"), "*.csv")],
        )
        if not path:
            return

        def work():
            df.to_csv(path, index=False, encoding="utf-8-sig")
            return path

        def on_success(p):
            self.workspace.show_msg(i18n.t("msg.exported", path=p), "ok")
            self._set_status(i18n.t("status.exported", name=os.path.basename(p)))

        def on_error(err):
            self.workspace.show_msg(err, "error")

        self.tasks.run(i18n.t("task.export"), work, on_success=on_success, on_error=on_error)

    # ==================== 图表 ====================
    # 数据处理页不再提供「一键出图」入口：图表统一在数据展示页插入，
    # 由 DashboardPage 的 ChartTile 负责渲染（charting.py 作为绘图能力保留）。

    # ==================== 语义层 ====================
    def _restore_semantic(self):
        """启动时从 settings 恢复上次加载的 YAML；失败则静默降级为兜底。"""
        path = str(self.settings.get("semantic_yaml_path", "") or "")
        name = str(self.settings.get("semantic_yaml_name", "") or "")
        if not path:
            return
        try:
            self.semantic = semantic_layer.load_file(path)
            self.semantic_path = path
            self.semantic_name = (name or
                                  str(self.semantic.meta.get("name", "")) or
                                  os.path.basename(path))
        except Exception:
            self.semantic = None
            self.semantic_path = ""
            self.semantic_name = ""

    def _on_load_semantic(self):
        path = filedialog.askopenfilename(
            title=i18n.t("dialog.pick_title"),
            filetypes=[("YAML / YML", "*.yaml *.yml"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            sl = semantic_layer.load_file(path)
        except semantic_layer.SemanticError as e:
            msg = i18n.t("semantic.err_parse", err=str(e))
            self.chat.add_error(msg)
            self._set_status(msg)
            return
        self.semantic = sl
        self.semantic_path = path
        self.semantic_name = (str(sl.meta.get("name", "")) or
                              os.path.basename(path))
        self.settings.set_many({
            "semantic_yaml_path": self.semantic_path,
            "semantic_yaml_name": self.semantic_name,
        })
        self.settings.save()
        if hasattr(self, "chat"):
            self.chat.set_semantic_name(self.semantic_name)
        self._set_status(i18n.t("semantic.toast_loaded",
                                name=self.semantic_name))

    def _on_tab_changed(self, tab):
        self._chat_tab = tab

    # ==================== AI 对话 ====================
    def _build_llm_client(self):
        cfg = self.sidebar.get_llm_config()
        if cfg["backend"] == "dify":
            if not cfg.get("api_key") or not cfg.get("dify_api_url"):
                raise TaskFailed(i18n.t("err.dify_config"))
            return LLMClient(backend="dify", api_key=cfg["api_key"],
                             dify_api_url=cfg["dify_api_url"])
        if cfg["backend"] == "ollama" and not cfg.get("model"):
            raise TaskFailed(i18n.t("err.ollama_no_model"))
        if not cfg.get("base_url") or not cfg.get("model"):
            raise TaskFailed(i18n.t("err.llm_config"))
        return LLMClient(backend=cfg["backend"], api_key=cfg.get("api_key", ""),
                         base_url=cfg["base_url"], model=cfg["model"])

    def _test_llm(self, cfg):
        def work():
            if cfg["backend"] == "dify":
                client = LLMClient(backend="dify", api_key=cfg.get("api_key", ""),
                                   dify_api_url=cfg.get("dify_api_url", ""))
            else:
                client = LLMClient(backend=cfg["backend"], api_key=cfg.get("api_key", ""),
                                   base_url=cfg.get("base_url", ""), model=cfg.get("model", ""))
            return client.test_connection()

        self.tasks.run(
            i18n.t("task.test"), work,
            on_success=lambda r: (
                self.sidebar.set_test_status(
                    i18n.t("llm.test_ok") if not r else r, ok=not r),
                self._set_status(i18n.t("llm.test_ok") if not r else r),
            ),
            on_error=lambda err: (
                self.sidebar.set_test_status(err, ok=False),
                self._set_status(err),
            ),
        )

    # ---------- Ollama 本地模型扫描 ----------
    def _on_backend_changed(self, backend):
        # 注意：Sidebar 构造期间也会触发此回调，那时 self.sidebar 尚未赋值，
        # 必须守卫；启动时的扫描由 __init__ 里的 after(600) 负责。
        if backend == "ollama" and hasattr(self, "sidebar"):
            self._scan_ollama()

    def _scan_ollama(self, attempt=0):
        # 会话恢复启动时可能正占用唯一的后台任务槽。tasks.run 遇到 busy 会
        # 直接回调 on_error，把状态栏刷成一条假的「扫描失败」；这里排队等空闲。
        if self.tasks.busy:
            if attempt < 60:
                self.after(200, lambda: self._scan_ollama(attempt + 1))
            return
        # Ollama 专用地址（settings.json 独立配置，绝不用其他后端的 base_url）
        base_url = self.sidebar.get_ollama_base_url()
        self._set_status(i18n.t("status.ollama_scanning"))

        def work():
            models, err = list_ollama_models(base_url)
            if err:
                raise TaskFailed(err)
            return models

        def on_success(models):
            self.sidebar.set_ollama_models(models)
            if models:
                self._set_status(i18n.t("status.ollama_ok", n=len(models),
                                        model=models[0]))
            else:
                self._set_status(i18n.t("llm.scan_failed"))

        def on_error(err):
            self.sidebar.set_ollama_models([])
            self._set_status(err)

        self.tasks.run(i18n.t("status.ollama_scanning"), work,
                       on_success=on_success, on_error=on_error)

    # ---------- 对话流程 ----------
    def _on_chat_send(self, text):
        if self.loaded_df is None:
            self.chat.add_error(i18n.t("chat.need_data"))
            return
        self.chat.add_user(text)
        self.chat_history.append({"role": "user", "content": text})
        self.chat.set_thinking(True)
        self._set_task(i18n.t("task.ai"))

        try:
            llm = self._build_llm_client()
        except TaskFailed as e:
            self.chat.set_thinking(False)
            self._set_task("")
            self.chat.add_error(str(e))
            return
        history_snapshot = list(self.chat_history[:-1])
        sem = self.semantic                    # 只读快照，工作线程不碰 Tk
        is_en = i18n.current() == "en"
        try:
            schema_hint = get_schema_hint(self.loaded_df)
        except Exception:
            schema_hint = ""

        def work():
            steps = []
            run = {
                "question": text,
                "time": datetime.now().strftime("%H:%M:%S"),
                "mode": "fallback",
                "steps": steps,
            }

            def add(title, status, t0, inp, out):
                steps.append({
                    "title": title,
                    "status": status,
                    "ms": int((time.perf_counter() - t0) * 1000),
                    "input": str(inp),
                    "output": str(out),
                })

            parsed = None
            fail_reason = ""
            if sem is not None:
                t0 = time.perf_counter()
                add(i18n.t("log.step.0"), "ok", t0, sem.path, sem.summary())

                opts = sem.build_prompt_options()
                # 注意：提示词内含 JSON 示例的裸花括号，只能用 replace，不能 format
                tpl = config.INTENT_PROMPT_EN if is_en else config.INTENT_PROMPT_ZH
                sys_prompt = tpl.replace("{options}", opts)
                t0 = time.perf_counter()
                add(i18n.t("log.step.1"), "ok", t0,
                    text + "\n\n[YAML 可选项]\n" + opts, sys_prompt)

                for attempt in (1, 2):
                    t0 = time.perf_counter()
                    try:
                        raw = llm.ask_json(text, sys_prompt, history_snapshot)
                        add(i18n.t("log.step.2") + " #%d" % attempt,
                            "ok", t0, sys_prompt, raw)
                    except Exception as e:
                        add(i18n.t("log.step.2") + " #%d" % attempt,
                            "fail", t0, sys_prompt, str(e))
                        fail_reason = str(e)
                        break

                    t0 = time.perf_counter()
                    ok, result = sem.validate(raw)
                    add(i18n.t("log.step.3") + " #%d" % attempt,
                        "ok" if ok else "fail", t0, raw,
                        json.dumps(result, ensure_ascii=False) if ok else str(result))
                    if ok:
                        parsed = result
                        break
                    fail_reason = str(result)
                    if attempt == 1:
                        sys_prompt = (sys_prompt +
                                      "\n\n[上次输出不合法，请修正]\n" + str(result))

                if parsed is not None:
                    intent_json = json.dumps(parsed, ensure_ascii=False)
                    t0 = time.perf_counter()
                    try:
                        sql = sem.compile(parsed)
                        add(i18n.t("log.step.4"), "ok", t0, intent_json, sql)
                    except Exception as e:
                        add(i18n.t("log.step.4"), "fail", t0, intent_json, str(e))
                        fail_reason = str(e)
                        sql = ""
                    if sql:
                        t0 = time.perf_counter()
                        ok2, err2 = validate_readonly_query(sql)
                        add(i18n.t("log.step.5"), "ok" if ok2 else "fail",
                            t0, sql, "PASS" if ok2 else str(err2))
                        if ok2:
                            run["mode"] = "compiled"
                            echo = i18n.t("chat.echo",
                                          text=sem.echo_line(parsed))
                            return ("compiled", sql, "", echo, run)
                        fail_reason = str(err2)
            else:
                fail_reason = i18n.t("chat.semantic_none")

            # ---------- 兜底链路 ----------
            tpl = (config.FALLBACK_SQL_PROMPT_EN if is_en
                   else config.FALLBACK_SQL_PROMPT_ZH)
            fb_sys = tpl.replace("{schema}", schema_hint)
            t0 = time.perf_counter()
            try:
                raw_fb = llm.nl2sql(text, fb_sys, "", history_snapshot)
                add(i18n.t("log.step.fallback"), "ok", t0,
                    i18n.t("chat.fallback_tag") + " · " + fail_reason +
                    "\n\n[兜底提示词]\n" + fb_sys, raw_fb)
            except Exception as e:
                add(i18n.t("log.step.fallback"), "fail", t0, fb_sys, str(e))
                return ("error", str(e), "", "", run)
            if raw_fb.startswith("❌"):
                return ("error", raw_fb, "", "", run)
            return ("fallback", raw_fb, i18n.t("chat.fallback_tag"), "", run)

        def on_success(packed):
            kind, sql, tag, echo, run = packed
            self.chat.set_thinking(False)
            self._set_task("")
            if kind == "error":
                self.chat.add_error(sql)
                self._set_status(i18n.t("status.ai_fail"))
                return
            self.chat.add_sql(sql, tag=tag, echo=echo)
            self.chat_history.append({
                "role": "assistant", "content": "已生成SQL:\n" + sql,
            })
            self.run_logs.append(run)
            self.chat.refresh_logs(self.run_logs)
            self._set_status(i18n.t("status.ai_sql_ready"))

        def on_error(err):
            self.chat.set_thinking(False)
            self._set_task("")
            self.chat.add_error(err)

        self.tasks.run(i18n.t("task.ai"), work,
                       on_success=on_success, on_error=on_error)

    def _adopt_sql_run(self, sql):
        self.workspace.set_sql(sql)
        self._run_sql(sql)

    def _adopt_sql_only(self, sql):
        self.workspace.set_sql(sql)
        self._set_status(i18n.t("snippets.toast_adopted"))

    def _on_chat_clear(self):
        self.chat_history = []
        self.run_logs.clear()
        self.chat.reset()
        self.chat.refresh_logs([])
        self._set_status(i18n.t("status.chat_cleared"))

    # ==================== 主题 ====================
    def _toggle_theme(self):
        cur = ctk.get_appearance_mode()
        nxt = "Dark" if cur == "Light" else "Light"
        ctk.set_appearance_mode(nxt)
        self.settings.set("theme", nxt.lower())
        self.settings.save()
        self._refresh_theme_btn()
        # 手动刷新不受 appearance mode 自动接管的原生控件
        self.after(80, self._apply_manual_theme)

    def _refresh_theme_btn(self):
        light = ctk.get_appearance_mode() == "Light"
        self.theme_btn.configure(text=i18n.t("titlebar.theme_dark" if light else "titlebar.theme_light"))

    def _apply_manual_theme(self):
        try:
            if self.workspace.winfo_exists():
                self.workspace.apply_theme()
        except Exception:
            pass
        # 展示页的网格与图表不跟随 appearance mode，需显式重绘
        if getattr(self, "dashboard", None) is not None:
            try:
                self.dashboard.apply_theme()
            except Exception:
                pass

    # ==================== 异常处理 ====================
    # 无害的“widget 已销毁”类错误：界面重建/关闭后残留的 after 回调触发，
    # 只打印不弹窗（弹窗反而会把主循环拖死，形成错误窗风暴）。
    _HARMLESS_TK_ERRORS = (
        "invalid command name",
        "application has been destroyed",
        "can't invoke",
    )

    def _on_tk_error(self, exc, val, tb):
        """Tk 回调异常：真实错误弹非模态窗（不用模态——会阻塞主循环），
        无害的销毁残留错误只打印。"""
        import traceback
        traceback.print_exception(exc, val, tb)
        msg = str(val)
        if any(h in msg for h in self._HARMLESS_TK_ERRORS):
            return
        self._show_error_window(msg)

    def _show_error_window(self, text):
        try:
            if hasattr(self, "_err_win") and self._err_win.winfo_exists():
                self._err_win.destroy()
            win = ctk.CTkToplevel(self)
            win.title(i18n.t("common.error_title"))
            win.attributes("-topmost", True)
            win.resizable(False, False)
            ctk.CTkLabel(win, text=i18n.t("common.error_body", err=text),
                         font=self._fonts.small, text_color=T.TEXT,
                         wraplength=420, justify="left").pack(padx=20, pady=(20, 10))
            ctk.CTkButton(win, text=i18n.t("common.ok"), width=80,
                          command=win.destroy).pack(pady=(0, 16))
            # 居中于主窗口
            self.update_idletasks()
            x = self.winfo_x() + (self.winfo_width() - 500) // 2
            y = self.winfo_y() + (self.winfo_height() - 220) // 2
            win.geometry(f"500x220+{x}+{y}")
            self._err_win = win
        except Exception:
            pass

    # ==================== 会话恢复 ====================
    def _try_restore_session(self, snapshot=None, attempt=0):
        """等界面就绪、且后台任务槽空闲再恢复，避免和 Ollama 自动扫描抢槽。

        恢复只是一次「自动加载」：如果用户已经手动选了文件/正在跑任务，
        就完全让位，绝不覆盖用户当前的进度。
        """
        snap = snapshot if snapshot is not None else self._restore_snapshot
        if self._restore_done or not snap:
            return
        if self.loaded_df is not None:
            self._restore_done = True
            return
        if self.tasks.busy:
            if attempt < 60:                       # 最多让位约 12 秒
                self.after(200, lambda: self._try_restore_session(snap, attempt + 1))
                return
            # 任务槽被长期占用（例如 Ollama 扫描超时）：不硬抢，
            # 至少把不需要后台线程的 SQL 文本 / 引用 / 对话先放回去。
            self._restore_done = True
            self._restore_text_progress(snap)
            self._restore_chat(snap)
            return
        self._restore_done = True
        self._begin_restore(snap)

    def _restore_text_progress(self, snap):
        """不依赖后台任务的那部分进度：数据源引用、SQL 编辑器文本、待回放 SQL。"""
        self._session_source = snap.get("source")
        self._result_sql = snap.get("result_sql", "")
        if snap.get("sql"):
            self.workspace.set_sql(snap["sql"])

    def _begin_restore(self, snap):
        src = snap.get("source")
        code, path = session.source_status(src)
        name = session.display_name(src)

        # 无论数据源读不读得到，先把 SQL 文本和引用放回界面 ——
        # 用户要的是「不要一切清空」，哪怕只剩一条 SQL 也是进度。
        self._restore_text_progress(snap)

        if code == "none":
            self._restore_chat(snap)
            return                                  # 只有 SQL 进度，没有数据源
        if code == "databricks":
            self._restore_notice("session.skip_db", snap)
            return
        if code in ("missing", "unsupported"):
            self._session_source = None             # 源文件已不存在，别反复报错
            self._restore_notice("session.missing", snap, name=name or path or "?")
            return

        # code == "ok"：后台重新读文件，主线程不卡
        self.tasks.run(
            i18n.t("task.restore"),
            lambda: session.load_source(src),
            on_success=lambda packed: self._on_restore_loaded(packed, snap),
            on_error=lambda err: self._restore_notice("session.load_failed", snap, err=err),
            on_start=lambda: self._set_task(i18n.t("task.restore")),
            on_finish=lambda: self._set_task(""),
        )

    def _on_restore_loaded(self, packed, snap):
        df, err = packed if isinstance(packed, tuple) else (None, "empty")
        src = snap.get("source")
        if err or df is None:
            self._session_source = None
            if err == "empty":
                self._restore_notice("session.empty", snap)
            else:
                self._restore_notice("session.load_failed", snap, err=err or "?")
            return
        try:
            self._on_data_loaded(df, session.display_name(src), source=src)
            self._result_sql = snap.get("result_sql", "")
            if snap.get("has_result") and self._result_sql:
                # 回放上次那条成功执行的 SQL；回放结束后再恢复勾选列/页码/编辑器文本。
                # 回放失败也算「恢复成功」：数据已在，只是 SQL 过期了，给个软提示。
                self._run_sql(
                    self._result_sql,
                    on_success_extra=lambda _r: self._restore_view_state(snap),
                    on_error_extra=lambda e: self._restore_view_state(
                        snap, note=i18n.t("session.load_failed", err=e)),
                )
            else:
                self._restore_view_state(snap)
        except Exception as e:
            self._restore_notice("session.load_failed", snap, err=e)

    def _restore_view_state(self, snap, note=""):
        """数据/SQL 就绪后，恢复字段勾选、分页位置、SQL 编辑器文本。"""
        try:
            cols = [c for c in snap.get("visible_columns", [])
                    if c in self.result_df.columns]
            if cols:
                # set_columns 会触发 _on_columns_changed → 已把视图刷成勾选后的样子
                self.sidebar.set_columns(list(self.result_df.columns), checked=cols)
        except Exception:
            pass
        try:
            tbl = self.workspace.table
            ps = int(snap.get("page_size") or self.settings.get(
                "page_size", config.DEFAULT_PAGE_SIZE))
            tbl.page_size = ps
            tbl.size_var.set(str(ps))
            tbl.page = int(snap.get("page") or 1)
            tbl.refresh()
        except Exception:
            pass
        self.workspace.set_sql(snap.get("sql") or self._result_sql
                               or config.DEFAULT_SQL)
        self._last_checked = self.sidebar.get_visible_columns()
        msg = note or i18n.t("session.restored",
                             name=session.display_name(snap.get("source")))
        self.workspace.show_msg(msg, "warn" if note else "ok")
        self._set_status(msg)
        self._restore_chat(snap)

    def _restore_chat(self, snap):
        """恢复 AI 对话气泡与 LLM 上下文。必须在 _on_data_loaded 之后调用
        （它会 chat.reset() 清空同一个列表）。chat_log 用切片原地赋值，
        保持 ChatPanel._log 与 App.chat_log 是同一个对象。"""
        if getattr(self, "_chat_restored", False):
            return
        self._chat_restored = True
        self.chat_log[:] = [tuple(x) for x in snap.get("chat_log", [])]
        self.chat_history[:] = [dict(x) for x in snap.get("chat_history", [])]
        if self.chat_log:
            self.chat.render_log()

    def _restore_notice(self, key, snap=None, **kwargs):
        msg = i18n.t(key, **kwargs)
        self.workspace.show_msg(msg, "warn")
        self._set_status(msg)
        if snap is not None:
            self._restore_chat(snap)

    def _session_snapshot(self):
        """关闭时收集快照。只存引用与视图状态，不序列化任何 DataFrame。"""
        snap = session.empty_session()
        snap["source"] = self._session_source
        try:
            snap["sql"] = self.workspace.get_sql()
        except Exception:
            pass
        snap["result_sql"] = self._result_sql or ""
        snap["has_result"] = bool(snap["result_sql"]) and self.result_df is not None
        try:
            snap["visible_columns"] = [str(c) for c in self.sidebar.get_visible_columns()]
        except Exception:
            pass
        try:
            tbl = self.workspace.table
            snap["page"] = int(tbl.page)
            snap["page_size"] = int(tbl.page_size)
        except Exception:
            pass
        # AI 对话：渲染日志 + LLM 上下文，都是纯字符串，重开后可继续接着问
        snap["chat_log"] = [list(x) for x in self.chat_log]
        snap["chat_history"] = [dict(x) for x in self.chat_history]
        # 再洗一遍：任何类型异常都在这里被夹回安全值，settings.json 永远写不坏
        return session.normalize(snap) or session.empty_session()

    # ==================== 关闭 ====================
    def _on_close(self):
        try:
            self.settings.set("window_geometry", self.geometry())
            self.settings.set("session", self._session_snapshot())
            self.settings.set("last_page", self.page)
            if getattr(self, "dashboard", None) is not None:
                self._dashboard_layout = self.dashboard.get_layout()
            self.settings.set("dashboard_layout", self._dashboard_layout)
            self.settings.save()
        except Exception:
            pass
        self.destroy()
