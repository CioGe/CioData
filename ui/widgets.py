# -*- coding: utf-8 -*-
"""
通用 UI 组件：字体管理、卡片、分区标题、按钮、分隔线。
所有颜色来自 ui.theme 的 (浅色, 暗色) 二元组令牌。
"""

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


class Card(ctk.CTkFrame):
    """白色圆角卡片 + 细边框。"""

    def __init__(self, master, title: str = None, **kw):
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
