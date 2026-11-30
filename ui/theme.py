# -*- coding: utf-8 -*-
"""
CioNote 风格设计令牌 —— 浅色为主，暗色自适应。
所有颜色用 (浅色, 暗色) 二元组，交给 CustomTkinter 的 set_appearance_mode 切换。
"""

# ---------- 颜色（浅色, 暗色） ----------
BG          = ("#F5F5F7", "#16161B")   # 应用底色
SURFACE     = ("#FFFFFF", "#1E1E24")   # 卡片
SURFACE_2   = ("#FAFAFB", "#24242C")   # 卡片内嵌区 / 代码块
HOVER       = ("#F0F0F3", "#2A2A33")   # 悬停
BORDER      = ("#E5E5EA", "#2E2E38")   # 细边框
BORDER_STRONG = ("#D4D4DB", "#3A3A46")

TEXT        = ("#23232B", "#EFEFF3")   # 主文字
TEXT_2      = ("#6E6E78", "#A6A6B0")   # 次文字
TEXT_3      = ("#A8A8B2", "#63636E")   # 占位/弱提示

ACCENT      = ("#5254E8", "#7C7FF5")   # 主色（克制靛蓝）
ACCENT_HOVER= ("#4143D6", "#8B8DF8")
ACCENT_SOFT = ("#EEEEFC", "#26263C")   # 主色浅底（user气泡/选中态）
ON_ACCENT   = ("#FFFFFF", "#FFFFFF")

SUCCESS     = ("#15803D", "#4ADE80")
SUCCESS_SOFT= ("#EBF7EE", "#1B2E1F")
ERROR       = ("#DC2626", "#F87171")
ERROR_SOFT  = ("#FDECEC", "#331c1C")
WARNING     = ("#B45309", "#FBBF24")
WARNING_SOFT= ("#FDF3E3", "#33260F")

CODE_BG     = ("#F7F7F9", "#141419")
CODE_TEXT   = ("#3B3B46", "#D6D6DE")

# SQL 高亮色
SQL_KEYWORD = ("#7C3AED", "#C4B5FD")
SQL_STRING  = ("#15803D", "#86EFAC")
SQL_NUMBER  = ("#B45309", "#FCD34D")
SQL_COMMENT = ("#9CA3AF", "#6B7280")
SQL_FUNC    = ("#0369A1", "#7DD3FC")

SELECTED_ROW = ("#E8E8FD", "#2E2E45")

# ---------- ttk（表格 / 滚动条） ----------
# Windows 默认的 vista 主题**不认 background 配置**：表头永远画成白色、滚动条槽是
# 浅灰，深色模式下表格就顶着三圈白边。统一走 clam 主题才能自己上色。
TREE_ROW    = ("#FFFFFF", "#24242C")   # 行底色（深色 = 浅黑，不是纯黑）
TREE_HEAD   = ("#F7F7F9", "#2A2A33")   # 表头
TREE_TEXT   = ("#23232B", "#FFFFFF")   # 行文字（深色 = 纯白）
TREE_TEXT2  = ("#4B4B57", "#D7D7DF")   # 表头文字
TREE_TROUGH = ("#F2F2F5", "#1A1A20")   # 滚动条槽
TREE_THUMB  = ("#D2D2DA", "#3C3C48")   # 滚动条滑块

# ---------- 字体 ----------
UI_FONT_FAMILY = "Microsoft YaHei UI"
UI_FONT_FALLBACKS = ("Microsoft YaHei", "Segoe UI", "PingFang SC", "Noto Sans CJK SC",
                    "Source Han Sans SC", "WenQuanYi Micro Hei", "DejaVu Sans", "sans-serif")
MONO_FAMILY = ("Consolas", "Cascadia Mono", "JetBrains Mono", "Menlo", "monospace")

# ---------- 尺寸 ----------
RADIUS = 10          # 卡片圆角
RADIUS_SM = 7        # 按钮/输入框圆角
SIDEBAR_W = 248      # 左侧栏宽
CHAT_W = 320         # 右侧对话栏宽
TITLEBAR_H = 46
STATUSBAR_H = 30

# ---------- 主题元数据 ----------
THEME_LIGHT = "light"
THEME_DARK = "dark"


def resolve(color):
    """把 (浅色, 暗色) 二元组按当前外观模式解析为单个颜色值。
    原生 tk 控件（tag_config / Text.configure 等）不认二元组，必须先解析。"""
    if isinstance(color, (tuple, list)) and len(color) == 2:
        import customtkinter as ctk
        try:
            return color[0] if ctk.get_appearance_mode() == "Light" else color[1]
        except Exception:
            return color[0]
    return color


def _pick_family(candidates):
    """返回第一个匹配当前环境的字体族（由调用方在 Tk 初始化后探测）。"""
    return candidates


def mono_family():
    return MONO_FAMILY[0]


def ui_family():
    return UI_FONT_FAMILY


# ---------- ttk：表格与滚动条 ----------
def use_flat_ttk():
    """把 ttk 默认主题切成 clam（幂等）。

    必须在**创建控件或改 layout 之前**调用：`theme_use()` 会把所有 layout 重置成
    新主题的默认值，先改 layout 再切主题等于白改。clam 是纯自绘主题，认
    background / foreground / troughcolor，vista 那种「表头固定白底」的毛病没有。
    """
    try:
        from tkinter import ttk
        s = ttk.Style()
        if str(s.theme_use()) != "clam":
            s.theme_use("clam")
    except Exception:
        pass


def apply_ttk(light=None):
    """按明暗模式给 Treeview / 表头 / 滚动条上色（树表白边的根治点）。

    light 不传时读 customtkinter 当前外观模式。
    """
    if light is None:
        try:
            import customtkinter as ctk
            light = ctk.get_appearance_mode() == "Light"
        except Exception:
            light = True
    use_flat_ttk()
    idx = 0 if light else 1
    try:
        from tkinter import ttk
        s = ttk.Style()
        # 只留内容区：把主题自带的 field（画边框/底色的那一层）整个去掉
        s.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
        s.configure("Treeview",
                    background=TREE_ROW[idx],
                    fieldbackground=TREE_ROW[idx],
                    foreground=TREE_TEXT[idx],
                    borderwidth=0, relief="flat", rowheight=30)
        s.configure("Treeview.Heading",
                    background=TREE_HEAD[idx],
                    foreground=TREE_TEXT2[idx],
                    borderwidth=0, relief="flat", padding=(6, 5))
        s.map("Treeview",
              background=[("selected", SELECTED_ROW[idx])],
              foreground=[("selected", TEXT[idx])])
        s.map("Treeview.Heading",
              background=[("active", HOVER[idx])],
              relief=[("active", "flat"), ("pressed", "flat")])
        for orient in ("Vertical", "Horizontal"):
            s.configure(orient + ".TScrollbar",
                        background=TREE_THUMB[idx],
                        troughcolor=TREE_TROUGH[idx],
                        bordercolor=TREE_TROUGH[idx],
                        arrowcolor=TEXT_2[idx],
                        lightcolor=TREE_THUMB[idx],
                        darkcolor=TREE_THUMB[idx],
                        borderwidth=0, relief="flat", arrowsize=12)
            s.map(orient + ".TScrollbar",
                  background=[("active", BORDER_STRONG[idx])])
    except Exception:
        pass

