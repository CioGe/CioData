# -*- coding: utf-8 -*-
"""
数据展示页 · 画布与组件

结构：
  DashboardPage  工具栏 + 16:9 画布
  _Canvas        虚线网格背景（可隐藏 → 白板）+ 组件托管 + 缩放映射
  DashboardTile  组件基类：标题栏拖动、右下角缩放、删除、双击编辑
  ValueTile / ChartTile / PivotTile

所有位置与尺寸以「格子」存储，渲染时按当前缩放比例换算，窗口缩放自动跟随。
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk, filedialog

import customtkinter as ctk

from . import theme as T
from .widgets import FontsHolder, PrimaryButton, SubtleButton, GhostButton
from . import dashboard_dialogs as DLG
import dashboard as DB
import i18n

_HEAD_H = 26


def _fonts():
    return FontsHolder.get()


# ============================================================
# 页面
# ============================================================
class DashboardPage(ctk.CTkFrame):
    def __init__(self, master, on_change=None, on_status=None, **kw):
        super().__init__(master, fg_color=T.BG, corner_radius=0, **kw)
        self._fonts = _fonts()
        self._on_change = on_change
        self._on_status = on_status
        self._df = None
        self._pending = None
        self._layout = {"tiles": [], "show_grid": True}

        self._build_toolbar()
        self.canvas = _Canvas(self, self)
        self.canvas.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self._build_empty_hint()

    # ---------- 工具栏 ----------
    def _build_toolbar(self):
        bar = ctk.CTkFrame(self, fg_color=T.SURFACE, corner_radius=T.RADIUS,
                           border_width=1, border_color=T.BORDER)
        bar.pack(fill="x", padx=10, pady=(10, 4))
        self._toolbar = bar

        self.btn_chart = PrimaryButton(bar, text=i18n.t("dash.insert_chart"),
                                       command=self._insert_chart, height=30)
        self.btn_chart.pack(side="left", padx=(12, 6), pady=8)
        self.btn_pivot = GhostButton(bar, text=i18n.t("dash.insert_pivot"),
                                     command=self._insert_pivot, height=30)
        self.btn_pivot.pack(side="left", padx=6, pady=8)
        self.btn_value = GhostButton(bar, text=i18n.t("dash.insert_value"),
                                     command=self._insert_value, height=30)
        self.btn_value.pack(side="left", padx=6, pady=8)

        ctk.CTkLabel(bar, text="", font=self._fonts.tiny).pack(side="left", padx=4)

        self.clear_btn = SubtleButton(bar, text=i18n.t("dash.clear"),
                                      command=self._clear, height=28, width=70)
        self.clear_btn.pack(side="right", padx=(0, 12), pady=8)

        self.export_btn = SubtleButton(bar, text=i18n.t("dash.export_pptx"),
                                       command=self._export_pptx,
                                       height=28, width=96)
        self.export_btn.pack(side="right", padx=(0, 6), pady=8)

        self.grid_var = ctk.BooleanVar(value=True)
        self.grid_switch = ctk.CTkCheckBox(
            bar, text=i18n.t("dash.show_grid"), variable=self.grid_var,
            font=self._fonts.small, text_color=T.TEXT_2,
            checkbox_width=16, checkbox_height=16,
            command=self._toggle_grid)
        self.grid_switch.pack(side="right", padx=12, pady=8)

    def _build_empty_hint(self):
        self.empty_hint = ctk.CTkLabel(
            self.canvas, text=i18n.t("dash.empty_hint"),
            font=self._fonts.small, text_color=T.TEXT_3, justify="center")

    # ---------- 数据 ----------
    def set_data(self, df):
        self._df = df
        if self._pending:
            try:
                self.after_cancel(self._pending)
            except Exception:
                pass
        self._pending = self.after(260, self._apply_data)

    def _apply_data(self):
        self._pending = None
        for t in self.canvas.tiles:
            t.refresh_data()

    def _notify(self, text=""):
        if text and self._on_status:
            self._on_status(text)
        if self._on_change:
            self._on_change(self.get_layout())

    # ---------- 布局 ----------
    def load_layout(self, layout):
        lay = DB.sanitize_layout(layout or {})
        self._layout = lay
        self.grid_var.set(bool(lay.get("show_grid", True)))
        self.canvas.show_grid = bool(lay.get("show_grid", True))
        self.canvas.clear_tiles()
        for t in lay.get("tiles", []):
            self.canvas.add_tile(t)
        self._sync_empty()
        self.canvas.after(30, self.canvas.relayout)

    def get_layout(self):
        return {
            "tiles": [dict(t) for t in self.canvas.tiles_spec()],
            "show_grid": bool(self.grid_var.get()),
        }

    def commit(self):
        self._notify()

    # ---------- 插入 ----------
    def _insert_chart(self):
        if not self._check_data():
            return
        ctype = DLG.ask_chart_type(self, lang=i18n.current())
        if not ctype:
            return
        spec = DB.default_chart_spec()
        spec["ctype"] = ctype
        spec["values"] = self._auto_values()
        spec["axis"] = self._auto_axis()
        res = DLG.ask_chart(self, self._df, spec, lang=i18n.current())
        if not res:
            return
        self._add_tile(DB.TILE_CHART, res, 14, 8)

    def _insert_pivot(self):
        if not self._check_data():
            return
        spec = DB.default_pivot_spec()
        spec["values"] = self._auto_values()
        rows = self._auto_axis()
        if rows:
            spec["rows"] = [rows]
        res = DLG.ask_pivot(self, self._df, spec, lang=i18n.current())
        if not res:
            return
        self._add_tile(DB.TILE_PIVOT, res, 14, 8)

    def _insert_value(self):
        if not self._check_data():
            return
        spec = DB.default_value_spec()
        spec["column"] = self._auto_axis() or ""
        res = DLG.ask_value(self, self._df, spec, lang=i18n.current())
        if not res:
            return
        self._add_tile(DB.TILE_VALUE, res, 8, 4)

    def _add_tile(self, kind, spec, gw, gh):
        tiles = self.canvas.tiles_spec()
        gx, gy, gw, gh = DB.find_free_slot(tiles, gw, gh)
        tile = DB.make_tile(kind, spec=spec, gx=gx, gy=gy, gw=gw, gh=gh)
        self.canvas.add_tile(tile)
        self._sync_empty()
        self.commit()

    def _check_data(self):
        if self._df is None or len(self._df.columns) == 0:
            if self._on_status:
                self._on_status(i18n.t("dash.no_data"))
            return False
        return True

    def _auto_values(self):
        for c in DB.column_options(self._df):
            if c["numeric"]:
                return [{"column": c["name"], "agg": "sum"}]
        cols = list(self._df.columns)
        return [{"column": str(cols[0]), "agg": "count"}] if cols else []

    def _auto_axis(self):
        """优先选低基数非数值列当分类轴。"""
        for c in DB.column_options(self._df):
            if not c["numeric"] and 0 < c["nunique"] <= 20:
                return c["name"]
        return ""

    # ---------- 导出 ----------
    def _status(self, text):
        if self._on_status:
            self._on_status(text)

    def _export_pptx(self):
        """把当前画布导成一页 16:9 的 .pptx（每个卡片都是原生对象，不是截图）。"""
        if not self.canvas.tiles:
            self._status(i18n.t("dash.export_empty"))
            return
        if self._df is None or len(self._df.columns) == 0:
            self._status(i18n.t("dash.no_data"))
            return

        import pptx_export as PX
        if not PX.available():
            self._status(i18n.t("dash.export_need_dep", cmd=PX.install_hint()))
            return

        path = filedialog.asksaveasfilename(
            parent=self, title=i18n.t("dash.export_dialog"),
            defaultextension=".pptx", initialfile=PX.default_filename(),
            filetypes=[("PowerPoint", "*.pptx")])
        if not path:
            return

        self._status(i18n.t("dash.export_working"))
        try:
            ok, msg = PX.export_deck(path, self.get_layout(), self._df,
                                     lang=i18n.current())
        except Exception as e:
            ok, msg = False, str(e)

        if ok:
            self._status(i18n.t("dash.export_done", name=os.path.basename(msg)))
            return
        if msg == "permission_denied":
            self._status(i18n.t("dash.export_locked"))
        elif msg == "empty":
            self._status(i18n.t("dash.export_empty"))
        elif msg == "missing_dependency":
            self._status(i18n.t("dash.export_need_dep", cmd=PX.install_hint()))
        else:
            self._status(i18n.t("dash.export_failed", err=msg))

    # ---------- 其它 ----------
    def _toggle_grid(self):
        self.canvas.show_grid = bool(self.grid_var.get())
        self.canvas.redraw_grid()
        self.commit()

    def _clear(self):
        if not self.canvas.tiles:
            return
        self.canvas.clear_tiles()
        self._sync_empty()
        self.commit()

    def _sync_empty(self):
        if self.canvas.tiles:
            self.empty_hint.place_forget()
        else:
            self.empty_hint.place(relx=0.5, rely=0.5, anchor="center")

    def apply_theme(self):
        self.canvas.redraw_grid()
        for t in self.canvas.tiles:
            t.apply_theme()


# ============================================================
# 画布
# ============================================================
class _Canvas(ctk.CTkFrame):
    def __init__(self, master, page):
        super().__init__(master, fg_color=T.SURFACE, corner_radius=T.RADIUS,
                         border_width=1, border_color=T.BORDER)
        self.page = page
        self.tiles = []
        self.show_grid = True
        self.scale = 1.0
        self._cw = self._ch = 0
        self._ox = self._oy = 0
        self._last_size = (0, 0)
        self._relayout_job = None

        self._bg = tk.Canvas(self, highlightthickness=0, bd=0, bg=T.resolve(T.SURFACE))
        self._bg.place(x=0, y=0, relwidth=1, relheight=1)
        self.bind("<Configure>", self._on_configure)

    # ---------- 尺寸 ----------
    def _on_configure(self, event):
        if (event.width, event.height) == self._last_size:
            return
        self._last_size = (event.width, event.height)
        if self._relayout_job:
            try:
                self.after_cancel(self._relayout_job)
            except Exception:
                pass
        self._relayout_job = self.after(30, self.relayout)

    def relayout(self):
        self._relayout_job = None
        W, H = self.winfo_width(), self.winfo_height()
        if W < 80 or H < 60:
            return
        # 16:9 居中，留 12px 内边距
        W -= 24
        H -= 24
        if W / H > 16 / 9:
            ch = H
            cw = ch * 16 / 9
        else:
            cw = W
            ch = cw * 9 / 16
        cw, ch = max(240, cw), max(135, ch)
        self._cw, self._ch = cw, ch
        self._ox = (self.winfo_width() - cw) / 2
        self._oy = (self.winfo_height() - ch) / 2
        self.scale = cw / DB.LOGIC_W
        self.redraw_grid()
        for t in self.tiles:
            t.reposition()

    def redraw_grid(self):
        c = self._bg
        c.delete("all")
        # 窗口留白用应用底色，16:9 区域内才是「画布」本身，
        # 这样即使隐藏格线也能看清画布边界。
        c.configure(bg=T.resolve(T.BG))
        if self._cw <= 1 or self._ch <= 1:
            return
        x0, y0 = self._ox, self._oy
        x1, y1 = x0 + self._cw, y0 + self._ch
        if self.show_grid:
            fill = T.resolve(T.SURFACE_2)
        else:
            fill = T.resolve(("#FFFFFF", "#141419"))
        c.create_rectangle(x0, y0, x1, y1, fill=fill, outline="")
        if not self.show_grid:
            return
        color = T.resolve(T.BORDER)
        c.create_rectangle(x0, y0, x1, y1, outline=color, dash=(4, 4))
        for i in range(1, DB.GRID_COLS):
            x = x0 + i * DB.CELL_W * self.scale
            c.create_line(x, y0, x, y1, fill=color, dash=(2, 5))
        for j in range(1, DB.GRID_ROWS):
            y = y0 + j * DB.CELL_H * self.scale
            c.create_line(x0, y, x1, y, fill=color, dash=(2, 5))

    # ---------- 组件托管 ----------
    def add_tile(self, spec):
        cls = _TILE_CLASS.get(spec.get("kind"), ValueTile)
        t = cls(self, self.page, spec)
        self.tiles.append(t)
        t.reposition()
        return t

    def remove_tile(self, tile):
        if tile in self.tiles:
            self.tiles.remove(tile)
        try:
            tile.destroy()
        except Exception:
            pass
        self.page._sync_empty()
        self.page.commit()

    def clear_tiles(self):
        for t in list(self.tiles):
            try:
                t.destroy()
            except Exception:
                pass
        self.tiles.clear()

    def tiles_spec(self):
        return [t.tile for t in self.tiles]


# ============================================================
# 组件基类
# ============================================================
class DashboardTile(tk.Frame):
    """组件基类。

    刻意用原生 tk.Frame 而不是 CTkFrame：customtkinter 的 place() 禁止传
    width/height（要求写进构造函数），而本页面的组件尺寸随画布缩放实时变化，
    必须能在 place 时直接指定宽高。内部子控件仍用 CTk，外观不受影响。
    """

    def __init__(self, master, page, tile):
        super().__init__(master, bg=T.resolve(T.SURFACE), bd=0,
                         highlightthickness=1,
                         highlightbackground=T.resolve(T.BORDER),
                         highlightcolor=T.resolve(T.ACCENT))
        self.page = page
        self.tile = tile
        self._fonts = _fonts()
        self._drag = None
        self._resize = None

        self.head = ctk.CTkFrame(self, fg_color=T.resolve(T.SURFACE), height=_HEAD_H)
        self.head.pack(fill="x", padx=6, pady=(3, 0))
        self.head.pack_propagate(False)
        self.title_label = ctk.CTkLabel(
            self.head, text=self._title(), font=self._fonts.tiny,
            text_color=T.TEXT_2, anchor="w", fg_color=T.resolve(T.SURFACE))
        self.title_label.pack(side="left", fill="x", expand=True)
        self.del_btn = ctk.CTkLabel(self.head, text="✕", font=self._fonts.tiny,
                                    text_color=T.TEXT_3, width=18, cursor="hand2",
                                    fg_color=T.resolve(T.SURFACE))
        self.del_btn.pack(side="right")
        self.del_btn.bind("<Button-1>", lambda _e: self._delete())
        self.del_btn.bind("<Enter>", lambda _e: self.del_btn.configure(text_color=T.ERROR))
        self.del_btn.bind("<Leave>", lambda _e: self.del_btn.configure(text_color=T.TEXT_3))

        for w in (self.head, self.title_label):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
            w.bind("<Double-Button-1>", lambda _e: self.edit())
        self.title_label.bind("<Enter>", lambda _e: self._highlight(True))
        self.title_label.bind("<Leave>", lambda _e: self._highlight(False))

        self.body = ctk.CTkFrame(self, fg_color=T.resolve(T.SURFACE))
        self.body.pack(fill="both", expand=True, padx=3, pady=(0, 3))

        self.handle = ctk.CTkLabel(self, text="◢", font=self._fonts.tiny,
                                   text_color=T.TEXT_3, cursor="size_nw_se",
                                   fg_color=T.resolve(T.SURFACE))
        self.handle.place(relx=1.0, rely=1.0, anchor="se", x=-1, y=-1)
        self.handle.bind("<ButtonPress-1>", self._resize_start)
        self.handle.bind("<B1-Motion>", self._resize_move)
        self.handle.bind("<ButtonRelease-1>", self._resize_end)

        self.render()

    def _highlight(self, on):
        try:
            self.configure(highlightbackground=T.resolve(T.ACCENT if on else T.BORDER))
        except Exception:
            pass

    # ---------- 几何 ----------
    def reposition(self):
        t = self.tile
        s = self.page.canvas.scale
        ox, oy = self.page.canvas._ox, self.page.canvas._oy
        try:
            self.place(x=ox + t["gx"] * DB.CELL_W * s,
                       y=oy + t["gy"] * DB.CELL_H * s,
                       width=max(40, t["gw"] * DB.CELL_W * s - 1),
                       height=max(30, t["gh"] * DB.CELL_H * s - 1))
        except Exception:
            pass

    def _drag_start(self, event):
        try:
            self.lift()
        except Exception:
            pass
        self._drag = (event.x_root, event.y_root, self.tile["gx"], self.tile["gy"])
        self._highlight(True)

    def _drag_move(self, event):
        if not self._drag:
            return
        sx, sy, gx0, gy0 = self._drag
        s = self.page.canvas.scale
        if s <= 0:
            return
        dgx = round((event.x_root - sx) / (DB.CELL_W * s))
        dgy = round((event.y_root - sy) / (DB.CELL_H * s))
        gx, gy, _gw, _gh = DB.clamp_grid(gx0 + dgx, gy0 + dgy,
                                         self.tile["gw"], self.tile["gh"])
        if (gx, gy) != (self.tile["gx"], self.tile["gy"]):
            self.tile["gx"], self.tile["gy"] = gx, gy
            self.reposition()

    def _drag_end(self, _event):
        if not self._drag:
            return
        self._drag = None
        self._highlight(False)
        self.page.commit()

    def _resize_start(self, event):
        try:
            self.lift()
        except Exception:
            pass
        self._resize = (event.x_root, event.y_root, self.tile["gw"], self.tile["gh"])
        self._highlight(True)

    def _resize_move(self, event):
        if not self._resize:
            return
        sx, sy, gw0, gh0 = self._resize
        s = self.page.canvas.scale
        if s <= 0:
            return
        dgw = round((event.x_root - sx) / (DB.CELL_W * s))
        dgh = round((event.y_root - sy) / (DB.CELL_H * s))
        gx, gy, gw, gh = DB.clamp_grid(self.tile["gx"], self.tile["gy"],
                                       gw0 + dgw, gh0 + dgh)
        if (gw, gh) != (self.tile["gw"], self.tile["gh"]):
            self.tile["gw"], self.tile["gh"] = gw, gh
            self.reposition()

    def _resize_end(self, _event):
        if not self._resize:
            return
        self._resize = None
        self._highlight(False)
        self.render()
        self.page.commit()

    # ---------- 内容 ----------
    def _title(self):
        return DB.tile_title(self.tile, i18n.current())

    def clear_body(self):
        for w in self.body.winfo_children():
            w.destroy()

    def render(self):
        pass

    def refresh_data(self):
        self.render()
        try:
            self.title_label.configure(text=self._title())
        except Exception:
            pass

    def apply_theme(self):
        try:
            self.configure(bg=T.resolve(T.SURFACE),
                           highlightbackground=T.resolve(T.BORDER))
            self.head.configure(fg_color=T.resolve(T.SURFACE))
            self.body.configure(fg_color=T.resolve(T.SURFACE))
            self.title_label.configure(fg_color=T.resolve(T.SURFACE))
            self.del_btn.configure(fg_color=T.resolve(T.SURFACE))
            self.handle.configure(fg_color=T.resolve(T.SURFACE))
        except Exception:
            pass
        self.render()

    def _delete(self):
        self.page.canvas.remove_tile(self)

    def edit(self):
        pass


# ============================================================
# 数值卡
# ============================================================
class ValueTile(DashboardTile):
    def render(self):
        self.clear_body()
        spec = self.tile.get("spec") or {}
        r = DB.value_card(self.page._df, spec, i18n.current())

        # 名称已在标题栏，卡片主体只放大数字 + 口径说明，避免同一名称出现两次
        gh = self.tile.get("gh", 4)
        size = max(15, min(44, int(gh * DB.CELL_H / 6)))
        try:
            big = ctk.CTkFont(family=self._fonts.ui_family, size=size, weight="bold")
        except Exception:
            big = self._fonts.title

        ctk.CTkLabel(self.body, text=r["text"], font=big,
                     text_color=T.TEXT if r.get("ok") else T.TEXT_3,
                     anchor="w").pack(fill="both", expand=True, padx=8)
        hint = r.get("hint", "")
        if not r.get("ok"):
            hint = i18n.t("dash.err." + str(r.get("error") or "no_data"))
        ctk.CTkLabel(self.body, text=hint, font=self._fonts.tiny,
                     text_color=T.TEXT_3, anchor="w").pack(fill="x", padx=8, pady=(0, 4))

    def edit(self):
        res = DLG.ask_value(self, self.page._df, self.tile.get("spec"),
                            lang=i18n.current())
        if res:
            self.tile["spec"] = res
            self.render()
            self.title_label.configure(text=self._title())
            self.page.commit()


# ============================================================
# 图表
# ============================================================
class ChartTile(DashboardTile):
    def render(self):
        self.clear_body()
        spec = self.tile.get("spec") or {}
        try:
            import matplotlib
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            import charting
            charting.ensure_fonts()
        except Exception as e:
            ctk.CTkLabel(self.body, text=i18n.t("dash.chart.need_matplotlib", err=e),
                         font=self._fonts.tiny, text_color=T.ERROR,
                         wraplength=260, justify="left").pack(padx=6, pady=8)
            return

        data = DB.chart_series(self.page._df, spec, i18n.current())
        if data.get("error"):
            ctk.CTkLabel(self.body,
                         text=i18n.t("dash.err." + str(data["error"])),
                         font=self._fonts.tiny, text_color=T.WARNING,
                         wraplength=260, justify="left").pack(padx=6, pady=8)
            return

        s = self.page.canvas.scale or 1.0
        w_in = max(2.0, self.tile["gw"] * DB.CELL_W * s / 100.0)
        h_in = max(1.4, (self.tile["gh"] * DB.CELL_H * s - _HEAD_H) / 100.0)
        fig = Figure(figsize=(w_in, h_in), dpi=100)
        fig.patch.set_facecolor(T.resolve(T.SURFACE))
        ax = fig.add_subplot(111)
        try:
            _draw_chart(ax, fig, data, spec.get("ctype", "bar"))
        except Exception as e:
            ctk.CTkLabel(self.body, text=i18n.t("dash.chart.render_failed", err=e),
                         font=self._fonts.tiny, text_color=T.ERROR,
                         wraplength=260, justify="left").pack(padx=6, pady=8)
            return
        canvas = FigureCanvasTkAgg(fig, master=self.body)
        widget = canvas.get_tk_widget()
        widget.configure(bg=T.resolve(T.SURFACE), highlightthickness=0)
        widget.pack(fill="both", expand=True)
        canvas.draw_idle()

    def edit(self):
        res = DLG.ask_chart(self, self.page._df, self.tile.get("spec"),
                            lang=i18n.current())
        if res:
            self.tile["spec"] = res
            self.render()
            self.title_label.configure(text=self._title())
            self.page.commit()


# ============================================================
# 透视表
# ============================================================
class PivotTile(DashboardTile):
    def render(self):
        self.clear_body()
        spec = self.tile.get("spec") or {}
        r = DB.pivot_frame(self.page._df, spec, i18n.current())
        if r.get("error"):
            ctk.CTkLabel(self.body, text=i18n.t("dash.err." + str(r["error"])),
                         font=self._fonts.tiny, text_color=T.WARNING,
                         wraplength=260, justify="left").pack(padx=6, pady=8)
            return

        cols = r["columns"]
        wrap = ctk.CTkFrame(self.body, fg_color="transparent")
        wrap.pack(fill="both", expand=True)
        wrap.grid_rowconfigure(0, weight=1)
        wrap.grid_columnconfigure(0, weight=1)

        style = ttk.Style()
        try:
            style.configure("Dash.Treeview", rowheight=22, borderwidth=0,
                            font=(self._fonts.ui_family, 10))
            style.configure("Dash.Treeview.Heading", borderwidth=0,
                            font=(self._fonts.ui_family, 10, "bold"))
        except Exception:
            pass

        tree = ttk.Treeview(wrap, columns=[str(i) for i in range(len(cols))],
                            show="headings", style="Dash.Treeview")
        for i, c in enumerate(cols):
            tree.heading(str(i), text=str(c), anchor="w")
            width = min(180, max(64, len(str(c)) * 9 + 20))
            tree.column(str(i), width=width, minwidth=48, stretch=True, anchor="w")
        for row in r["rows"]:
            tree.insert("", "end", values=[str(x) for x in row])

        vsb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self._apply_tree_theme(tree)

    def _apply_tree_theme(self, tree):
        light = ctk.get_appearance_mode() == "Light"
        idx = 0 if light else 1
        try:
            style = ttk.Style()
            style.configure("Dash.Treeview",
                            background=T.SURFACE[idx], fieldbackground=T.SURFACE[idx],
                            foreground=T.TEXT[idx])
            style.configure("Dash.Treeview.Heading",
                            background=T.SURFACE_2[idx], foreground=T.TEXT_2[idx])
            style.map("Dash.Treeview",
                      background=[("selected", T.SELECTED_ROW[idx])])
        except Exception:
            pass

    def edit(self):
        res = DLG.ask_pivot(self, self.page._df, self.tile.get("spec"),
                            lang=i18n.current())
        if res:
            self.tile["spec"] = res
            self.render()
            self.title_label.configure(text=self._title())
            self.page.commit()


_TILE_CLASS = {
    DB.TILE_VALUE: ValueTile,
    DB.TILE_CHART: ChartTile,
    DB.TILE_PIVOT: PivotTile,
}


# ============================================================
# 绘图
# ============================================================
def _draw_chart(ax, fig, data, ctype):
    import matplotlib.ticker as mticker

    x = data.get("x") or []
    series = data.get("series") or []
    if not series:
        raise ValueError("no series")

    light = ctk.get_appearance_mode() == "Light"
    idx = 0 if light else 1
    fg = T.TEXT[idx]
    grid_c = T.BORDER[idx]
    palette = ["#5254E8", "#0EA5E9", "#10B981", "#F59E0B", "#EF4444",
               "#8B5CF6", "#14B8A6", "#EC4899", "#84CC16", "#F97316"]

    ax.set_facecolor(T.SURFACE[idx])
    for spine in ("top", "right"):
        if spine in ax.spines:
            ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        if spine in ax.spines:
            ax.spines[spine].set_color(grid_c)
    ax.tick_params(colors=fg, labelsize=8)
    ax.grid(axis="y", color=grid_c, linestyle=":", linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)

    if ctype == "pie":
        vals = [v for v in series[0]["values"] if v and v > 0]
        labels = [x[i] for i, v in enumerate(series[0]["values"]) if v and v > 0]
        if not vals:
            raise ValueError("pie needs positive values")
        if len(vals) > 12:
            vals, labels = vals[:12], labels[:12]
        ax.grid(False)
        # matplotlib 3.x 在 autopct 非空时返回 (wedges, texts, autotexts) 三元组，
        # 不能按二元组解包；这里不需要这些对象。
        ax.pie(vals, labels=labels, autopct="%1.0f%%",
               textprops={"fontsize": 8, "color": fg},
               colors=palette[:len(vals)],
               startangle=90, counterclock=False)
        ax.axis("equal")
        return

    if ctype == "scatter":
        for i, s in enumerate(series):
            ax.scatter(s.get("x") or [], s["values"], s=14,
                       color=palette[i % len(palette)], alpha=0.75,
                       label=s["name"], edgecolors="none")
        if len(series) > 1:
            ax.legend(fontsize=7, frameon=False, labelcolor=fg)
        ax.grid(True, color=grid_c, linestyle=":", linewidth=0.7, alpha=0.8)
        return

    n = len(x)
    if n == 0:
        raise ValueError("no categories")

    if ctype == "line":
        for i, s in enumerate(series):
            ax.plot(range(n), s["values"], marker="o", markersize=3,
                    linewidth=1.6, color=palette[i % len(palette)], label=s["name"])
        ax.set_xticks(range(n))
    else:  # bar
        import numpy as np
        k = len(series)
        width = 0.8 / max(1, k)
        base = np.arange(n)
        for i, s in enumerate(series):
            vals = [0 if v is None else v for v in s["values"]]
            ax.bar(base + (i - (k - 1) / 2) * width, vals, width=width * 0.92,
                   color=palette[i % len(palette)], label=s["name"])
        ax.set_xticks(base)

    labels = [str(v) for v in x]
    if len(labels) > 10:
        ax.set_xticklabels(labels, rotation=35, ha="right", fontsize=7)
    else:
        ax.set_xticklabels(labels, fontsize=8)
    if len(series) > 1:
        ax.legend(fontsize=7, frameon=False, labelcolor=fg, ncol=min(3, len(series)))
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _p: _short(v)))
    try:
        fig.tight_layout(pad=0.6)
    except Exception:
        pass


def _short(v, lang=None):
    lang = lang or i18n.current()
    try:
        a = abs(v)
        if a >= 1e8:
            return f"{v / 1e8:.1f}" + ("亿" if lang == "zh" else "B")
        if a >= 1e4:
            return f"{v / 1e4:.1f}" + ("万" if lang == "zh" else "K")
        if a >= 1000:
            return f"{v:,.0f}"
        return f"{v:g}"
    except Exception:
        return str(v)
