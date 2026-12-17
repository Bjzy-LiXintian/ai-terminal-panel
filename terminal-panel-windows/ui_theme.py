"""主题定义 + 颜色工具纯函数（excel_pdf_sync 拆出的第一个模块）。

本模块只放「纯函数 + 纯数据」，不含运行时被 `globals().update()` 改值的
颜色常量（ACCENT/TEXT/BG/PANEL/... 等仍留在主文件 excel_pdf_sync.py，
切主题时由 `_apply_app_theme` 用 `globals().update` 动态改写）。

依赖：仅标准库，不依赖主文件（主文件 import 本模块，单向依赖）。
"""


def _hex_to_rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    if len(hex_color) == 3:
        hex_color = "".join(c * 2 for c in hex_color)
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _rgb_to_hex(rgb):
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _lighten_color(hex_color, factor=0.18):
    """把颜色往白色方向混合，用于按钮hover状态。factor越大越亮。"""
    try:
        r, g, b = _hex_to_rgb(hex_color)
    except Exception:
        return hex_color
    r = r + (255 - r) * factor
    g = g + (255 - g) * factor
    b = b + (255 - b) * factor
    return _rgb_to_hex((r, g, b))


def _darken_color(hex_color, factor=0.18):
    """把颜色往黑色方向混合，用于按钮按下状态。factor越大越暗。"""
    try:
        r, g, b = _hex_to_rgb(hex_color)
    except Exception:
        return hex_color
    r = r * (1 - factor)
    g = g * (1 - factor)
    b = b * (1 - factor)
    return _rgb_to_hex((r, g, b))


# ── 小米汽车车漆色主题（车漆色 → 深色主题，base 做强调色）──────────
# 官方只公布色名、未公布 HEX，下表色值为按实车观感的估算值，可逐项微调。
# 顺序按车型分组：SU7 → SU7 Ultra → YU7 → YU7 GT，菜单里作为「小米汽车色」分类追加在末尾。
_XIAOMI_COLORS = [
    # ── SU7（9 色）──
    ("mi_gulf_blue",       "海湾蓝", "#0E6BA8"),
    ("mi_elegant_gray",    "雅灰",   "#A7ACB1"),
    ("mi_olive_green",     "橄榄绿", "#6B7A3C"),
    ("mi_meteor_blue",     "流星蓝", "#6FA8DC"),
    ("mi_pearl_white",     "珍珠白", "#F0F1EC"),
    ("mi_lava_orange",     "熔岩橙", "#F06A0A"),
    ("mi_cambrian_gray",   "寒武岩灰", "#6F7983"),
    ("mi_aurora_purple",   "霞光紫", "#7B5CC4"),
    ("mi_diamond_black",   "钻石黑", "#1A1C20"),
    # ── SU7 Ultra（新增 4 色）──
    ("mi_lightning_yellow", "闪电黄", "#F5C800"),
    ("mi_parrot_green",     "鹦鹉绿", "#14A04F"),
    ("mi_space_silver",     "太空银", "#C1C7CC"),
    ("mi_obsidian_black",   "曜石黑", "#0E0F12"),
    # ── YU7（新增 8 色）──
    ("mi_gem_green",       "宝石绿", "#17A673"),
    ("mi_titanium",        "钛金属", "#A6ABB0"),
    ("mi_shadow_cyan",     "影青",   "#55B2AC"),
    ("mi_gold_pink",       "流金粉", "#E6B1A5"),
    ("mi_danxia_purple",   "丹霞紫", "#8D5FC2"),
    ("mi_deep_sea_blue",   "深海蓝", "#12395F"),
    ("mi_cherry_red",      "车厘子红", "#A60F2C"),
    ("mi_volcanic_gray",   "火山灰", "#565A60"),
    # ── YU7 GT 高端定制漆（3 款哑光/液态）──
    ("mi_warrior_black_matte", "武士黑哑光", "#232426"),
    ("mi_titanium_matte",      "钛金属哑光", "#8E9499"),
    ("mi_liquid_silver",       "液态银",     "#C9CDD1"),
]


