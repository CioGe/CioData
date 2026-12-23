# -*- coding: utf-8 -*-
"""
运行日志视图：一次提问 = 一条 Run，每个 Run 内按 Step 竖排折叠卡片。

纯展示组件，不碰 App 状态；Run 由工作线程组装成 dict 后经主线程传入。
内容仅存内存，关闭程序即清空（不写 settings、不落文件）。
"""

import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder
import i18n

LONG_TEXT = 3000


class RunLogView(ctk.CTkScrollableFrame):
    """运行日志列表（最新在最下，与 AI 对话一致）。"""

    def __init__(self, master, **kw):
        super().__init__(
            master, fg_color="transparent", corner_radius=0,
            scrollbar_button_color=T.BORDER_STRONG, **kw,
        )
        self._fonts = FontsHolder.get()
        self._runs = []
        self._open = set()      # "runid|stepIndex" —— 重绘时保留用户展开的步骤
        self._placeholder()

    # ---------- 对外 API ----------
    def render(self, runs):
        """用完整的 Run 列表重绘（生成过程中每来一步就会重绘一次）。

        顺序与 AI 对话一致：旧在上、新在下。重绘前记录用户是否贴在底部，
        贴底才跟随滚动到最新——生成过程中能看到步骤长出来，但用户主动
        上翻看历史时不打扰。
        """
        try:
            at_bottom = self._parent_canvas.yview()[1] >= 0.98
        except Exception:
            at_bottom = True
        for w in self.winfo_children():
            w.destroy()
        self._runs = list(runs or [])
        if not self._runs:
            self._placeholder()
            return
        for run in self._runs:
            if isinstance(run, dict):
                self._draw_run(run)
        if at_bottom:
            self._scroll_bottom()

    def _scroll_bottom(self):
        def _do():
            try:
                if self.winfo_exists():
                    self._parent_canvas.yview_moveto(1.0)
            except Exception:
                pass  # 面板已被销毁（如语言切换重建），忽略
        try:
            self.after(60, _do)
        except Exception:
            pass

    def _placeholder(self):
        ctk.CTkLabel(
            self, text=i18n.t("log.empty"), font=self._fonts.small,
            text_color=T.TEXT_3, justify="left", wraplength=250,
        ).pack(anchor="w", padx=8, pady=10)

    # ---------- 绘制 ----------
    def _draw_run(self, run):
        card = ctk.CTkFrame(
            self, fg_color=T.SURFACE, border_width=1,
            border_color=T.BORDER, corner_radius=T.RADIUS_SM,
        )
        card.pack(fill="x", padx=6, pady=(0, 8))

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=8, pady=(7, 2))
        mode = run.get("mode", "fallback")
        compiled = mode == "compiled"
        running = not run.get("done", True)
        if running:
            badge = i18n.t("log.running")
            badge_fg, badge_bg = T.ACCENT, T.ACCENT_SOFT
        elif compiled:
            badge = i18n.t("log.step.4")
            badge_fg, badge_bg = T.SUCCESS, T.SUCCESS_SOFT
        else:
            badge = i18n.t("log.step.fallback")
            badge_fg, badge_bg = T.WARNING, T.WARNING_SOFT
        ctk.CTkLabel(
            top, text=badge, font=self._fonts.tiny,
            text_color=badge_fg, fg_color=badge_bg,
            corner_radius=4, padx=5, pady=1,
        ).pack(side="left")

        steps = run.get("steps", [])
        if not isinstance(steps, list):
            steps = []
        total = 0
        for s in steps:
            try:
                total += int(s.get("ms", 0))
            except (TypeError, ValueError):
                pass
        meta = i18n.t("log.meta", n=len(steps), ms=total)
        ctk.CTkLabel(top, text="%s · %s" % (str(run.get("time", "")), meta),
                     font=self._fonts.tiny, text_color=T.TEXT_3).pack(side="right")

        question = str(run.get("question", ""))
        short = question if len(question) <= 80 else question[:77] + "..."
        ctk.CTkLabel(
            card, text=short, font=self._fonts.small, text_color=T.TEXT,
            anchor="w", justify="left", wraplength=260,
        ).pack(fill="x", padx=8, pady=(2, 6))

        rid = str(run.get("id", "")) or str(run.get("time", ""))
        for i, step in enumerate(steps):
            if isinstance(step, dict):
                self._draw_step(card, step, "%s|%d" % (rid, i))

    def _draw_step(self, parent, step, key=""):
        title = str(step.get("title", ""))
        status = step.get("status", "ok")
        ms = step.get("ms", 0)
        try:
            ms = int(ms)
        except (TypeError, ValueError):
            ms = 0
        inp = str(step.get("input", ""))
        out = str(step.get("output", ""))
        chars = len(inp) + len(out)

        color = T.SUCCESS if status == "ok" else (
            T.ERROR if status == "fail" else T.TEXT_3)
        mark = "✓" if status == "ok" else ("✕" if status == "fail" else "–")
        extra = " · %d字" % chars if chars > LONG_TEXT else ""
        label = "%s %s · %d ms%s" % (mark, title, ms, extra)

        outer = ctk.CTkFrame(
            parent, fg_color=T.SURFACE_2, corner_radius=T.RADIUS_SM,
            border_width=1, border_color=T.BORDER,
        )
        outer.pack(fill="x", padx=6, pady=(0, 4))

        state = {"open": key in self._open}
        detail = ctk.CTkFrame(outer, fg_color="transparent")

        def toggle():
            state["open"] = not state["open"]
            if state["open"]:
                self._open.add(key)
                detail.pack(fill="x", padx=6, pady=(2, 6))
                btn.configure(text_color=T.ACCENT)
            else:
                self._open.discard(key)
                detail.pack_forget()
                btn.configure(text_color=color)

        btn = ctk.CTkButton(
            outer, text=label, command=toggle, height=24, anchor="w",
            font=self._fonts.tiny, text_color=color, fg_color="transparent",
            hover_color=T.HOVER, corner_radius=4,
        )
        btn.pack(fill="x", padx=4, pady=(3, 1))

        self._text_block(detail, i18n.t("log.input"), inp, height=64)
        self._text_block(detail, i18n.t("log.output"), out, height=80)

        if state["open"]:
            detail.pack(fill="x", padx=6, pady=(2, 6))
            btn.configure(text_color=T.ACCENT)

    def _text_block(self, parent, caption, content, height):
        ctk.CTkLabel(parent, text=caption, font=self._fonts.tiny,
                     text_color=T.TEXT_2, anchor="w").pack(fill="x", pady=(4, 1))
        box = ctk.CTkTextbox(
            parent, height=height, wrap="word", font=self._fonts.mono_sm,
            fg_color=T.CODE_BG, text_color=T.CODE_TEXT,
            border_width=1, border_color=T.BORDER,
            corner_radius=T.RADIUS_SM,
        )
        box.insert("1.0", content or "")
        box.configure(state="disabled")
        box.pack(fill="x")
