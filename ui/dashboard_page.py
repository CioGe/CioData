# -*- coding: utf-8 -*-
"""
数据展示页 · 画布与组件

结构：
  DashboardPage  工具栏 + 16:9 画布
  _Canvas        虚线网格背景（可隐藏 → 白板）+ 组件托管 + 缩放映射
  DashboardTile  组件基类：标题栏拖动、右下角缩放、删除、双击编辑
  ValueTile / ChartTile / PivotTile / TextTile

所有位置与尺寸以「格子」存储，渲染时按当前缩放比例换算，窗口缩放自动跟随。
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk, filedialog

import customtkinter as ctk

from . import theme as T
from . import dash_chart as DC
from .text_overlay import TextOverlay
from .widgets import FontsHolder, PrimaryButton, SubtleButton, GhostButton
from . import dashboard_dialogs as DLG
import dashboard as DB
import i18n

_HEAD_H = 26


def _fonts():
    return FontsHolder.get()


def _chart_style():
    """图表配色跟当前主题走，但只影响图内元素，不改窗口底色。"""
    idx = 0 if ctk.get_appearance_mode() == "Light" else 1
    return {
        "surface": T.SURFACE[idx],
        "text": T.TEXT[idx],
        "muted": T.TEXT_2[idx],
        "grid": T.BORDER[idx],
        "lang": i18n.current(),
    }


# ============================================================
# 页面
# ============================================================
class DashboardPage(ctk.CTkFrame):
    def __init__(self, master, on_change=None, on_status=None, on_ai=None, **kw):
        super().__init__(master, fg_color=T.BG, corner_radius=0, **kw)
        self._fonts = _fonts()
        self._on_change = on_change
        self._on_status = on_status
        self._on_ai = on_ai           # 文字块「AI 生成」的出口，由 App 注入
        self._df = None
        self._pending = None
        self._layout = {"tiles": [], "show_grid": True}
        # 透明文字块：Tk 子控件不能像素级透明，只能开一层色键窗口来画，
        # 页面这边负责在布局 / 选中 / 主题变化时把它同步一遍。
        self._overlay = None
        self._ov_job = None
        self._active = True           # App 切到数据页时置 False，叠加层跟着藏

        self._build_toolbar()
        self.canvas = _Canvas(self, self)
        self.canvas.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self._build_empty_hint()
        self.bind("<Destroy>", self._on_destroy, add="+")
        # 从别的程序切回来（Alt+Tab / 点任务栏）时主窗口会跑到最前，叠加窗口
        # 可能被压到下面，顺手补一次置顶。绑定记下 id，页面销毁时要摘干净，
        # 否则语言切换重建界面会留下指向已销毁对象的回调。
        self._focus_bind = None
        try:
            self._focus_bind = self.winfo_toplevel().bind(
                "<FocusIn>", self._on_root_focus, add="+")
        except Exception:
            self._focus_bind = None
        # 拖窗口 / 拉边框时 Configure 是连续的，靠轮询会明显滞后，这里即时跟一次
        self._conf_bind = None
        try:
            self._conf_bind = self.winfo_toplevel().bind(
                "<Configure>", self._on_root_configure, add="+")
        except Exception:
            self._conf_bind = None
        self._ov_job = self.after(400, self._ov_tick)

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

        self.btn_text = GhostButton(bar, text=i18n.t("dash.insert_text"),
                                    command=self._insert_text, height=30)
        self.btn_text.pack(side="left", padx=6, pady=8)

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

    # ---------- 选中 ----------
    def select_tile(self, tile):
        """点了某个卡片：只有它显示边框和操作提示，其余全部收起。"""
        changed = False
        for t in self.canvas.tiles:
            want = (t is tile)
            if t.selected != want:
                t.set_selected(want)
                changed = True
        if changed:
            self._status(i18n.t("dash.tile_hint"))

    def deselect_all(self):
        for t in self.canvas.tiles:
            if t.selected:
                t.set_selected(False)

    # ---------- 透明文字块的叠加层 ----------
    def sync_overlay(self, force=False):
        """把「要透明显示的文字块」重新画一遍。

        没有透明文字块时连窗口都不建（_overlay 保持 None），所以不用这个功能
        的用户不会多出任何窗口或后台开销。
        """
        if self._overlay is None:
            if not self._has_transparent():
                return
            self._overlay = TextOverlay(self)
        self._overlay.sync(force)

    def _has_transparent(self):
        for t in self.canvas.tiles:
            try:
                if t.is_transparent():
                    return True
            except Exception:
                continue
        return False

    def set_active(self, on):
        """App 把这一页压到别的页下面时调用：叠加层是独立窗口，不跟着 lift，
        必须手动收起，否则切到数据页后文字会浮在数据页上面。"""
        self._active = bool(on)
        if not self._active:
            if self._overlay is not None:
                self._overlay.hide()
        else:
            self.sync_overlay(force=True)     # 切回本页时重新排到最上层

    def _ov_tick(self):
        """主窗口会动、会缩、会被别的窗口盖住，这些事件 Tk 不一定都通知到，
        所以用一个低频轮询兜底：有叠加层时 150ms，没有时 700ms。"""
        self._ov_job = None
        try:
            self.sync_overlay()
        except Exception:
            pass
        delay = 150 if (self._overlay is not None and self._overlay.visible) else 700
        try:
            self._ov_job = self.after(delay, self._ov_tick)
        except Exception:
            self._ov_job = None

    def _on_root_focus(self, event=None):
        try:
            if event is not None and event.widget is not self.winfo_toplevel():
                return          # 只是页内某个控件抢到焦点，不用动叠加层
        except Exception:
            return
        self.sync_overlay(force=True)

    def _on_root_configure(self, event=None):
        try:
            if event is not None and event.widget is not self.winfo_toplevel():
                return
        except Exception:
            return
        self.sync_overlay()

    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self:
            return
        for attr, seq in (("_focus_bind", "<FocusIn>"),
                          ("_conf_bind", "<Configure>")):
            bid = getattr(self, attr, None)
            if bid:
                try:
                    self.winfo_toplevel().unbind(seq, bid)
                except Exception:
                    pass
                setattr(self, attr, None)
        if self._ov_job:
            try:
                self.after_cancel(self._ov_job)
            except Exception:
                pass
            self._ov_job = None
        if self._overlay is not None:
            self._overlay.destroy()
            self._overlay = None

    # ---------- 布局 ----------
    def load_layout(self, layout):
        lay = DB.sanitize_layout(layout or {})
        # 老布局里没有名字的组件补一个默认名（图表 1 / 表格 2 …），
        # 否则「AI 生成 · 基于」下拉里会出现一串没法区分的自动标题。
        taken = []
        for t in lay.get("tiles", []):
            spec = t.setdefault("spec", {})
            if not str(spec.get("label") or "").strip():
                spec["label"] = DB.default_label(t.get("kind"), taken, i18n.current())
            taken.append(t)
        self._layout = lay
        self.grid_var.set(bool(lay.get("show_grid", True)))
        self.canvas.show_grid = bool(lay.get("show_grid", True))
        self.canvas.clear_tiles()
        for t in lay.get("tiles", []):
            self.canvas.add_tile(t)
        self.canvas.lift_text_tiles()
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

    def _insert_text(self):
        """＋ 文字：自由文字块，可以调 AI 基于页面上已有的图表生成解读。"""
        spec = DB.default_text_spec()
        res = DLG.ask_text(self, self._df, spec, self.text_targets(),
                           generate=self._on_ai, lang=i18n.current())
        if not res:
            return
        self._add_tile(DB.TILE_TEXT, res, 16, 4)

    def text_targets(self):
        """「基于：」下拉的候选——只列已经放在画布上的图表 / 表格 / 数值。"""
        out = []
        for t in self.canvas.tiles:
            kind = t.tile.get("kind")
            if kind == DB.TILE_TEXT:
                continue
            out.append({"id": t.tile.get("id"),
                        "kind": kind,
                        "label": DB.tile_title(t.tile, i18n.current()),
                        "tile": t.tile})
        return out

    def _add_tile(self, kind, spec, gw, gh):
        tiles = self.canvas.tiles_spec()
        gx, gy, gw, gh = DB.find_free_slot(tiles, gw, gh)
        spec = dict(spec or {})
        if not str(spec.get("label") or "").strip():
            spec["label"] = DB.default_label(kind, tiles, i18n.current())
        tile = DB.make_tile(kind, spec=spec, gx=gx, gy=gy, gw=gw, gh=gh)
        w = self.canvas.add_tile(tile)
        self._sync_empty()
        # 新插入的卡片默认选中，用户马上能看到「✥ / ✕ / ◢」三个提示
        self.select_tile(w)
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
        self.sync_overlay()      # 叠加层用直接取色的文字，主题换了得重画一遍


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
        # 点画布空白处 = 取消选中，所有边框与操作提示一起隐藏
        self._bg.bind("<Button-1>", lambda _e: self.page.deselect_all())
        self.bind("<Button-1>", lambda _e: self.page.deselect_all())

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
        self.lift_text_tiles()
        return t

    def lift_text_tiles(self):
        """文字块永远盖在图表 / 表格上面（后插入的图表也不许压住它）。"""
        for t in self.tiles:
            if t.tile.get("kind") != DB.TILE_TEXT:
                continue
            try:
                t.lift()
            except Exception:
                pass

    def remove_tile(self, tile):
        if tile in self.tiles:
            self.tiles.remove(tile)
        try:
            tile.destroy()
        except Exception:
            pass
        self.page._sync_empty()
        self.page.sync_overlay()      # 删掉的可能是透明文字块，叠加层要立刻跟上
        self.page.commit()

    def clear_tiles(self):
        for t in list(self.tiles):
            try:
                t.destroy()
            except Exception:
                pass
        self.tiles.clear()
        self.page.sync_overlay()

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

    选中态（v3.6）：默认**不画边框**，页面保持干净；点一下某个卡片才出现
    1px 强调色边框 + 左上「✥ 拖动」+ 右上「✕ 删除」+ 右下「◢ 缩放」三个提示。
    点画布空白处或点别的卡片，这些提示立刻收回去。导出 PPT 时同样不带边框。
    """

    def __init__(self, master, page, tile):
        super().__init__(master, bg=T.resolve(T.SURFACE), bd=0,
                         highlightthickness=0,
                         highlightbackground=T.resolve(T.ACCENT),
                         highlightcolor=T.resolve(T.ACCENT))
        self.page = page
        self.tile = tile
        self._fonts = _fonts()
        self._drag = None
        self._resize = None
        self._selected = False

        self.head = ctk.CTkFrame(self, fg_color=T.resolve(T.SURFACE), height=_HEAD_H)
        self.head.pack(fill="x", padx=6, pady=(3, 0))
        self.head.pack_propagate(False)
        # 拖动提示：只有选中时才露出来，平时标题直接顶到左边
        self.grip = ctk.CTkLabel(self.head, text="✥", font=self._fonts.tiny,
                                 text_color=T.ACCENT, width=14,
                                 cursor="fleur", fg_color=T.resolve(T.SURFACE))
        self.title_label = ctk.CTkLabel(
            self.head, text=self._title(), font=self._fonts.tiny,
            text_color=T.TEXT_2, anchor="w", fg_color=T.resolve(T.SURFACE))
        self.title_label.pack(side="left", fill="x", expand=True)
        self.del_btn = ctk.CTkLabel(self.head, text="✕", font=self._fonts.tiny,
                                    text_color=T.TEXT_3, width=18, cursor="hand2",
                                    fg_color=T.resolve(T.SURFACE))
        self.del_btn.bind("<Button-1>", lambda _e: self._delete())
        self.del_btn.bind("<Enter>", lambda _e: self.del_btn.configure(text_color=T.ERROR))
        self.del_btn.bind("<Leave>", lambda _e: self.del_btn.configure(text_color=T.TEXT_3))

        for w in (self.head, self.title_label, self.grip):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)
            w.bind("<Double-Button-1>", lambda _e: self.edit())

        self.body = ctk.CTkFrame(self, fg_color=T.resolve(T.SURFACE))
        self.body.pack(fill="both", expand=True, padx=3, pady=(0, 3))

        self.handle = ctk.CTkLabel(self, text="◢", font=self._fonts.tiny,
                                   text_color=T.TEXT_3, cursor="size_nw_se",
                                   fg_color=T.resolve(T.SURFACE))
        self.handle.bind("<ButtonPress-1>", self._resize_start)
        self.handle.bind("<B1-Motion>", self._resize_move)
        self.handle.bind("<ButtonRelease-1>", self._resize_end)

        self.render()
        self._apply_title_style()
        self._bind_select()

    # ---------- 选中态 ----------
    def _bind_select(self, w=None):
        """把「点我 = 选中我」挂到卡片和它的所有后代控件上。

        子控件（Treeview / matplotlib 画布 / 标签）不会把点击冒泡给父控件，
        所以只能递归绑；用 add="+" 保证不覆盖控件自己的绑定。
        """
        w = w if w is not None else self
        try:
            w.bind("<Button-1>", self._on_click, add="+")
        except Exception:
            pass
        for c in w.winfo_children():
            self._bind_select(c)

    def _on_click(self, _event=None):
        self.page.select_tile(self)

    def _bind_new_body_children(self):
        for c in self.body.winfo_children():
            self._bind_select(c)

    def set_selected(self, on):
        """显示 / 收起边框与三个操作提示。重复调用幂等。"""
        on = bool(on)
        self._selected = on
        try:
            self.configure(highlightthickness=1 if on else 0)
        except Exception:
            pass
        try:
            if on:
                self.grip.pack(side="left", padx=(2, 4), before=self.title_label)
                self.del_btn.pack(side="right")
                self.handle.place(relx=1.0, rely=1.0, anchor="se", x=-1, y=-1)
            else:
                self.grip.pack_forget()
                self.del_btn.pack_forget()
                self.handle.place_forget()
        except Exception:
            pass

    @property
    def selected(self):
        return self._selected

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

    def _raise(self):
        """把当前卡片提到最前；但如果它不是文字块，还得把文字块重新压回最上面。"""
        try:
            self.lift()
        except Exception:
            pass
        if self.tile.get("kind") != DB.TILE_TEXT:
            try:
                self.page.canvas.lift_text_tiles()
            except Exception:
                pass

    def _drag_start(self, event):
        self._raise()
        self.page.select_tile(self)
        self._drag = (event.x_root, event.y_root, self.tile["gx"], self.tile["gy"])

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
                                         self.tile["gw"], self.tile["gh"],
                                         *DB.min_size(self.tile.get("kind")))
        if (gx, gy) != (self.tile["gx"], self.tile["gy"]):
            self.tile["gx"], self.tile["gy"] = gx, gy
            self.reposition()

    def _drag_end(self, _event):
        if not self._drag:
            return
        self._drag = None
        self.page.commit()

    def _resize_start(self, event):
        self._raise()
        self.page.select_tile(self)
        self._resize = (event.x_root, event.y_root, self.tile["gw"], self.tile["gh"])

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
                                       gw0 + dgw, gh0 + dgh,
                                       *DB.min_size(self.tile.get("kind")))
        if (gw, gh) != (self.tile["gw"], self.tile["gh"]):
            self.tile["gw"], self.tile["gh"] = gw, gh
            self.reposition()

    def _resize_end(self, _event):
        if not self._resize:
            return
        self._resize = None
        self.render()
        self.page.commit()

    # ---------- 内容 ----------
    def _spec(self):
        return self.tile.get("spec") or {}

    def _title(self):
        return DB.tile_title(self.tile, i18n.current())

    def _apply_title_style(self):
        """标题的对齐 / 字体 / 字号来自配置，卡片和 PPT 导出都用这一份。"""
        spec = self._spec()
        fam = spec.get("title_font") or self._fonts.ui_family
        align = spec.get("title_align")
        if align not in DC.TITLE_ALIGNS:
            align = "left"
        try:
            self.title_label.configure(
                font=ctk.CTkFont(family=fam, size=DC.title_size(spec)),
                anchor={"left": "w", "center": "center", "right": "e"}[align])
        except Exception:
            pass

    def clear_body(self):
        for w in self.body.winfo_children():
            w.destroy()
        # 新画的控件要等 render() 跑完才存在，所以放到空闲回调里挂「点我即选中」
        try:
            self.after_idle(self._bind_new_body_children)
        except Exception:
            pass

    def render(self):
        pass

    def refresh_data(self):
        self.render()
        try:
            self.title_label.configure(text=self._title())
        except Exception:
            pass
        self._apply_title_style()

    def apply_theme(self):
        try:
            self.configure(bg=T.resolve(T.SURFACE),
                           highlightbackground=T.resolve(T.ACCENT))
            self.head.configure(fg_color=T.resolve(T.SURFACE))
            self.body.configure(fg_color=T.resolve(T.SURFACE))
            self.title_label.configure(fg_color=T.resolve(T.SURFACE))
            self.grip.configure(fg_color=T.resolve(T.SURFACE))
            self.del_btn.configure(fg_color=T.resolve(T.SURFACE))
            self.handle.configure(fg_color=T.resolve(T.SURFACE))
        except Exception:
            pass
        self.render()
        self._apply_title_style()
        # 主题切换会重建内容，选中态跟着收回去，避免边框配不上新底色
        self.set_selected(self._selected)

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
            DC.draw_chart(ax, fig, data, spec, _chart_style())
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
            self._apply_title_style()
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

        # 每个卡片一套独立样式名：ttk 样式是全局的，两张表字体不同时不互相覆盖
        fam = spec.get("body_font") or self._fonts.ui_family
        size = DC.body_size(spec)
        sname = f"Dash{id(self)}.Treeview"
        style = ttk.Style()
        try:
            style.configure(sname, rowheight=max(18, int(size * 2.1)),
                            borderwidth=0, font=(fam, size))
            # 表头与内容同字体，只是加粗
            style.configure(sname + ".Heading", borderwidth=0,
                            font=(fam, size, "bold"))
        except Exception:
            pass

        tree = ttk.Treeview(wrap, columns=[str(i) for i in range(len(cols))],
                            show="headings", style=sname)
        for i, c in enumerate(cols):
            tree.heading(str(i), text=str(c), anchor="w")
            width = min(180, max(64, len(str(c)) * (size - 1) + 20))
            tree.column(str(i), width=width, minwidth=48, stretch=True, anchor="w")
        for row in r["rows"]:
            tree.insert("", "end", values=[str(x) for x in row])

        vsb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        # 滚动条默认不露面：这张页是拿去汇报的，静止状态必须干净。
        # 只有内容真的装不下才把它请出来，把卡片拉大之后又会自动收回去。
        vsb.grid_remove()
        hsb.grid_remove()
        self._bars = (tree, vsb, hsb)
        self._bar_shown = [False, False]
        self.after(60, self._fit_bars)
        self._apply_tree_theme(tree, sname)

    def _fit_bars(self, tries=0):
        """按「是否真的溢出」决定滚动条去留。加竖条会挤窄表格，所以要多量一轮。"""
        bars = getattr(self, "_bars", None)
        if not bars:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        tree, vsb, hsb = bars
        try:
            tree.update_idletasks()
            y0, y1 = tree.yview()
            x0, x1 = tree.xview()
        except Exception:
            return
        need = ((y1 - y0) < 0.998, (x1 - x0) < 0.998)
        changed = False
        for idx, bar, where in ((0, vsb, {"row": 0, "column": 1, "sticky": "ns"}),
                                (1, hsb, {"row": 1, "column": 0, "sticky": "ew"})):
            if bool(need[idx]) == bool(self._bar_shown[idx]):
                continue
            changed = True
            self._bar_shown[idx] = bool(need[idx])
            try:
                if need[idx]:
                    bar.grid(**where)
                else:
                    bar.grid_remove()
            except Exception:
                pass
        if changed and tries < 2:
            try:
                self.after(40, lambda: self._fit_bars(tries + 1))
            except Exception:
                pass

    def _apply_tree_theme(self, tree, sname="Dash.Treeview"):
        light = ctk.get_appearance_mode() == "Light"
        idx = 0 if light else 1
        try:
            # 卡片里的透视表同样要有深底白字、不能有白边：先让 theme 把 clam
            # 主题与滚动条配好，再按卡片自己的 style 名覆盖一遍（继承默认也生效，
            # 这里显式写一遍是防止某些 tk 版本不认样式名继承）。
            T.apply_ttk(light)
            style = ttk.Style()
            style.configure(sname,
                            background=T.TREE_ROW[idx],
                            fieldbackground=T.TREE_ROW[idx],
                            foreground=T.TREE_TEXT[idx],
                            borderwidth=0, relief="flat")
            style.configure(sname + ".Heading",
                            background=T.TREE_HEAD[idx],
                            foreground=T.TREE_TEXT2[idx],
                            borderwidth=0, relief="flat", padding=(6, 5))
            style.map(sname,
                      background=[("selected", T.SELECTED_ROW[idx])],
                      foreground=[("selected", T.TEXT[idx])])
        except Exception:
            pass

    def edit(self):
        res = DLG.ask_pivot(self, self.page._df, self.tile.get("spec"),
                            lang=i18n.current())
        if res:
            self.tile["spec"] = res
            self.render()
            self.title_label.configure(text=self._title())
            self._apply_title_style()
            self.page.commit()