def _theme_from_car_color(name, base):
    """由车漆色生成一套深色主题：base 做 ACCENT 强调色，背景向 base 去饱和偏色。

    车漆色多为高饱和色，直接铺满背景会刺眼，所以背景统一「去饱和 + 压暗」，
    只在强调色处保留车漆原色，保证主题一眼能认出车色、又耐看。
    """
    r, g, b = _hex_to_rgb(base)
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    def tone(sat, light):
        """sat: 保留饱和度的比例(0~1)；light: 明度缩放(0~1，越小越暗)。"""
        rr = luma + (r - luma) * sat
        gg = luma + (g - luma) * sat
        bb = luma + (b - luma) * sat
        return _rgb_to_hex((rr * light, gg * light, bb * light))

    return {
        "name": name,
        "BG": tone(0.30, 0.20),
        "PANEL": tone(0.28, 0.28),
        "CARD": tone(0.26, 0.36),
        "ENTRY": tone(0.24, 0.46),
        "BORDER": tone(0.28, 0.52),
        "ACCENT": base,
        "GREEN": "#2dd4a8",
        "TEXT": "#e8eaf0",
        "DIM": "#8b92a0",
        "CANVAS": tone(0.34, 0.12),
    }


def derive_secondary_colors(palette):
    """根据主题明暗派生弹窗/浮层二级色（硬编码中性色的浅/深两套）。"""
    try:
        r, g, b = _hex_to_rgb(palette["BG"])
        dark = (0.299 * r + 0.587 * g + 0.114 * b) < 128
    except Exception:
        dark = True
    if dark:
        return {"POPUP_BG": "#1a1a1a", "POPUP_CARD": "#2d2d2d",
                "POPUP_DIM": "#999999"}
    return {"POPUP_BG": "#f5f5f5", "POPUP_CARD": "#ffffff",
            "POPUP_DIM": "#666666"}


