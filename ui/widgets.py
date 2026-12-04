# -*- coding: utf-8 -*-
"""
通用 UI 组件：字体管理、卡片、分区标题、按钮、分隔线。
所有颜色来自 ui.theme 的 (浅色, 暗色) 二元组令牌。
"""

import os
import tkinter.font as tkfont
import customtkinter as ctk

from . import theme as T


def pick_family(candidates):
    """从候选字体族中选当前系统真实存在的第一个。"""
    try:
        available = set(tkfont.families())
    except Exception:
        return candidates[0]
    for c in candidates:
        if c in available:
            return c
    return candidates[-1]


# 展示页里允许用户挑的字体：只列中文能正常显示的常见族，
# 免得用户选了某个西欧字体后中文全变方框
_PICKABLE_FONTS = (
    "Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "SimSun",
    "DengXian", "KaiTi", "FangSong", "Segoe UI", "Arial",
    "Calibri", "Times New Roman", "Verdana", "Tahoma",
)


def pickable_families():
    """界面上可选的字体列表（已按系统实际安装过滤，保持上面的优先级顺序）。"""
    try:
        available = set(tkfont.families())
    except Exception:
        available = set()
    out = [f for f in _PICKABLE_FONTS if f in available]
    return out or [T.UI_FONT_FAMILY]


class Fonts:
    """全局字体（需在 CTk 根窗口创建后实例化）。"""

    def __init__(self):
        self.ui_family = pick_family([T.UI_FONT_FAMILY, *T.UI_FONT_FALLBACKS])
        self.mono_family = pick_family(list(T.MONO_FAMILY))
        ui, mono = self.ui_family, self.mono_family
        self.title = ctk.CTkFont(family=ui, size=14, weight="bold")
        self.section = ctk.CTkFont(family=ui, size=12, weight="bold")
        self.body = ctk.CTkFont(family=ui, size=12)
        self.small = ctk.CTkFont(family=ui, size=11)
        self.tiny = ctk.CTkFont(family=ui, size=10)
        self.mono = ctk.CTkFont(family=mono, size=12)
        self.mono_sm = ctk.CTkFont(family=mono, size=11)
        self.mono_lg = ctk.CTkFont(family=mono, size=13)


ICON_SIZE = 18        # 卡片标题左侧小图标的逻辑边长（px）

_ICON_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icons")
_ICON_CACHE = {}


def icon_image(name, size=ICON_SIZE):
    """卡片标题用的小图标（PNG，线条画）。

    每个图标备两份墨色：`*_light.png` 给浅色主题（近黑）、`*_dark.png` 给深色
    主题（近白）。CTkImage 自带 light/dark 双图，切换外观模式时自动换，不用
    监听主题事件去重建控件。

    文件缺失或 Pillow 不可用时返回 None —— 调用方退化成纯文字标题，
    绝不因为一个装饰性图标把侧栏搞崩。
    """
    if not name:
        return None
    key = (str(name), int(size))
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    img = None
    light = os.path.join(_ICON_DIR, "%s_light.png" % name)
    dark = os.path.join(_ICON_DIR, "%s_dark.png" % name)
    if os.path.exists(light) and os.path.exists(dark):
        try:
            from PIL import Image
            li, di = Image.open(light), Image.open(dark)
            # 立刻解码，别把文件句柄留到 CTkImage 上（Windows 上会锁文件）
            li.load()
            di.load()
            img = ctk.CTkImage(light_image=li, dark_image=di,
                               size=(int(size), int(size)))
        except Exception:
            img = None
    _ICON_CACHE[key] = img
    return img


