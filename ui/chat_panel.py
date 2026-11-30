# -*- coding: utf-8 -*-
"""
AI 面板：顶部「对话 / 日志」Tab + 语义层入口 + 聊天气泡 + SQL 代码块。

  user 气泡（右侧，主色浅底）
  assistant 文本气泡（左侧）
  assistant SQL 气泡（左侧，等宽代码块 + 采用并执行/仅采用 按钮）
  错误提示（左侧，红色浅底）

消息流同时记入 log 列表（App 持有），界面重建（如语言切换）后按 log 重放。
日志表项统一为三元组 (kind, payload, tag)：旧二元组自动兼容。
"""

import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder, PrimaryButton, SubtleButton, HLine, SegmentedButton
from .run_log_view import RunLogView
import i18n


class ChatPanel(ctk.CTkFrame):
    def __init__(self, master, on_send=None, on_adopt_run=None, on_adopt_only=None,
                 on_clear=None, on_load_semantic=None, on_tab_changed=None,
                 log=None, runs=None, semantic_name="", tab=None, **kw):
        super().__init__(master, fg_color=T.SURFACE, border_width=1,
                         border_color=T.BORDER, corner_radius=T.RADIUS, **kw)
        self._fonts = FontsHolder.get()
        self._on_send = on_send
        self._on_adopt_run = on_adopt_run
        self._on_adopt_only = on_adopt_only
        self._on_clear = on_clear
        self._on_load_semantic = on_load_semantic
        self._on_tab_changed = on_tab_changed
        self._thinking = False
        self._log = log if log is not None else []
        self.current_tab = self._tab_value(tab or "chat")

        # ---------- 头部 ----------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=14, pady=(12, 2))
        ctk.CTkLabel(header, text=i18n.t("chat.title"), font=self._fonts.section,
                     text_color=T.TEXT, anchor="w").pack(side="left")
        self.status_label = ctk.CTkLabel(header, text="", font=self._fonts.tiny,
                                         text_color=T.TEXT_3)
        self.status_label.pack(side="left", padx=(8, 0))
        SubtleButton(header, text=i18n.t("chat.clear"), command=self._clear, width=44,
                     height=24).pack(side="right")

        # ---------- 语义层入口 ----------
        sem_row = ctk.CTkFrame(self, fg_color="transparent")
        sem_row.pack(fill="x", padx=14, pady=(2, 4))
        SubtleButton(sem_row, text=i18n.t("chat.semantic_load"),
                     command=self._load_semantic, width=76, height=23).pack(side="left")
        self.semantic_label = ctk.CTkLabel(
            sem_row, text=semantic_name or i18n.t("chat.semantic_none"),
            font=self._fonts.tiny, text_color=T.TEXT_2, anchor="w",
            justify="left", wraplength=180,
        )
        self.semantic_label.pack(side="left", padx=(6, 0))

        # ---------- Tab ----------
        self.tab_bar = SegmentedButton(
            self, values=[i18n.t("log.tab.chat"), i18n.t("log.tab.run")],
            command=self._on_tab, height=26,
            font=self._fonts.small,
        )
        self.tab_bar.pack(fill="x", padx=14, pady=(2, 6))

        # ---------- 两个内容层叠放（先建后 pack，见下方「pack 顺序」） ----------
        panes = ctk.CTkFrame(self, fg_color="transparent")
        panes.grid_rowconfigure(0, weight=1)
        panes.grid_columnconfigure(0, weight=1)

        self.chat_area = ctk.CTkFrame(panes, fg_color="transparent")
        self.chat_area.grid(row=0, column=0, sticky="nsew")
        self.messages = ctk.CTkScrollableFrame(
            self.chat_area, fg_color="transparent", corner_radius=0,
            scrollbar_button_color=T.BORDER_STRONG,
        )
        self.messages.pack(fill="both", expand=True, padx=6)

        self.log_view = RunLogView(panes)
        self.log_view.grid(row=0, column=0, sticky="nsew")
        self._apply_tab()

        # ---------- 输入区 ----------
        # pack 顺序 = 抢空间的优先顺序：先入队的先拿到空间，最后入队的在
        # 窗口不够高时被裁掉。所以输入区必须**先**以 side="bottom" 占住底部，
        # 再让消息区 expand 吃剩余高度 —— 否则小屏上输入框会被压成 1px。
        input_bar = ctk.CTkFrame(self, fg_color="transparent")
        input_bar.pack(fill="x", padx=14, pady=10, side="bottom")
        self.input = ctk.CTkTextbox(
            input_bar, height=64, wrap="word", font=self._fonts.body,
            fg_color=T.SURFACE_2, border_width=1, border_color=T.BORDER,
            corner_radius=T.RADIUS_SM, text_color=T.TEXT,
        )
        self.input.pack(fill="x")
        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<Shift-Return>", lambda e: None)
        btn_row = ctk.CTkFrame(input_bar, fg_color="transparent")
        btn_row.pack(fill="x", pady=(6, 0))
        ctk.CTkLabel(btn_row, text=i18n.t("chat.input_hint"),
                     font=self._fonts.tiny, text_color=T.TEXT_3).pack(side="left")
        self.send_btn = PrimaryButton(btn_row, text=i18n.t("chat.send"),
                                      command=self._send, width=72, height=28)
        self.send_btn.pack(side="right")

        # 分隔线：紧贴在输入区上方（同样从底部开始堆，所以后 pack）
        HLine(self).pack(fill="x", padx=14, side="bottom")

        # 最后才让消息区吃掉剩余高度：窗口再矮也只是对话区变窄，
        # 输入框与发送按钮始终在。
        panes.pack(fill="both", expand=True)

        # CTkSegmentedButton 建好后不会自动选中任何一项（_current_value = ""），
        # 两块都会画成未选中的灰底 —— 看起来像「两个都没开」。这里显式选上当前 Tab。
        self.set_tab(self.current_tab)

        self.render_log()

    # ---------- 内部 ----------
    def _tab_value(self, value):
        if value in ("run", i18n.t("log.tab.run")):
            return "run"
        return "chat"

    def _on_tab(self, value):
        self.current_tab = self._tab_value(value)
        self._apply_tab()
        if self._on_tab_changed:
            self._on_tab_changed(self.current_tab)

    def _apply_tab(self):
        # 注意：RunLogView 是 CTkScrollableFrame，它把 pack/grid/lift 代理到内部的
        # _parent_frame，但**没有**代理 tkraise —— 用 tkraise 只会把 canvas 里的
        # 那个 Frame 提上来，屏幕上一点变化都没有（「点了日志还是对话」就是这么来的）。
        try:
            if self.current_tab == "run":
                self.log_view.lift()
                self.chat_area.lower()
            else:
                self.chat_area.lift()
                self.log_view.lower()
        except Exception:
            pass

    def _load_semantic(self):
        if self._on_load_semantic:
            self._on_load_semantic()

    def render_log(self):
        """按日志重放全部消息（界面重建后调用）。"""
        self.clear()
        if not self._log:
            self._placeholder()
            return
        for item in self._log:
            kind, payload = item[0], item[1]
            tag = item[2] if len(item) > 2 else ""
            if kind == "user":
                self._draw_user(payload)
            elif kind == "text":
                self._draw_text(payload)
            elif kind == "error":
                self._draw_error(payload)
            elif kind == "sql":
                self._draw_sql(payload, tag)

    def _placeholder(self):
        lbl = ctk.CTkLabel(
            self.messages,
            text=i18n.t("chat.placeholder"),
            font=self._fonts.small, text_color=T.TEXT_3, justify="left",
        )
        lbl.pack(anchor="w", padx=8, pady=8)

    def _scroll_bottom(self):
        def _do():
            try:
                if self.messages.winfo_exists():
                    self.messages._parent_canvas.yview_moveto(1.0)
            except Exception:
                pass  # 面板已被销毁（如语言切换重建），忽略
        try:
            self.after(60, _do)
        except Exception:
            pass

    def _on_enter(self, event=None):
        self._send()
        return "break"

    def _send(self):
        if self._thinking:
            return
        text = self.input.get("1.0", "end-1c").strip()
        if not text:
            return
        self.input.delete("1.0", "end")
        if self._on_send:
            self._on_send(text)

    def _clear(self):
        if self._on_clear:
            self._on_clear()

    # ---------- 绘制原语 ----------
    def _draw_user(self, text):
        self._clear_placeholder_if_needed()
        bubble = ctk.CTkFrame(self.messages, fg_color=T.ACCENT_SOFT,
                              corner_radius=T.RADIUS_SM)
        ctk.CTkLabel(bubble, text=text, font=self._fonts.body,
                     text_color=T.TEXT, justify="left", wraplength=200).pack(
            padx=10, pady=8)
        bubble.pack(anchor="e", padx=8, pady=4)
        self._scroll_bottom()

    def _draw_text(self, text):
        self._clear_placeholder_if_needed()
        bubble = ctk.CTkFrame(self.messages, fg_color=T.SURFACE_2,
                              corner_radius=T.RADIUS_SM)
        ctk.CTkLabel(bubble, text=text, font=self._fonts.body,
                     text_color=T.TEXT, justify="left", wraplength=200).pack(
            padx=10, pady=8)
        bubble.pack(anchor="w", padx=8, pady=4)
        self._scroll_bottom()

    def _draw_error(self, text):
        self._clear_placeholder_if_needed()
        bubble = ctk.CTkFrame(self.messages, fg_color=T.ERROR_SOFT,
                              corner_radius=T.RADIUS_SM)
        ctk.CTkLabel(bubble, text=text, font=self._fonts.small,
                     text_color=T.ERROR, justify="left", wraplength=200).pack(
            padx=10, pady=8)
        bubble.pack(anchor="w", padx=8, pady=4)
        self._scroll_bottom()

    def _draw_sql(self, sql, tag=""):
        self._clear_placeholder_if_needed()
        wrap = ctk.CTkFrame(self.messages, fg_color="transparent")
        wrap.pack(anchor="w", padx=4, pady=4, fill="x")
        if tag:
            ctk.CTkLabel(
                wrap, text=tag, font=self._fonts.tiny, text_color=T.WARNING,
                fg_color=T.WARNING_SOFT, corner_radius=4, anchor="w",
            ).pack(fill="x", padx=4, pady=(0, 3))
        code = ctk.CTkTextbox(
            wrap, height=90, wrap="word", font=self._fonts.mono_sm,
            fg_color=T.CODE_BG, text_color=T.CODE_TEXT,
            border_width=1, border_color=T.BORDER, corner_radius=T.RADIUS_SM,
        )
        code.insert("1.0", sql)
        code.configure(state="disabled")
        code.pack(fill="x", padx=4, pady=(0, 4))
        btns = ctk.CTkFrame(wrap, fg_color="transparent")
        btns.pack(fill="x", padx=4)
        PrimaryButton(btns, text=i18n.t("chat.adopt_run"), height=26,
                      command=lambda: self._adopt(sql, run=True)).pack(side="left")
        SubtleButton(btns, text=i18n.t("chat.adopt_only"), height=26, width=88,
                     command=lambda: self._adopt(sql, run=False)).pack(side="left", padx=(6, 0))
        self._scroll_bottom()

    def _adopt(self, sql, run):
        if run and self._on_adopt_run:
            self._on_adopt_run(sql)
        elif not run and self._on_adopt_only:
            self._on_adopt_only(sql)

    def _clear_placeholder_if_needed(self):
        children = self.messages.winfo_children()
        if len(children) == 1 and isinstance(children[0], ctk.CTkLabel):
            children[0].destroy()

    # ---------- 对外 API ----------
    def clear(self):
        for w in self.messages.winfo_children():
            w.destroy()

    def reset(self):
        """清空对话并恢复占位提示（日志由 App 同步清空）。"""
        self._log.clear()
        self.clear()
        self._placeholder()

    def set_status(self, text: str):
        self.status_label.configure(text=text)

    def set_semantic_name(self, text: str):
        self.semantic_label.configure(
            text=text or i18n.t("chat.semantic_none"))

    def get_tab(self):
        return self.current_tab

    def set_tab(self, tab):
        """语言重建后恢复 Tab；CTkSegmentedButton.set 会触发 command。"""
        self.current_tab = self._tab_value(tab)
        value = (i18n.t("log.tab.run") if self.current_tab == "run"
                 else i18n.t("log.tab.chat"))
        try:
            self.tab_bar.set(value)
        except Exception:
            pass
        self._apply_tab()

    def refresh_logs(self, runs):
        """刷新日志视图（runs 为 App 内存中的 Run 列表）。"""
        self.log_view.render(runs)

    def set_thinking(self, thinking: bool):
        self._thinking = thinking
        if thinking:
            self.send_btn.configure(state="disabled", text=i18n.t("chat.sending"))
            self.input.configure(state="disabled")
        else:
            self.send_btn.configure(state="normal", text=i18n.t("chat.send"))
            self.input.configure(state="normal")
            self.input.focus()

    def add_user(self, text: str):
        self._log.append(("user", text, ""))
        self._draw_user(text)

    def add_text(self, text: str):
        self._log.append(("text", text, ""))
        self._draw_text(text)

    def add_error(self, text: str):
        self._log.append(("error", text, ""))
        self._draw_error(text)

    def add_sql(self, sql: str, tag: str = "", echo: str = ""):
        """SQL 气泡；tag=兜底标注，echo=命中口径回显（单独一行显示在气泡上方）。"""
        self._clear_placeholder_if_needed()
        if echo:
            self._log.append(("text", echo, ""))
            self._draw_text(echo)
        self._log.append(("sql", sql, tag))
        self._draw_sql(sql, tag)

    def apply_theme(self):
        pass  # 颜色均为主题令牌，随 appearance mode 自动切换
