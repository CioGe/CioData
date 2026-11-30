# -*- coding: utf-8 -*-
"""透明文字块的叠加渲染层（窗口级色键透明）。

为什么非要有这么一层：
    Tk 的子控件没有像素级透明。文字块如果是一个普通 Frame / Label，它的矩形
    是实心的，会整块盖住下面的图表 —— 用户要的「底色透明、不遮挡其他元素」
    用子控件根本做不到，把 bg 设成空串在 Windows 上会被直接拒掉
    （unknown color name ""，那是 X11 才有的行为）。

    窗口管理器唯一给的手段是「分层窗口 + 色键」：整个窗口底色填成一个正常
    界面绝不会用到的品红，系统把这种颜色的像素整块挖空 —— 挖空处既看不见，
    鼠标点上去也会穿到下面的窗口。Tk 侧对应
    ``overrideredirect(True)`` + ``wm_attributes("-transparentcolor", 品红)``，
    只能作用在 Toplevel 上，所以文字搬到 Toplevel 里用 Canvas item 画，
    画布上原来的文字块只留一个不显示的「定位骨架」负责记账。

    品红的坑（实测两个，都踩过）：
      1. 光 deiconify() 不够。Tk 映射出来的 Toplevel 会落在主窗口**下面**，
	 wm stackorder 里能看见它在最底层，屏幕上什么都没有（截图能骗人：
	 CAPTUREBLT 会把看不见的分层窗口也抓进来）。必须在 deiconify 之后
	 补一次 lift()。
      2. 底色不能用品红。GDI 画字有抗锯齿，字边像素是「文字色↔窗口底色」的
	 混合，底色是品红就镶一圈粉边。所以色键取「文字色差 1」的怪色：混合
	 结果肉眼看不出来，系统仍然能把纯底色那一块整片挖空。

分工：
    TextTile       只管格子坐标、拖动 / 缩放 / 删除的数学（全部基于 x_root），
                   以及「要不要透明」这个开关；
    TextOverlay    只管把透明文字块画到屏幕上，并把鼠标事件转发给 TextTile。
    两者之间只靠 canvas_rect() / _tk_font() / _spec() 三个公开方法通信。
"""

from __future__ import annotations

import tkinter as tk

from . import theme as T

FALLBACK_KEY = "#FE00FE"   # 取不到主题色时的兜底（纯品红，能看出粉边）
PAD_X = 10            # 与普通文字块的 body padx 对齐
PAD_Y = 14            # 与普通文字块的 body pady 对齐
BTN = 20              # 选中时三个方形按钮的边长


def key_color():
    """色键取「文字色把最低位翻一下」：和文字色差 1，抗锯齿混出来看不出来，
    又绝不会和文字本身撞色（撞了字就被挖空了）。"""
    fill = T.resolve(T.TEXT)
    try:
        if not (isinstance(fill, str) and fill.startswith("#") and len(fill) == 7):
            return FALLBACK_KEY
        r = int(fill[1:3], 16)
        g = int(fill[3:5], 16)
        b = int(fill[5:7], 16) ^ 0x01
        return "#%02X%02X%02X" % (r, g, b)
    except Exception:
        return FALLBACK_KEY