class Card(ctk.CTkFrame):
    """白色圆角卡片 + 细边框。"""

    def __init__(self, master, title: str = None, icon: str = None, **kw):
        super().__init__(
            master,
            fg_color=T.SURFACE,
            border_width=1,
            border_color=T.BORDER,
            corner_radius=T.RADIUS,
            **kw,
        )
        self._body = None
        if title:
            img = icon_image(icon, ICON_SIZE) if icon else None
            if img is not None:
                # 图标 + 文字并排：图标走 CTkImage 的浅/深双图，切主题不用重建控件
                hdr = ctk.CTkFrame(self, fg_color="transparent")
                hdr.pack(fill="x", padx=14, pady=(12, 2))
                ctk.CTkLabel(hdr, text="", image=img, fg_color="transparent",
                             width=ICON_SIZE, height=ICON_SIZE
                             ).pack(side="left", padx=(0, 6))
                ctk.CTkLabel(hdr, text=title, font=FontsHolder.get().section,
                             text_color=T.TEXT, anchor="w").pack(side="left")
            else:
                # 缺资源时退回纯文字标题，不能因为一个图标把整个侧栏搞白屏
                hdr = ctk.CTkLabel(self, text=title, font=FontsHolder.get().section, text_color=T.TEXT, anchor="w")
                hdr.pack(fill="x", padx=14, pady=(12, 2))
            self._body = ctk.CTkFrame(self, fg_color="transparent")
            self._body.pack(fill="both", expand=True, padx=14, pady=(0, 12))

    @property
    def body(self):
        return self._body if self._body is not None else self


class SectionLabel(ctk.CTkLabel):
    def __init__(self, master, text, **kw):
        super().__init__(
            master, text=text, font=FontsHolder.get().small,
            text_color=T.TEXT_2, anchor="w", **kw,
        )


class PrimaryButton(ctk.CTkButton):
    def __init__(self, master, text, command=None, height=32, **kw):
        super().__init__(
            master, text=text, command=command, height=height,
            fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER,
            text_color=T.ON_ACCENT, corner_radius=T.RADIUS_SM,
            font=FontsHolder.get().body, border_width=0, **kw,
        )


class GhostButton(ctk.CTkButton):
    def __init__(self, master, text, command=None, height=32, **kw):
        super().__init__(
            master, text=text, command=command, height=height,
            fg_color="transparent", hover_color=T.HOVER,
            text_color=T.TEXT, border_width=1, border_color=T.BORDER_STRONG,
            corner_radius=T.RADIUS_SM, font=FontsHolder.get().body, **kw,
        )


class SubtleButton(ctk.CTkButton):
    """无边框弱化按钮，用于工具栏小操作。"""

    def __init__(self, master, text, command=None, height=28, **kw):
        super().__init__(
            master, text=text, command=command, height=height,
            fg_color="transparent", hover_color=T.HOVER,
            text_color=T.TEXT_2, corner_radius=T.RADIUS_SM,
            font=FontsHolder.get().small, border_width=0, **kw,
        )


class SegmentedButton(ctk.CTkSegmentedButton):
    """分段按钮：选中项文字用 ON_ACCENT，未选中用次文字色。

    CTk 原生只有一个 text_color，选中态的底是深色 ACCENT 时，
    次文字色糊在靛蓝上几乎读不出来（"File / Chat" 这类标签会变成一块色块）。
    这里在 set() 之后按当前选中项重新上色，其余行为与原生一致。
    """

    def __init__(self, master, values, command=None, height=28, **kw):
        kw.setdefault("fg_color", T.SURFACE_2)
        kw.setdefault("selected_color", T.ACCENT)
        kw.setdefault("selected_hover_color", T.ACCENT_HOVER)
        kw.setdefault("text_color", T.TEXT_2)
        self._idle_text = kw.get("text_color")
        super().__init__(master, values=values, command=command, height=height, **kw)
        self._paint_selected()

    def set(self, value="", *args, **kwargs):
        super().set(value, *args, **kwargs)
        self._paint_selected()

    def _paint_selected(self):
        try:
            cur = self.get()
        except Exception:
            return
        for val, btn in getattr(self, "_buttons_dict", {}).items():
            try:
                btn.configure(text_color=T.ON_ACCENT if val == cur else self._idle_text)
            except Exception:
                pass


