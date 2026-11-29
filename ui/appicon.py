# -*- coding: utf-8 -*-
"""
窗口图标：把 customtkinter 自带的蓝色方块图标换成本项目的 icon.ico。

customtkinter 的行为：每个 CTk / CTkToplevel 构造时 `after(200, _windows_set_titlebar_icon)`，
到点检查 `_iconbitmap_method_called`，只要没人调过 iconbitmap 就贴它自己的
`CustomTkinter_icon_Windows.ico`（就是那个蓝底白 C）。所以只在自己窗口里调一次
iconbitmap 是不够的——满屏弹窗还会各自贴一次。

这里在启动时替换掉这个类方法：到点直接贴我们的 ico，并置位标志，
CTk 的默认逻辑就再也不会生效。所有窗口（含以后新加的）一次搞定。
"""

import os

_ICON_NAME = "icon.ico"
_installed = [False]


def icon_path():
    """CioData/assets/icon.ico 的绝对路径；不存在返回 ""。"""
    here = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(os.path.dirname(here), "assets", _ICON_NAME)
    return p if os.path.isfile(p) else ""


def install():
    """全局接管标题栏图标。重复调用无副作用。"""
    if _installed[0]:
        return True
    path = icon_path()
    if not path:
        return False
    try:
        import customtkinter as ctk
    except Exception:
        return False

    def _apply(win):
        try:
            win._iconbitmap_method_called = True
            win.iconbitmap(path)
        except Exception:
            pass

    def _patched(self):
        _apply(self)

    for cls in (ctk.CTk, ctk.CTkToplevel):
        try:
            cls._windows_set_titlebar_icon = _patched
        except Exception:
            pass

    _installed[0] = True
    return True
