# -*- coding: utf-8 -*-
"""
数据展示页 · 配置对话框

三类插入/编辑面板：数值卡、图表、透视表，以及通用的多选值面板。
全部是模态 CTkToplevel，返回配置 dict 或 None（取消）。
"""

from __future__ import annotations

import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder, PrimaryButton, SubtleButton
import dashboard as DB
import i18n

_W = 620


def _f():
    return FontsHolder.get()


# ============================================================
# 基础模态框
# ============================================================
class ModalDialog(ctk.CTkToplevel):
    def __init__(self, master, title, width=_W, height=620):
        super().__init__(master)
        self.result = None
        self._fonts = _f()
        self.title(title)
        self.resizable(False, False)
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
            x = max(20, min(mx + (mw - w) // 2, sw - w - 20))
            y = max(20, min(my + (mh - h) // 2, sh - h - 60))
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
    def footer(self, parent):
        bar = ctk.CTkFrame(parent, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(8, 14))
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

        self.preview = ctk.CTkLabel(self, text="", font=self._fonts.small,
                                    text_color=T.TEXT_2, anchor="w")
        self.preview.pack(fill="x", padx=18, pady=(6, 0))
        self.footer(self)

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
# 图表
# ============================================================
class ChartConfigDialog(ModalDialog):
    def __init__(self, master, df, spec=None, lang="zh"):
        super().__init__(master, i18n.t("dash.chart.dialog"), width=680, height=740)
        self._df = df
        self._lang = lang
        s = dict(DB.default_chart_spec())
        s.update(spec or {})
        self._spec = s
        self._columns = DB.column_options(df) if df is not None else []
        self._col_names = [""] + [c["name"] for c in self._columns]
        self._numeric = [c["name"] for c in self._columns if c["numeric"]]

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

        self.preview = ctk.CTkLabel(self, text="", font=self._fonts.small,
                                    text_color=T.TEXT_2, anchor="w", justify="left",
                                    wraplength=620)
        self.preview.pack(fill="x", padx=18, pady=(6, 0))
        self.footer(self)
        self._render_values()
        self._render_filters()
        self.after(50, self._refresh)

    # ---------- 类型 ----------
    def _on_type(self, label):
        for c in DB.CHART_TYPES:
            if i18n.t(f"dash.ctype.{c}") == label:
                self._spec["ctype"] = c
                break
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
    def _refresh(self):
        spec = dict(self._spec)
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        r = DB.chart_series(self._df, spec, self._lang)
        if r.get("error"):
            self.preview.configure(
                text=i18n.t("dash.chart.preview_err",
                            err=i18n.t("dash.err." + str(r["error"]))),
                text_color=T.ERROR)
            return
        cats = len(r.get("x") or [])
        nseries = len(r.get("series") or [])
        self.preview.configure(
            text=i18n.t("dash.chart.preview", cats=cats, series=nseries),
            text_color=T.SUCCESS if cats and nseries else T.WARNING)

    def _collect(self):
        spec = dict(self._spec)
        spec["label"] = self.name_entry.get().strip()
        spec["filters"] = [f for f in (spec.get("filters") or []) if f.get("values")]
        spec["values"] = [v for v in (spec.get("values") or []) if v.get("column")]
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

        self.preview = ctk.CTkLabel(self, text="", font=self._fonts.small,
                                    text_color=T.TEXT_2, anchor="w")
        self.preview.pack(fill="x", padx=18, pady=(6, 0))
        self.footer(self)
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
        return spec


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