class HLine(ctk.CTkFrame):
    def __init__(self, master, **kw):
        super().__init__(master, height=1, fg_color=T.BORDER, **kw)


class _FontsHolder:
    _fonts = None

    @classmethod
    def set(cls, fonts):
        cls._fonts = fonts

    @classmethod
    def get(cls):
        if cls._fonts is None:
            cls._fonts = Fonts()
        return cls._fonts


FontsHolder = _FontsHolder


def ask_save_on_exit(master):
    """关窗前的三选一确认：保存项目 / 不保存 / 取消。

    返回 "save" / "discard" / None（取消，或直接把对话框关掉）。

    为什么不用 tkinter.messagebox：它的按钮文字跟**系统语言**走，界面切了英文
    它还是「是/否/取消」；样式也和本应用其它对话框不是一套。这里自绘一个，
    文案走 i18n，尺寸按内容算，屏幕放不下就贴边收进去。
    """
    import i18n

    fonts = FontsHolder.get()
    dlg = ctk.CTkToplevel(master)
    dlg.title(i18n.t("project.close_dirty_title"))
    dlg.resizable(False, False)
    dlg.configure(fg_color=T.BG)
    try:
        dlg.transient(master)
    except Exception:
        pass

    result = {"value": None}

    def done(value):
        result["value"] = value
        try:
            dlg.grab_release()
        except Exception:
            pass
        try:
            dlg.destroy()
        except Exception:
            pass

    box = ctk.CTkFrame(dlg, fg_color=T.SURFACE, corner_radius=T.RADIUS,
                       border_width=1, border_color=T.BORDER)
    box.pack(fill="both", expand=True, padx=14, pady=14)

    ctk.CTkLabel(box, text=i18n.t("project.close_dirty_body"),
                 font=fonts.body, text_color=T.TEXT, anchor="w",
                 justify="left", wraplength=372).pack(
        fill="x", padx=16, pady=(16, 6))
    ctk.CTkLabel(box, text=i18n.t("project.close_dirty_hint"),
                 font=fonts.small, text_color=T.TEXT_2, anchor="w",
                 justify="left", wraplength=372).pack(
        fill="x", padx=16, pady=(0, 12))

    bar = ctk.CTkFrame(box, fg_color="transparent")
    bar.pack(fill="x", padx=16, pady=(0, 14))
    # pack(side="right") 先入先占最右：视觉顺序是 [取消][不保存][保存]
    PrimaryButton(bar, text=i18n.t("common.save"), width=84, height=30,
                  command=lambda: done("save")).pack(side="right")
    SubtleButton(bar, text=i18n.t("common.dont_save"), width=84,
                 command=lambda: done("discard")).pack(side="right", padx=(0, 8))
    SubtleButton(bar, text=i18n.t("common.cancel"), width=72,
                 command=lambda: done(None)).pack(side="right", padx=(0, 8))

    dlg.protocol("WM_DELETE_WINDOW", lambda: done(None))

    # 尺寸按内容算，再夹进屏幕：宁可贴边也不能让按钮跑到屏幕外
    try:
        dlg.update_idletasks()
        w = max(428, dlg.winfo_reqwidth())
        h = max(176, dlg.winfo_reqheight())
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        w, h = min(w, sw - 60), min(h, sh - 100)
        mx, my = master.winfo_rootx(), master.winfo_rooty()
        mw, mh = master.winfo_width(), master.winfo_height()
        x = max(20, min(mx + (mw - w) // 2, sw - w - 20))
        y = max(10, min(my + (mh - h) // 2, sh - h - 40))
        dlg.geometry("%dx%d+%d+%d" % (w, h, x, y))
    except Exception:
        dlg.geometry("440x190")

    try:
        dlg.grab_set()
        dlg.lift()
        dlg.focus_force()
    except Exception:
        pass

    master.wait_window(dlg)
    return result["value"]