# ── 22 个内置主题（车漆色主题由 _XIAOMI_COLORS 动态生成，不在这里）──
BASE_THEMES = {
    "graphite": {
        "name": "石墨深色", "BG": "#1e2128", "PANEL": "#282c34",
        "CARD": "#2f343f", "ENTRY": "#363b46", "BORDER": "#3a3f4b",
        "ACCENT": "#4f8cff", "GREEN": "#3ec97c",
        "TEXT": "#e6e9ef", "DIM": "#9aa0ac", "CANVAS": "#15171c"},
    "cyber": {
        "name": "科技蓝", "BG": "#07111f", "PANEL": "#0d1b2a",
        "CARD": "#10263d", "ENTRY": "#15334d", "BORDER": "#1f6f8b",
        "ACCENT": "#00bfe8", "GREEN": "#32f5a9",
        "TEXT": "#dff8ff", "DIM": "#7fb3c8", "CANVAS": "#030912"},
    "neon": {
        "name": "霓虹紫", "BG": "#120b24", "PANEL": "#1b1233",
        "CARD": "#241a42", "ENTRY": "#302453", "BORDER": "#59407d",
        "ACCENT": "#a855f7", "GREEN": "#22d3ee",
        "TEXT": "#f4eeff", "DIM": "#ad9bc8", "CANVAS": "#090512"},
    "aurora": {
        "name": "极光青", "BG": "#071a1b", "PANEL": "#0d292a",
        "CARD": "#123637", "ENTRY": "#194647", "BORDER": "#267375",
        "ACCENT": "#19c5b4", "GREEN": "#8ee66b",
        "TEXT": "#e2fffb", "DIM": "#8ebfba", "CANVAS": "#031011"},
    "titanium": {
        "name": "钛金浅色", "BG": "#e9eef5", "PANEL": "#f7f9fc",
        "CARD": "#ffffff", "ENTRY": "#e7edf5", "BORDER": "#b8c5d6",
        "ACCENT": "#2563eb", "GREEN": "#059669",
        "TEXT": "#172033", "DIM": "#64748b", "CANVAS": "#cfd8e5"},
    "pure_white": {
        "name": "纯白", "BG": "#ffffff", "PANEL": "#f8f8f8",
        "CARD": "#f0f0f0", "ENTRY": "#e8e8e8", "BORDER": "#d0d0d0",
        "ACCENT": "#1a6ef5", "GREEN": "#16a34a",
        "TEXT": "#111111", "DIM": "#888888", "CANVAS": "#ececec"},
    "dark": {
        "name": "暗黑", "BG": "#121212", "PANEL": "#1a1a1a",
        "CARD": "#242424", "ENTRY": "#2d2d2d", "BORDER": "#3a3a3a",
        "ACCENT": "#4f8cff", "GREEN": "#3ec97c",
        "TEXT": "#e6e6e6", "DIM": "#9a9a9a", "CANVAS": "#0d0d0d"},
    "daylight": {
        "name": "日间模式", "BG": "#f5f6f8", "PANEL": "#ffffff",
        "CARD": "#fafbfc", "ENTRY": "#f0f1f3", "BORDER": "#d0d3d8",
        "ACCENT": "#2563eb", "GREEN": "#16a34a",
        "TEXT": "#1a1a1a", "DIM": "#6b7280", "CANVAS": "#f6f7f9"},
    "warm_eye": {
        "name": "暖橙护眼", "BG": "#fdf6e3", "PANEL": "#fef8eb",
        "CARD": "#fffdf5", "ENTRY": "#f5edce", "BORDER": "#e0c97a",
        "ACCENT": "#d97706", "GREEN": "#2e7d32",
        "TEXT": "#3b2a0e", "DIM": "#8a6c3a", "CANVAS": "#f0e6c8"},
    "rose": {
        "name": "玫瑰粉", "BG": "#fff0f3", "PANEL": "#fff5f7",
        "CARD": "#ffffff", "ENTRY": "#ffe4ea", "BORDER": "#ffb3c1",
        "ACCENT": "#e11d48", "GREEN": "#059669",
        "TEXT": "#3d0014", "DIM": "#9f4057", "CANVAS": "#ffd6de"},
    "forest": {
        "name": "森林绿", "BG": "#f0fff4", "PANEL": "#f5fff8",
        "CARD": "#ffffff", "ENTRY": "#dcfce7", "BORDER": "#86efac",
        "ACCENT": "#15803d", "GREEN": "#0ea5e9",
        "TEXT": "#052e16", "DIM": "#4a7c59", "CANVAS": "#c6f6d5"},
    # ── 经典开发工具配色（VSCode/Atom/Sublime/GitHub 等）──
    "vscode": {
        "name": "VSCode 深色", "BG": "#1e1e1e", "PANEL": "#252526",
        "CARD": "#2d2d30", "ENTRY": "#3c3c3c", "BORDER": "#3e3e42",
        "ACCENT": "#007acc", "GREEN": "#4ec9b0",
        "TEXT": "#d4d4d4", "DIM": "#858585", "CANVAS": "#171717"},
    "one_dark": {
        "name": "One Dark", "BG": "#282c34", "PANEL": "#21252b",
        "CARD": "#2c313a", "ENTRY": "#3b4048", "BORDER": "#3e4451",
        "ACCENT": "#61afef", "GREEN": "#98c379",
        "TEXT": "#abb2bf", "DIM": "#5c6370", "CANVAS": "#1b1e24"},
    "dracula": {
        "name": "Dracula", "BG": "#282a36", "PANEL": "#21222c",
        "CARD": "#343746", "ENTRY": "#44475a", "BORDER": "#6272a4",
        "ACCENT": "#bd93f9", "GREEN": "#50fa7b",
        "TEXT": "#f8f8f2", "DIM": "#6b7394", "CANVAS": "#191a21"},
    "nord": {
        "name": "Nord", "BG": "#2e3440", "PANEL": "#3b4252",
        "CARD": "#434c5e", "ENTRY": "#4c566a", "BORDER": "#4f5b70",
        "ACCENT": "#88c0d0", "GREEN": "#a3be8c",
        "TEXT": "#eceff4", "DIM": "#d8dee9", "CANVAS": "#242933"},
    "tokyo_night": {
        "name": "Tokyo Night", "BG": "#1a1b26", "PANEL": "#16161e",
        "CARD": "#24283b", "ENTRY": "#2f334d", "BORDER": "#3b4261",
        "ACCENT": "#7aa2f7", "GREEN": "#9ece6a",
        "TEXT": "#c0caf5", "DIM": "#565f89", "CANVAS": "#13141a"},
    "github_dark": {
        "name": "GitHub 暗色", "BG": "#0d1117", "PANEL": "#161b22",
        "CARD": "#21262d", "ENTRY": "#30363d", "BORDER": "#333a42",
        "ACCENT": "#58a6ff", "GREEN": "#3fb950",
        "TEXT": "#c9d1d9", "DIM": "#8b949e", "CANVAS": "#010409"},
    "monokai": {
        "name": "Monokai", "BG": "#272822", "PANEL": "#1e1f1c",
        "CARD": "#3e3d32", "ENTRY": "#49483e", "BORDER": "#75715e",
        "ACCENT": "#fd971f", "GREEN": "#a6e22e",
        "TEXT": "#f8f8f2", "DIM": "#6e6a58", "CANVAS": "#1b1c19"},
    # ── 纯黑 + 高饱和鲜艳色（拉开色相差异，OLED/活力色系）──
    "pure_black": {
        "name": "纯黑", "BG": "#000000", "PANEL": "#0a0a0a",
        "CARD": "#141414", "ENTRY": "#1c1c1c", "BORDER": "#2e2e2e",
        "ACCENT": "#00d4ff", "GREEN": "#00e676",
        "TEXT": "#f5f5f5", "DIM": "#8a8a8a", "CANVAS": "#000000"},
    "vivid_orange": {
        "name": "活力橙", "BG": "#1a0c00", "PANEL": "#261100",
        "CARD": "#351a00", "ENTRY": "#452300", "BORDER": "#7c4000",
        "ACCENT": "#ff8c00", "GREEN": "#ffd600",
        "TEXT": "#fff4e8", "DIM": "#d09a66", "CANVAS": "#120800"},
    "vivid_cyan": {
        "name": "荧光青", "BG": "#001410", "PANEL": "#001f18",
        "CARD": "#002c22", "ENTRY": "#00392c", "BORDER": "#007356",
        "ACCENT": "#00ffc8", "GREEN": "#aaff00",
        "TEXT": "#e6fff8", "DIM": "#66c4aa", "CANVAS": "#000d09"},
    "vivid_magenta": {
        "name": "洋红", "BG": "#1a0010", "PANEL": "#260016",
        "CARD": "#350020", "ENTRY": "#450029", "BORDER": "#7c0050",
        "ACCENT": "#ff2e88", "GREEN": "#00e5ff",
        "TEXT": "#ffeaf5", "DIM": "#c466a0", "CANVAS": "#12000a"},
}


