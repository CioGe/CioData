# -*- coding: utf-8 -*-
"""
数据处理页 · 帮助窗口：列代号 / 右键菜单 / 拖动换序 / 计算列 的速查说明。
内容全部来自 i18n（中英双语），selfcheck 会校验键集合一致。
"""

from __future__ import annotations

import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder, PrimaryButton
import i18n


class HelpWindow(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        self._fonts = FontsHolder.get()
        self.title(i18n.t("help.title"))
        self.configure(fg_color=T.BG)
        self.geometry("620x520")
        self.minsize(420, 320)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(30, self._grab)

        ctk.CTkLabel(self, text=i18n.t("help.title"), font=self._fonts.title,
                     text_color=T.TEXT, anchor="w").pack(fill="x",
                                                         padx=18, pady=(14, 4))
        body = ctk.CTkTextbox(self, font=self._fonts.small,
                              fg_color=T.SURFACE, text_color=T.TEXT,
                              border_width=1, border_color=T.BORDER,
                              wrap="word")
        body.pack(fill="both", expand=True, padx=18, pady=(4, 8))
        body.insert("1.0", i18n.t("help.content"))
        body.configure(state="disabled")

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(0, 14))
        PrimaryButton(bar, text=i18n.t("common.ok"), width=96, height=32,
                      command=self.destroy).pack(side="right")

    def _grab(self):
        try:
            self.grab_set()
            self.lift()
            self.focus_force()
        except Exception:
            pass


def show_help(master):
    HelpWindow(master)
