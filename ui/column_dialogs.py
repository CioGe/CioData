# -*- coding: utf-8 -*-
"""
数据处理页 · 列操作对话框

RenameColumnDialog：重命名列（列代号保持不变，公式不碎）。
CalcColumnDialog：新增计算列——字母代号公式 + 实时校验 + 预览。

全部是模态 CTkToplevel，返回结果或 None（取消）。
"""

from __future__ import annotations

import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder, PrimaryButton, SubtleButton
import calc_columns
import i18n

# 可一键插入的运算符 / 函数片段（点击插入到光标处，省得手打）
_FN_CHIPS = ["+", "-", "*", "/", "(", ")", "ROUND(", "ABS(", "COALESCE(",
             "IFNULL(", "UPPER(", "LOWER(", "LENGTH(", "SUBSTR(", "SUM(", "AVG("]


def _f():
    return FontsHolder.get()


class _ValidationBlocked(Exception):
    """确定时校验不过：弹窗保持打开，错误已亮在界面上。"""


class _BaseDialog(ctk.CTkToplevel):
    """小号模态框（比 dashboard_dialogs 的简单，够用就好）。"""

    def __init__(self, master, title, width=520):
        super().__init__(master)
        self.result = None
        self._fonts = _f()
        self._want_w = width
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.configure(fg_color=T.BG)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        # 居中推迟到子类控件都 pack 完再量高度，否则窗口会被固定在
        # 控件还没创建时的高度上，内容被截掉
        self.after(60, self._center_now)
        self.after(70, self._grab)

    def _center_now(self):
        try:
            self.update_idletasks()
            master = self.master
            w = self._want_w
            h = max(self.winfo_reqheight(), 200)
            mx, my = master.winfo_rootx(), master.winfo_rooty()
            mw, mh = master.winfo_width(), master.winfo_height()
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            w = min(w, sw - 60)
            h = min(h, sh - 100)
            x = max(20, min(mx + (mw - w) // 2, sw - w - 20))
            y = max(10, min(my + (mh - h) // 2, sh - h - 40))
            self.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _grab(self):
        try:
            self.grab_set()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def show(self):
        self.wait_window()
        return self.result

    def _ok(self):
        try:
            self.result = self._collect()
        except _ValidationBlocked:
            self.bell()
            return
        self._close()

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()

    def _collect(self):
        return None

    def footer(self, parent, ok_text=None, extra_text=None, extra_cmd=None):
        bar = ctk.CTkFrame(parent, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(8, 14))
        PrimaryButton(bar, text=ok_text or i18n.t("common.ok"),
                      command=self._ok, width=96, height=32).pack(side="right")
        SubtleButton(bar, text=i18n.t("common.cancel"), command=self._cancel,
                     width=96, height=32).pack(side="right", padx=(0, 8))
        if extra_text and extra_cmd:
            SubtleButton(bar, text=extra_text, width=96, height=32,
                         command=extra_cmd).pack(side="left")
        return bar

    def err_label(self, parent):
        lab = ctk.CTkLabel(parent, text="", font=self._fonts.small,
                           text_color=T.ERROR, anchor="w", wraplength=460,
                           justify="left")
        lab.pack(fill="x", pady=(4, 0))
        return lab


class RenameColumnDialog(_BaseDialog):
    """重命名列。返回新列名（str）或 None。"""

    def __init__(self, master, col, letter, existing_columns):
        super().__init__(master, i18n.t("dt.rename_title"), width=460)
        self._col = str(col)
        self._existing = [str(c) for c in existing_columns]
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=6, pady=(14, 0))

        ctk.CTkLabel(body, text=i18n.t("dt.rename_prefix", old=self._col,
                                       letter=letter or "-"),
                     font=self._fonts.small, text_color=T.TEXT_2,
                     anchor="w", justify="left").pack(fill="x")
        ctk.CTkLabel(body, text=i18n.t("dt.rename_label"),
                     font=self._fonts.small, text_color=T.TEXT_2,
                     anchor="w").pack(fill="x", pady=(10, 2))
        self.entry = ctk.CTkEntry(body, height=32, font=self._fonts.mono,
                                  border_width=1, border_color=T.BORDER,
                                  fg_color=T.SURFACE, text_color=T.TEXT)
        self.entry.pack(fill="x")
        self.entry.insert(0, self._col)
        self.entry.bind("<Return>", lambda e: self._ok())
        self.err = self.err_label(body)
        self.footer(body, ok_text=i18n.t("dt.rename_btn"))
        self.after(60, lambda: (self.entry.focus(),
                                self.entry.select_range(0, "end")))

    def _validate(self):
        # 重命名允许沿用原名（等于没改）；只拦「改成另一个已存在的名字」
        others = [c for c in self._existing if c != self._col]
        ok, msg = calc_columns.validate_new_column_name(self.entry.get(), others)
        self.err.configure(text="" if ok else msg)
        return ok, msg

    def _collect(self):
        ok, msg = self._validate()
        if not ok:
            raise _ValidationBlocked(msg)
        return self.entry.get().strip()


class CalcColumnDialog(_BaseDialog):
    """新增计算列。返回 (新列名, 公式) 或 None。

    letters: {列名: 字母代号}
    preview_fn(formula) -> (预览文本, 错误)  由 App 提供（跑真实 SQL 取前几行）
    """

    def __init__(self, master, letters, existing_columns, preview_fn=None):
        super().__init__(master, i18n.t("dt.calc_title"), width=560)
        self._letters = {str(k): str(v) for k, v in (letters or {}).items()}
        self._existing = [str(c) for c in existing_columns]
        self._preview_fn = preview_fn
        self._hint_text = ""

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=6, pady=(14, 0))

        ctk.CTkLabel(body, text=i18n.t("dt.calc_formula"),
                     font=self._fonts.small, text_color=T.TEXT_2,
                     anchor="w").pack(fill="x")
        self.formula = ctk.CTkEntry(body, height=34, font=self._fonts.mono,
                                    border_width=1, border_color=T.BORDER,
                                    fg_color=T.SURFACE, text_color=T.TEXT,
                                    placeholder_text=i18n.t("dt.calc_ph"))
        self.formula.pack(fill="x", pady=(2, 4))
        self.formula.bind("<KeyRelease>", lambda e: self._validate(silent=True))

        # 代号 chips：点击插入，hover 时在提示行显示对应列名
        chips = ctk.CTkFrame(body, fg_color="transparent")
        chips.pack(fill="x")
        self._build_letter_chips(chips)
        fnchips = ctk.CTkFrame(body, fg_color="transparent")
        fnchips.pack(fill="x", pady=(4, 0))
        self._build_fn_chips(fnchips)

        ctk.CTkLabel(body, text=i18n.t("dt.calc_name"),
                     font=self._fonts.small, text_color=T.TEXT_2,
                     anchor="w").pack(fill="x", pady=(10, 2))
        self.name = ctk.CTkEntry(body, height=32, font=self._fonts.mono,
                                 border_width=1, border_color=T.BORDER,
                                 fg_color=T.SURFACE, text_color=T.TEXT)
        self.name.pack(fill="x")

        self.err = self.err_label(body)
        self.hint = ctk.CTkLabel(body, text="", font=self._fonts.small,
                                 text_color=T.TEXT_2, anchor="w",
                                 wraplength=500, justify="left")
        self.hint.pack(fill="x", pady=(6, 0))
        self.preview = ctk.CTkLabel(body, text="", font=self._fonts.mono,
                                    text_color=T.TEXT, anchor="w",
                                    wraplength=500, justify="left")
        self.preview.pack(fill="x", pady=(2, 0))

        self.footer(body, ok_text=i18n.t("dt.calc_btn"),
                    extra_text=i18n.t("dt.calc_preview_btn"),
                    extra_cmd=self._do_preview)
        self.formula.focus()

    # ---------- chips ----------
    def _build_letter_chips(self, parent):
        items = sorted(self._letters.items(), key=lambda kv: (len(kv[1]), kv[1]))
        for col, letter in items:
            btn = SubtleButton(parent, text=letter, width=34, height=26,
                               command=lambda _l=letter: self._insert(_l))
            btn.pack(side="left", padx=(0, 4), pady=2)
            btn.bind("<Enter>", lambda e, _c=col, _l=letter: self._show_hint(
                i18n.t("dt.calc_letter_tip", letter=_l, col=_c)))
            btn.bind("<Leave>", lambda e: self._show_hint(""))

    def _build_fn_chips(self, parent):
        for fn in _FN_CHIPS:
            SubtleButton(parent, text=fn, width=max(34, len(fn) * 9 + 12),
                         height=26,
                         command=lambda _f=fn: self._insert(_f)).pack(
                side="left", padx=(0, 4), pady=2)

    def _show_hint(self, text):
        self._hint_text = text
        self.hint.configure(text=text)

    def _insert(self, text):
        self.formula.insert(self.formula.index("insert"), text)
        self.formula.focus()
        self._validate(silent=True)

    # ---------- 校验 / 预览 ----------
    def _validate(self, silent=False):
        ok, msg = calc_columns.validate_formula(self.formula.get(), self._letters)
        self.err.configure(text="" if ok else msg)
        return ok, msg

    def _do_preview(self):
        ok, msg = self._validate()
        if not ok:
            self.preview.configure(text=i18n.t("dt.calc_preview_err", err=msg),
                                   text_color=T.ERROR)
            return
        if not self._preview_fn:
            return
        try:
            text, err = self._preview_fn(self.formula.get().strip())
        except Exception as e:
            text, err = None, str(e)
        if err:
            self.preview.configure(text=i18n.t("dt.calc_preview_err", err=err),
                                   text_color=T.ERROR)
        else:
            self.preview.configure(text=i18n.t("dt.calc_preview_ok",
                                               vals=text or ""),
                                   text_color=T.TEXT)

    def _collect(self):
        okf, msgf = self._validate()
        if not okf:
            raise _ValidationBlocked(msgf)
        okn, msgn = calc_columns.validate_new_column_name(
            self.name.get(), self._existing)
        if not okn:
            raise _ValidationBlocked(msgn)
        return (self.name.get().strip(), self.formula.get().strip())
