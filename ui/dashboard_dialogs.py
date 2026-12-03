# -*- coding: utf-8 -*-
"""
数据展示页 · 配置对话框

三类插入/编辑面板：数值卡、图表、透视表，以及通用的多选值面板。
全部是模态 CTkToplevel，返回配置 dict 或 None（取消）。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import colorchooser

import customtkinter as ctk

from . import theme as T
from . import dash_chart as DC
from .widgets import FontsHolder, PrimaryButton, SubtleButton, pickable_families
import dashboard as DB
import i18n

_W = 620
_PREVIEW_H = 210
_SIZE_CHOICES = ("8", "9", "10", "11", "12", "14", "16", "18", "20", "24", "28", "32")
_LABEL_SIZES = ("6", "7", "8", "9", "10", "11", "12", "14", "16", "18")
_SWATCHES = ("#5254E8", "#0EA5E9", "#10B981", "#F59E0B", "#EF4444",
             "#8B5CF6", "#14B8A6", "#EC4899", "#84CC16", "#64748B")


def _f():
    return FontsHolder.get()


def _chart_style(lang="zh"):
    idx = 0 if ctk.get_appearance_mode() == "Light" else 1
    return {"surface": T.SURFACE[idx], "text": T.TEXT[idx],
            "muted": T.TEXT_2[idx], "grid": T.BORDER[idx], "lang": lang}


# ============================================================
# 基础模态框
# ============================================================
class ModalDialog(ctk.CTkToplevel):
    def __init__(self, master, title, width=_W, height=620):
        super().__init__(master)
        self.result = None
        self._fonts = _f()
        self.title(title)
        # 可拉伸 / 最大化：小屏放不下时用户能把窗口拉大，双击标题栏即全屏
        self.resizable(True, True)
        self.minsize(320, 260)
        self.transient(master)
        self.configure(fg_color=T.BG)
        self._center(master, width, height)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(30, self._grab)

    def _grab(self):
        try:
            self.grab_set()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _center(self, master, w, h):
        try:
            self.update_idletasks()
            mx, my = master.winfo_rootx(), master.winfo_rooty()
            mw, mh = master.winfo_width(), master.winfo_height()
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            # 屏幕放不下就贴边裁掉：宁可让内容进滚动条，也不能把窗口截没
            w = max(320, min(w, sw - 60))
            h = max(260, min(h, sh - 100))
            x = max(20, min(mx + (mw - w) // 2, sw - w - 20))
            y = max(10, min(my + (mh - h) // 2, sh - h - 40))
            self.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            self.geometry(f"{w}x{h}")

    def show(self):
        self.wait_window()
        return self.result

    def _ok(self):
        self.result = self._collect()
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

    # ---------- 通用控件 ----------
    def footer(self, parent, padx=18):
        """底部按钮条。

        parent 是滚动区时传 padx=0 —— 滚动区自己已经有 18px 内边距，
        再套一层就变成 36px，按钮会明显比内容缩进一截。
        """
        bar = ctk.CTkFrame(parent, fg_color="transparent")
        bar.pack(fill="x", padx=padx, pady=(8, 14))
        PrimaryButton(bar, text=i18n.t("common.ok"), command=self._ok,
                      width=96, height=32).pack(side="right")
        SubtleButton(bar, text=i18n.t("common.cancel"), command=self._cancel,
                     width=96, height=32).pack(side="right", padx=(0, 8))
        return bar

    def label(self, parent, text, top=9):
        return ctk.CTkLabel(parent, text=text, font=self._fonts.small,
                            text_color=T.TEXT_2, anchor="w").pack(fill="x", pady=(top, 2))

    def combo(self, parent, values, value, command=None, width=200, height=30):
        vals = [str(v) for v in (values or [])] or [""]
        var = ctk.StringVar(value=str(value) if str(value) in vals else vals[0])
        menu = ctk.CTkOptionMenu(
            parent, values=vals, variable=var, width=width, height=height,
            font=self._fonts.small, dropdown_font=self._fonts.small,
            fg_color=T.SURFACE_2, button_color=T.SURFACE_2,
            button_hover_color=T.HOVER, text_color=T.TEXT,
            command=(lambda _v: command(var.get())) if command else None,
        )
        menu._cio_var = var
        return menu

    def entry(self, parent, value="", width=200, height=30, placeholder=""):
        e = ctk.CTkEntry(parent, width=width, height=height,
                         fg_color=T.SURFACE_2, border_color=T.BORDER,
                         font=self._fonts.small, placeholder_text=placeholder)
        if value not in (None, ""):
            e.insert(0, str(value))
        return e


def _agg_values():
    return [i18n.t(f"dash.agg.{a}") for a in DB.AGG_OPS]


def _agg_from_label(label):
    for a in DB.AGG_OPS:
        if i18n.t(f"dash.agg.{a}") == label:
            return a
    return "sum"


def _cond_values():
    return [i18n.t(f"dash.cond.{o}") for o in DB.COND_OPS]


def _cond_from_label(label):
    for o in DB.COND_OPS:
        if i18n.t(f"dash.cond.{o}") == label:
            return o
    return "none"


def _text_values():
    return [i18n.t(f"dash.text.{m}") for m in DB.TEXT_MODES]


def _text_from_label(label):
    for m in DB.TEXT_MODES:
        if i18n.t(f"dash.text.{m}") == label:
            return m
    return "contains"


# ============================================================
# 多选面板（Filter 取值 / 透视行字段）
# ============================================================
class MultiPickDialog(ModalDialog):
    def __init__(self, master, title, options, selected=None, searchable=False):
        super().__init__(master, title, width=420, height=560)
        self._options = [str(o) for o in options]
        self._selected = set(str(s) for s in (selected or []))
        self._vars = {}
        self._searchable = searchable
        self._query = ""

        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=16, pady=(14, 4))

        if searchable:
            self.search = self.entry(wrap, "", width=380)
            self.search.pack(fill="x", pady=(0, 8))
            self.search.bind("<KeyRelease>", lambda _e: self._refilter())

        tools = ctk.CTkFrame(wrap, fg_color="transparent")
        tools.pack(fill="x", pady=(0, 6))
        SubtleButton(tools, text=i18n.t("dash.pick_all"),
                     command=lambda: self._bulk(True), width=72, height=26).pack(side="left")
        SubtleButton(tools, text=i18n.t("dash.pick_none"),
                     command=lambda: self._bulk(False), width=72, height=26).pack(side="left", padx=6)
        self.count_label = ctk.CTkLabel(tools, text="", font=self._fonts.tiny,
                                        text_color=T.TEXT_3)
        self.count_label.pack(side="right")

        self.list_box = ctk.CTkScrollableFrame(wrap, fg_color=T.SURFACE_2,
                                               border_width=1, border_color=T.BORDER)
        self.list_box.pack(fill="both", expand=True)
        self._render_list()
        self.footer(self)

    def _render_list(self):
        for w in self.list_box.winfo_children():
            w.destroy()
        self._vars.clear()
        q = self._query.strip().lower()
        shown = 0
        for opt in self._options:
            if q and q not in opt.lower():
                continue
            var = ctk.BooleanVar(value=opt in self._selected)
            cb = ctk.CTkCheckBox(
                self.list_box, text=opt, variable=var, font=self._fonts.small,
                text_color=T.TEXT, checkbox_width=16, checkbox_height=16,
                command=lambda o=opt, v=var: self._toggle(o, v),
            )
            cb.pack(anchor="w", padx=8, pady=2)
            self._vars[opt] = var
            shown += 1
        if not shown:
            ctk.CTkLabel(self.list_box, text=i18n.t("dash.pick_empty"),
                         font=self._fonts.small, text_color=T.TEXT_3).pack(pady=12)
        self._update_count()

    def _toggle(self, opt, var):
        if var.get():
            self._selected.add(opt)
        else:
            self._selected.discard(opt)
        self._update_count()

    def _bulk(self, on):
        for opt, var in self._vars.items():
            var.set(on)
            if on:
                self._selected.add(opt)
            else:
                self._selected.discard(opt)
        self._update_count()

    def _update_count(self):
        try:
            self.count_label.configure(text=i18n.t("dash.pick_count", n=len(self._selected)))
        except Exception:
            pass

    def _refilter(self):
        self._query = self.search.get()
        self._render_list()

    def _collect(self):
        # 保持原始顺序，结果稳定可复现
        return [o for o in self._options if o in self._selected]


# ============================================================
# 数值卡
# ============================================================
class ValueConfigDialog(ModalDialog):
    def __init__(self, master, df, spec=None, lang="zh"):
        super().__init__(master, i18n.t("dash.value.dialog"), width=_W, height=700)
        self._df = df
        self._lang = lang
        self._spec = dict(spec or DB.default_value_spec())
        self._columns = DB.column_options(df) if df is not None else []
        self._col_names = [c["name"] for c in self._columns]

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=(14, 0))

        self.label(body, i18n.t("dash.field.name"), top=0)
        self.name_entry = self.entry(body, self._spec.get("label", ""), width=560)
        self.name_entry.pack(fill="x")

        self.label(body, i18n.t("dash.value.kind"))
        self.kind_seg = ctk.CTkSegmentedButton(
            body, values=[i18n.t("dash.value.abs"), i18n.t("dash.value.pct")],
            font=self._fonts.small, command=lambda _v: self._on_kind(),
        )
        self.kind_seg.pack(fill="x")
        self.kind_seg.set(i18n.t("dash.value.pct" if self._spec.get("kind") == "pct"
                                 else "dash.value.abs"))

        self.host = ctk.CTkFrame(body, fg_color="transparent")
        self.host.pack(fill="both", expand=True, pady=(8, 0))

        # 汇总行与按钮必须在滚动区内：窗口被压矮时（小屏 / 用户拉小），
        # 滚动区外的控件滚不到，按钮就再也点不着
        self.preview = ctk.CTkLabel(body, text="", font=self._fonts.small,
                                    text_color=T.TEXT_2, anchor="w")
        self.preview.pack(fill="x", pady=(6, 0))
        self.footer(body, padx=0)

        self._build_block()

    def _on_kind(self):
        self._spec["kind"] = "pct" if self.kind_seg.get() == i18n.t("dash.value.pct") else "abs"
        self._build_block()

    def _is_pct(self):
        return self._spec.get("kind") == "pct"

    def _build_block(self):
        for w in self.host.winfo_children():
            w.destroy()
        if self._is_pct():
            self._build_abs(self.host, "left", i18n.t("dash.value.numerator"))
            ctk.CTkLabel(self.host, text="÷", font=(self._fonts.ui_family, 18, "bold"),
                         text_color=T.TEXT_3).pack(pady=2)
            self._build_abs(self.host, "right", i18n.t("dash.value.denominator"))
        else:
            self._build_abs(self.host, "abs", "")
        self._refresh_preview()

    def _build_abs(self, parent, key, title):
        box = ctk.CTkFrame(parent, fg_color=T.SURFACE, corner_radius=8,
                           border_width=1, border_color=T.BORDER)
        box.pack(fill="x", pady=4)
        if title:
            ctk.CTkLabel(box, text=title, font=self._fonts.small,
                         text_color=T.ACCENT, anchor="w").pack(fill="x", padx=12, pady=(8, 2))
        spec = self._spec if key == "abs" else self._spec.setdefault(key, {})

        row1 = ctk.CTkFrame(box, fg_color="transparent")
        row1.pack(fill="x", padx=12, pady=(6, 2))
        ctk.CTkLabel(row1, text=i18n.t("dash.field.column"), font=self._fonts.small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        col_menu = self.combo(row1, self._col_names,
                              spec.get("column", ""),
                              command=lambda v: (spec.__setitem__("column", v),
                                                 self._refresh_preview()),
                              width=300)
        col_menu.pack(side="left")

        row2 = ctk.CTkFrame(box, fg_color="transparent")
        row2.pack(fill="x", padx=12, pady=2)
        ctk.CTkLabel(row2, text=i18n.t("dash.field.agg"), font=self._fonts.small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        agg_menu = self.combo(row2, _agg_values(),
                              i18n.t(f"dash.agg.{spec.get('agg', 'sum')}"),
                              command=lambda v: (spec.__setitem__("agg", _agg_from_label(v)),
                                                 self._sync_text_mode(),
                                                 self._refresh_preview()),
                              width=140)
        agg_menu.pack(side="left")

        row3 = ctk.CTkFrame(box, fg_color="transparent")
        row3.pack(fill="x", padx=12, pady=2)
        ctk.CTkLabel(row3, text=i18n.t("dash.field.cond"), font=self._fonts.small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        cond_menu = self.combo(row3, _cond_values(),
                               i18n.t(f"dash.cond.{spec.get('op', 'none')}"),
                               command=lambda v: (spec.__setitem__("op", _cond_from_label(v)),
                                                  self._refresh_preview()),
                               width=140)
        cond_menu.pack(side="left")
        thr = self.entry(row3, spec.get("threshold", ""), width=120, placeholder="0")
        thr.pack(side="left", padx=(8, 0))
        thr.bind("<KeyRelease>", lambda _e: self._on_threshold(spec, thr))
        spec["_thr_widget"] = thr

        # 文本统计行：仅当聚合=计数时启用
        row4 = ctk.CTkFrame(box, fg_color="transparent")
        row4.pack(fill="x", padx=12, pady=(2, 8))
        ctk.CTkLabel(row4, text=i18n.t("dash.field.text_mode"), font=self._fonts.small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        tm = self.combo(row4, _text_values(),
                        i18n.t(f"dash.text.{spec.get('text_mode', 'contains')}"),
                        command=lambda v: (spec.__setitem__("text_mode", _text_from_label(v)),
                                           self._refresh_preview()),
                        width=180)
        tm.pack(side="left")
        spec["_tm_widget"] = row4
        spec["_tm_combo"] = tm
        self.after(0, self._sync_text_mode)

    def _on_threshold(self, spec, widget):
        spec["threshold"] = widget.get()
        self._refresh_preview()

    def _sync_text_mode(self):
        """只有聚合=计数时才显示「文本匹配方式」。"""
        for key in ("abs", "left", "right"):
            spec = self._spec if key == "abs" else self._spec.get(key)
            if not isinstance(spec, dict):
                continue
            row = spec.get("_tm_widget")
            if row is None:
                continue
            try:
                if spec.get("agg") == "count":
                    row.pack(fill="x", padx=12, pady=(2, 8))
                else:
                    row.pack_forget()
            except Exception:
                pass

    def _clean(self, spec):
        return {k: v for k, v in (spec or {}).items() if not k.startswith("_")}

    def _refresh_preview(self):
        spec = self._clean(self._spec)
        if self._is_pct():
            spec["left"] = self._clean(self._spec.get("left"))
            spec["right"] = self._clean(self._spec.get("right"))
        else:
            spec["kind"] = "abs"
        r = DB.value_card(self._df, spec, self._lang)
        if r.get("ok"):
            self.preview.configure(text=i18n.t("dash.value.preview",
                                               text=r["text"], hint=r.get("hint", "")),
                                   text_color=T.SUCCESS)
        else:
            self.preview.configure(text=i18n.t("dash.value.preview_err",
                                               err=i18n.t("dash.err." + str(r.get("error") or "no_data"))),
                                   text_color=T.ERROR)

    def _collect(self):
        spec = self._clean(self._spec)
        spec["label"] = self.name_entry.get().strip()
        spec["kind"] = "pct" if self._is_pct() else "abs"
        if spec["kind"] == "pct":
            spec["left"] = self._clean(self._spec.get("left"))
            spec["right"] = self._clean(self._spec.get("right"))
        spec["decimals"] = 1 if spec["kind"] == "pct" else 2
        return spec


# ============================================================
# 样式区块（图表 / 透视表共用）
# ============================================================
class _StyleBlock:
    """标题位置 / 标题字体字号 / 内容字体字号。

    改动直接写回 spec，再回调 on_change 让预览立刻跟新。留空字体表示
    「跟随界面字体」，这样用户换主题字体时卡片自动跟着变。
    """

    def __init__(self, dlg, parent, spec, on_change, body_label_key="dash.style.chart_body"):
        self.dlg = dlg
        self.spec = spec
        self._on_change = on_change
        fonts = pickable_families()
        ui = _f().ui_family
        self._fonts = ([ui] if ui not in fonts else []) + fonts
        st = DB.style_of(spec)

        box = ctk.CTkFrame(parent, fg_color=T.SURFACE, corner_radius=8,
                           border_width=1, border_color=T.BORDER)
        box.pack(fill="x", pady=(12, 2))
        ctk.CTkLabel(box, text=i18n.t("dash.style.title"), font=_f().small,
                     text_color=T.ACCENT, anchor="w").pack(fill="x", padx=12, pady=(8, 2))

        row1 = ctk.CTkFrame(box, fg_color="transparent")
        row1.pack(fill="x", padx=12, pady=2)
        ctk.CTkLabel(row1, text=i18n.t("dash.style.align"), font=_f().small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        self.align_seg = ctk.CTkSegmentedButton(
            row1, values=[i18n.t("dash.style.left"), i18n.t("dash.style.center"),
                          i18n.t("dash.style.right")],
            font=_f().small, command=self._on_align)
        self.align_seg.pack(side="left")
        self.align_seg.set(self._align_label(st["title_align"]))

        row2 = ctk.CTkFrame(box, fg_color="transparent")
        row2.pack(fill="x", padx=12, pady=2)
        ctk.CTkLabel(row2, text=i18n.t("dash.style.title_font"), font=_f().small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        dlg.combo(row2, self._fonts, st["title_font"] or ui,
                  command=lambda v: self._set("title_font", v),
                  width=176, height=28).pack(side="left", padx=(0, 6))
        dlg.combo(row2, _SIZE_CHOICES, str(st["title_size"]),
                  command=lambda v: self._set("title_size", v),
                  width=68, height=28).pack(side="left")

        row3 = ctk.CTkFrame(box, fg_color="transparent")
        row3.pack(fill="x", padx=12, pady=(2, 8))
        ctk.CTkLabel(row3, text=i18n.t(body_label_key), font=_f().small,
                     text_color=T.TEXT_2, width=76, anchor="w").pack(side="left")
        dlg.combo(row3, self._fonts, st["body_font"] or ui,
                  command=lambda v: self._set("body_font", v),
                  width=176, height=28).pack(side="left", padx=(0, 6))
        dlg.combo(row3, _SIZE_CHOICES, str(st["body_size"]),
                  command=lambda v: self._set("body_size", v),
                  width=68, height=28).pack(side="left")

    @staticmethod
    def _align_label(align):
        key = {"left": "dash.style.left",
               "center": "dash.style.center",
               "right": "dash.style.right"}.get(align, "dash.style.left")
        return i18n.t(key)

    def _on_align(self, label):
        for a in DB.TITLE_ALIGNS:
            if self._align_label(a) == label:
                self._set("title_align", a)
                return

    def _set(self, key, value):
        if key in ("title_size", "body_size"):
            try:
                value = int(value)
            except Exception:
                return
        self.spec[key] = value
        try:
            self._on_change()
        except Exception:
            pass


# ============================================================
# 图表
# ============================================================
class ChartConfigDialog(ModalDialog):
    def __init__(self, master, df, spec=None, lang="zh"):
        super().__init__(master, i18n.t("dash.chart.dialog"), width=720, height=840)
        self._df = df
        self._lang = lang
        s = dict(DB.default_chart_spec())
        s.update(spec or {})
        self._spec = s
        self._columns = DB.column_options(df) if df is not None else []
        self._col_names = [""] + [c["name"] for c in self._columns]
        self._numeric = [c["name"] for c in self._columns if c["numeric"]]
        self._sel_key = None        # 当前选中的颜色槽位，如 "i3" / "s0"
        self._pv_job = None
        self._pv_ax = None
        self._pv_canvas = None
        self._last_data = {}
        self._drag = None           # 正在拖动的数值标注

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=(14, 0))
        self._body = body

        top = ctk.CTkFrame(body, fg_color="transparent")
        top.pack(fill="x")
        self.label(top, i18n.t("dash.field.name"), top=0)
        self.name_entry = self.entry(top, s.get("label", ""), width=250)
        self.name_entry.pack(side="left")
        ctk.CTkLabel(top, text=i18n.t("dash.field.type"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left", padx=(16, 4))
        self.type_menu = self.combo(
            top, [i18n.t(f"dash.ctype.{c}") for c in DB.CHART_TYPES],
            i18n.t(f"dash.ctype.{s.get('ctype', 'bar')}"),
            command=self._on_type, width=110)
        self.type_menu.pack(side="left")

        self.label(body, i18n.t("dash.field.axis"))
        self.axis_menu = self.combo(body, self._col_names, s.get("axis", ""),
                                    command=lambda v: (self._spec.__setitem__("axis", v),
                                                       self._refresh()), width=300)
        self.axis_menu.pack(fill="x")

        self.label(body, i18n.t("dash.field.legend"))
        self.legend_menu = self.combo(body, self._col_names, s.get("legend", ""),
                                      command=lambda v: (self._spec.__setitem__("legend", v),
                                                         self._refresh()), width=300)
        self.legend_menu.pack(fill="x")

        self._build_values(body)
        self._build_filters(body)

        self.label(body, i18n.t("dash.field.sort"))
        sort_row = ctk.CTkFrame(body, fg_color="transparent")
        sort_row.pack(fill="x")
        self.sort_menu = self.combo(
            sort_row, [i18n.t("dash.sort.desc"), i18n.t("dash.sort.asc"), i18n.t("dash.sort.none")],
            i18n.t(f"dash.sort.{s.get('sort', 'desc')}"),
            command=lambda v: (self._spec.__setitem__(
                "sort", {i18n.t("dash.sort.desc"): "desc",
                         i18n.t("dash.sort.asc"): "asc"}.get(v, "none")), self._refresh()),
            width=130)
        self.sort_menu.pack(side="left")
        ctk.CTkLabel(sort_row, text=i18n.t("dash.field.top_n"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left", padx=(14, 4))
        self.top_entry = self.entry(sort_row, s.get("top_n", 0), width=80)
        self.top_entry.pack(side="left")
        self.top_entry.bind("<KeyRelease>", lambda _e: self._on_top())

        # 样式：标题位置 / 字体 / 字号 / 图内文字
        self._style = _StyleBlock(self, body, self._spec, self._refresh)

        self._build_color_block()
        self._build_preview()

        # 汇总行与按钮也放进滚动区：小屏上滚动条要能带到窗口最底部
        # （否则按钮在滚动区外，窗口一矮就再也点不到）
        self.preview = ctk.CTkLabel(self._body, text="", font=self._fonts.tiny,
                                    text_color=T.TEXT_3, anchor="w", justify="left",
                                    wraplength=660)
        self.preview.pack(fill="x", pady=(2, 0))
        self.footer(self._body, padx=0)
        self._render_values()
        self._render_filters()
        self.after(60, self._refresh)

    # ---------- 类型 ----------
    def _on_type(self, label):
        for c in DB.CHART_TYPES:
            if i18n.t(f"dash.ctype.{c}") == label:
                self._spec["ctype"] = c
                break
        self._sel_key = None
        self._refresh()

    def _on_top(self):
        try:
            self._spec["top_n"] = max(0, int(self.top_entry.get().strip() or 0))
        except Exception:
            self._spec["top_n"] = 0
        self._refresh()

    # ---------- 度量 ----------
    def _build_values(self, parent):
        head = ctk.CTkFrame(parent, fg_color="transparent")
        head.pack(fill="x", pady=(12, 2))
        ctk.CTkLabel(head, text=i18n.t("dash.field.values"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left")
        SubtleButton(head, text=i18n.t("dash.add"), command=self._add_value,
                     width=64, height=24).pack(side="right")
        self.values_box = ctk.CTkFrame(parent, fg_color="transparent")
        self.values_box.pack(fill="x")

    def _add_value(self):
        col = self._numeric[0] if self._numeric else (self._col_names[1] if len(self._col_names) > 1 else "")
        self._spec.setdefault("values", []).append({"column": col, "agg": "sum"})
        self._render_values()
        self._refresh()

    def _render_values(self):
        for w in self.values_box.winfo_children():
            w.destroy()
        vals = self._spec.get("values") or []
        if not vals:
            ctk.CTkLabel(self.values_box, text=i18n.t("dash.need_value"),
                         font=self._fonts.tiny, text_color=T.WARNING).pack(anchor="w", pady=3)
            return
        for i, v in enumerate(vals):
            row = ctk.CTkFrame(self.values_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            self.combo(row, self._col_names[1:], v.get("column", ""),
                       command=lambda val, idx=i: (vals[idx].__setitem__("column", val),
                                                   self._refresh()),
                       width=220, height=28).pack(side="left")
            self.combo(row, _agg_values(), i18n.t(f"dash.agg.{v.get('agg', 'sum')}"),
                       command=lambda val, idx=i: (vals[idx].__setitem__("agg", _agg_from_label(val)),
                                                   self._refresh()),
                       width=110, height=28).pack(side="left", padx=6)
            SubtleButton(row, text="✕", width=30, height=28,
                         command=lambda idx=i: self._del_value(idx)).pack(side="left")

    def _del_value(self, idx):
        vals = self._spec.get("values") or []
        if 0 <= idx < len(vals):
            vals.pop(idx)
        self._render_values()
        self._refresh()

    # ---------- 筛选 ----------
    def _build_filters(self, parent):
        head = ctk.CTkFrame(parent, fg_color="transparent")
        head.pack(fill="x", pady=(12, 2))
        ctk.CTkLabel(head, text=i18n.t("dash.field.filters"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left")
        SubtleButton(head, text=i18n.t("dash.add"), command=self._add_filter,
                     width=64, height=24).pack(side="right")
        self.filters_box = ctk.CTkFrame(parent, fg_color="transparent")
        self.filters_box.pack(fill="x")

    def _add_filter(self):
        col = self._col_names[1] if len(self._col_names) > 1 else ""
        self._spec.setdefault("filters", []).append({"column": col, "values": []})
        self._render_filters()
        self._refresh()

    def _render_filters(self):
        for w in self.filters_box.winfo_children():
            w.destroy()
        flts = self._spec.get("filters") or []
        for i, flt in enumerate(flts):
            row = ctk.CTkFrame(self.filters_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            self.combo(row, self._col_names[1:], flt.get("column", ""),
                       command=lambda val, idx=i: (flts[idx].__setitem__("column", val),
                                                   flts[idx].__setitem__("values", []),
                                                   self._render_filters(), self._refresh()),
                       width=220, height=28).pack(side="left")
            n = len(flt.get("values") or [])
            SubtleButton(row, text=i18n.t("dash.pick_values", n=n) if n else i18n.t("dash.pick_all_values"),
                         width=110, height=28,
                         command=lambda idx=i: self._pick_filter(idx)).pack(side="left", padx=6)
            SubtleButton(row, text="✕", width=30, height=28,
                         command=lambda idx=i: self._del_filter(idx)).pack(side="left")

    def _pick_filter(self, idx):
        flts = self._spec.get("filters") or []
        if idx >= len(flts):
            return
        flt = flts[idx]
        opts = DB.unique_values(self._df, flt.get("column", ""))
        if not opts:
            return
        picked = MultiPickDialog(self, i18n.t("dash.pick_title", col=flt.get("column", "")),
                                 opts, flt.get("values"), searchable=len(opts) > 12).show()
        if picked is not None:
            flt["values"] = picked
            self._render_filters()
            self._refresh()

    def _del_filter(self, idx):
        flts = self._spec.get("filters") or []
        if 0 <= idx < len(flts):
            flts.pop(idx)
        self._render_filters()
        self._refresh()

    # ---------- 预览 ----------
    def _build_preview(self):
        self._build_label_bar()
        # 注意 parent 是滚动区（_body）：预览必须跟配置项同进退，
        # 滚动条才能控制整个窗口的内容
        self.preview_box = ctk.CTkFrame(self._body, fg_color=T.SURFACE, corner_radius=8,
                                        border_width=1, border_color=T.BORDER,
                                        height=_PREVIEW_H)
        self.preview_box.pack(fill="x", pady=(8, 0))
        self.preview_box.pack_propagate(False)
        # 窗口还没上屏时宽高是 1x1，等 Tk 分配好尺寸再画
        self.preview_box.bind("<Configure>", lambda _e: self._schedule_preview())

    # ---------- 数据标注 ----------
    def _build_label_bar(self):
        """预览上方的标注控制条：显隐开关 / 字号 / 复位位置 + 拖动提示。

        分成两行：一行放「显示数值 / 显示分类」两个勾选框，一行放字号与
        复位。全塞一行的话小屏（1366×768）下控件会被挤出可视区。
        """
        bar = ctk.CTkFrame(self._body, fg_color="transparent")
        bar.pack(fill="x", pady=(8, 0))
        self._label_bar = bar

        lspec = DC.label_spec(self._spec)
        cspec = DC.cat_spec(self._spec)

        row1 = ctk.CTkFrame(bar, fg_color="transparent")
        row1.pack(fill="x")
        self.label_var = ctk.BooleanVar(value=lspec["show"])
        ctk.CTkCheckBox(
            row1, text=i18n.t("dash.label.show"), variable=self.label_var,
            font=self._fonts.small, text_color=T.TEXT_2,
            checkbox_width=16, checkbox_height=16,
            command=self._on_label_toggle,
        ).pack(side="left")
        # 分类名（饼图外圈名 / x 轴分类名）的整体显隐开关
        self.cat_var = ctk.BooleanVar(value=cspec["show"])
        ctk.CTkCheckBox(
            row1, text=i18n.t("dash.label.show_cat"), variable=self.cat_var,
            font=self._fonts.small, text_color=T.TEXT_2,
            checkbox_width=16, checkbox_height=16,
            command=self._on_cat_toggle,
        ).pack(side="left", padx=(14, 0))
        ctk.CTkLabel(row1, text=i18n.t("dash.label.hint"), font=self._fonts.tiny,
                     text_color=T.TEXT_3).pack(side="right")

        row2 = ctk.CTkFrame(bar, fg_color="transparent")
        row2.pack(fill="x", pady=(2, 0))
        ctk.CTkLabel(row2, text=i18n.t("dash.label.size"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left")
        sizes = [i18n.t("dash.label.auto")] + list(_LABEL_SIZES)
        cur = lspec["size"]
        self.label_size_menu = self.combo(
            row2, sizes,
            str(cur) if cur > 0 else i18n.t("dash.label.auto"),
            command=self._on_label_size, width=72, height=26)
        self.label_size_menu.pack(side="left")

        # 分类文字（饼图外圈名 / x 轴分类名）的字号，和上面的数值标注分开
        ctk.CTkLabel(row2, text=i18n.t("dash.label.cat"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left", padx=(12, 4))
        ccur = cspec["size"]
        self.cat_size_menu = self.combo(
            row2, sizes,
            str(ccur) if ccur > 0 else i18n.t("dash.label.auto"),
            command=self._on_cat_size, width=72, height=26)
        self.cat_size_menu.pack(side="left")

        SubtleButton(row2, text=i18n.t("dash.label.reset"),
                     command=self._reset_label_pos, width=76, height=26).pack(
            side="left", padx=(10, 0))

    def _labels_dict(self):
        labels = self._spec.get("labels")
        if not isinstance(labels, dict):
            labels = {}
            self._spec["labels"] = labels
        return labels

    def _on_label_toggle(self):
        self._labels_dict()["show"] = bool(self.label_var.get())
        self._refresh()

    def _on_cat_toggle(self):
        self._cats_dict()["show"] = bool(self.cat_var.get())
        self._refresh()

    def _on_label_size(self, value):
        labels = self._labels_dict()
        if value == i18n.t("dash.label.auto"):
            labels.pop("size", None)
        else:
            try:
                labels["size"] = int(value)
            except Exception:
                labels.pop("size", None)
        self._refresh()

    # ---------- 分类文字（饼图外圈名 / x 轴分类名） ----------
    def _cats_dict(self):
        cats = self._spec.get("cats")
        if not isinstance(cats, dict):
            cats = {}
            self._spec["cats"] = cats
        return cats

    def _on_cat_size(self, value):
        cats = self._cats_dict()
        if value == i18n.t("dash.label.auto"):
            cats.pop("size", None)
        else:
            try:
                cats["size"] = int(value)
            except Exception:
                cats.pop("size", None)
        self._refresh()

    def _reset_label_pos(self):
        """「复位位置」把数值标注和分类文字的拖动一起退回原位。"""
        self._labels_dict().pop("offsets", None)
        cats = self._spec.get("cats")
        if isinstance(cats, dict):
            cats.pop("offsets", None)
        self._refresh()

    def _schedule_preview(self):
        if self._pv_job is not None:
            try:
                self.after_cancel(self._pv_job)
            except Exception:
                pass
        self._pv_job = self.after(110, self._draw_preview)

    def _draw_preview(self):
        self._pv_job = None
        box = getattr(self, "preview_box", None)
        if box is None:
            return
        w, h = box.winfo_width(), box.winfo_height()
        if w < 80 or h < 80:
            self._schedule_preview()
            return
        for c in box.winfo_children():
            c.destroy()
        self._pv_ax = None
        self._pv_canvas = None

        spec = dict(self._spec)
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        st = DB.style_of(spec)

        # 标题行与卡片上的标题栏一致，位置/字体/字号所见即所得
        head = ctk.CTkFrame(box, fg_color="transparent", height=22)
        head.pack(fill="x", padx=8, pady=(4, 0))
        head.pack_propagate(False)
        title = (self.name_entry.get().strip()
                 or DB.tile_title({"kind": DB.TILE_CHART, "spec": spec}, self._lang))
        try:
            ctk.CTkLabel(
                head, text=title,
                font=ctk.CTkFont(family=st["title_font"] or _f().ui_family,
                                 size=st["title_size"]),
                text_color=T.TEXT_2,
                anchor={"left": "w", "center": "center", "right": "e"}[st["title_align"]],
            ).pack(fill="both", expand=True)
        except Exception:
            pass

        host = ctk.CTkFrame(box, fg_color="transparent")
        host.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        data = DB.chart_series(self._df, spec, self._lang)
        self._last_data = data
        if data.get("error"):
            ctk.CTkLabel(host, text=i18n.t("dash.err." + str(data["error"])),
                         font=self._fonts.small, text_color=T.WARNING,
                         wraplength=max(120, w - 40), justify="left").pack(expand=True)
            return
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            import charting
            charting.ensure_fonts()
        except Exception as e:
            ctk.CTkLabel(host, text=i18n.t("dash.chart.need_matplotlib", err=e),
                         font=self._fonts.tiny, text_color=T.ERROR,
                         wraplength=max(120, w - 40), justify="left").pack(expand=True)
            return

        fig = Figure(figsize=(max(2.0, (w - 24) / 100.0),
                              max(1.2, (h - 40) / 100.0)), dpi=100)
        fig.patch.set_facecolor(T.resolve(T.SURFACE))
        ax = fig.add_subplot(111)
        try:
            DC.draw_chart(ax, fig, data, spec, _chart_style(self._lang))
            self._mark_selection(ax)
        except Exception as e:
            ctk.CTkLabel(host, text=i18n.t("dash.chart.render_failed", err=e),
                         font=self._fonts.tiny, text_color=T.ERROR,
                         wraplength=max(120, w - 40), justify="left").pack(expand=True)
            return
        canvas = FigureCanvasTkAgg(fig, master=host)
        canvas.get_tk_widget().configure(bg=T.resolve(T.SURFACE), highlightthickness=0)
        canvas.get_tk_widget().pack(fill="both", expand=True)
        canvas.mpl_connect("button_press_event", self._on_preview_click)
        canvas.mpl_connect("motion_notify_event", self._on_preview_motion)
        canvas.mpl_connect("button_release_event", self._on_preview_release)
        canvas.draw_idle()
        self._pv_ax = ax
        self._pv_canvas = canvas

    # ---------- 颜色 ----------
    def _build_color_block(self):
        # parent 用滚动区（_body），保证滚动条覆盖到配色区
        box = ctk.CTkFrame(self._body, fg_color=T.SURFACE, corner_radius=8,
                           border_width=1, border_color=T.BORDER)
        box.pack(fill="x", pady=(6, 0))
        self._color_box = box

        top = ctk.CTkFrame(box, fg_color="transparent")
        top.pack(fill="x", padx=10, pady=(6, 2))
        self.color_hint = ctk.CTkLabel(top, text=i18n.t("dash.color.hint"),
                                       font=self._fonts.tiny, text_color=T.TEXT_3,
                                       anchor="w")
        self.color_hint.pack(side="left")
        SubtleButton(top, text=i18n.t("dash.color.reset"),
                     command=self._reset_color, width=72, height=22).pack(side="right")

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(0, 8))
        self._swatches = []
        for c in _SWATCHES:
            b = ctk.CTkButton(row, text="", width=22, height=22, corner_radius=4,
                              fg_color=c, hover_color=c, border_width=0,
                              command=lambda _c=c: self._apply_color(_c))
            b.pack(side="left", padx=(0, 4))
            self._swatches.append(b)
        self.color_entry = ctk.CTkEntry(row, width=88, height=24, font=self._fonts.small,
                                        fg_color=T.SURFACE_2, border_color=T.BORDER,
                                        placeholder_text="#RRGGBB")
        self.color_entry.pack(side="left", padx=(8, 4))
        self.color_entry.bind("<Return>", lambda _e: self._apply_entry_color())
        SubtleButton(row, text=i18n.t("dash.color.apply"),
                     command=self._apply_entry_color, width=52, height=24).pack(side="left")
        SubtleButton(row, text=i18n.t("dash.color.pick"),
                     command=self._pick_color, width=64, height=24).pack(side="left", padx=6)
        self._set_color_enabled(False)

    def _set_color_enabled(self, on):
        state = "normal" if on else "disabled"
        for b in getattr(self, "_swatches", []):
            try:
                b.configure(state=state)
            except Exception:
                pass
        for w in (getattr(self, "color_entry", None),):
            if w is not None:
                try:
                    w.configure(state=state)
                except Exception:
                    pass

    # ---------- 预览里的数值标注：拖动挪位置 ----------
    def _hit_label(self, event):
        ax = self._pv_ax
        if ax is None:
            return None
        try:
            rend = ax.figure.canvas.get_renderer()
        except Exception:
            return None
        # 数值标注（ax.texts，gid=l…）和分类文字（饼图外圈同样在 texts 里，
        # 轴刻度则在 ax.xaxis 里，gid=c…）都要能被按住
        cands = list(getattr(ax, "texts", []))
        try:
            cands += list(ax.get_xticklabels())
        except Exception:
            pass
        for t in cands:
            gid = str(t.get_gid() or "")
            if not (gid.startswith("l") or gid.startswith("c")):
                continue          # 只认数值标注 l… 与分类文字 c…
            try:
                if not str(t.get_text() or "").strip():
                    continue
                bb = t.get_window_extent(renderer=rend).expanded(1.6, 1.9)
                if bb.contains(event.x, event.y):
                    return t
            except Exception:
                continue
        return None

    def _on_preview_press(self, event):
        """按在标注/分类文字上 → 进入拖动状态，交给 _on_preview_motion 跟手。"""
        t = self._hit_label(event)
        if t is None:
            return False
        key = str(t.get_gid())
        if key.startswith("c"):
            # 分类文字的位置由 matplotlib 管，只能叠 transform 偏移；
            # 记下原始 transform，连续拖动才不会越拖越远
            dx, dy = DC.cat_offset(self._spec, key)
            base = t.get_transform()
        else:
            dx, dy = DC.label_offset(self._spec, key)
            base = None
        self._drag = {"text": t, "key": key, "x": event.x, "y": event.y,
                      "dx": dx, "dy": dy, "base": base}
        return True

    def _on_preview_motion(self, event):
        d = self._drag
        if not d or event.x is None or event.y is None:
            return
        try:
            dpi = float(d["text"].figure.dpi or 100.0)
        except Exception:
            dpi = 100.0
        # 屏幕像素 → pt（matplotlib 的 offset points 就是 pt）
        dx = d["dx"] + (event.x - d["x"]) * 72.0 / dpi
        dy = d["dy"] + (event.y - d["y"]) * 72.0 / dpi
        d["cur"] = (dx, dy)
        try:
            if str(d["key"]).startswith("c"):
                DC.cat_apply(d["text"], dx, dy, d.get("base"))
            else:
                d["text"].set_position((dx, dy))
            self._pv_canvas.draw_idle()
        except Exception:
            pass

    def _on_preview_release(self, event):
        d = self._drag
        self._drag = None
        if not d or "cur" not in d:
            return
        labels = self._labels_dict() if not str(d["key"]).startswith("c") \
            else self._cats_dict()
        offs = labels.get("offsets")
        if not isinstance(offs, dict):
            offs = {}
            labels["offsets"] = offs
        offs[d["key"]] = [round(d["cur"][0], 1), round(d["cur"][1], 1)]
        self._refresh()

    def _on_preview_click(self, event):
        if self._on_preview_press(event):
            return                      # 点在标注上：只拖动，不改选中色块
        ax = self._pv_ax
        if ax is None or getattr(event, "inaxes", None) is not ax:
            self._select_none()
            return
        cands = []
        try:
            cands += list(ax.patches) + list(ax.lines) + list(ax.collections)
        except Exception:
            return
        for a in cands:
            gid = a.get_gid() or ""
            if not gid:
                continue
            try:
                hit = bool(a.contains(event)[0])
            except Exception:
                hit = False
            if hit:
                self._select_gid(gid)
                return
        self._select_none()

    def _select_none(self):
        self._sel_key = None
        self._set_color_enabled(False)
        try:
            self.color_hint.configure(text=i18n.t("dash.color.hint"),
                                      text_color=T.TEXT_3)
        except Exception:
            pass

    def _select_gid(self, gid):
        parts = str(gid).split("|")
        try:
            i = int(parts[0][1:])
        except Exception:
            self._select_none()
            return
        series = self._last_data.get("series") or []
        cats = self._last_data.get("x") or []
        multi = len(series) > 1
        name = str(i18n.t("dash.chart.dialog"))
        if 0 <= i < len(series):
            name = str(series[i].get("name") or name)

        if len(parts) > 1 and not multi:
            # 单系列：点哪根柱子 / 哪个扇区就改哪一个
            try:
                j = int(parts[1][1:])
            except Exception:
                self._select_none()
                return
            cat = str(cats[j]) if 0 <= j < len(cats) else f"#{j + 1}"
            self._sel_key = f"i{j}"
            text = i18n.t("dash.color.sel_item", name=cat)
        else:
            self._sel_key = f"s{i}"
            text = i18n.t("dash.color.sel_series", name=name)

        self._set_color_enabled(True)
        try:
            self.color_hint.configure(text=text, text_color=T.ACCENT)
            cur = (self._spec.get("colors") or {}).get(self._sel_key, "")
            self.color_entry.configure(state="normal")
            self.color_entry.delete(0, "end")
            if cur:
                self.color_entry.insert(0, cur)
        except Exception:
            pass

    def _apply_color(self, hex_color):
        if not self._sel_key:
            return
        colors = self._spec.get("colors")
        if not isinstance(colors, dict):
            colors = {}
            self._spec["colors"] = colors
        colors[self._sel_key] = str(hex_color).upper()
        try:
            self.color_entry.configure(state="normal")
            self.color_entry.delete(0, "end")
            self.color_entry.insert(0, str(hex_color).upper())
        except Exception:
            pass
        self._refresh()

    def _apply_entry_color(self):
        if not self._sel_key:
            return
        raw = ""
        try:
            raw = self.color_entry.get().strip()
        except Exception:
            pass
        if len(raw) == 7 and raw.startswith("#"):
            try:
                int(raw[1:], 16)
            except ValueError:
                self.color_hint.configure(text=i18n.t("dash.color.bad"),
                                          text_color=T.ERROR)
                return
            self._apply_color(raw)
        else:
            try:
                self.color_hint.configure(text=i18n.t("dash.color.bad"),
                                          text_color=T.ERROR)
            except Exception:
                pass

    def _pick_color(self):
        if not self._sel_key:
            return
        cur = (self._spec.get("colors") or {}).get(self._sel_key) or "#5254E8"
        try:
            _rgb, hex_color = colorchooser.askcolor(
                color=cur, parent=self, title=i18n.t("dash.color.pick"))
        except Exception:
            return
        if hex_color:
            self._apply_color(hex_color)

    def _reset_color(self):
        if not self._sel_key:
            return
        colors = self._spec.get("colors")
        if isinstance(colors, dict):
            colors.pop(self._sel_key, None)
            if not colors:
                self._spec.pop("colors", None)
        try:
            self.color_entry.delete(0, "end")
        except Exception:
            pass
        self._refresh()

    def _mark_selection(self, ax):
        """把当前选中的元素描一圈，让用户知道改的是哪一个。"""
        key = self._sel_key
        if not key:
            return
        accent = T.resolve(T.ACCENT)

        def hit(gid):
            parts = str(gid or "").split("|")
            if not parts or not parts[0]:
                return False
            if key.startswith("i"):
                return len(parts) > 1 and parts[1] == key
            return parts[0] == key

        try:
            for a in list(ax.patches) + list(ax.lines) + list(ax.collections):
                if not hit(a.get_gid()):
                    continue
                for setter, val in (("set_edgecolor", accent),
                                    ("set_markeredgecolor", accent),
                                    ("set_linewidth", 2.0),
                                    ("set_markeredgewidth", 1.6)):
                    fn = getattr(a, setter, None)
                    if fn is None:
                        continue
                    try:
                        fn(val)
                    except Exception:
                        pass
        except Exception:
            pass

    # ---------- 汇总 ----------
    def _refresh(self):
        spec = dict(self._spec)
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        r = DB.chart_series(self._df, spec, self._lang)
        if r.get("error"):
            self.preview.configure(
                text=i18n.t("dash.chart.preview_err",
                            err=i18n.t("dash.err." + str(r["error"]))),
                text_color=T.ERROR)
        else:
            cats = len(r.get("x") or [])
            nseries = len(r.get("series") or [])
            self.preview.configure(
                text=i18n.t("dash.chart.preview", cats=cats, series=nseries),
                text_color=T.SUCCESS if cats and nseries else T.WARNING)
        self._schedule_preview()

    def _collect(self):
        spec = dict(self._spec)
        spec["label"] = self.name_entry.get().strip()
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        spec["values"] = [v for v in (spec.get("values") or []) if v.get("column")]
        # 没调过分类字号、没拖过分类文字、也没关过分类名，就别往 layout.json 里塞空壳
        cats = spec.get("cats")
        if (isinstance(cats, dict) and cats.get("show", True)
                and not cats.get("size") and not cats.get("offsets")):
            spec.pop("cats", None)
        spec.update(DB.style_of(spec))
        return spec


# ============================================================
# 透视表
# ============================================================
class PivotConfigDialog(ModalDialog):
    def __init__(self, master, df, spec=None, lang="zh"):
        super().__init__(master, i18n.t("dash.pivot.dialog"), width=_W, height=720)
        self._df = df
        self._lang = lang
        s = dict(DB.default_pivot_spec())
        s.update(spec or {})
        self._spec = s
        self._columns = DB.column_options(df) if df is not None else []
        self._col_names = [c["name"] for c in self._columns]
        self._numeric = [c["name"] for c in self._columns if c["numeric"]]

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=(14, 0))

        self.label(body, i18n.t("dash.field.name"), top=0)
        self.name_entry = self.entry(body, s.get("label", ""), width=560)
        self.name_entry.pack(fill="x")

        self.label(body, i18n.t("dash.field.rows"))
        row = ctk.CTkFrame(body, fg_color="transparent")
        row.pack(fill="x")
        self.rows_btn = SubtleButton(row, text=self._rows_text(),
                                     command=self._pick_rows, width=300, height=30)
        self.rows_btn.pack(side="left")

        self.label(body, i18n.t("dash.field.cols"))
        self.cols_menu = self.combo(body, [""] + self._col_names,
                                    (s.get("cols") or [""])[0] if s.get("cols") else "",
                                    command=lambda v: (self._spec.__setitem__(
                                        "cols", [v] if v else []), self._refresh()),
                                    width=300)
        self.cols_menu.pack(fill="x")

        head = ctk.CTkFrame(body, fg_color="transparent")
        head.pack(fill="x", pady=(12, 2))
        ctk.CTkLabel(head, text=i18n.t("dash.field.values"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left")
        SubtleButton(head, text=i18n.t("dash.add"), command=self._add_value,
                     width=64, height=24).pack(side="right")
        self.values_box = ctk.CTkFrame(body, fg_color="transparent")
        self.values_box.pack(fill="x")

        fhead = ctk.CTkFrame(body, fg_color="transparent")
        fhead.pack(fill="x", pady=(12, 2))
        ctk.CTkLabel(fhead, text=i18n.t("dash.field.filters"), font=self._fonts.small,
                     text_color=T.TEXT_2).pack(side="left")
        SubtleButton(fhead, text=i18n.t("dash.add"), command=self._add_filter,
                     width=64, height=24).pack(side="right")
        self.filters_box = ctk.CTkFrame(body, fg_color="transparent")
        self.filters_box.pack(fill="x")

        self.totals_var = ctk.BooleanVar(value=bool(s.get("show_totals", True)))
        ctk.CTkCheckBox(body, text=i18n.t("dash.field.totals"), variable=self.totals_var,
                        font=self._fonts.small, text_color=T.TEXT,
                        checkbox_width=16, checkbox_height=16,
                        command=self._refresh).pack(anchor="w", pady=(12, 2))

        # 样式：标题位置 + 表名字体字号 + 表格内文字字体字号（表头同字体加粗）
        self._style = _StyleBlock(self, body, self._spec, self._refresh,
                                  body_label_key="dash.style.pivot_body")

        # 汇总行与按钮必须在滚动区内：窗口被压矮时（小屏 / 用户拉小），
        # 滚动区外的控件滚不到，按钮就再也点不着
        self.preview = ctk.CTkLabel(body, text="", font=self._fonts.small,
                                    text_color=T.TEXT_2, anchor="w")
        self.preview.pack(fill="x", pady=(6, 0))
        self.footer(body, padx=0)
        self._render_values()
        self._render_filters()
        self.after(50, self._refresh)

    def _rows_text(self):
        rows = self._spec.get("rows") or []
        if not rows:
            return i18n.t("dash.pick_all_values")
        return " · ".join(rows)

    def _pick_rows(self):
        picked = MultiPickDialog(self, i18n.t("dash.field.rows"),
                                 self._col_names, self._spec.get("rows"),
                                 searchable=len(self._col_names) > 12).show()
        if picked is not None:
            self._spec["rows"] = picked
            try:
                self.rows_btn.configure(text=self._rows_text())
            except Exception:
                pass
            self._refresh()

    def _add_value(self):
        col = self._numeric[0] if self._numeric else (self._col_names[0] if self._col_names else "")
        self._spec.setdefault("values", []).append({"column": col, "agg": "sum"})
        self._render_values()
        self._refresh()

    def _render_values(self):
        for w in self.values_box.winfo_children():
            w.destroy()
        vals = self._spec.get("values") or []
        if not vals:
            ctk.CTkLabel(self.values_box, text=i18n.t("dash.need_value"),
                         font=self._fonts.tiny, text_color=T.WARNING).pack(anchor="w", pady=3)
            return
        for i, v in enumerate(vals):
            row = ctk.CTkFrame(self.values_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            self.combo(row, self._col_names, v.get("column", ""),
                       command=lambda val, idx=i: (vals[idx].__setitem__("column", val),
                                                   self._refresh()),
                       width=220, height=28).pack(side="left")
            self.combo(row, _agg_values(), i18n.t(f"dash.agg.{v.get('agg', 'sum')}"),
                       command=lambda val, idx=i: (vals[idx].__setitem__("agg", _agg_from_label(val)),
                                                   self._refresh()),
                       width=110, height=28).pack(side="left", padx=6)
            SubtleButton(row, text="✕", width=30, height=28,
                         command=lambda idx=i: self._del_value(idx)).pack(side="left")

    def _del_value(self, idx):
        vals = self._spec.get("values") or []
        if 0 <= idx < len(vals):
            vals.pop(idx)
        self._render_values()
        self._refresh()

    def _add_filter(self):
        col = self._col_names[0] if self._col_names else ""
        self._spec.setdefault("filters", []).append({"column": col, "values": []})
        self._render_filters()
        self._refresh()

    def _render_filters(self):
        for w in self.filters_box.winfo_children():
            w.destroy()
        flts = self._spec.get("filters") or []
        for i, flt in enumerate(flts):
            row = ctk.CTkFrame(self.filters_box, fg_color="transparent")
            row.pack(fill="x", pady=1)
            self.combo(row, self._col_names, flt.get("column", ""),
                       command=lambda val, idx=i: (flts[idx].__setitem__("column", val),
                                                   flts[idx].__setitem__("values", []),
                                                   self._render_filters(), self._refresh()),
                       width=220, height=28).pack(side="left")
            n = len(flt.get("values") or [])
            SubtleButton(row, text=i18n.t("dash.pick_values", n=n) if n else i18n.t("dash.pick_all_values"),
                         width=110, height=28,
                         command=lambda idx=i: self._pick_filter(idx)).pack(side="left", padx=6)
            SubtleButton(row, text="✕", width=30, height=28,
                         command=lambda idx=i: self._del_filter(idx)).pack(side="left")

    def _pick_filter(self, idx):
        flts = self._spec.get("filters") or []
        if idx >= len(flts):
            return
        flt = flts[idx]
        opts = DB.unique_values(self._df, flt.get("column", ""))
        if not opts:
            return
        picked = MultiPickDialog(self, i18n.t("dash.pick_title", col=flt.get("column", "")),
                                 opts, flt.get("values"), searchable=len(opts) > 12).show()
        if picked is not None:
            flt["values"] = picked
            self._render_filters()
            self._refresh()

    def _del_filter(self, idx):
        flts = self._spec.get("filters") or []
        if 0 <= idx < len(flts):
            flts.pop(idx)
        self._render_filters()
        self._refresh()

    def _refresh(self):
        spec = dict(self._spec)
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        spec["show_totals"] = bool(self.totals_var.get())
        r = DB.pivot_frame(self._df, spec, self._lang)
        if r.get("error"):
            self.preview.configure(
                text=i18n.t("dash.pivot.preview_err",
                            err=i18n.t("dash.err." + str(r["error"]))),
                text_color=T.ERROR)
            return
        self.preview.configure(
            text=i18n.t("dash.pivot.preview",
                        rows=max(0, len(r["rows"]) - 1), cols=len(r["columns"])),
            text_color=T.SUCCESS if r["rows"] else T.WARNING)

    def _collect(self):
        spec = dict(self._spec)
        spec["label"] = self.name_entry.get().strip()
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        spec["values"] = [v for v in (spec.get("values") or []) if v.get("column")]
        spec["show_totals"] = bool(self.totals_var.get())
        spec.update(DB.style_of(spec))
        return spec


# ============================================================
# 文字块
# ============================================================
class TextConfigDialog(ModalDialog):
    """自由文字块：写内容 + 可选让 AI 读某张图表写一段解读。

    「AI 生成」不在这里阻塞等待：交给调用方（App）丢到后台线程，
    模型回来后再回调 `_ai_done` 填进编辑框，所以弹窗全程不假死。
    """

    def __init__(self, master, df, spec=None, targets=None, generate=None,
                 lang="zh", editing=False):
        super().__init__(master, i18n.t("dash.txt.edit" if editing else "dash.txt.dialog"),
                         width=660, height=640)
        self._df = df
        self._lang = lang
        s = dict(DB.default_text_spec())
        s.update(spec or {})
        self._spec = s
        self._targets = [t for t in (targets or []) if isinstance(t, dict)]
        self._generate = generate
        self._busy = False

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=(14, 0))

        self.label(body, i18n.t("dash.field.name"), top=0)
        self.name_entry = self.entry(body, s.get("label", ""), width=600)
        self.name_entry.pack(fill="x")

        self.label(body, i18n.t("dash.txt.content"))
        self.content = ctk.CTkTextbox(
            body, height=186, wrap="word", font=self._fonts.small,
            fg_color=T.SURFACE_2, border_color=T.BORDER, border_width=1,
            text_color=T.TEXT)
        self.content.pack(fill="x")
        txt = str(s.get("text") or "")
        if txt:
            self.content.insert("1.0", txt)
        else:
            self.content.insert("1.0", "")

        # AI 生成 + 「基于：」下拉
        ai_row = ctk.CTkFrame(body, fg_color="transparent")
        ai_row.pack(fill="x", pady=(10, 2))
        self.ai_btn = PrimaryButton(ai_row, text=i18n.t("dash.txt.ai_gen"),
                                    command=self._on_ai, height=30, width=118)
        self.ai_btn.pack(side="left")
        ctk.CTkLabel(ai_row, text=i18n.t("dash.txt.based_on"),
                     font=self._fonts.small, text_color=T.TEXT_2).pack(side="left", padx=(12, 4))
        # 下拉里允许同名（用户可能把两图都叫「销量」），所以重名时补序号，
        # 标签 → 组件本体用字典对应，选谁都不会串。
        self._labels = [i18n.t("dash.txt.none")]
        self._tile_of = {}
        for t in self._targets:
            base = str(t.get("label") or i18n.t("dash.chart.dialog"))
            lab, n = base, 2
            while lab in self._tile_of:
                lab = f"{base} ({n})"
                n += 1
            self._tile_of[lab] = t.get("tile")
            self._labels.append(lab)
        cur = i18n.t("dash.txt.none")
        for lab, t in zip(self._labels[1:], self._targets):
            if t.get("id") and t.get("id") == s.get("based_on"):
                cur = lab
                break
        else:
            # 新建时默认指向第一张图，点一下「AI 生成」就有内容，不用先选；
            # 编辑已有文字块则保持原样（它可能压根不是 AI 写的）。
            if not editing and len(self._labels) > 1:
                cur = self._labels[1]
        self.based_menu = self.combo(ai_row, self._labels, cur, width=250, height=30)
        self.based_menu.pack(side="left")

        self.status = ctk.CTkLabel(body, text="", font=self._fonts.tiny,
                                   text_color=T.TEXT_3, anchor="w", justify="left",
                                   wraplength=600)
        self.status.pack(fill="x", pady=(4, 0))

        self._build_style(body)

        ctk.CTkLabel(body, text=i18n.t("dash.txt.tip"), font=self._fonts.tiny,
                     text_color=T.TEXT_3, anchor="w", justify="left",
                     wraplength=600).pack(fill="x", pady=(8, 0))
        self.footer(self)

    def _build_style(self, parent):
        st = DB.style_of(self._spec)
        box = ctk.CTkFrame(parent, fg_color=T.SURFACE, corner_radius=8,
                           border_width=1, border_color=T.BORDER)
        box.pack(fill="x", pady=(10, 2))
        ctk.CTkLabel(box, text=i18n.t("dash.txt.style"), font=self._fonts.small,
                     text_color=T.ACCENT, anchor="w").pack(fill="x", padx=12, pady=(8, 2))

        fonts = pickable_families()
        ui = self._fonts.ui_family
        self._fonts_list = ([ui] if ui not in fonts else []) + fonts

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(2, 10))
        ctk.CTkLabel(row, text=i18n.t("dash.txt.font"), font=self._fonts.small,
                     text_color=T.TEXT_2, width=48, anchor="w").pack(side="left")
        self.combo(row, self._fonts_list, st["body_font"] or ui,
                   command=lambda v: self._set("body_font", v),
                   width=180, height=28).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(row, text=i18n.t("dash.txt.size"), font=self._fonts.small,
                     text_color=T.TEXT_2, width=40, anchor="w").pack(side="left")
        self.combo(row, _SIZE_CHOICES, str(st["body_size"]),
                   command=lambda v: self._set("body_size", v),
                   width=68, height=28).pack(side="left")
        # 底色透明：勾上就不画卡片底，文字直接浮在图表上方。
        # 放在这一行是为了不把弹窗撑高——小屏（1100×680）下窗口本来就快贴边了。
        self.transp_var = ctk.BooleanVar(value=bool(self._spec.get("transparent")))
        self.transp_box = ctk.CTkCheckBox(
            row, text=i18n.t("dash.txt.transparent"), variable=self.transp_var,
            font=self._fonts.small, text_color=T.TEXT_2,
            checkbox_width=16, checkbox_height=16,
            command=self._on_transparent)
        self.transp_box.pack(side="left", padx=(16, 0))

    def _on_transparent(self):
        self._spec["transparent"] = bool(self.transp_var.get())

    def _set(self, key, value):
        if key == "body_size":
            try:
                value = int(value)
            except Exception:
                return
        self._spec[key] = value

    # ---------- AI ----------
    def _picked_tile(self):
        try:
            label = self.based_menu._cio_var.get()
        except Exception:
            label = i18n.t("dash.txt.none")
        return self._tile_of.get(label)

    def _set_status(self, text, ok=None):
        color = T.TEXT_3 if ok is None else (T.SUCCESS if ok else T.ERROR)
        try:
            self.status.configure(text=text, text_color=color)
        except Exception:
            pass

    def _on_ai(self):
        if self._busy:
            return
        tile = self._picked_tile()
        if tile is None:
            self._set_status(i18n.t("dash.txt.need_target"), ok=False)
            return
        if not callable(self._generate):
            self._set_status(i18n.t("dash.txt.need_ai"), ok=False)
            return
        self._busy = True
        try:
            self.ai_btn.configure(state="disabled", text=i18n.t("dash.txt.generating"))
        except Exception:
            pass
        self._set_status(i18n.t("dash.txt.generating"))
        try:
            self._generate(tile, self._ai_done)
        except Exception as e:      # 回调方同步抛错时也要把按钮放开
            self._ai_done(None, str(e))

    def _ai_done(self, text, err):
        if not self.winfo_exists():
            return
        self._busy = False
        try:
            self.ai_btn.configure(state="normal", text=i18n.t("dash.txt.ai_gen"))
        except Exception:
            pass
        if err or not text:
            self._set_status(i18n.t("dash.txt.ai_failed", err=err or "empty"), ok=False)
            return
        try:
            self.content.delete("1.0", "end")
            self.content.insert("1.0", text)
        except Exception:
            pass
        tile = self._picked_tile()
        if isinstance(tile, dict) and tile.get("id"):
            self._spec["based_on"] = tile.get("id")
        self._set_status(i18n.t("dash.txt.ai_done"), ok=True)

    # ---------- 汇总 ----------
    def _collect(self):
        spec = dict(self._spec)
        spec["label"] = self.name_entry.get().strip()
        try:
            spec["text"] = self.content.get("1.0", "end").rstrip("\n")
        except Exception:
            spec["text"] = ""
        try:
            spec["transparent"] = bool(self.transp_var.get())
        except Exception:
            pass
        spec.update(DB.style_of(spec))
        if not spec.get("transparent"):
            spec.pop("transparent", None)      # 不透明就不往存档里塞无用键
        return spec

    def _ok(self):
        spec = self._collect()
        if not str(spec.get("text") or "").strip():
            self._set_status(i18n.t("dash.txt.empty"), ok=False)
            return
        self.result = spec
        self._close()


# ============================================================
# 对外的入口函数
# ============================================================
def ask_chart_type(master, lang="zh"):
    """先选图表类型，再进入详细配置。返回 ctype 或 None。"""
    dlg = ModalDialog(master, i18n.t("dash.chart.pick_type"), width=360, height=330)
    dlg.result = None
    picked = {"v": None}

    box = ctk.CTkFrame(dlg, fg_color="transparent")
    box.pack(fill="both", expand=True, padx=24, pady=20)
    for c in DB.CHART_TYPES:
        def go(_c=c):
            picked["v"] = _c
            dlg.result = _c
            dlg._close()
        PrimaryButton(box, text=i18n.t(f"dash.ctype.{c}"), command=go,
                      height=36).pack(fill="x", pady=5)
    SubtleButton(box, text=i18n.t("common.cancel"), command=dlg._cancel,
                 height=30).pack(fill="x", pady=(10, 0))
    return dlg.show()


def ask_value(master, df, spec=None, lang="zh"):
    return ValueConfigDialog(master, df, spec, lang).show()


def ask_chart(master, df, spec=None, lang="zh"):
    return ChartConfigDialog(master, df, spec, lang).show()


def ask_pivot(master, df, spec=None, lang="zh"):
    return PivotConfigDialog(master, df, spec, lang).show()


def ask_text(master, df, spec=None, targets=None, generate=None,
             lang="zh", editing=False):
    """文字块弹窗。

    targets:  [{"id", "kind", "label", "tile"}]，只列已经放在画布上的组件，
              供「基于：」下拉选择；generate(tile, done) 由 App 注入（后台跑模型）。
    """
    return TextConfigDialog(master, df, spec, targets, generate,
                            lang, editing).show()