# ============================================================
# 文字块
# ============================================================
class TextTile(DashboardTile):
    """自由文字块：标题 / 结论 / 注解。

    刻意不显示标题栏——汇报页上的文字就是文字本身，再加一条灰标题只会把版面切碎。
    拖动靠「按住文字本身」；选中时左上 ✥、右上 ✕、右下 ◢。
    重排 / 拖动 / 缩放之后都会 lift 回最上层，所以文字永远不会被图表盖住。
    """

    _text = None      # 类属性：基类 __init__ 里会先跑一次 render()

    def __init__(self, master, page, tile):
        super().__init__(master, page, tile)
        # 标题栏没用了，收起来；正文上边留一条窄带，选中时的 ✥ 才有地方站
        try:
            self.head.pack_forget()
            self.body.pack_configure(padx=10, pady=(14, 10))
        except Exception:
            pass
        # 基类的 ✕ / ✥ 都挂在 head 里，head 一藏就跟着消失，所以另做一套
        self.close_btn = ctk.CTkLabel(self, text="✕", font=self._fonts.tiny,
                                      text_color=T.TEXT_3, width=18, cursor="hand2",
                                      fg_color=T.resolve(T.SURFACE))
        self.close_btn.bind("<Button-1>", lambda _e: self._delete())
        self.close_btn.bind("<Enter>", lambda _e: self.close_btn.configure(text_color=T.ERROR))
        self.close_btn.bind("<Leave>", lambda _e: self.close_btn.configure(text_color=T.TEXT_3))
        self.mark = ctk.CTkLabel(self, text="✥", font=self._fonts.tiny,
                                 text_color=T.ACCENT, width=14, cursor="fleur",
                                 fg_color=T.resolve(T.SURFACE))
        self._bind_drag(self)
        self._bind_drag(self.body)
        self.render()
        self._bind_select()

    # ---------- 交互 ----------
    def _bind_drag(self, w):
        w.bind("<ButtonPress-1>", self._drag_start, add="+")
        w.bind("<B1-Motion>", self._drag_move, add="+")
        w.bind("<ButtonRelease-1>", self._drag_end, add="+")
        w.bind("<Double-Button-1>", lambda _e: self.edit(), add="+")

    def set_selected(self, on):
        on = bool(on)
        self._selected = on
        if self.is_transparent():
            # 透明文字块在画布上不可见，✥ / ✕ / ◢ 由叠加层画（那三个方块是
            # 不透明的，才有点得中的面积），这里只通知它重画。
            self.page.sync_overlay()
            return
        try:
            self.configure(highlightthickness=1 if on else 0)
        except Exception:
            pass
        try:
            if on:
                self.mark.place(x=2, y=0)
                self.close_btn.place(relx=1.0, x=-2, y=0, anchor="ne")
                self.handle.place(relx=1.0, rely=1.0, anchor="se", x=-1, y=-1)
                self.lift()
            else:
                self.mark.place_forget()
                self.close_btn.place_forget()
                self.handle.place_forget()
        except Exception:
            pass

    # ---------- 内容 ----------
    def is_transparent(self):
        """底色是否透明。透明时必须走叠加层：Tk 子控件做不到像素级透明。"""
        return bool(self._spec().get("transparent"))

    def canvas_rect(self):
        """在画布坐标系里的像素矩形 (x, y, w, h)，屏幕绘制和 place 共用一份。"""
        t = self.tile
        s = self.page.canvas.scale
        ox, oy = self.page.canvas._ox, self.page.canvas._oy
        return (ox + t["gx"] * DB.CELL_W * s,
                oy + t["gy"] * DB.CELL_H * s,
                max(40, t["gw"] * DB.CELL_W * s - 1),
                max(30, t["gh"] * DB.CELL_H * s - 1))

    def _tk_font(self):
        spec = self._spec()
        fam = spec.get("body_font") or self._fonts.ui_family
        return (fam, DC.body_size(spec))

    def render(self):
        self.clear_body()
        if self.is_transparent():
            # 透明模式下卡片整体不显示，文字交给 TextOverlay 画到叠加窗口上。
            # 这个 Frame 退化成「记账骨架」（reposition 里 place_forget），
            # 格子坐标 / 拖动 / 缩放 / 删除的数学照旧复用基类。
            self._text = None
            self.page.sync_overlay()
            return
        txt = str(self._spec().get("text") or "")
        self._text = tk.Label(
            self.body, text=txt, bg=T.resolve(T.SURFACE), fg=T.resolve(T.TEXT),
            font=self._tk_font(), justify="left", anchor="nw",
            wraplength=200, bd=0, highlightthickness=0)
        self._text.pack(fill="both", expand=True)
        self._bind_drag(self._text)
        try:
            self.after_idle(self._fit_wrap)
        except Exception:
            pass
        self.page.sync_overlay()      # 刚关掉透明时叠加层要及时收起

    def _fit_wrap(self, retry=0):
        """按卡片实际宽度重算换行宽度，窗口缩放 / 拖大拖小时文字跟着重排。"""
        if self.is_transparent() or self._text is None:
            return
        try:
            # 用卡片自身宽度而不是 body 的实测宽度：render() 刚重建完 label 时
            # body 还没排版，winfo_width() 会是 1，一取就误判成「太窄」直接放弃。
            w = self.winfo_width()
        except Exception:
            return
        if w <= 1:
            # 尺寸还没落到控件上，下一轮空闲再算（最多重试几次，避免死循环）
            if retry < 5:
                try:
                    self.after(30, lambda: self._fit_wrap(retry + 1))
                except Exception:
                    pass
            return
        try:
            # 文字块最小能缩到 2 格（约 60px），换行宽度必须跟着缩，
            # 否则窄块里的字会被裁掉而不是折行。
            self._text.configure(wraplength=max(24, w - 8))
        except Exception:
            pass

    def reposition(self):
        x, y, w, h = self.canvas_rect()
        if self.is_transparent():
            # 画布上这一层不留下任何像素，否则实心矩形还是会盖住图表
            try:
                self.place_forget()
            except Exception:
                pass
            self.page.sync_overlay()
            return
        try:
            self.place(x=x, y=y, width=w, height=h)
        except Exception:
            pass
        try:
            self.after_idle(self._fit_wrap)
        except Exception:
            pass

    def apply_theme(self):
        super().apply_theme()
        for w in (self.close_btn, self.mark):
            try:
                w.configure(fg_color=T.resolve(T.SURFACE))
            except Exception:
                pass

    def edit(self):
        res = DLG.ask_text(self, self.page._df, self.tile.get("spec"),
                           self.page.text_targets(), generate=self.page._on_ai,
                           lang=i18n.current(), editing=True)
        if res:
            self.tile["spec"] = res
            self.render()
            self.reposition()
            self._apply_title_style()
            self.page.commit()


_TILE_CLASS = {
    DB.TILE_VALUE: ValueTile,
    DB.TILE_CHART: ChartTile,
    DB.TILE_PIVOT: PivotTile,
    DB.TILE_TEXT: TextTile,
}