class TextOverlay:
    """一个页面一个实例，懒创建；没有透明文字块时自动隐藏，不留空窗口。"""

    def __init__(self, page):
        self.page = page
        self.win = None
        self.cv = None
        self._geom = None
        self._sig = None
        self._key = None
        self._visible = False
        self._drag = None          # (tile, "mv" | "rs")

    # ==================== 生命周期 ====================
    def _alive(self):
        try:
            return self.win is not None and self.win.winfo_exists()
        except Exception:
            return False

    def _ensure(self):
        """建窗口。顺序有讲究，照抄验证过的原型：
        withdraw → transient → overrideredirect → 色键 → deiconify（后面由
        sync 统一做，因为还要 lift 一次才排得上去）。"""
        if self._alive():
            return True
        root = self.page.winfo_toplevel()
        key = self._key or key_color()
        try:
            win = tk.Toplevel(root)
            win.withdraw()
            win.transient(root)          # 挂在主窗口名下：主窗口最小化它跟着藏
            win.overrideredirect(True)   # 无标题栏、不进任务栏
            win.configure(bg=key)
            win.wm_attributes("-transparentcolor", key)
        except Exception:
            try:
                win.destroy()
            except Exception:
                pass
            return False
        cv = tk.Canvas(win, bg=key, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        cv.bind("<ButtonPress-1>", self._on_press, add="+")
        cv.bind("<B1-Motion>", self._on_motion, add="+")
        cv.bind("<ButtonRelease-1>", self._on_release, add="+")
        self.win, self.cv = win, cv
        self._geom = None
        self._sig = None
        self._visible = False
        return True

    def _grab(self):
        """当前有没有模态窗口抢着鼠标（CTk 弹窗都 grab_set）。"""
        try:
            return self.page.winfo_toplevel().grab_current()
        except Exception:
            return None

    def _blocked_by_grab(self):
        """有别人的模态弹窗就返回 True；抓在自己身上（拖动时的隐式 grab）不算。"""
        g = self._grab()
        if g is None:
            return False
        if self._alive():
            try:
                if g is self.win or str(g).startswith(str(self.win)):
                    return False
            except Exception:
                pass
        return True

    @property
    def visible(self):
        return bool(self._visible)

    def hide(self):
        self._drag = None
        if not self._alive():
            self._visible = False
            return
        try:
            self.win.withdraw()
        except Exception:
            pass
        self._visible = False
        self._geom = None
        self._sig = None

    def destroy(self):
        self._drag = None
        if self._alive():
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = self.cv = None
        self._visible = False
        self._geom = self._sig = None

    # ==================== 同步 ====================
    def sync(self, force=False):
        """把当前所有透明文字块画到屏幕上。由页面在布局 / 选中 / 主题变化时调用。

        force=True 时会再 lift 一次：App 被切回前台、或用户刚点了这一页的时候，
        叠加窗口可能已经滑到主窗口下面，需要重新排到最上层。
        """
        page = self.page
        # 有模态弹窗抢着鼠标时一律让位：叠加层是独立窗口，不参与 grab，
        # 不收起来就会浮在弹窗上面。
        if self._blocked_by_grab():
            self.hide()
            return
        plan = self._plan()
        if not plan or not getattr(page, "_active", True):
            self.hide()
            return
        root = page.winfo_toplevel()
        try:
            # 黑名单而不是白名单：Windows 上「最大化」时 wm state 返回 zoomed
            # 而不是 normal，写成 != "normal" 会让叠加层一最大化就整块消失。
            # 只有最小化（iconic）和隐藏（withdrawn）才真的需要让位。
            if str(root.state()) in ("iconic", "withdrawn"):
                self.hide()
                return
        except Exception:
            pass
        try:
            # 只跳过、不 hide：主题切换 / 重建控件的那一瞬间 winfo_ismapped()
            # 会短暂返回 0，如果当成「页面不可见」处理，叠加层会莫名其妙消失。
            if not page.canvas.winfo_ismapped():
                return
        except Exception:
            pass

        # 主题切换会改文字色，色键是跟着文字色算的：变了就得重建窗口
        key = key_color()
        if key != self._key:
            self.destroy()
            self._key = key
        if not self._ensure():
            return

        canv = page.canvas
        try:
            geom = (canv.winfo_rootx(), canv.winfo_rooty(),
                    canv.winfo_width(), canv.winfo_height())
        except Exception:
            self.hide()
            return
        if geom[2] < 20 or geom[3] < 20:
            self.hide()
            return
        moved = geom != self._geom
        if moved:
            try:
                self.win.geometry("%dx%d+%d+%d" % (geom[2], geom[3], geom[0], geom[1]))
            except Exception:
                self.hide()
                return
            self._geom = geom
            # 搬窗口 / 最大化 / 还原之后，分层窗口的内容会跟着窗口整体平移，
            # 而 Tk 只有收到完整的 expose 才会重画。不强制重画的话，文字会
            # 停在原地或整块不见（最大化后「文字消失」就是这么来的）。
            self._sig = None
        if not self._visible:
            try:
                self.win.deiconify()
                # 关键一步：deiconify 出来的窗口会排在主窗口下面，不 lift 就
                # 「存在但看不见」。它只在显示 / 从弹窗让位回来时做一次，
                # 不在每轮轮询里做，免得反复抢 z 序干扰正在操作的弹窗。
                self.win.lift()
            except Exception:
                return
            self._visible = True
        elif force or moved:
            # 最大化 / 还原 / 手动拉边框 / 拖动窗口之后，主窗口会重新抢到前面，
            # 叠加窗口可能被挤到下面（这时 visible 仍是 True，光看状态看不出
            # 问题），所以位置或尺寸一变就顺手重排一次。
            try:
                self.win.lift()
            except Exception:
                pass

        sig = tuple((id(p["tile"]), p["x"], p["y"], p["w"], p["h"], p["text"],
                     p["font"], p["fill"], p["sel"], p["accent"], p["warn"])
                    for p in plan)
        if sig != self._sig:
            self._paint(plan)
            self._sig = sig

    # ---------- 计划 ----------
    def _plan(self):
        """把「谁要透明、画在哪、画什么」算成一张表，顺便当重绘签名用。"""
        page = self.page
        out = []
        try:
            tiles = list(page.canvas.tiles)
        except Exception:
            return out
        fill = T.resolve(T.TEXT)
        accent = T.resolve(T.ACCENT)
        warn = T.resolve(T.ERROR)
        for t in tiles:
            try:
                if not t.is_transparent():
                    continue
                x, y, w, h = t.canvas_rect()
            except Exception:
                continue
            spec = t._spec()
            out.append({
                "tile": t,
                "x": int(x), "y": int(y), "w": int(w), "h": int(h),
                "text": str(spec.get("text") or ""),
                "font": t._tk_font(),
                "fill": fill, "accent": accent, "warn": warn,
                "sel": bool(t.selected),
            })
        return out

    # ---------- 绘制 ----------
    def _paint(self, plan):
        cv = self.cv
        try:
            cv.delete("all")
        except Exception:
            return
        for p in plan:
            base = "tile:%s" % p["tile"].tile.get("id", "")
            box_h = p["h"]
            # 文字块最小能缩到 2 格（约 61px）。按钮固定 20px 的话，三个方块
            # 就把小框占掉一半、还压住字，所以小框里按钮和内边距一起收。
            btn = BTN
            if p["w"] < 4 * BTN or p["h"] < 4 * BTN:
                btn = max(12, min(BTN, p["w"] // 4, max(12, box_h // 3)))
            pad_x = min(PAD_X, max(4, p["w"] // 10))
            pad_y = min(PAD_Y, max(4, p["h"] // 12))
            if p["text"]:
                try:
                    item = cv.create_text(p["x"] + pad_x, p["y"] + pad_y, anchor="nw",
                                          text=p["text"], font=p["font"], fill=p["fill"],
                                          width=max(40, p["w"] - 2 * pad_x),
                                          tags=("text", "grab", base))
                    # 透明块没有卡片裁切，文字比格子框高时会挂到框外。选框跟着长高，
                    # 免得虚线从文字中间穿过去（只影响选中态的观感，不改布局）。
                    bb = cv.bbox(item)
                    if bb and bb[3] > p["y"] + box_h:
                        box_h = bb[3] - p["y"] + 6
                except Exception:
                    pass
            if not p["sel"]:
                continue
            try:
                cv.create_rectangle(p["x"], p["y"], p["x"] + p["w"] - 1,
                                    p["y"] + box_h - 1,
                                    outline=p["accent"], dash=(4, 3), tags=("chrome", base))
            except Exception:
                pass
            self._btn(p, p["x"], p["y"], "✥", p["accent"], "grip", btn)
            self._btn(p, p["x"] + p["w"] - btn, p["y"], "✕", p["warn"], "del", btn)
            self._btn(p, p["x"] + p["w"] - btn, p["y"] + box_h - btn, "◢",
                      p["accent"], "rs", btn)

    def _btn(self, p, x, y, glyph, bg, act, size=None):
        """选中态的方形按钮：整块不透明才有点得中的面积（透明像素是穿透的）。"""
        base = "tile:%s" % p["tile"].tile.get("id", "")
        s = BTN if size is None else size
        try:
            self.cv.create_rectangle(x, y, x + s, y + s, fill=bg, outline=bg,
                                     tags=(act, base))
            self.cv.create_text(x + s / 2.0, y + s / 2.0, text=glyph,
                                fill="#FFFFFF", tags=(act, base))
        except Exception:
            pass

    # ==================== 鼠标 ====================
    def _hit(self, event):
        """返回 (动作, 文字块)。动作 ∈ text / grip / del / rs。"""
        try:
            cur = self.cv.find_withtag("current")
        except Exception:
            cur = ()
        if not cur:
            return None, None
        tags = set(self.cv.gettags(cur[0]))
        act = "text"
        for a in ("grip", "del", "rs"):
            if a in tags:
                act = a
                break
        key = ""
        for tg in tags:
            if str(tg).startswith("tile:"):
                key = str(tg)[5:]
                break
        for t in self.page.canvas.tiles:
            if str(t.tile.get("id", "")) == key and key:
                return act, t
        return None, None

    def _on_press(self, event):
        act, tile = self._hit(event)
        if tile is None:
            return None
        if act == "del":
            self._drag = None
            tile._delete()
            return "break"
        if act == "rs":
            self._drag = (tile, "rs")
            tile._resize_start(event)
        else:
            self._drag = (tile, "mv")
            tile._drag_start(event)
        return "break"

    def _on_motion(self, event):
        if not self._drag:
            return None
        tile, mode = self._drag
        if mode == "rs":
            tile._resize_move(event)
        else:
            tile._drag_move(event)
        return "break"

    def _on_release(self, event):
        if not self._drag:
            return None
        tile, mode = self._drag
        self._drag = None
        if mode == "rs":
            tile._resize_end(event)
        else:
            tile._drag_end(event)
        return "break"