# ── 运行时颜色常量（切主题时由 set_active 更新，各模块用 theme.XXX 现场读值）──
# 初值与主文件 excel_pdf_sync.py 里的模块级常量一致。主文件切主题时调
# set_active() 同步更新这里——用「属性访问 theme.ACCENT」而非「from theme
# import ACCENT」，后者的值是导入那一刻的快照，切主题不会跟着变。
BG = "#0f1117"
PANEL = "#171a26"
CARD = "#1e2230"
ENTRY = "#262b3d"
BORDER = "#171a26"
ACCENT = "#7c6cf0"
GREEN = "#2dd4a8"
TEXT = "#e9eaf5"
DIM = "#8d92ab"
CANVAS = "#0a0b12"
POPUP_BG = "#1a1a1a"
POPUP_CARD = "#2d2d2d"
POPUP_DIM = "#999999"


def set_active(colors):
    """切主题时同步更新本模块的运行时颜色常量，供 theme.XXX 现场读最新值。

    colors: 完整主题字典（含 BG/PANEL/... 等键）。会一并重算二级色 POPUP_*。
    """
    g = globals()
    for k in ("BG", "PANEL", "CARD", "ENTRY", "BORDER",
              "ACCENT", "GREEN", "TEXT", "DIM", "CANVAS"):
        if k in colors:
            g[k] = colors[k]
    sec = derive_secondary_colors(colors)
    g["POPUP_BG"] = sec["POPUP_BG"]
    g["POPUP_CARD"] = sec["POPUP_CARD"]
    g["POPUP_DIM"] = sec["POPUP_DIM"]
