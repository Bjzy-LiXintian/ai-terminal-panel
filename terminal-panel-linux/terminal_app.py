#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立版 🖥 终端（Linux）

从 smart_pdf_read.py 的「🖥 终端」页签中独立抽出的单程序：
  - 最多 12 个终端同屏平铺（自适应网格），每终端用 xterm -into 嵌入 Tk 宿主 Frame（X11）
  - xterm 里用 tmux 包一层：支撑左右问答标记点击跳转、常用语括号粘贴发送
  - 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ >_ 终端
  - 每终端子项目路径（双击路径 → 重启终端直达运行 claude --permission-mode auto）
  - 每终端状态灯（手动循环/右键；Claude Code hooks 自动同步）
  - 左右问答标记轨道（左=Claude 回复 / 右=我的提问，数据来自 Claude 会话 JSONL；
    悬停预览，点击经 tmux 滚动终端到对应轮次）
  - 右键菜单「💬 常用语」：点击经 tmux 括号粘贴进终端并回车发送；管理窗持久化
  - 配置持久化在同目录 config.json

系统依赖：sudo apt install python3-tk xterm tmux
Python 依赖：pip install -r requirements.txt   （Pillow）
运行：./run_linux.sh
仅支持 Linux（X11 会话；Wayland 下需 XWayland）。
"""

import os
import sys
import re
import json
import time
import math
import random
import shlex
import shutil
import signal
import ctypes
import tempfile
import threading
import subprocess
import datetime

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, colorchooser
from PIL import Image, ImageTk, ImageDraw

# ── 颜色常量（启动时按 config 中 app_theme 应用主题）──
BG      = "#0f1117"
PANEL   = "#171a26"
CARD    = "#1e2230"
ENTRY   = "#262b3d"
BORDER  = "#171a26"
ACCENT  = "#7c6cf0"
GREEN   = "#2dd4a8"
TEXT    = "#e9eaf5"
DIM     = "#8d92ab"
CANVAS  = "#0a0b12"
BUTTON_CORNER_RADIUS = 8

# ── AI CLI 路径补全（GUI 启动时进程 PATH 往往缺 ~/.npm-global/bin、~/.local/bin 等）──
_CLI_DIRS_CACHE = None


def _extra_cli_dirs():
    """收集用户 shell 的 PATH 及常见 CLI 安装目录（只探测一次并缓存）。"""
    global _CLI_DIRS_CACHE
    if _CLI_DIRS_CACHE is not None:
        return list(_CLI_DIRS_CACHE)
    dirs = []
    # 询问登录+交互 shell 的 PATH（能读到 .bashrc/.zshrc 里追加的 PATH）
    shells = []
    for s in (os.environ.get("SHELL", ""), "/bin/bash", "/bin/zsh"):
        if s and s not in shells and os.path.isfile(s):
            shells.append(s)
    for sh in shells:
        for flag in ("-ilc", "-lc"):
            try:
                out = subprocess.run(
                    [sh, flag, 'printf "%s" "$PATH"'],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    timeout=4, text=True).stdout or ""
            except Exception:
                continue
            lines = [l for l in out.splitlines() if l.strip()]
            if lines and "\x1b" not in lines[-1]:
                dirs.extend(p for p in lines[-1].split(os.pathsep) if p)
                break
        if dirs:
            break
    home = os.path.expanduser("~")
    for d in (
        os.path.join(home, ".local", "bin"),
        os.path.join(home, ".npm-global", "bin"),
        os.path.join(home, ".npm", "bin"),
        os.path.join(home, "bin"),
        os.path.join(home, ".bun", "bin"),
        os.path.join(home, ".yarn", "bin"),
        os.path.join(home, ".volta", "bin"),
        os.path.join(home, ".local", "share", "pnpm"),
        "/usr/local/bin", "/opt/homebrew/bin",
    ):
        dirs.append(d)
    # nvm / fnm / nodenv 的 node 版本目录（claude 常是 npm 全局包）
    import glob as _glob
    for pat in (
        os.path.join(home, ".nvm", "versions", "node", "*", "bin"),
        os.path.join(home, ".fnm", "node-versions", "*", "installation", "bin"),
        os.path.join(home, ".local", "share", "fnm", "node-versions", "*", "installation", "bin"),
        os.path.join(home, ".nodenv", "versions", "*", "bin"),
    ):
        try:
            dirs.extend(sorted(_glob.glob(pat), reverse=True))
        except Exception:
            pass
    uniq = []
    for d in dirs:
        if d and d not in uniq:
            uniq.append(d)
    _CLI_DIRS_CACHE = uniq
    return list(uniq)


def _env_with_cli_path(env):
    """把用户 shell / 常见安装目录补进子进程 PATH 头部，让内嵌终端能找到 claude 等命令。"""
    cur = env.get("PATH", "")
    parts = [p for p in cur.split(os.pathsep) if p]
    prepend = [d for d in _extra_cli_dirs() if d not in parts]
    if prepend:
        env["PATH"] = os.pathsep.join(prepend + parts)
    return env


def _hex_to_rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

def _rgb_to_hex(rgb):
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return "#{:02x}{:02x}{:02x}".format(r, g, b)

def _lighten_color(hex_color, pct):
    r, g, b = _hex_to_rgb(hex_color)
    return _rgb_to_hex((r + (255 - r) * pct, g + (255 - g) * pct, b + (255 - b) * pct))

def _darken_color(hex_color, pct):
    r, g, b = _hex_to_rgb(hex_color)
    return _rgb_to_hex((r * (1 - pct), g * (1 - pct), b * (1 - pct)))

def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

def _apply_theme_to_globals(palette):
    g = globals()
    for k in ("BG", "PANEL", "CARD", "ENTRY", "BORDER", "ACCENT", "GREEN", "TEXT", "DIM", "CANVAS"):
        if k in palette:
            g[k] = palette[k]

# ════════════════════════════════════════════════════════════════
# 主题列表
# ════════════════════════════════════════════════════════════════
APP_THEMES = {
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

# ════════════════════════════════════════════════════════════════
# X11 右键事件结构
# ════════════════════════════════════════════════════════════════
class _XButtonEvent(ctypes.Structure):
    """libX11 XButtonEvent（x86_64 布局），用于解析右键抓取事件。"""
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong),
        ("x", ctypes.c_int), ("y", ctypes.c_int),
        ("x_root", ctypes.c_int), ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint), ("button", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]

# ════════════════════════════════════════════════════════════════
# AI 工具小图标
# ════════════════════════════════════════════════════════════════
def _make_agent_icon(kind, size=20):
    """生成 AI 工具小图标（透明底、4x 超采样后缩小）：claude/codebuddy/codex/opencode。"""
    img = Image.new("RGBA", (max(64, size * 4),) * 2, (0, 0, 0, 0))
    S = img.width
    d = ImageDraw.Draw(img)
    cx = cy = S / 2
    if kind == "claude":
        c = (217, 119, 87, 255)   # Claude 橙：星芒
        for i in range(10):
            ang = -math.pi / 2 + i * (2 * math.pi / 10)
            r1 = S * (0.14 if i % 2 == 0 else 0.10)
            r2 = S * (0.45 if i % 2 == 0 else 0.36)
            w = max(2, int(S * (0.085 if i % 2 == 0 else 0.07)))
            d.line([(cx + math.cos(ang) * r1, cy + math.sin(ang) * r1),
                    (cx + math.cos(ang) * r2, cy + math.sin(ang) * r2)],
                   fill=c, width=w)
        d.ellipse([cx - S * .09, cy - S * .09, cx + S * .09, cy + S * .09], fill=c)
    elif kind == "codebuddy":
        g = (45, 212, 168, 255)   # 青绿：小机器人
        dark = (15, 17, 23, 255)
        d.line([(cx, S * .22), (cx, S * .34)], fill=g, width=max(2, int(S * .07)))
        d.ellipse([cx - S * .075, S * .05, cx + S * .075, S * .20], fill=g)
        d.rounded_rectangle([S * .15, S * .30, S * .85, S * .86], radius=S * .20, fill=g)
        d.ellipse([S * .29, S * .46, S * .42, S * .61], fill=dark)
        d.ellipse([S * .58, S * .46, S * .71, S * .61], fill=dark)
        d.arc([S * .32, S * .54, S * .68, S * .78], start=20, end=160, fill=dark,
              width=max(2, int(S * .055)))
    elif kind == "codex":
        c = (233, 234, 245, 255)   # 白色：六环结（OpenAI 风格）
        r_ring, r_orb = S * 0.16, S * 0.19
        w = max(2, int(S * 0.065))
        for i in range(6):
            ang = -math.pi / 2 + i * math.pi / 3
            ox = cx + math.cos(ang) * r_ring
            oy = cy + math.sin(ang) * r_ring
            d.ellipse([ox - r_orb, oy - r_orb, ox + r_orb, oy + r_orb],
                      outline=c, width=w)
    elif kind == "opencode":
        c = (245, 158, 11, 255)   # 琥珀：</> 代码符号
        w = max(2, int(S * 0.085))
        d.line([(S * .34, S * .30), (S * .17, S * .50), (S * .34, S * .70)],
               fill=c, width=w, joint="curve")
        d.line([(S * .66, S * .30), (S * .83, S * .50), (S * .66, S * .70)],
               fill=c, width=w, joint="curve")
        d.line([(S * .57, S * .24), (S * .43, S * .76)], fill=c, width=w)
    return img.resize((size, size), Image.LANCZOS)

# ════════════════════════════════════════════════════════════════
# 通用组件 RoundedButton / SlimScrollbar
# ════════════════════════════════════════════════════════════════
class RoundedButton(tk.Canvas):
    """
    VS Code 风格按钮：默认透明背景 + 彩色文字/图标，hover 时显示微妙底色。
    原 bg 参数自动转为文字颜色（亮色=彩色文字，暗色=普通文字）。
    """

    def __init__(self, parent, text="", command=None, bg=None, fg="white",
                 font=None, padx=12, pady=6, cursor="hand2",
                 activebackground=None, activeforeground=None,
                 width=None, height=None, wraplength=None, state="normal",
                 bd=0, relief=None, **kwargs):
        try:
            parent_bg = kwargs.pop("bg_canvas", None) or parent["bg"]
        except Exception:
            parent_bg = BG
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)

        self._text = text
        self._command = command
        self._parent_bg = parent_bg
        # ── VS Code 风格：bg 参数转为文字颜色 ──
        raw_bg = bg or TEXT
        self._text_color = self._map_to_text_color(raw_bg)
        self._fg = self._text_color  # 默认文字颜色
        self._font = font or ("Microsoft YaHei UI", 9)
        self._padx = padx
        self._pady = pady
        # hover/pressed 背景色（VS Code 微妙层次）
        self._hover_bg = _lighten_color(parent_bg, 0.10)
        self._press_bg = _lighten_color(parent_bg, 0.18)
        self._state = state
        self._wraplength = wraplength
        self._fixed_w = width
        self._fixed_h = height

        self._hover = False
        self._pressed = False

        try:
            super().config(cursor=cursor)
        except Exception:
            pass

        self.bind("<Configure>", self._redraw)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

        self._apply_size()
        self.after_idle(self._redraw)

    @staticmethod
    def _map_to_text_color(raw_bg):
        """将原 bg 参数映射为 VS Code 风格的文字颜色。"""
        # 已知的深色UI背景 → 转为普通文字颜色
        DARK_UI = {"#454b63", "#343a52", "#262b3d", "#1e2230", "#3a3f56",
                   ENTRY, CARD, PANEL, BG, CANVAS, BORDER}
        if raw_bg in DARK_UI:
            return TEXT
        # 暗色 → 普通文字
        try:
            r, g, b = _hex_to_rgb(raw_bg)
            brightness = 0.299 * r + 0.587 * g + 0.114 * b
            if brightness < 90:
                return TEXT
        except Exception:
            pass
        # 亮色/彩色 → 用原色作为文字颜色
        return raw_bg

    # ── 尺寸计算：按文字+内边距自动估算，使其行为接近原生Button ──
    def _apply_size(self):
        import tkinter.font as tkfont
        try:
            f = tkfont.Font(font=self._font)
            text_w = max(f.measure(self._text), 1)
            text_h = f.metrics("linespace")
        except Exception:
            text_w, text_h = max(10 * len(self._text), 20), 16

        if self._fixed_w:
            # tk.Button的width参数是"字符数"，这里粗略按字符平均宽度估算
            try:
                w = max(text_w, int(self._fixed_w) * 8) + self._padx * 2
            except Exception:
                w = text_w + self._padx * 2
        else:
            w = text_w + self._padx * 2
        h = (self._fixed_h * 18 if self._fixed_h else text_h) + self._pady * 2
        self._natural_w = max(int(w), 24)
        self._natural_h = max(int(h), 20)
        self.config(width=self._natural_w, height=self._natural_h)

    # ── 颜色状态（VS Code 风格：透明 → hover 微妙底色 → pressed 更深）──
    def _current_colors(self):
        if self._state == "disabled":
            return self._parent_bg, DIM
        if self._pressed:
            return self._press_bg, self._text_color
        if self._hover:
            return self._hover_bg, self._text_color
        return self._parent_bg, self._text_color

    def _refresh_theme(self, color_map=None, new_palette=None):
        """主题切换后重算自身颜色（父背景 + 文字色），让按钮跟随明暗主题。"""
        try:
            self._parent_bg = self.master["bg"]
        except Exception:
            self._parent_bg = (new_palette or {}).get("PANEL", BG)
        old_text = str(self._text_color).lower()
        if color_map and old_text in color_map:
            self._text_color = color_map[old_text]
        self._hover_bg = _lighten_color(self._parent_bg, 0.10)
        self._press_bg = _lighten_color(self._parent_bg, 0.18)
        try:
            super().config(bg=self._parent_bg)
        except Exception:
            pass
        self._redraw()

    def _draw_pill(self, x0, y0, x1, y1, fill):
        """
        画一个带圆角的矩形（不是全圆的"胶囊"两端半圆，而是在原本方角矩形
        基础上，四个角用小圆弧稍微"削"一下，弧度可以通过模块级常量
        BUTTON_CORNER_RADIUS 统一调整，数值越大弧度越明显，0就是纯方角）。
        """
        w, h = x1 - x0, y1 - y0
        r = max(0, min(BUTTON_CORNER_RADIUS, w / 2, h / 2))
        if r < 1:
            self.create_rectangle(x0, y0, x1, y1, fill=fill, outline=fill)
            return
        # 四个角各画一个90度扇形
        self.create_arc(x0, y0, x0 + 2 * r, y0 + 2 * r,
                         start=90, extent=90, fill=fill, outline=fill)
        self.create_arc(x1 - 2 * r, y0, x1, y0 + 2 * r,
                         start=0, extent=90, fill=fill, outline=fill)
        self.create_arc(x0, y1 - 2 * r, x0 + 2 * r, y1,
                         start=180, extent=90, fill=fill, outline=fill)
        self.create_arc(x1 - 2 * r, y1 - 2 * r, x1, y1,
                         start=270, extent=90, fill=fill, outline=fill)
        # 中间用两条矩形条补满（横向一条+纵向一条，覆盖四角之间的全部区域）
        self.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, outline=fill)
        self.create_rectangle(x0, y0 + r, x1, y1 - r, fill=fill, outline=fill)

    def _redraw(self, event=None):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            w, h = self._natural_w, self._natural_h
        fill, fg = self._current_colors()
        self._draw_pill(1, 1, w - 1, h - 1, fill)
        self.create_text(
            w / 2, h / 2, text=self._text, fill=fg, font=self._font,
            width=self._wraplength if self._wraplength else 0,
            justify=tk.CENTER)

    # ── 鼠标事件 ──
    def _on_enter(self, _e=None):
        if self._state != "disabled":
            self._hover = True
            self._redraw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._pressed = False
        self._redraw()

    def _on_press(self, _e=None):
        if self._state == "disabled":
            return
        self._pressed = True
        self._redraw()

    def _on_release(self, event=None):
        if self._state == "disabled":
            return
        was_pressed = self._pressed
        self._pressed = False
        self._redraw()
        if was_pressed and event is not None:
            w, h = self.winfo_width(), self.winfo_height()
            if 0 <= event.x <= w and 0 <= event.y <= h and self._command:
                self._command()

    # ── tk.Button兼容的 config()/configure()（VS Code 风格）──
    def config(self, **kwargs):
        if not kwargs:
            return
        need_resize = False
        if "text" in kwargs:
            self._text = kwargs.pop("text")
            need_resize = True
        if "bg" in kwargs:
            raw_bg = kwargs.pop("bg")
            self._text_color = self._map_to_text_color(raw_bg)
        if "fg" in kwargs:
            v = kwargs.pop("fg")
            if v is not None:
                self._text_color = v
        if "font" in kwargs:
            self._font = kwargs.pop("font")
            need_resize = True
        if "command" in kwargs:
            self._command = kwargs.pop("command")
        if "state" in kwargs:
            self._state = kwargs.pop("state")
        if "cursor" in kwargs:
            try:
                super().config(cursor=kwargs.pop("cursor"))
            except Exception:
                kwargs.pop("cursor", None)
        if kwargs:
            try:
                super().config(**kwargs)
            except Exception:
                pass
        if need_resize:
            self._apply_size()
        self._redraw()

    configure = config

    def cget(self, key):
        mapping = {"text": self._text, "bg": self._text_color, "fg": self._text_color,
                   "state": self._state, "font": self._font,
                   "command": self._command}
        if key in mapping:
            return mapping[key]
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)


class SlimScrollbar(tk.Canvas):
    """超薄滚动条：默认 6px，鼠标悬停临时加宽，颜色随全局主题。

    对外兼容 ttk.Scrollbar 的关键接口：
      - set(first, last)：画布 yscrollcommand 回调，更新滑块位置/大小
      - 构造时传入 command：拖动/点击时回调 command("moveto"/"scroll", ...)
    这样可以直接替换原来的 ttk.Scrollbar，画布配置不用改。
    """
    def __init__(self, parent, command=None, orient="vertical",
                 width=6, hover_width=14):
        self._orient = orient
        self._command = command
        self._width = width
        self._hover_width = hover_width
        self._first = 0.0
        self._last = 1.0
        self._dragging = False
        self._bg = CANVAS
        self._thumb = DIM
        self._thumb_active = ACCENT
        if orient == "vertical":
            super().__init__(parent, width=width, bg=CANVAS,
                             highlightthickness=0, bd=0)
        else:
            super().__init__(parent, height=width, bg=CANVAS,
                             highlightthickness=0, bd=0)
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def _refresh_theme(self, color_map=None, new_palette=None):
        """主题切换后重读新配色（recolor 会先于 globals().update 调用，
        所以不能读模块全局，要用传入的 new_palette）。"""
        if new_palette:
            self._bg = new_palette.get("CANVAS", self._bg)
            self._thumb = new_palette.get("DIM", self._thumb)
            self._thumb_active = new_palette.get("ACCENT", self._thumb_active)
        self.configure(bg=self._bg)
        self._redraw()

    def set(self, first, last):
        """画布 yscrollcommand 回调：更新滑块位置/大小。"""
        try:
            first = max(0.0, min(1.0, float(first)))
            last = max(first, min(1.0, float(last)))
        except Exception:
            return
        if abs(first - self._first) < 1e-6 and abs(last - self._last) < 1e-6:
            return
        self._first = first
        self._last = last
        self._redraw()

    # ── 几何计算 ──
    def _span(self):
        """返回 (轨道长度, 轨道厚度)，长度沿滚动方向。"""
        if self._orient == "vertical":
            return max(1, self.winfo_height() - 1), max(1, self.winfo_width())
        return max(1, self.winfo_width() - 1), max(1, self.winfo_height())

    def _thumb_rect(self):
        length, thick = self._span()
        inner = max(1, length - 2)
        frac = max(0.01, self._last - self._first)
        thumb_len = max(12, int(inner * frac))
        max_off = max(0, inner - thumb_len)
        off = max(0, min(int(self._first * inner), max_off))
        if self._orient == "vertical":
            return (0, off + 1, thick, off + 1 + thumb_len)
        return (off + 1, 0, off + 1 + thumb_len, thick)

    def _redraw(self):
        self.delete("all")
        x0, y0, x1, y1 = self._thumb_rect()
        color = self._thumb_active if self._dragging else self._thumb
        self.create_rectangle(x0, y0, x1, y1, fill=color, outline="",
                              width=0, tags="thumb")

    def _on_enter(self, _e):
        if self._orient == "vertical":
            self.configure(width=self._hover_width)
        else:
            self.configure(height=self._hover_width)
        self._redraw()

    def _on_leave(self, _e):
        if self._dragging:
            return
        if self._orient == "vertical":
            self.configure(width=self._width)
        else:
            self.configure(height=self._width)
        self._redraw()

    def _frac_from_event(self, event):
        length, _ = self._span()
        inner = max(1, length - 2)
        x0, y0, x1, y1 = self._thumb_rect()
        thumb_len = (y1 - y0) if self._orient == "vertical" else (x1 - x0)
        pos = event.y if self._orient == "vertical" else event.x
        # 让滑块中心对齐鼠标，返回滑块顶部对应的比例
        return max(0.0, min(1.0, (pos - thumb_len / 2.0) / inner))

    def _on_press(self, event):
        x0, y0, x1, y1 = self._thumb_rect()
        hit = (x0 <= event.x <= x1 and y0 <= event.y <= y1)
        if hit:
            self._dragging = True
            self._redraw()
            self._drag_move(event)
        else:
            # 点击轨道：直接跳到对应位置
            frac = self._frac_from_event(event)
            self._invoke("moveto", frac)

    def _drag_move(self, event):
        self._invoke("moveto", self._frac_from_event(event))

    def _on_drag(self, event):
        if self._dragging:
            self._drag_move(event)

    def _on_release(self, event):
        if self._dragging:
            self._dragging = False
            self._redraw()
            # 拖动期间 Leave 被忽略，松开时若指针已移出控件则收回加宽
            if (event.x < 0 or event.x > self.winfo_width()
                    or event.y < 0 or event.y > self.winfo_height()):
                self._on_leave(event)

    def _invoke(self, *args):
        if self._command:
            try:
                self._command(*args)
            except Exception:
                pass

# ════════════════════════════════════════════════════════════════
# Claude Code 会话记录解析（终端页签「📜 对话导航」用）
#   Claude Code 把每次会话存为 ~/.claude/projects/<slug>/<session>.jsonl
#   每行一条 JSON：user 提问 / assistant 回复（含 thinking、tool_use 等）
#   这里只抽取「我的提问 + Claude 的纯文本回复」，按轮聚合。
# ════════════════════════════════════════════════════════════════

def claude_projects_root():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


def claude_project_dir_for_path(path):
    """工作目录 → Claude Code 的 projects 子目录名（非字母数字全部替换为 -）。"""
    try:
        abspath = os.path.abspath(path or "")
    except Exception:
        abspath = ""
    slug = re.sub(r"[^A-Za-z0-9]", "-", abspath)
    return os.path.join(claude_projects_root(), slug)


def _claude_fmt_time(ts):
    """ISO 时间 → 本地 'MM-DD HH:MM'。"""
    if not isinstance(ts, str) or not ts:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%m-%d %H:%M")
    except Exception:
        return ts[11:16] if len(ts) >= 16 else ""


def _qa_match_norm(text):
    """终端跳转匹配用的归一化：只保留文字/数字/汉字，去掉空白、标点和 markdown 符号。"""
    if not isinstance(text, str) or not text:
        return ""
    return re.sub(r"[\W_]+", "", text)


def _pane_is_prompt_line(line):
    """判断 tmux 画面行是否是用户提问行（ASCII/UNICODE 提示符）。"""
    s = (line or "").lstrip()
    return (s.startswith("❯") or s.startswith(">")
            or s.startswith("┃") or s.startswith("│"))


def _claude_clean_user_text(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S)
    text = text.strip()
    if not text:
        return ""
    for prefix in ("[Request interrupted", "<command-", "<local-command", "Caveat:"):
        if text.startswith(prefix):
            return ""
    return text


def _claude_content_text(content):
    """提取 message.content 里的纯文本；含 tool_result 的条目返回 None（非真人提问）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_result":
                return None
            if btype == "text":
                t = block.get("text")
                if t:
                    parts.append(t)
        return "\n".join(parts)
    return ""


def parse_claude_transcript(transcript_path):
    """解析会话 JSONL → [{'q','a','q_time','a_time'}, ...]（按提问轮次聚合）。"""
    turns = []
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
    except Exception:
        return turns
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if not isinstance(d, dict) or d.get("isSidechain"):
            continue
        typ = d.get("type")
        if typ == "user":
            if d.get("isMeta"):
                continue
            msg = d.get("message") or {}
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if isinstance(content, list):
                if any(isinstance(b, dict) and b.get("type") == "tool_result"
                       for b in content):
                    continue
            text = _claude_clean_user_text(_claude_content_text(content))
            if not text:
                continue
            turns.append({
                "q": text,
                "a": "",
                "q_time": _claude_fmt_time(d.get("timestamp")),
                "a_time": "",
            })
        elif typ == "assistant":
            msg = d.get("message") or {}
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            parts = [b.get("text") for b in content
                     if isinstance(b, dict) and b.get("type") == "text"
                     and b.get("text")]
            if not parts:
                continue
            text = "\n".join(parts).strip()
            if not text:
                continue
            ts = _claude_fmt_time(d.get("timestamp"))
            if turns:
                cur = turns[-1]
                cur["a"] = (cur["a"] + "\n\n" + text) if cur["a"] else text
                if ts:
                    cur["a_time"] = ts
            else:
                # 少数会话（如压缩摘要）开头没有用户消息，单独成轮
                turns.append({"q": "（会话开始）", "a": text,
                              "q_time": ts, "a_time": ts})
    return turns


def find_latest_claude_transcript(project_path, min_mtime=0.0):
    """回退定位：项目目录下最近修改的会话 JSONL（且 mtime >= min_mtime）。"""
    d = claude_project_dir_for_path(project_path)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".jsonl")]
    except Exception:
        return ""
    best = ""
    best_t = 0.0
    for n in names:
        p = os.path.join(d, n)
        try:
            mt = os.path.getmtime(p)
        except Exception:
            continue
        if mt < min_mtime:
            continue
        if mt > best_t:
            best_t = mt
            best = p
    return best


# ── CodeBuddy / OpenCode 会话记录解析（终端侧边问答标记用） ──

def _fmt_ms_time(ms):
    """毫秒时间戳 → 本地 'MM-DD HH:MM'。"""
    try:
        return datetime.datetime.fromtimestamp(float(ms) / 1000.0).strftime("%m-%d %H:%M")
    except Exception:
        return ""


def codebuddy_projects_root():
    base = os.environ.get("CODEBUDDY_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".codebuddy")
    return os.path.join(base, "projects")


def codebuddy_project_dir_for_path(path):
    """CodeBuddy 项目目录名：路径斜杠→'-'（保留空格），兼容旧版非字母数字→'-'。"""
    try:
        abspath = os.path.abspath(path or "")
    except Exception:
        abspath = ""
    root = codebuddy_projects_root()
    dashed = abspath.lstrip("/\\").replace("/", "-").replace("\\", "-")
    safe = re.sub(r"[^A-Za-z0-9]", "-", abspath)
    cands = [dashed, safe, safe.lstrip("-")]
    for slug in cands:
        if slug:
            d = os.path.join(root, slug)
            if os.path.isdir(d):
                return d
    return os.path.join(root, dashed or safe)


def find_latest_codebuddy_transcript(project_path, min_mtime=0.0):
    d = codebuddy_project_dir_for_path(project_path)
    try:
        names = [n for n in os.listdir(d) if n.endswith(".jsonl")]
    except Exception:
        return ""
    best = ""
    best_t = 0.0
    for n in names:
        p = os.path.join(d, n)
        try:
            mt = os.path.getmtime(p)
        except Exception:
            continue
        if mt < min_mtime:
            continue
        if mt > best_t:
            best_t = mt
            best = p
    return best


def parse_codebuddy_transcript(transcript_path):
    """解析 CodeBuddy 会话 JSONL → 与 Claude 相同结构的 turns 列表。"""
    turns = []
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
    except Exception:
        return turns
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        if not isinstance(d, dict) or d.get("type") != "message":
            continue
        role = d.get("role")
        content = d.get("content")
        parts = []
        if isinstance(content, list):
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") in ("input_text", "output_text", "text"):
                    t = b.get("text")
                    if t:
                        parts.append(t)
        elif isinstance(content, str):
            parts.append(content)
        text = "\n".join(parts).strip()
        if not text:
            continue
        ts = _fmt_ms_time(d.get("timestamp"))
        if role == "user":
            turns.append({"q": text, "a": "", "q_time": ts, "a_time": ""})
        elif role == "assistant":
            if turns:
                cur = turns[-1]
                cur["a"] = (cur["a"] + "\n\n" + text) if cur["a"] else text
                if ts:
                    cur["a_time"] = ts
            else:
                turns.append({"q": "（会话开始）", "a": text,
                              "q_time": ts, "a_time": ts})
    return turns


def opencode_db_path():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "opencode", "opencode.db")


def parse_opencode_transcript(db_path, project_path, min_ms=0):
    """从 OpenCode SQLite 库读取该目录当前会话 → turns 列表。"""
    turns = []
    if not db_path or not os.path.isfile(db_path):
        return turns
    con = None
    try:
        import sqlite3
        import urllib.parse
        uri = "file:" + urllib.parse.quote(os.path.abspath(db_path)) + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=0.3)
        cur = con.cursor()
        rows = cur.execute(
            "select id, directory from session where parent_id is null "
            "and time_updated >= ? order by time_updated desc limit 50",
            (int(min_ms or 0),)).fetchall()
        want = os.path.normpath(os.path.abspath(project_path or "")) if project_path else ""
        sid = ""
        for row in rows:
            if not want or os.path.normpath(str(row[1] or "")) == want:
                sid = row[0]
                break
        if not sid:
            return turns
        msgs = cur.execute(
            "select id, time_created, data from message where session_id=? "
            "order by time_created, rowid", (sid,)).fetchall()
        parts = cur.execute(
            "select message_id, data from part where session_id=? "
            "order by time_created, rowid", (sid,)).fetchall()
        pm = {}
        for mid, pdata in parts:
            try:
                pd = json.loads(pdata)
            except Exception:
                continue
            pm.setdefault(mid, []).append(pd)
        for mid, tc, mdata in msgs:
            try:
                m = json.loads(mdata)
            except Exception:
                continue
            role = m.get("role")
            texts = []
            for pd in pm.get(mid, []):
                if (pd.get("type") == "text" and not pd.get("synthetic")
                        and pd.get("text")):
                    texts.append(pd["text"])
            text = "\n\n".join(texts).strip()
            if not text:
                continue
            ts = _fmt_ms_time(tc)
            if role == "user":
                turns.append({"q": text, "a": "", "q_time": ts, "a_time": ""})
            elif role == "assistant":
                if turns:
                    cur_t = turns[-1]
                    cur_t["a"] = ((cur_t["a"] + "\n\n" + text)
                                  if cur_t["a"] else text)
                    if ts:
                        cur_t["a_time"] = ts
                else:
                    turns.append({"q": "（会话开始）", "a": text,
                                  "q_time": ts, "a_time": ts})
    except Exception:
        pass
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return turns


class _FakeNotebook:
    """单页签替身：让原 _term_* 代码里的页签可见性判断始终成立。"""
    def __init__(self, tab):
        self._tab = tab

    def select(self):
        return str(self._tab)

    def tab(self, which, opt=None):
        if opt == "text":
            return "🖥 终端"
        return ""

    def bind(self, *args, **kwargs):
        pass


class TerminalApp(tk.Tk):
    """独立窗口：只承载 🖥 终端页签。"""

    def __init__(self):
        super().__init__()
        self.title("🖥 终端 — Linux")
        # 初始/最小尺寸按当前屏幕裁剪：小屏笔记本（如 1096x685 逻辑屏）上写死
        # 1500x900 + minsize(900,600) 时，最小高度超过可用工作区，最大化会超出屏幕底部
        sw = max(640, int(self.winfo_screenwidth()))
        sh = max(480, int(self.winfo_screenheight()))
        self.geometry(f"{min(1500, max(640, sw - 40))}x{min(900, max(480, sh - 120))}")
        self.minsize(min(900, max(640, sw - 40)), min(600, max(420, sh - 120)))

        self._config_file = os.path.join(_app_dir(), "config.json")
        # ── 状态（与原程序初始化一致）──
        self._term_count = 1
        self._term_paths = [""] * 12
        self._term_names = [""] * 12
        self._term_cards = []
        self._term_count_btns = {}
        self._term_relayout_job = None
        self._term_last_layout = None
        self._term_status_var = None
        self._term_x11 = None
        self._term_dpy = None
        self._term_watchdog_job = None
        self._term_light_states = [""] * 12
        self._term_light_phase = False
        self._term_light_job = None
        self._term_matrix_last = 0.0
        self._term_matrix_job = None
        self._term_quick_phrases = []
        self._term_click_poll_job = None
        self._term_x11_pressed = None
        self._term_marker_job = None
        self._term_marker_tip = None
        # 悬停放大（主从布局）：鼠标停在某终端上 → 左半全高放大；其余在右半紧凑网格，
        # 悬停右侧任一卡片切换；鼠标离开终端区域恢复原网格
        self._term_hover_zoom_enabled = True
        self._term_hover_zoom_pinned = False
        self._term_zoom_last_idx = None
        self._term_zoom_idx = None
        self._term_zoom_slots = []
        self._term_hover_job = None
        self._term_hover_card = None
        self._term_hover_since = 0.0
        self._term_hover_suppress = None
        self._term_hover_leave_since = 0.0
        self._term_app_top_cache = None
        # 右键菜单弹出期间冻结悬停放大（菜单是独立 X 窗口，避免被误判为离开终端区域）
        self._term_menu_open = False
        self._term_popup_menu = None
        # 本目录同步按钮（Syncthing REST API，绿=已同步到所有电脑 / 红=有电脑未同步）
        self._dir_sync_btn = None
        self._dir_sync_job = None            # 轮询 after 句柄
        self._dir_sync_fetching = False
        self._dir_sync_seq = 0
        self._dir_sync_result = None
        self._dir_sync_win = None
        self._dir_sync_detail_text = None

        self._app_theme = tk.StringVar(value="pure_black")
        self._app_themes = dict(APP_THEMES)
        self._load_config()
        palette = self._app_themes.get(self._app_theme.get()) or self._app_themes["pure_black"]
        self._active_app_palette = dict(palette)
        self._color_panel_win = None
        self._color_preset_btns = {}
        self._color_swatches = {}
        self._color_hexvars = {}
        _apply_theme_to_globals(palette)
        self.configure(bg=BG)

        self._tab_terminal = tk.Frame(self, bg=BG)
        self._tab_terminal.pack(fill=tk.BOTH, expand=True)
        self._notebook = _FakeNotebook(self._tab_terminal)
        self._build_terminal_tab()
        self.after(150, self._term_start_visible)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_close(self):
        try:
            self._term_cleanup_all()
        except Exception:
            pass
        try:
            self._save_config()
        except Exception:
            pass
        self.destroy()

    # ── 配置读写（仅终端相关键）──

    def _load_config(self):
        try:
            with open(self._config_file, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        if not isinstance(data, dict):
            return
        custom = self._normalize_palette(data.get("app_theme_custom"), name="自定义")
        if custom:
            self._app_themes["custom"] = custom
        theme = data.get("app_theme")
        if isinstance(theme, str) and theme in self._app_themes:
            self._app_theme.set(theme)
        tc = data.get("terminal_count", 1)
        if isinstance(tc, int) and 1 <= tc <= 12:
            self._term_count = tc
        tp = data.get("terminal_paths", [])
        if isinstance(tp, list):
            for i, v in enumerate(tp[:12]):
                if isinstance(v, str):
                    self._term_paths[i] = v
        tn = data.get("terminal_names", [])
        if isinstance(tn, list):
            for i, v in enumerate(tn[:12]):
                if isinstance(v, str):
                    self._term_names[i] = v
        tl = data.get("terminal_lights", [])
        if isinstance(tl, list):
            for i, v in enumerate(tl[:12]):
                if isinstance(v, str) and v in ("", "ongoing", "done", "issue"):
                    self._term_light_states[i] = v
        qp = data.get("terminal_quick_phrases", [])
        if isinstance(qp, list):
            self._term_quick_phrases = [
                v.strip() for v in qp if isinstance(v, str) and v.strip()]
        hz = data.get("terminal_hover_zoom", True)
        if isinstance(hz, bool):
            self._term_hover_zoom_enabled = hz
        pz = data.get("terminal_hover_zoom_pinned", False)
        if isinstance(pz, bool):
            self._term_hover_zoom_pinned = pz
        if self._term_hover_zoom_pinned:
            # 固定放大依赖悬停放大布局，配置不一致时以固定开启为准
            self._term_hover_zoom_enabled = True

    def _save_config(self):
        try:
            data = {}
            try:
                with open(self._config_file, "r", encoding="utf-8") as f:
                    old = json.load(f)
                if isinstance(old, dict):
                    data = old
            except Exception:
                pass
            _cp = getattr(self, "_active_app_palette", None)
            _custom_out = ({k: _cp[k] for k in self._COLOR_KEYS if k in _cp}
                           if isinstance(_cp, dict) else None)
            data.update({
                "app_theme": self._app_theme.get(),
                "app_theme_custom": _custom_out,
                "terminal_count": getattr(self, "_term_count", 1),
                "terminal_paths": getattr(self, "_term_paths", [""] * 12),
                "terminal_names": getattr(self, "_term_names", [""] * 12),
                "terminal_lights": getattr(self, "_term_light_states", [""] * 12),
                "terminal_quick_phrases": getattr(self, "_term_quick_phrases", []),
                "terminal_hover_zoom": bool(getattr(self, "_term_hover_zoom_enabled", True)),
                "terminal_hover_zoom_pinned": bool(
                    getattr(self, "_term_hover_zoom_pinned", False)),
            })
            tmp = self._config_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._config_file)
        except Exception as e:
            print("[config] 保存失败:", e)

    # ════════════════════════════════════════════════════════════════
    # 🖥 终端（以下方法从 smart_pdf_read.py 原样抽出）
    # ════════════════════════════════════════════════════════════════

    # ════════════════════════════════════════════════════════════════

    _TERM_MAX = 12
    _TERM_HOVER_POLL_MS = 80      # 悬停检测轮询间隔
    _TERM_HOVER_DWELL_MS = 150    # 鼠标停在卡片上多久触发放大/切换
    _TERM_HOVER_LEAVE_MS = 250    # 鼠标离开终端区域多久恢复原网格
    _TERM_PATH_DISPLAY_MAX = 24
    _TERM_PATH_LABEL_WIDTH = 28
    # 网格布局阈值（1500x900 默认窗口实测：容器 1462x790，4 列时单卡宽 354px 仍可正常显示；
    # 5 列时仅 280px，终端约 30 列过窄，因此以 340px 为可用下限）
    _TERM_MIN_CARD_W = 340
    _TERM_MIN_CELL_H = 200
    _TERM_FALLBACK_WH = (1462, 790)
    _TERM_HINT_FULL = ("每终端内嵌真实终端 · 双击 📁 路径 → 运行 claude · "
                       "左轨=Claude回复 / 右轨=我的提问（悬停预览·点击跳转）· 右键清除/重命名")
    _TERM_HOOK_SCRIPT = '''import json, os, sys, time
state_path = os.environ.get("BJZY_TERM_STATE")
if not state_path:
    sys.exit(0)
event = sys.argv[1] if len(sys.argv) > 1 else ""
raw = ""
try:
    if not sys.stdin.isatty():
        raw = sys.stdin.read()
except Exception:
    raw = ""
payload = {}
if raw and raw.strip():
    try:
        payload = json.loads(raw)
    except Exception:
        payload = {}
if not isinstance(payload, dict):
    payload = {}
# 记录 claude 会话元数据（session_id / transcript_path），供对话导航定位 JSONL
sid = payload.get("session_id") or ""
tpath = payload.get("transcript_path") or ""
cwd = payload.get("cwd") or ""
if sid or tpath:
    try:
        tmp = state_path + ".session.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"session_id": str(sid), "transcript_path": str(tpath),
                       "cwd": str(cwd), "event": event, "ts": time.time()},
                      f, ensure_ascii=False)
        os.replace(tmp, state_path + ".session")
    except Exception:
        pass
state = ""
if event in ("working", "done", "blocked", "idle"):
    state = event
elif event == "notification":
    nt = str(payload.get("notification_type") or payload.get("type") or "")
    if nt in ("permission_prompt", "elicitation_dialog"):
        state = "blocked"
if not state:
    sys.exit(0)
try:
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(state)
    os.replace(tmp, state_path)
except Exception:
    pass
'''

    def _build_terminal_tab(self):
        parent = self._tab_terminal
        parent.rowconfigure(1, weight=1)
        parent.columnconfigure(0, weight=1)
        parent.columnconfigure(1, weight=0)

        bar = tk.Frame(parent, bg=PANEL)
        bar.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        tk.Label(bar, text="🖥 终端", bg=PANEL, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side=tk.LEFT)
        RoundedButton(bar, text="🎨 颜色", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 8), padx=8, pady=2, cursor="hand2",
                      command=self._open_color_panel).pack(side=tk.LEFT, padx=(10, 0))
        self._dir_sync_btn = tk.Button(
            bar, text="⇄ 本目录同步", command=self._dir_sync_show_detail,
            bg=self._DIR_SYNC_RED, fg="white", activebackground="#c0392b",
            activeforeground="white", relief=tk.FLAT, bd=0,
            font=("Microsoft YaHei UI", 8, "bold"), padx=10, pady=2,
            cursor="hand2")
        self._dir_sync_btn.pack(side=tk.LEFT, padx=(12, 0))
        self._term_zoom_btn = RoundedButton(
            bar, text="⤢ 悬停放大", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
            font=("Microsoft YaHei UI", 8), padx=8, pady=2, cursor="hand2",
            command=self._term_toggle_hover_zoom)
        self._term_zoom_btn.pack(side=tk.LEFT, padx=(10, 0))
        self._term_pin_btn = RoundedButton(
            bar, text="📌 固定放大", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
            font=("Microsoft YaHei UI", 8), padx=8, pady=2, cursor="hand2",
            command=self._term_toggle_pin)
        self._term_pin_btn.pack(side=tk.LEFT, padx=(6, 0))
        self._term_refresh_zoom_btn()
        self._term_refresh_pin_btn()
        self._term_bar = bar
        self._term_hint_lbl = tk.Label(bar, text=self._TERM_HINT_FULL,
                                       bg=PANEL, fg=DIM,
                                       font=("Microsoft YaHei UI", 8))
        self._term_hint_lbl.pack(side=tk.LEFT, padx=(10, 0))
        self._term_bar.bind("<Configure>", self._term_bar_on_resize)

        for n in range(self._TERM_MAX, 0, -1):
            b = RoundedButton(bar, text=str(n), bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                              font=("Microsoft YaHei UI", 8, "bold"), padx=6, pady=2,
                              cursor="hand2", command=lambda n=n: self._term_set_count(n))
            b.pack(side=tk.RIGHT, padx=(0, 3))
            self._term_count_btns[n] = b
        tk.Label(bar, text="数量:", bg=PANEL, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).pack(side=tk.RIGHT, padx=(0, 2))

        self._term_container = tk.Frame(parent, bg=CARD,
                                        highlightbackground=BORDER,
                                        highlightthickness=1)
        self._term_container.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 4))

        self._term_status_var = tk.StringVar(
            value="双击终端卡片里的 📁 路径，即可在该内嵌终端 cd 并运行 claude")
        tk.Label(parent, textvariable=self._term_status_var, bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).grid(
                 row=2, column=0, sticky="w", padx=8, pady=(0, 4))

        self._term_cards = [self._term_new_card(i) for i in range(self._TERM_MAX)]
        self._terminal_refresh_ui()
        self._term_container.bind("<Configure>", self._term_on_container_resize)
        try:
            self._notebook.bind("<<NotebookTabChanged>>",
                                self._term_on_tab_changed, add="+")
        except Exception:
            pass
        self._term_watchdog_schedule()
        self._term_hover_zoom_schedule()
        self._term_light_schedule()
        self._term_matrix_schedule(self._TERM_MATRIX_IDLE_MS)
        self._term_marker_schedule()
        self._term_click_poll_schedule()
        self._dir_sync_start()

    # ── 本目录同步按钮（Syncthing REST API）──
    #  判定对象：本程序所在目录（_app_dir）→ 找到包含它的 Syncthing 共享文件夹，
    #  检查本机与所有参与电脑（忽略名称含 mac/苹果 的设备）是否都已同步完成。
    #  按钮颜色：绿=全部电脑已同步；红=至少一台电脑未同步（含检测不到 Syncthing）。
    #  点击按钮：弹出详情，明确列出哪台电脑没有同步过去及原因。
    _DIR_SYNC_POLL_MS = 4000
    _DIR_SYNC_IGNORE_HINTS = ("mac", "苹果", "macbook", "imac", "ipad", "iphone")
    _DIR_SYNC_GREEN = "#2ecc71"
    _DIR_SYNC_RED = "#e74c3c"
    _DIR_SYNC_ACTIVE = {"ok": "#27ae60", "bad": "#c0392b"}

    def _dir_sync_start(self):
        self._dir_sync_refresh()
        self._dir_sync_schedule()

    def _dir_sync_schedule(self):
        try:
            if getattr(self, "_dir_sync_job", None):
                try:
                    self.after_cancel(self._dir_sync_job)
                except Exception:
                    pass
            self._dir_sync_job = self.after(self._DIR_SYNC_POLL_MS,
                                            self._dir_sync_tick)
        except Exception:
            self._dir_sync_job = None

    def _dir_sync_tick(self):
        self._dir_sync_job = None
        try:
            self._dir_sync_refresh()
        except Exception:
            pass
        self._dir_sync_schedule()

    def _dir_sync_refresh(self):
        if getattr(self, "_dir_sync_fetching", False):
            return
        self._dir_sync_seq = getattr(self, "_dir_sync_seq", 0) + 1
        seq = self._dir_sync_seq
        self._dir_sync_fetching = True

        def worker():
            try:
                res = self._dir_sync_collect()
            except Exception as e:
                res = {"ok": False, "summary": "同步检测异常",
                       "detail": f"同步检测异常：{type(e).__name__}: {e}"}
            try:
                self.after(0, lambda: self._dir_sync_apply(seq, res))
            except Exception:
                self._dir_sync_fetching = False

        try:
            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            self._dir_sync_fetching = False

    def _dir_sync_config_path(self):
        cands = []
        home = os.path.expanduser("~")
        if os.name == "nt":
            for env in ("LOCALAPPDATA", "APPDATA"):
                base = os.environ.get(env)
                if base:
                    cands += [
                        os.path.join(base, "Syncthing", "config.xml"),
                        os.path.join(base, "syncthing", "config.xml"),
                    ]
            cands += [
                os.path.join(home, ".config", "syncthing", "config.xml"),
                os.path.join(home, ".local", "state", "syncthing", "config.xml"),
            ]
        else:
            cands += [
                os.path.join(home, ".local", "state", "syncthing", "config.xml"),
                os.path.join(home, ".config", "syncthing", "config.xml"),
            ]
        for p in cands:
            try:
                if p and os.path.isfile(p):
                    return p
            except Exception:
                pass
        return None

    def _dir_sync_collect(self):
        """查询本程序所在目录在 Syncthing 中是否已同步到所有参与电脑。"""
        import urllib.parse
        import urllib.request
        import xml.etree.ElementTree as ET

        now = datetime.datetime.now().strftime("%H:%M:%S")
        app_dir = os.path.realpath(_app_dir())
        head = [f"🕒 检查时间：{now}",
                f"📂 本程序目录：{app_dir}"]
        path = self._dir_sync_config_path()
        if not path:
            return {"ok": False, "summary": "未检测到 Syncthing",
                    "detail": "\n".join(head + [
                        "",
                        "❌ 未检测到 Syncthing 配置（config.xml）",
                        "请确认本机已安装并运行 Syncthing。"])}
        try:
            root = ET.parse(path).getroot()
        except Exception as e:
            return {"ok": False, "summary": "Syncthing 配置读取失败",
                    "detail": "\n".join(head + [
                        "", f"❌ 读取 Syncthing 配置失败：{e}"])}
        gui = root.find("gui")
        addr = (gui.findtext("address") if gui is not None else "") or "127.0.0.1:8384"
        api_key = (gui.findtext("apikey") if gui is not None else "") or ""
        if not api_key:
            return {"ok": False, "summary": "Syncthing API Key 缺失",
                    "detail": "\n".join(head + [
                        "", "❌ Syncthing 配置中缺少 API Key。"])}
        if "://" not in addr:
            addr = "http://" + addr
        addr = (addr.replace("0.0.0.0", "127.0.0.1")
                    .replace("[::]", "127.0.0.1").rstrip("/"))
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def api(sub):
            req = urllib.request.Request(addr + sub,
                                         headers={"X-API-Key": api_key})
            with opener.open(req, timeout=2.0) as r:
                return json.loads(r.read().decode("utf-8", "ignore"))

        # 找到包含本程序目录的共享文件夹（最长路径优先）
        folder = None
        folder_real = ""
        for f in root.findall("folder"):
            fp = f.get("path") or ""
            if not fp:
                continue
            try:
                fr = os.path.realpath(os.path.expanduser(fp))
            except Exception:
                continue
            if app_dir == fr or app_dir.startswith(fr.rstrip(os.sep) + os.sep):
                if len(fr) >= len(folder_real):
                    folder, folder_real = f, fr
        if folder is None:
            return {"ok": False, "summary": "本目录不在共享文件夹内",
                    "detail": "\n".join(head + [
                        "",
                        "❌ 本程序目录不属于任何 Syncthing 共享文件夹，",
                        "   因此不会自动同步到其他电脑。"])}
        fid = folder.get("id") or ""
        label = folder.get("label") or fid
        f_paused = str(folder.get("paused", "")).lower() in ("true", "1")
        head.append(f"📁 共享文件夹：{label}（{fid}）")

        try:
            sys_st = api("/rest/system/status")
            conns = (api("/rest/system/connections") or {}).get("connections") or {}
        except Exception as e:
            return {"ok": False, "summary": "Syncthing API 不可达",
                    "detail": "\n".join(head + [
                        "", f"❌ 无法连接本机 Syncthing（{addr}）：{e}",
                        "请确认 Syncthing 正在运行。"])}
        my_id = sys_st.get("myID", "")
        dev_names = {}
        for d in root.findall("device"):
            did = d.get("id") or ""
            if did:
                dev_names[did] = d.get("name") or did[:10]
        self_name = dev_names.get(my_id, "本机")
        shared_ids = {e.get("id") for e in folder.findall("device") if e.get("id")}
        targets = {}
        for did, name in dev_names.items():
            if did == my_id or did not in shared_ids:
                continue
            if any(h in name.lower() for h in self._DIR_SYNC_IGNORE_HINTS):
                continue
            targets[did] = name

        bad = []      # [(name, reason)]
        rows = []     # 逐机结果文本

        # 本机状态
        local_ok = False
        if f_paused:
            local_reason = "共享文件夹已暂停"
        else:
            try:
                st = api("/rest/db/status?folder=" + urllib.parse.quote(fid))
                state = str(st.get("state") or "?")
                local_err = (int(st.get("errors") or 0)
                             + int(st.get("pullErrors") or 0))
                need_total = st.get("needTotalItems")
                if need_total is None:
                    need_total = sum(int(st.get(k) or 0) for k in (
                        "needFiles", "needDirectories", "needSymlinks", "needDeletes"))
                need_total = int(need_total or 0)
                local_ok = (state == "idle" and local_err == 0 and need_total == 0)
                if local_ok:
                    local_reason = ""
                else:
                    bits = []
                    if state != "idle":
                        bits.append(f"状态 {state}")
                    if need_total:
                        bits.append(f"待处理 {need_total} 项")
                    if local_err:
                        bits.append(f"错误 {local_err}")
                    local_reason = "、".join(bits) or "未完成"
            except Exception as e:
                local_reason = f"读取本地状态失败（{e}）"
        if local_ok:
            rows.append(f"🏠 本机 {self_name}：✅ 已同步")
        else:
            bad.append((f"本机 {self_name}", local_reason))
            rows.append(f"🏠 本机 {self_name}：❌ 未同步（{local_reason}）")

        # 其它电脑
        if not targets:
            rows.append("💻 （除 Mac 外没有共享此文件夹的其他电脑）")
        for did, name in targets.items():
            c = conns.get(did) or {}
            connected = bool(c.get("connected"))
            dev_paused = bool(c.get("paused"))
            ok_peer = False
            if dev_paused:
                reason = "Syncthing 中已暂停"
            elif not connected:
                reason = "离线（未连接，无法确认完成）"
            else:
                try:
                    comp = api(
                        "/rest/db/completion?folder="
                        + urllib.parse.quote(fid)
                        + "&device=" + urllib.parse.quote(did))
                    need = int(comp.get("needItems") or 0)
                    need_del = int(comp.get("needDeletes") or 0)
                    pct = float(comp.get("completion") or 0)
                    ok_peer = (need == 0 and need_del == 0 and pct >= 99.999)
                    if ok_peer:
                        reason = ""
                    else:
                        reason = f"{pct:.2f}%"
                        extra = []
                        if need:
                            extra.append(f"待 {need} 项")
                        if need_del:
                            extra.append(f"待删除 {need_del} 项")
                        if extra:
                            reason += "，" + "、".join(extra)
                except Exception as e:
                    reason = f"读取同步进度失败（{e}）"
            if ok_peer:
                rows.append(f"💻 {name}：✅ 已同步 100%")
            else:
                bad.append((name, reason))
                rows.append(f"💻 {name}：❌ 未同步（{reason}）")

        lines = list(head)
        lines.append("")
        if not bad:
            lines.append(f"✅ 本程序目录已同步到全部 {len(targets) + 1} 台电脑")
        else:
            lines.append(f"❌ 以下 {len(bad)} 台电脑尚未同步过去：")
            for nm, rs in bad:
                lines.append(f"   • {nm} — {rs}")
        lines.append("")
        lines.append("── 各电脑状态 ──")
        lines.extend(rows)
        ok = not bad
        if ok:
            summary = f"已同步到全部 {len(targets) + 1} 台电脑"
        else:
            names = "、".join(nm for nm, _ in bad)
            summary = f"未同步：{names}"
        return {"ok": ok, "summary": summary, "detail": "\n".join(lines)}

    def _dir_sync_apply(self, seq, res):
        self._dir_sync_fetching = False
        if seq != getattr(self, "_dir_sync_seq", 0):
            return
        self._dir_sync_result = res
        ok = bool(res.get("ok"))
        color = self._DIR_SYNC_GREEN if ok else self._DIR_SYNC_RED
        active = self._DIR_SYNC_ACTIVE["ok" if ok else "bad"]
        btn = getattr(self, "_dir_sync_btn", None)
        if btn is not None:
            try:
                btn.config(bg=color, activebackground=active)
            except Exception:
                pass
        self._dir_sync_update_popup(res)

    def _dir_sync_update_popup(self, res=None):
        txt = getattr(self, "_dir_sync_detail_text", None)
        win = getattr(self, "_dir_sync_win", None)
        if txt is None or win is None:
            return
        try:
            if not win.winfo_exists():
                return
            res = res or getattr(self, "_dir_sync_result", None)
            content = (res.get("detail") if res else None) or "检测中…"
            txt.config(state=tk.NORMAL)
            txt.delete("1.0", tk.END)
            txt.insert("1.0", content)
            txt.config(state=tk.DISABLED)
        except Exception:
            pass

    def _dir_sync_show_detail(self, event=None):
        self._dir_sync_refresh()
        win = getattr(self, "_dir_sync_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    win.focus_force()
                    self._dir_sync_update_popup()
                    return
            except Exception:
                pass
        win = tk.Toplevel(self)
        win.title("本目录同步状态")
        win.configure(bg=BG)
        win.transient(self)
        win.geometry("620x460")
        self._dir_sync_win = win
        top = tk.Frame(win, bg=BG)
        top.pack(fill=tk.X, padx=12, pady=(10, 4))
        tk.Label(top, text="⇄ 本程序目录同步状态", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(side=tk.LEFT)
        RoundedButton(top, text="刷新", bg=ACCENT, fg="white", relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 8), padx=10, cursor="hand2",
                      command=lambda: self._dir_sync_refresh()).pack(side=tk.RIGHT)
        body = tk.Frame(win, bg=CARD)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        txt = tk.Text(body, bg=CARD, fg=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 9), wrap=tk.WORD,
                      padx=8, pady=8, insertwidth=0)
        sb = SlimScrollbar(body, orient=tk.VERTICAL, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        txt.config(state=tk.DISABLED)
        self._dir_sync_detail_text = txt
        self._dir_sync_update_popup()


    # ════════════════════════════════════════════════════════════════
    # 🎨 颜色设置面板（页面颜色主题预设 + 自定义各区域颜色）
    # ════════════════════════════════════════════════════════════════

    _COLOR_KEYS = ("BG", "PANEL", "CARD", "ENTRY", "BORDER",
                   "ACCENT", "GREEN", "TEXT", "DIM", "CANVAS")
    _COLOR_LABELS = [
        ("BG", "页面背景"), ("PANEL", "面板/工具栏"), ("CARD", "卡片背景"),
        ("ENTRY", "输入框/按钮"), ("BORDER", "边框"), ("CANVAS", "终端/画布"),
        ("TEXT", "主要文字"), ("DIM", "次要文字"),
        ("ACCENT", "强调色"), ("GREEN", "成功/绿色"),
    ]

    def _normalize_palette(self, pal, name=None):
        out = {}
        if not isinstance(pal, dict):
            return None
        for k in self._COLOR_KEYS:
            v = pal.get(k)
            if not isinstance(v, str) or not re.match(r"^#[0-9a-fA-F]{6}$", v.strip()):
                return None
            out[k] = v.strip().lower()
        out["name"] = name or pal.get("name") or "自定义"
        return out

    def _open_color_panel(self):
        win = getattr(self, "_color_panel_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except Exception:
                pass
        win = tk.Toplevel(self)
        self._color_panel_win = win
        win.title("🎨 颜色设置")
        win.configure(bg=BG)
        win.transient(self)
        win.resizable(False, False)
        FONT = ("Microsoft YaHei UI", 9)
        FONT_B = ("Microsoft YaHei UI", 10, "bold")
        cur_pal = dict(self._active_app_palette)

        def on_close():
            try:
                win.destroy()
            except Exception:
                pass
            self._color_panel_win = None
            self._color_preset_btns = {}
            self._color_swatches = {}
            self._color_hexvars = {}

        win.protocol("WM_DELETE_WINDOW", on_close)
        win.bind("<Escape>", lambda e: on_close())

        head = tk.Frame(win, bg=BG)
        head.pack(fill=tk.X, padx=14, pady=(12, 4))
        tk.Label(head, text="🎨 页面颜色设置", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 12, "bold")).pack(side=tk.LEFT)
        tk.Label(head, text="点预设立即生效 · 也可逐项自定义后点「应用自定义颜色」",
                 bg=BG, fg=DIM, font=FONT).pack(side=tk.LEFT, padx=(10, 0))

        tk.Label(win, text="预设颜色主题", bg=BG, fg=TEXT,
                 font=FONT_B).pack(anchor="w", padx=14, pady=(8, 4))
        grid = tk.Frame(win, bg=BG)
        grid.pack(fill=tk.X, padx=14)
        self._color_preset_btns = {}
        preset_items = [(k, v) for k, v in self._app_themes.items() if isinstance(v, dict)]
        cols = 4
        for idx, (key, pal) in enumerate(preset_items):
            b = tk.Button(
                grid, text=pal.get("name", key), bg=pal.get("PANEL", PANEL),
                fg=pal.get("TEXT", TEXT), activebackground=pal.get("ACCENT", ACCENT),
                activeforeground="#ffffff", relief=tk.FLAT, bd=0,
                highlightthickness=1, cursor="hand2", font=FONT,
                width=12, pady=4,
                command=lambda k=key: self._apply_preset_theme(k))
            try:
                b.configure(highlightbackground=pal.get("ACCENT", ACCENT),
                            highlightcolor=pal.get("ACCENT", ACCENT))
            except Exception:
                pass
            b.grid(row=idx // cols, column=idx % cols, padx=3, pady=3, sticky="ew")
            self._color_preset_btns[key] = b
        for c in range(cols):
            grid.columnconfigure(c, weight=1)

        tk.Label(win, text="自定义各个区域颜色（点击色块选择颜色）", bg=BG, fg=TEXT,
                 font=FONT_B).pack(anchor="w", padx=14, pady=(10, 4))
        custom_pal = dict(cur_pal)
        cgrid = tk.Frame(win, bg=BG)
        cgrid.pack(fill=tk.X, padx=14)
        self._color_swatches = {}
        self._color_hexvars = {}

        def pick_color(key):
            try:
                col = colorchooser.askcolor(
                    color=custom_pal.get(key, "#0f1117"),
                    title="选择颜色：" + dict(self._COLOR_LABELS).get(key, key),
                    parent=win)
            except Exception:
                col = None
            if col and col[1]:
                val = str(col[1]).lower()
                custom_pal[key] = val
                sw = self._color_swatches.get(key)
                if sw is not None:
                    try:
                        sw.configure(bg=val)
                    except Exception:
                        pass
                hv = self._color_hexvars.get(key)
                if hv is not None:
                    hv.set(val)

        for r, (key, label) in enumerate(self._COLOR_LABELS):
            tk.Label(cgrid, text=label, bg=BG, fg=TEXT, width=12, anchor="w",
                     font=FONT).grid(row=r // 2, column=(r % 2) * 3, sticky="w",
                                     padx=(0, 4), pady=2)
            sw = tk.Button(cgrid, text="", width=4, height=1, relief=tk.FLAT, bd=1,
                           bg=custom_pal.get(key, "#000000"), cursor="hand2",
                           command=lambda k=key: pick_color(k))
            sw.grid(row=r // 2, column=(r % 2) * 3 + 1, padx=(0, 2), pady=2)
            self._color_swatches[key] = sw
            hv = tk.StringVar(value=custom_pal.get(key, "#000000"))
            self._color_hexvars[key] = hv
            tk.Label(cgrid, textvariable=hv, bg=BG, fg=DIM, width=9,
                     anchor="w", font=FONT).grid(
                row=r // 2, column=(r % 2) * 3 + 2, sticky="w",
                padx=(0, 12), pady=2)

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill=tk.X, padx=14, pady=(12, 12))

        def apply_custom():
            pal = self._normalize_palette(custom_pal, name="自定义")
            if not pal:
                messagebox.showwarning("颜色设置", "颜色值必须是 #rrggbb 格式", parent=win)
                return
            self._app_themes["custom"] = pal
            self._app_theme.set("custom")
            self._apply_app_theme_new(pal, persist=True)
            self._color_panel_refresh()

        RoundedButton(btns, text="恢复默认", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=FONT, padx=10, pady=3, cursor="hand2",
                      command=lambda: self._apply_preset_theme("pure_black")).pack(side=tk.LEFT)
        RoundedButton(btns, text="关闭", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=FONT, padx=12, pady=3, cursor="hand2",
                      command=on_close).pack(side=tk.RIGHT)
        RoundedButton(btns, text="应用自定义颜色", bg=ACCENT, fg="white",
                      relief=tk.FLAT, font=FONT, padx=14, pady=3, cursor="hand2",
                      command=apply_custom).pack(side=tk.RIGHT, padx=(0, 6))

        self._color_panel_refresh()

    def _color_panel_refresh(self):
        cur_key = self._app_theme.get()
        pal = self._active_app_palette
        for k, b in getattr(self, "_color_preset_btns", {}).items():
            try:
                if k == cur_key:
                    b.configure(relief=tk.FLAT, bd=0, highlightthickness=2,
                                highlightbackground=pal.get("ACCENT", ACCENT),
                                highlightcolor=pal.get("ACCENT", ACCENT))
                else:
                    b.configure(highlightthickness=1,
                                highlightbackground=b.cget("bg"),
                                highlightcolor=b.cget("bg"))
            except Exception:
                pass
        for key in self._COLOR_KEYS:
            sw = getattr(self, "_color_swatches", {}).get(key)
            hv = getattr(self, "_color_hexvars", {}).get(key)
            if sw is not None:
                try:
                    sw.configure(bg=pal.get(key, "#000000"))
                except Exception:
                    pass
            if hv is not None:
                try:
                    hv.set(pal.get(key, "#000000"))
                except Exception:
                    pass

    def _apply_preset_theme(self, key):
        pal = self._app_themes.get(key)
        if not isinstance(pal, dict):
            return
        self._app_theme.set(key)
        self._apply_app_theme_new(pal, persist=True)
        self._color_panel_refresh()

    def _apply_app_theme_new(self, new_pal, persist=True):
        new = self._normalize_palette(new_pal)
        if not new:
            new = self._normalize_palette(self._app_themes.get("pure_black"))
        if not new:
            return
        old = getattr(self, "_active_app_palette", None) or dict(new)
        color_map = {str(old[k]).lower(): new[k] for k in self._COLOR_KEYS}

        def recolor(widget):
            if isinstance(widget, (RoundedButton, SlimScrollbar)):
                try:
                    widget._refresh_theme(color_map, new)
                except Exception:
                    pass
                return
            try:
                keys = set(widget.keys())
            except Exception:
                keys = set()
            updates = {}
            for option in ("background", "foreground", "activebackground",
                           "activeforeground", "selectcolor", "insertbackground",
                           "highlightbackground", "highlightcolor", "troughcolor"):
                if option not in keys:
                    continue
                try:
                    current = str(widget.cget(option)).lower()
                except Exception:
                    continue
                if current in color_map:
                    updates[option] = color_map[current]
            if updates:
                try:
                    widget.configure(**updates)
                except Exception:
                    pass
            try:
                children = widget.winfo_children()
            except Exception:
                children = ()
            for child in children:
                recolor(child)

        recolor(self)
        globals().update({k: new[k] for k in self._COLOR_KEYS})

        self._active_app_palette = dict(new)
        self.configure(bg=new["BG"])
        try:
            for _i in range(len(getattr(self, "_term_cards", []) or [])):
                for _side in ("a", "q"):
                    self._term_rail_draw(_i, _side)
        except Exception:
            pass
        if persist:
            try:
                self._save_config()
            except Exception:
                pass

    # ── 终端状态灯（圆灯）：""无 / ongoing 绿红闪烁 / done 绿 / issue 红 ──

    _TERM_LIGHT_GREEN = "#2ecc71"
    _TERM_LIGHT_RED = "#e74c3c"
    _TERM_LIGHT_OFF = "#4a5066"
    _TERM_LIGHT_ORDER = ["", "ongoing", "done", "issue"]
    # 完成后外圈跑马灯绿色边框（track=底轨暗绿，run=绕圈亮绿）
    # ── 完成后：黑客帝国数字代码雨（整窗黑底绿码翻动）──
    #   done 状态时在卡片最上层覆盖 Canvas：黑底 + 多列绿色字符自上而下掉落，
    #   头部亮白绿、尾部渐暗、字符不断随机翻动；点击覆盖层关闭并聚焦终端。
    _TERM_MATRIX_MS = 50          # 约 20fps
    _TERM_MATRIX_IDLE_MS = 120
    _TERM_MATRIX_BG = "#000000"
    _TERM_MATRIX_HEAD = "#d9ffe4"
    _TERM_MATRIX_C1 = "#00ff66"
    _TERM_MATRIX_C2 = "#00c853"
    _TERM_MATRIX_C3 = "#0a6b2d"
    _TERM_MATRIX_GLYPHS = ("ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉ"
                           "ﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789")

    def _term_matrix_font(self):
        if getattr(self, "_term_matrix_font_obj", None) is not None:
            return self._term_matrix_font_obj
        import tkinter.font as tkfont
        try:
            fams = set(tkfont.families())
        except Exception:
            fams = set()
        fam = None
        for cand in ("Noto Sans Mono CJK SC", "Noto Sans CJK SC",
                     "DejaVu Sans Mono"):
            if cand in fams:
                fam = cand
                break
        if fam is None:
            try:
                fam = tkfont.nametofont("TkFixedFont").actual("family")
            except Exception:
                fam = "TkFixedFont"
        try:
            f = tkfont.Font(family=fam, size=10, weight="bold")
        except Exception:
            f = None
        self._term_matrix_font_obj = f
        return f

    def _term_matrix_schedule(self, delay=None):
        try:
            if getattr(self, "_term_matrix_job", None):
                try:
                    self.after_cancel(self._term_matrix_job)
                except Exception:
                    pass
            self._term_matrix_job = self.after(
                self._TERM_MATRIX_MS if delay is None else delay,
                self._term_matrix_tick)
        except Exception:
            self._term_matrix_job = None

    def _term_matrix_kick(self):
        """状态切到 done 时立即唤醒数字雨循环，避免等待空闲轮询间隔。"""
        try:
            if getattr(self, "_term_matrix_job", None):
                try:
                    self.after_cancel(self._term_matrix_job)
                except Exception:
                    pass
            self._term_matrix_job = self.after(0, self._term_matrix_tick)
        except Exception:
            pass

    def _term_matrix_init_cols(self, idx, w, h):
        cards = getattr(self, "_term_cards", None) or []
        if idx < 0 or idx >= len(cards):
            return
        t = cards[idx]
        font = self._term_matrix_font()
        try:
            cw = max(10, int(font.measure("0") * 1.55)) if font else 12
            ch = max(13, int(font.metrics("linespace")) + 1) if font else 16
        except Exception:
            cw, ch = 12, 16
        ncols = max(1, int(w // cw))
        rows = max(2, int(h // ch) + 2)
        glyphs = self._TERM_MATRIX_GLYPHS
        cols = []
        for ci in range(ncols):
            length = random.randint(8, 20)
            cols.append({
                "x": ci * cw + cw * 0.5,
                "y": random.uniform(-rows * 0.9, rows * 0.8),
                "speed": random.uniform(5.0, 14.0),
                "length": length,
                "chars": [random.choice(glyphs) for _ in range(length)],
            })
        t["matrix_cols"] = cols
        t["matrix_geom"] = (w, h, cw, ch, font, rows)

    def _term_matrix_start(self, idx):
        cards = getattr(self, "_term_cards", None) or []
        if idx < 0 or idx >= len(cards):
            return False
        t = cards[idx]
        c = t.get("matrix")
        if c is None:
            return False
        try:
            c.place(x=0, y=0, relwidth=1, relheight=1)
            c.tk.call("raise", c._w)
        except Exception:
            return False
        try:
            c.update_idletasks()
        except Exception:
            pass
        w = max(int(c.winfo_width()), int(t["card"].winfo_width()))
        h = max(int(c.winfo_height()), int(t["card"].winfo_height()))
        if w < 24 or h < 24:
            return False
        t["matrix_active"] = True
        self._term_matrix_init_cols(idx, w, h)
        return True

    def _term_matrix_stop(self, idx):
        cards = getattr(self, "_term_cards", None) or []
        if idx < 0 or idx >= len(cards):
            return
        t = cards[idx]
        t["matrix_active"] = False
        t["matrix_cols"] = None
        t["matrix_geom"] = None
        c = t.get("matrix")
        if c is not None:
            try:
                c.delete("all")
                c.place_forget()
            except Exception:
                pass

    def _term_matrix_dismiss(self, idx):
        """点击数字雨覆盖层：关闭效果并聚焦终端。"""
        cards = getattr(self, "_term_cards", None) or []
        if idx < 0 or idx >= len(cards):
            return
        cards[idx]["matrix_dismissed"] = True
        self._term_matrix_stop(idx)
        try:
            self._term_focus(idx)
        except Exception:
            pass

    def _term_matrix_resize(self, idx, w, h):
        cards = getattr(self, "_term_cards", None) or []
        if idx < 0 or idx >= len(cards):
            return
        t = cards[idx]
        if not t.get("matrix_active"):
            return
        geom = t.get("matrix_geom")
        if geom and abs(geom[0] - w) <= 2 and abs(geom[1] - h) <= 2:
            return
        if w >= 24 and h >= 24:
            self._term_matrix_init_cols(idx, w, h)

    def _term_matrix_draw(self, idx, dt):
        cards = getattr(self, "_term_cards", None) or []
        if idx < 0 or idx >= len(cards):
            return
        t = cards[idx]
        c = t.get("matrix")
        cols = t.get("matrix_cols")
        geom = t.get("matrix_geom")
        if c is None or not cols or not geom:
            return
        w, h, cw, ch, font, rows = geom
        glyphs = self._TERM_MATRIX_GLYPHS
        try:
            c.delete("rain")
            for col in cols:
                col["y"] += col["speed"] * max(0.0, dt)
                if col["y"] - col["length"] > rows:
                    length = random.randint(8, 20)
                    col["y"] = -random.uniform(0.0, 6.0)
                    col["speed"] = random.uniform(5.0, 14.0)
                    col["length"] = length
                    col["chars"] = [random.choice(glyphs) for _ in range(length)]
                chars = col["chars"]
                length = col["length"]
                for _ in range(max(1, length // 8)):
                    chars[random.randrange(length)] = random.choice(glyphs)
                # 头部字符偶尔翻动
                if random.random() < 0.35:
                    chars[0] = random.choice(glyphs)
                head = col["y"]
                x = col["x"]

                def draw_seg(a, b, color):
                    if a >= length:
                        return
                    b = min(b, length - 1)
                    if b < a:
                        return
                    txt = "\n".join(chars[a:b + 1])
                    y = (head - a) * ch
                    c.create_text(x, y, text=txt, fill=color, font=font,
                                  anchor="n", tags="rain")

                draw_seg(0, 0, self._TERM_MATRIX_HEAD)
                draw_seg(1, 3, self._TERM_MATRIX_C1)
                draw_seg(4, 7, self._TERM_MATRIX_C2)
                draw_seg(8, length - 1, self._TERM_MATRIX_C3)
        except Exception:
            pass

    def _term_matrix_tick(self):
        self._term_matrix_job = None
        active = False
        try:
            now = time.time()
            last = float(getattr(self, "_term_matrix_last", now) or now)
            dt = max(0.0, min(0.2, now - last))
            self._term_matrix_last = now
            cards = getattr(self, "_term_cards", None) or []
            states = getattr(self, "_term_light_states", []) or []
            n = min(int(getattr(self, "_term_count", 1)), len(cards))
            for i, t in enumerate(cards):
                st = states[i] if (i < n and i < len(states)) else ""
                if st != "done":
                    if t.get("matrix_dismissed"):
                        t["matrix_dismissed"] = False
                    if t.get("matrix_active"):
                        self._term_matrix_stop(i)
                    continue
                if t.get("matrix_dismissed"):
                    continue
                active = True
                if not t.get("matrix_active"):
                    if not self._term_matrix_start(i):
                        continue
                self._term_matrix_draw(i, dt)
        except Exception:
            pass
        self._term_matrix_schedule(self._TERM_MATRIX_MS if active
                                   else self._TERM_MATRIX_IDLE_MS)

    def _term_light_cycle(self, idx, event=None):
        cur = self._term_light_states[idx] if idx < len(self._term_light_states) else ""
        try:
            nxt = self._TERM_LIGHT_ORDER[
                (self._TERM_LIGHT_ORDER.index(cur) + 1) % len(self._TERM_LIGHT_ORDER)]
        except ValueError:
            nxt = "ongoing"
        self._term_set_light(idx, nxt)

    def _term_set_light(self, idx, state):
        if idx >= len(self._term_light_states):
            self._term_light_states.extend([""] * (idx + 1 - len(self._term_light_states)))
        self._term_light_states[idx] = state
        self._term_refresh_light(idx)
        try:
            self._save_config()
        except Exception:
            pass
        label = {"ongoing": "进行中（绿红闪烁）", "done": "完成（绿）",
                 "issue": "问题（红）", "": "无状态"}.get(state, state)
        self._term_set_status(f"🟢🔴 终端 {idx + 1} 状态灯：{label}")

    def _term_refresh_light(self, idx):
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t or not t.get("light"):
            return
        state = self._term_light_states[idx] if idx < len(self._term_light_states) else ""
        c = t["light"]
        try:
            c.delete("all")
            if state == "ongoing":
                color = (self._TERM_LIGHT_GREEN if getattr(self, "_term_light_phase", False)
                         else self._TERM_LIGHT_RED)
            elif state == "done":
                color = self._TERM_LIGHT_GREEN
            elif state == "issue":
                color = self._TERM_LIGHT_RED
            else:
                color = self._TERM_LIGHT_OFF
            c.create_oval(1, 1, 17, 17, outline=color, width=2)
            c.create_oval(4, 4, 14, 14, fill=color, outline=color)
        except Exception:
            pass
        if (self._term_light_states[idx]
                if idx < len(self._term_light_states) else "") == "done":
            self._term_matrix_kick()
        else:
            self._term_matrix_stop(idx)

    def _term_light_menu(self, idx, event):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="🟢 完成", command=lambda: self._term_set_light(idx, "done"))
        menu.add_command(label="🔴 问题", command=lambda: self._term_set_light(idx, "issue"))
        menu.add_command(label="🟢🔴 进行中（闪烁）",
                         command=lambda: self._term_set_light(idx, "ongoing"))
        menu.add_separator()
        menu.add_command(label="⚪ 无状态", command=lambda: self._term_set_light(idx, ""))
        self._term_freeze_hover_for_menu(menu)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        except Exception:
            self._term_unfreeze_hover_for_menu(menu)

    def _term_light_schedule(self):
        try:
            self._term_light_job = self.after(500, self._term_light_tick)
        except Exception:
            pass

    def _term_light_tick(self):
        self._term_light_job = None
        self._term_light_phase = not getattr(self, "_term_light_phase", False)
        try:
            for i in range(len(getattr(self, "_term_cards", []) or [])):
                self._term_poll_hook_state(i)
                st = self._term_light_states[i] if i < len(self._term_light_states) else ""
                if st == "ongoing":
                    self._term_refresh_light(i)
        except Exception:
            pass
        self._term_light_schedule()

    # ── Claude Code hooks：自动同步终端状态灯 ──
    #   claude 工作(UserPromptSubmit/PreToolUse/PostToolUse) → working（绿红闪）
    #   claude 完成(Stop) → done（绿）
    #   需要用户处理(Notification: permission_prompt/elicitation_dialog / PostToolUseFailure) → blocked（红）
    #   会话退出(SessionEnd) → idle（灭）
    #   启动 claude 时用 --settings 传临时 hooks 文件（不改全局 ~/.claude/settings.json）；
    #   终端环境变量 BJZY_TERM_STATE 指向本终端状态文件，hooks 写入，本程序 500ms 轮询读取。

    def _term_hook_python(self):
        import sys as _sys
        import shutil
        exe = _sys.executable or ""
        base = os.path.basename(exe).lower()
        if exe and base.startswith("python") and not getattr(_sys, "frozen", False):
            return exe
        return shutil.which("python3") or shutil.which("python")

    def _term_state_file(self, idx):
        import tempfile
        d = os.path.join(tempfile.gettempdir(), "bjzy_term_states")
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        return os.path.join(d, f"term_{os.getpid()}_{idx}.state")

    def _term_hook_settings_path(self, idx):
        """生成临时 claude --settings 文件（含状态 hooks），返回路径；失败返回 None。"""
        import json
        import tempfile
        try:
            py = self._term_hook_python()
            if not py:
                return None
            d = os.path.join(tempfile.gettempdir(), "bjzy_term_hooks")
            os.makedirs(d, exist_ok=True)
            script = os.path.join(d, "bjzy_term_state.py")
            old = ""
            try:
                if os.path.isfile(script):
                    with open(script, "r", encoding="utf-8") as f:
                        old = f.read()
            except Exception:
                old = ""
            if old != self._TERM_HOOK_SCRIPT:
                with open(script, "w", encoding="utf-8") as f:
                    f.write(self._TERM_HOOK_SCRIPT)
            cmd_base = '"{}" "{}"'.format(py, script)
            event_map = [("SessionStart", "session"),
                         ("UserPromptSubmit", "working"),
                         ("PreToolUse", "working"),
                         ("PostToolUse", "working"),
                         ("PostToolUseFailure", "blocked"),
                         ("Notification", "notification"),
                         ("Stop", "done"),
                         ("SessionEnd", "idle")]
            hooks = {}
            for ev, arg in event_map:
                hooks[ev] = [{"hooks": [{"type": "command",
                                         "command": f"{cmd_base} {arg}"}]}]
            settings = os.path.join(d, f"settings_{os.getpid()}_{idx}.json")
            with open(settings, "w", encoding="utf-8") as f:
                json.dump({"hooks": hooks}, f, ensure_ascii=False, indent=2)
            return settings
        except Exception as e:
            print("[term] 生成 claude 状态 hook 设置失败:", e)
            return None

    def _term_ensure_hook_script(self):
        import tempfile
        try:
            py = self._term_hook_python()
            if not py:
                return None, None
            d = os.path.join(tempfile.gettempdir(), "bjzy_term_hooks")
            os.makedirs(d, exist_ok=True)
            script = os.path.join(d, "bjzy_term_state.py")
            old = ""
            try:
                if os.path.isfile(script):
                    with open(script, "r", encoding="utf-8") as f:
                        old = f.read()
            except Exception:
                old = ""
            if old != self._TERM_HOOK_SCRIPT:
                with open(script, "w", encoding="utf-8") as f:
                    f.write(self._TERM_HOOK_SCRIPT)
            return py, script
        except Exception:
            return None, None

    def _term_codex_hook_args(self):
        """Codex CLI 的 -c hooks={...} 参数：工作/完成/退出写入同一状态文件。"""
        import json
        try:
            py, script = self._term_ensure_hook_script()
            if not py or not script:
                return []
            cmd = '"{}" "{}"'.format(py, script)
            event_map = [("SessionStart", "session"),
                         ("UserPromptSubmit", "working"),
                         ("PreToolUse", "working"),
                         ("PostToolUse", "working"),
                         ("Stop", "done"),
                         ("SessionEnd", "idle")]
            parts = []
            for ev, arg in event_map:
                c = f"{cmd} {arg}"
                parts.append(f'{ev}=[{{hooks=[{{type="command",command={json.dumps(c)}}}]}}]')
            return ["-c", "hooks={" + ",".join(parts) + "}"]
        except Exception as e:
            print("[term] 生成 codex hooks 参数失败:", e)
            return []

    _TERM_OPENCODE_PLUGIN = r'''import fs from "node:fs"
const statePath = process.env.BJZY_TERM_STATE
let activeSID = ""
function writeState(s) {
  if (!statePath) return
  try {
    const tmp = statePath + ".tmp"
    fs.writeFileSync(tmp, s)
    fs.renameSync(tmp, statePath)
  } catch (e) {}
}
function mine(sid) {
  return !activeSID || !sid || sid === activeSID
}
export const BjzyTermState = async () => {
  return {
    event: async ({ event }) => {
      try {
        const type = (event && event.type) || ""
        const props = (event && event.properties) || {}
        if (!mine(props.sessionID)) return
        if (type === "session.idle") {
          writeState("done")
        } else if (type === "session.status") {
          const st = props.status && props.status.type
          if (st === "busy") writeState("working")
          else if (st === "idle") writeState("done")
        }
      } catch (e) {}
    },
    "chat.message": async (input) => {
      try {
        if (input && input.sessionID) activeSID = input.sessionID
      } catch (e) {}
      writeState("working")
    },
    "tool.execute.before": async (input) => {
      if (mine(input && input.sessionID)) writeState("working")
    },
    "tool.execute.after": async (input) => {
      if (mine(input && input.sessionID)) writeState("working")
    },
  }
}
'''

    def _term_opencode_plugin_path(self):
        import tempfile
        try:
            d = os.path.join(tempfile.gettempdir(), "bjzy_term_hooks")
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, "bjzy_opencode_state.mjs")
            old = ""
            try:
                if os.path.isfile(p):
                    with open(p, "r", encoding="utf-8") as f:
                        old = f.read()
            except Exception:
                old = ""
            if old != self._TERM_OPENCODE_PLUGIN:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(self._TERM_OPENCODE_PLUGIN)
            return p
        except Exception as e:
            print("[term] 生成 opencode 状态插件失败:", e)
            return None

    def _term_poll_hook_state(self, idx):
        """轮询本终端状态文件（AI hooks/plugin 写入）→ 自动更新状态灯。"""
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t:
            return
        sf = t.get("state_file")
        if not sf:
            return
        try:
            with open(sf, "r", encoding="utf-8", errors="ignore") as f:
                st = f.read().strip()
        except Exception:
            return
        if st == t.get("hook_state", ""):
            return
        t["hook_state"] = st
        mapped = {"working": "ongoing", "done": "done",
                  "blocked": "issue", "idle": ""}.get(st)
        if mapped is None:
            return
        if idx >= len(self._term_light_states):
            self._term_light_states.extend([""] * (idx + 1 - len(self._term_light_states)))
        self._term_light_states[idx] = mapped
        self._term_refresh_light(idx)
        try:
            self._save_config()
        except Exception:
            pass
        label = {"ongoing": "进行中（绿红闪烁）", "done": "完成（绿）",
                 "issue": "问题（红）", "": "无状态"}.get(mapped, mapped)
        if st in ("working", "done", "blocked", "idle"):
            who = t.get("mode") or "AI"
            self._term_set_status(f"🟢🔴 终端 {idx + 1} {who}：{label}")

    def _term_agent_icon(self, kind, size=20):
        """缓存并返回 AI 工具图标 PhotoImage（PIL 生成，透明底）。"""
        cache = getattr(self, "_term_agent_icons", None)
        if cache is None:
            cache = self._term_agent_icons = {}
        key = (kind, size)
        if key not in cache:
            try:
                cache[key] = ImageTk.PhotoImage(_make_agent_icon(kind, size))
            except Exception:
                cache[key] = None
        return cache[key]

    def _term_agent_button(self, parent, kind, label, command):
        """AI 工具图标按钮（只显示标志，省面积）；悬停状态栏显示名称与命令。"""
        photo = self._term_agent_icon(kind, 20)
        if photo is not None:
            b = tk.Button(parent, image=photo, command=command, bd=0,
                          relief=tk.FLAT, bg=CARD, activebackground=ENTRY,
                          highlightthickness=0, padx=2, pady=0,
                          cursor="hand2", takefocus=0)
            b._keep_img = photo
            b.bind("<Enter>", lambda e, w=b, l=label, k=kind: (
                w.configure(bg=ENTRY),
                self._term_set_status(f"▶ {l}：在当前终端项目路径运行 {k}")))
            b.bind("<Leave>", lambda e, w=b: w.configure(bg=CARD))
        else:
            glyph = {"claude": "✻", "codebuddy": "☺", "codex": "⌬",
                     "opencode": "</>"}.get(kind, "AI")
            color = {"claude": "#d97757", "codebuddy": GREEN,
                     "codex": TEXT, "opencode": "#f59e0b"}.get(kind, TEXT)
            b = RoundedButton(parent, text=glyph, bg=color, relief=tk.FLAT,
                              font=("Microsoft YaHei UI", 8, "bold"),
                              padx=4, pady=1, cursor="hand2", command=command)
            b.bind("<Enter>", lambda e, l=label, k=kind: self._term_set_status(
                f"▶ {l}：在当前终端项目路径运行 {k}"), add="+")
        return b

    def _term_new_card(self, idx):
        card = tk.Frame(self._term_container, bg=CARD,
                        highlightbackground=ENTRY, highlightthickness=1)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(1, weight=1)
        hdr = tk.Frame(card, bg=CARD)
        hdr.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
        # 状态灯（圆灯）：左键循环 无→进行中(绿红闪)→完成(绿)→问题(红)；右键直接选
        light = tk.Canvas(hdr, width=18, height=18, bg=CARD,
                          highlightthickness=0, cursor="hand2")
        light.pack(side=tk.LEFT, padx=(0, 4))
        light.bind("<Button-1>", lambda e, i=idx: self._term_light_cycle(i))
        light.bind("<Button-3>", lambda e, i=idx: self._term_light_menu(i, e))
        name_lbl = tk.Label(hdr, text=f"🖥 终端 {idx + 1}", bg=CARD, fg=TEXT,
                            font=("Microsoft YaHei UI", 9, "bold"),
                            anchor="w", cursor="hand2")
        name_lbl.pack(side=tk.LEFT)
        name_lbl.bind("<Button-3>", lambda e, i=idx: self._term_context_menu(i, e))
        # 路径放在终端标题文字右边（标题行内），不额外占行也不占终端宽度
        path_lbl = tk.Label(hdr, bg=ENTRY, fg=DIM, anchor="w", padx=5, pady=1,
                            font=("Microsoft YaHei UI", 8), cursor="hand2")
        path_lbl.bind("<Double-Button-1>", lambda e, i=idx: self._term_on_path_dblclick(i))
        path_lbl.bind("<Button-3>", lambda e, i=idx: self._term_context_menu(i, e))
        path_lbl.bind("<Enter>", lambda e, i=idx: self._term_show_full_path(i))
        edit_b = tk.Label(hdr, text="✎", bg=CARD, fg=DIM,
                          font=("Microsoft YaHei UI", 9), cursor="hand2")
        edit_b.bind("<Button-1>", lambda e, i=idx: self._term_pick_path(i))
        # 右到左排：OpenCode → Codex → CodeBuddy → Claude → 终端（图标按钮省面积）
        self._term_agent_button(hdr, "opencode", "OpenCode",
                                lambda i=idx: self._term_run_agent(i, "opencode")).pack(
            side=tk.RIGHT, padx=(0, 2))
        self._term_agent_button(hdr, "codex", "Codex",
                                lambda i=idx: self._term_run_agent(i, "codex")).pack(
            side=tk.RIGHT, padx=(0, 2))
        self._term_agent_button(hdr, "codebuddy", "CodeBuddy",
                                lambda i=idx: self._term_run_codebuddy(i)).pack(
            side=tk.RIGHT, padx=(0, 2))
        self._term_agent_button(hdr, "claude", "Claude",
                                lambda i=idx: self._term_run_claude(i)).pack(
            side=tk.RIGHT, padx=(0, 2))
        RoundedButton(hdr, text=">_ 终端", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 8), padx=6, pady=2, cursor="hand2",
                      command=lambda i=idx: self._term_open_shell(i)).pack(
                      side=tk.RIGHT, padx=(0, 4))
        # 右侧按钮先占位，✎ 次之，路径标签最后 pack：窄卡片时优先压缩路径而不是挤掉按钮/✎
        edit_b.pack(side=tk.LEFT, padx=(0, 6))
        path_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 4))

        # 左右标记轨道（左=Claude 回复 / 右=我的提问）+ 内嵌 xterm 宿主 Frame
        body = tk.Frame(card, bg=CARD)
        body.grid(row=1, column=0, sticky="nsew", padx=2, pady=(0, 6))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=0)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=0)
        left_rail = tk.Canvas(body, width=16, bg=CARD, highlightthickness=0,
                              cursor="hand2", takefocus=0)
        left_rail.grid(row=0, column=0, sticky="ns")
        host = tk.Frame(body, bg=CANVAS, height=220)
        host.grid(row=0, column=1, sticky="nsew")
        right_rail = tk.Canvas(body, width=16, bg=CARD, highlightthickness=0,
                               cursor="hand2", takefocus=0)
        right_rail.grid(row=0, column=2, sticky="ns")
        host.bind("<Configure>", lambda e, i=idx: self._term_on_host_resize(i))
        for _side, _rail in (("a", left_rail), ("q", right_rail)):
            _rail.bind("<Configure>",
                       lambda e, i=idx, s=_side: self._term_rail_draw(i, s))
            _rail.bind("<Motion>",
                       lambda e, i=idx, s=_side: self._term_rail_hover(i, s, e))
            _rail.bind("<Leave>",
                       lambda e, i=idx, s=_side: self._term_rail_leave(i, s))
            _rail.bind("<Button-1>",
                       lambda e, i=idx, s=_side: self._term_rail_click(i, s, e))
            _rail.bind("<Button-3>",
                       lambda e, i=idx: self._term_context_menu(i, e))
        matrix = tk.Canvas(card, bg="#000000", highlightthickness=0, bd=0,
                           takefocus=0)
        matrix.bind("<Button-1>", lambda e, i=idx: self._term_matrix_dismiss(i))
        matrix.bind("<Configure>",
                    lambda e, i=idx: self._term_matrix_resize(i, e.width, e.height))
        return {"card": card, "name_label": name_lbl, "path_label": path_lbl,
                "light": light, "matrix": matrix,
                "matrix_active": False, "matrix_dismissed": False,
                "matrix_cols": None, "matrix_geom": None,
                "left_rail": left_rail, "right_rail": right_rail,
                "host": host, "host_hwnd": None, "xid": None, "proc": None,
                "started": False, "mode": "", "cur_path": "", "tmux_sock": "",
                "transcript_key": None, "transcript": "", "turns": [],
                "marker_sig": None, "rail_ys": {}, "rail_hover": None,
                "rail_active": None, "jumping": False}

    # ── 终端左右问答标记轨道（左=Claude 回复，右=我的提问）──
    #   每终端卡片里 xterm 左右各一条窄轨道：刻线按轮次顺序映射到轨道高度上；
    #   鼠标悬停显示该轮预览，点击后通过 tmux 在嵌入式终端里滚动到对应位置
    #   （先 C-Home 到顶，再逐页 PageDown 搜索该轮原文；数据来自 Claude 会话 JSONL）。

    _TERM_MARKER_MS = 1000

    def _term_tmux_conf_path(self, idx, mouse_on=False):
        """写一份专用 tmux 配置（无状态栏/无前缀键/保留滚动历史），返回路径。"""
        import tempfile
        try:
            d = os.path.join(tempfile.gettempdir(), "bjzy_term_hooks")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, f"tmux_{os.getpid()}_{idx}.conf")
            conf = (
                "set -g status off\n"
                "set -g prefix None\n"
                + ("set -g mouse on\n" if mouse_on else "set -g mouse off\n") +
                "set -g escape-time 0\n"
                "set -g history-limit 10000\n"
                "set -g default-terminal \"tmux-256color\"\n"
                "set -g terminal-features \",xterm-256color:RGB\"\n"
                "set -g visual-activity off\n"
                "set -g visual-bell off\n"
                "set -g bell-action none\n"
                "set -g set-clipboard off\n"
                "set -g display-time 0\n"
                "set -g focus-events on\n"
            )
            with open(path, "w", encoding="utf-8") as f:
                f.write(conf)
            return path
        except Exception:
            return ""

    def _term_tmux_kill(self, sock):
        if not sock:
            return
        try:
            subprocess.run(["tmux", "-L", sock, "kill-server"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=2)
        except Exception:
            pass

    def _term_tmux_run(self, sock, *args, timeout=2.5):
        """在指定 tmux socket 上执行一条命令，返回 stdout 文本；失败返回 None。"""
        if not sock:
            return None
        try:
            p = subprocess.run(["tmux", "-L", sock, *args],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               timeout=timeout)
            return p.stdout.decode("utf-8", "replace")
        except Exception:
            return None

    def _term_marker_schedule(self):
        job = getattr(self, "_term_marker_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._term_marker_job = None
        try:
            self._term_marker_job = self.after(self._TERM_MARKER_MS,
                                               self._term_marker_tick)
        except Exception:
            self._term_marker_job = None

    def _term_marker_tick(self):
        self._term_marker_job = None
        try:
            visible = str(self._notebook.select()) == str(self._tab_terminal)
        except Exception:
            visible = False
        if visible and getattr(self, "_term_cards", None):
            n = min(int(getattr(self, "_term_count", 1)), len(self._term_cards))
            for i in range(n):
                try:
                    self._term_marker_refresh(i)
                except Exception:
                    pass
        self._term_marker_schedule()

    def _term_resolve_transcript(self, idx):
        """确定该终端当前对应的会话记录（claude/codebuddy JSONL）：优先 hooks 写下的 transcript_path，回退目录最新文件。"""
        if idx < 0 or idx >= len(self._term_cards):
            return "", ""
        t = self._term_cards[idx]
        mode = t.get("mode") or ""
        path = t.get("cur_path") or ""
        if not path and idx < len(self._term_paths):
            path = self._term_paths[idx].strip()
        sf = t.get("state_file")
        if sf and mode in ("claude", "codebuddy"):
            try:
                with open(sf + ".session", "r", encoding="utf-8") as f:
                    info = json.load(f)
            except Exception:
                info = None
            if isinstance(info, dict):
                tp = info.get("transcript_path") or ""
                if tp and os.path.isfile(tp):
                    return tp, "hook"
                sid = info.get("session_id") or ""
                if sid and path:
                    root = (claude_project_dir_for_path(path)
                            if mode == "claude"
                            else codebuddy_project_dir_for_path(path))
                    cand = os.path.join(root, sid + ".jsonl")
                    if os.path.isfile(cand):
                        return cand, "hook"
        # 普通 shell 终端（未运行 AI 工具）不显示问答标记，避免蹭到同目录别的会话
        if mode not in ("claude", "codebuddy"):
            return "", ""
        if not path or not os.path.isdir(path):
            return "", ""
        started = float(t.get("agent_started_ts")
                        or t.get("claude_started_ts") or 0.0)
        if mode == "codebuddy":
            tp = find_latest_codebuddy_transcript(
                path, min_mtime=(started - 3.0 if started else 0.0))
        else:
            tp = find_latest_claude_transcript(
                path, min_mtime=(started - 3.0 if started else 0.0))
        return tp, ("latest" if tp else "")

    def _term_turns(self, idx, force=False):
        """读取并缓存该终端会话的 turns（按记录文件 mtime/size 判断是否变化）。"""
        if idx < 0 or idx >= len(self._term_cards):
            return []
        t = self._term_cards[idx]
        mode = t.get("mode") or ""
        if mode == "opencode":
            db = opencode_db_path()
            key_parts = []
            for p in (db, db + "-wal"):
                try:
                    st = os.stat(p)
                    key_parts.append((st.st_mtime_ns, st.st_size))
                except Exception:
                    key_parts.append(None)
            key = (db, tuple(key_parts), t.get("agent_started_ts") or 0.0,
                   t.get("cur_path") or "")
            if not force and key == t.get("transcript_key"):
                return t.get("turns") or []
            path = t.get("cur_path") or ""
            if not path and idx < len(self._term_paths):
                path = self._term_paths[idx].strip()
            started = float(t.get("agent_started_ts") or 0.0)
            min_ms = int(started * 1000) - 3000 if started else 0
            turns = parse_opencode_transcript(db, path, min_ms=min_ms)
            t["transcript_key"] = key
            t["transcript"] = db
            t["turns"] = turns
            return turns
        tp, _src = self._term_resolve_transcript(idx)
        if not tp:
            if t.get("turns") or t.get("transcript_key"):
                t["transcript_key"] = None
                t["transcript"] = ""
                t["turns"] = []
            return []
        try:
            st = os.stat(tp)
            key = (tp, st.st_mtime_ns, st.st_size)
        except Exception:
            key = (tp, 0, 0)
        if not force and key == t.get("transcript_key"):
            return t.get("turns") or []
        if mode == "codebuddy":
            turns = parse_codebuddy_transcript(tp)
        else:
            turns = parse_claude_transcript(tp)
        t["transcript_key"] = key
        t["transcript"] = tp
        t["turns"] = turns
        return turns

    def _term_marker_refresh(self, idx, force=False):
        """会话 JSONL 有变化时重画该终端左右轨道上的标记。"""
        t = self._term_cards[idx]
        turns = self._term_turns(idx, force=force)
        last = turns[-1] if turns else None
        sig = (len(turns),
               len(last.get("q") or "") if last else 0,
               len(last.get("a") or "") if last else 0,
               (last.get("q_time") or "") if last else "")
        if force or sig != t.get("marker_sig"):
            t["marker_sig"] = sig
            for side in ("a", "q"):
                self._term_rail_draw(idx, side)

    @staticmethod
    def _term_rail(t, side):
        return t.get("left_rail" if side == "a" else "right_rail")

    @staticmethod
    def _term_rail_ys(rail, n):
        """把 n 条标记按顺序均匀映射到轨道高度上（上下各留一点边距）。"""
        try:
            h = max(1, int(rail.winfo_height()))
        except Exception:
            h = 1
        top, bot = 8.0, max(8.0, h - 8.0)
        if n <= 0:
            return []
        if n == 1:
            return [(top + bot) / 2.0]
        span = bot - top
        return [top + span * i / (n - 1) for i in range(n)]

    def _term_rail_draw(self, idx, side):
        if idx < 0 or idx >= len(self._term_cards):
            return
        t = self._term_cards[idx]
        rail = self._term_rail(t, side)
        if rail is None:
            return
        try:
            rail.delete("all")
            w = max(2, int(rail.winfo_width()))
        except Exception:
            return
        turns = t.get("turns") or []
        ys = self._term_rail_ys(rail, len(turns))
        t.setdefault("rail_ys", {})[side] = ys
        hover = t.get("rail_hover")
        active = t.get("rail_active")
        base = ACCENT if side == "a" else GREEN
        try:
            for i, y in enumerate(ys):
                hot = (hover == (side, i))
                act = (active == (side, i))
                col = TEXT if hot else base
                wd = 4 if hot else (3 if act else 2)
                if side == "a":     # 左侧轨道：刻线靠右（贴近终端）
                    x1 = max(1, 3 if hot else 5)
                    x2 = max(x1 + 2, w - 2)
                else:               # 右侧轨道：刻线靠左
                    x1 = 2
                    x2 = min(w - 1, w - 3 if hot else w - 5)
                    if x2 <= x1:
                        x2 = x1 + 2
                rail.create_line(x1, y, x2, y, fill=col, width=wd,
                                 capstyle=tk.ROUND)
        except Exception:
            pass

    @staticmethod
    def _term_rail_hit(t, side, y):
        ys = (t.get("rail_ys") or {}).get(side) or []
        if not ys:
            return None
        best_i, best_d = None, 1e9
        for i, yy in enumerate(ys):
            d = abs(y - yy)
            if d < best_d:
                best_i, best_d = i, d
        return best_i if best_d <= 6.0 else None

    def _term_rail_hover(self, idx, side, event):
        if idx < 0 or idx >= len(self._term_cards):
            return
        t = self._term_cards[idx]
        hit = self._term_rail_hit(t, side, int(event.y))
        cur = t.get("rail_hover")
        nxt = (side, hit) if hit is not None else None
        if nxt == cur:
            return
        t["rail_hover"] = nxt
        self._term_rail_draw(idx, side)
        if nxt is None:
            self._term_rail_hide_tip()
        else:
            self._term_rail_show_tip(idx, side, hit)

    def _term_rail_leave(self, idx, side):
        if idx < 0 or idx >= len(self._term_cards):
            return
        t = self._term_cards[idx]
        if t.get("rail_hover") is not None:
            t["rail_hover"] = None
            self._term_rail_draw(idx, side)
        self._term_rail_hide_tip()

    def _term_rail_hide_tip(self):
        tip = getattr(self, "_term_marker_tip", None)
        self._term_marker_tip = None
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass

    @staticmethod
    def _term_marker_preview(text, limit=180):
        s = re.sub(r"\s+", " ", (text or "")).strip()
        if len(s) > limit:
            s = s[:limit].rstrip() + "…"
        return s or "（空）"

    @staticmethod
    def _term_agent_label(t):
        return {"claude": "Claude", "codebuddy": "CodeBuddy",
                "opencode": "OpenCode", "codex": "Codex"}.get(
                    (t or {}).get("mode") or "", "AI")

    def _term_rail_show_tip(self, idx, side, ti):
        t = self._term_cards[idx]
        turns = t.get("turns") or []
        if ti < 0 or ti >= len(turns):
            return
        turn = turns[ti]
        if side == "a":
            title = f"🤖 {self._term_agent_label(t)} 回复 · 第 {ti + 1} 轮"
            tm = turn.get("a_time") or ""
            body = self._term_marker_preview(turn.get("a"))
        else:
            title = f"🙋 我的提问 · 第 {ti + 1} 问"
            tm = turn.get("q_time") or ""
            body = self._term_marker_preview(turn.get("q"))
        if tm:
            title += f"  {tm}"
        self._term_rail_hide_tip()
        try:
            palette = {}
            try:
                palette = self._app_themes.get(self._app_theme.get(), {}) or {}
            except Exception:
                palette = {}
            bg = palette.get("PANEL", PANEL)
            fg = palette.get("TEXT", TEXT)
            dim = palette.get("DIM", DIM)
            bd = palette.get("ACCENT", ACCENT)
            tip = tk.Toplevel(self)
            tip.withdraw()
            tip.overrideredirect(True)
            try:
                tip.attributes("-topmost", True)
            except Exception:
                pass
            frm = tk.Frame(tip, bg=bg, highlightbackground=bd,
                           highlightthickness=1)
            frm.pack(fill=tk.BOTH, expand=True)
            tk.Label(frm, text=title, bg=bg, fg=bd, anchor="w",
                     justify=tk.LEFT, font=("Microsoft YaHei UI", 9, "bold")
                     ).pack(fill=tk.X, padx=8, pady=(6, 2))
            tk.Label(frm, text=body, bg=bg, fg=fg, anchor="w",
                     justify=tk.LEFT, wraplength=340,
                     font=("Microsoft YaHei UI", 9)).pack(
                fill=tk.X, padx=8, pady=(0, 2))
            tk.Label(frm, text="点击跳转到终端对应位置", bg=bg, fg=dim,
                     anchor="w", font=("Microsoft YaHei UI", 8)).pack(
                fill=tk.X, padx=8, pady=(0, 5))
            px, py = self.winfo_pointerxy()
            tip.update_idletasks()
            tw = tip.winfo_reqwidth()
            th = tip.winfo_reqheight()
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            x = px + 16
            if x + tw > sw - 4:
                x = max(4, px - tw - 16)
            y = py + 12
            if y + th > sh - 4:
                y = max(4, py - th - 12)
            tip.geometry(f"+{int(x)}+{int(y)}")
            tip.deiconify()
            self._term_marker_tip = tip
        except Exception:
            pass

    def _term_rail_click(self, idx, side, event):
        if idx < 0 or idx >= len(self._term_cards):
            return
        t = self._term_cards[idx]
        hit = self._term_rail_hit(t, side, int(event.y))
        if hit is None:
            return
        self._term_rail_hide_tip()
        t["rail_active"] = (side, hit)
        self._term_rail_draw(idx, side)
        self._term_marker_jump(idx, side, hit)

    @staticmethod
    def _pane_contains(cap_raw, side, sig):
        """在 tmux capture-pane 文本里找目标签名。
        q：优先匹配提示符行（Claude ❯ / codebuddy > / opencode ┃），并把该行及后几行拼起来
           以兼容多行提问；找不到再回退整屏归一化子串匹配。"""
        if not cap_raw or not sig:
            return False
        lines = cap_raw.splitlines()
        if side == "q":
            norms = [_qa_match_norm(ln) for ln in lines]
            for i, ln in enumerate(lines):
                if _pane_is_prompt_line(ln):
                    cand = "".join(norms[i:i + 4])
                    if sig in cand:
                        return True
        return sig in _qa_match_norm(cap_raw)

    @staticmethod
    def _pane_match_row(cap_raw, side, sig):
        """返回签名在画面中首次出现的行号（0 起）；找不到返回 -1。"""
        lines = cap_raw.splitlines()
        if side == "q":
            for i, ln in enumerate(lines):
                if _pane_is_prompt_line(ln):
                    cand = "".join(_qa_match_norm(x) for x in lines[i:i + 4])
                    if sig and sig in cand:
                        return i
        acc = []
        total = 0
        for ln in lines:
            l = len(_qa_match_norm(ln))
            acc.append((total, total + l))
            total += l
        full = "".join(_qa_match_norm(ln) for ln in lines)
        pos = full.find(sig)
        if pos < 0:
            return -1
        for i, (lo, hi) in enumerate(acc):
            if lo <= pos < hi or (lo == hi and pos == lo):
                return i
        return -1

    def _term_jump_align(self, sock, side, sig, raw, cap):
        """找到后若签名落在画面偏下位置，再按一次 PageDown 让它靠近顶部，便于阅读。"""
        try:
            row = self._pane_match_row(raw, side, sig)
            if row >= 15 and len(raw.splitlines()) >= 26:
                self._term_tmux_run(sock, "send-keys", "-t", "main", "PageDown")
                time.sleep(0.025)
                nxt = cap() or ""
                if not self._pane_contains(nxt, side, sig):
                    self._term_tmux_run(sock, "send-keys", "-t", "main", "PageUp")
                    time.sleep(0.025)
        except Exception:
            pass
        return True

    def _term_jump_worker(self, sock, side, sig):
        """在 tmux 会话里滚动到签名所在位置。返回 True 表示找到。"""
        def cap():
            return self._term_tmux_run(sock, "capture-pane", "-t", "main", "-p")

        raw = cap()
        if raw is None:
            return False
        if self._pane_contains(raw, side, sig):
            return self._term_jump_align(sock, side, sig, raw, cap)
        # 先滚回顶部，再逐页 PageDown 扫描；画面不再变化说明已到底
        self._term_tmux_run(sock, "send-keys", "-t", "main", "C-Home")
        time.sleep(0.06)
        prev = None
        for _ in range(600):
            raw = cap() or ""
            if self._pane_contains(raw, side, sig):
                return self._term_jump_align(sock, side, sig, raw, cap)
            if prev is not None and raw == prev:
                return False
            prev = raw
            self._term_tmux_run(sock, "send-keys", "-t", "main", "PageDown")
            time.sleep(0.022)
        return False

    def _term_jump_codebuddy(self, sock, side, turn):
        """CodeBuddy 非 alt-screen：在 tmux 历史缓存里找目标行并进入 copy-mode 滚到该行。"""
        raw = self._term_tmux_run(sock, "capture-pane", "-t", "main", "-p", "-S", "-")
        if not raw:
            return False
        lines = raw.splitlines()
        sig = _qa_match_norm(turn.get("q") if side == "q" else turn.get("a"))
        sig = sig[:20 if side == "q" else 14]
        if not sig:
            return False
        idx = -1
        if side == "q":
            for i, ln in enumerate(lines):
                if _pane_is_prompt_line(ln):
                    cand = "".join(_qa_match_norm(x) for x in lines[i:i + 4])
                    if sig in cand:
                        idx = i
                        break
        if idx < 0:
            idx = self._pane_match_row(raw, "a", sig)
        if idx < 0:
            return False
        hist_s = self._term_tmux_run(
            sock, "display-message", "-t", "main", "-p", "#{history_size}")
        try:
            hist = int((hist_s or "0").strip())
        except Exception:
            hist = 0
        scroll = hist - idx
        if scroll < 0:
            scroll = 0
        if scroll > hist:
            scroll = hist
        if scroll > 0:
            self._term_tmux_run(sock, "copy-mode", "-t", "main")
            self._term_tmux_run(sock, "send-keys", "-t", "main", "-X",
                                "goto-line", str(scroll))
        return True

    def _term_marker_jump(self, idx, side, ti):
        """点击标记：后台线程驱动 tmux 把终端滚动到第 ti 轮对应位置。"""
        if idx < 0 or idx >= len(self._term_cards):
            return
        t = self._term_cards[idx]
        sock = t.get("tmux_sock") or ""
        if not sock:
            self._term_set_status(
                "⚠ 该终端未运行在 tmux 会话里（请重新点对应 AI 按钮启动），无法跳转")
            return
        if t.get("jumping"):
            return
        turns = self._term_turns(idx, force=True)
        if ti < 0 or ti >= len(turns):
            return
        self._term_marker_refresh(idx, force=True)
        turn = turns[ti]
        candidates = []
        if side == "q":
            sig = _qa_match_norm(turn.get("q") or "")[:20]
            if sig:
                candidates.append(("q", sig))
        else:
            sig_a = _qa_match_norm(turn.get("a") or "")[:14]
            sig_q = _qa_match_norm(turn.get("q") or "")[:20]
            if len(sig_a) >= 4:
                candidates.append(("a", sig_a))
            if sig_q:
                candidates.append(("q", sig_q))   # 回退：按本轮提问定位
        if not candidates:
            self._term_set_status(f"⚠ 第 {ti + 1} 轮没有可定位的文字")
            return
        label = (f"{self._term_agent_label(t)} 回复"
                 if side == "a" else "我的提问")
        mode = t.get("mode") or ""
        t["jumping"] = True
        self._term_set_status(f"🔎 正在跳转到第 {ti + 1} 轮 · {label}…")

        def work():
            ok = False
            if mode == "codebuddy":
                try:
                    ok = self._term_jump_codebuddy(sock, side, turn)
                    if not ok and side == "a":
                        ok = self._term_jump_codebuddy(sock, "q", turn)
                except Exception:
                    ok = False
            else:
                for c_side, c_sig in candidates:
                    try:
                        if self._term_jump_worker(sock, c_side, c_sig):
                            ok = True
                            break
                    except Exception:
                        break

            def done():
                t["jumping"] = False
                if ok:
                    self._term_set_status(f"✅ 已跳转到第 {ti + 1} 轮 · {label}")
                else:
                    self._term_set_status(
                        f"⚠ 未在终端里找到第 {ti + 1} 轮 · {label}（可能已滚出滚动缓存或仍在输出）")
            try:
                self.after(0, done)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _term_short_path_label(path, max_units=24):
        """路径行只显示最后一级子文件夹名（按显示宽度截断）。
        避免长路径把该终端卡片/列撑宽、导致其他短路径终端被挤小。"""
        if not path:
            return ""
        p = path.rstrip("/\\")
        base = os.path.basename(p.replace("\\", "/")) if p else ""
        if not base:
            base = p or "/"
        out = ""
        units = 0
        for ch in base:
            cu = 2 if ord(ch) > 0x2E7F else 1
            if units + cu > max_units:
                if out:
                    out = out[:-1] + "…"
                else:
                    out = "…"
                break
            out += ch
            units += cu
        return out or base

    def _term_show_full_path(self, idx):
        path = self._term_paths[idx].strip() if idx < len(self._term_paths) else ""
        if path:
            self._term_set_status(f"📁 终端 {idx + 1} 完整路径：{path}")

    def _term_bar_on_resize(self, event=None):
        """顶栏变窄（小屏笔记本）时按可用宽度截断提示文字，
        避免长提示把右侧「数量: 1-12」按钮挤出屏幕。"""
        bar = getattr(self, "_term_bar", None)
        lbl = getattr(self, "_term_hint_lbl", None)
        if not bar or not lbl:
            return
        try:
            w = int(event.width) if event is not None else int(bar.winfo_width())
            if w <= 1:
                return
            others = 0
            for ch in bar.winfo_children():
                if ch is lbl:
                    continue
                try:
                    others += int(ch.winfo_reqwidth())
                except Exception:
                    pass
            # 各子控件 pack 的左右 padx 合计：左 10+12+10，右 2+12*3
            avail = w - others - 70
            import tkinter.font as tkfont
            f = tkfont.Font(font=lbl.cget("font"))
            full = self._TERM_HINT_FULL
            if f.measure(full) <= avail:
                text = full
            elif avail <= f.measure("…"):
                text = ""
            else:
                lo, hi = 0, len(full)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if f.measure(full[:mid].rstrip() + "…") <= avail:
                        lo = mid
                    else:
                        hi = mid - 1
                text = full[:lo].rstrip() + "…" if lo > 0 else ""
            if str(lbl.cget("text")) != text:
                lbl.config(text=text)
        except Exception:
            pass

    def _term_fit_path_label(self, t, path):
        """按卡片实际宽度 + 字体度量截断路径显示文本（带省略号，不依赖硬编码字符宽度）。"""
        try:
            w = int(t["card"].winfo_width())
        except Exception:
            w = 0
        if w < 60:
            return "📁 " + self._term_short_path_label(path, self._TERM_PATH_DISPLAY_MAX)
        try:
            import tkinter.font as tkfont
            f = tkfont.Font(font=t["path_label"].cget("font"))
            name_w = int(t["name_label"].winfo_reqwidth())
            # w - 279 = 路径标签文字区可用宽度（扣除状态灯/名称/✎/四个图标按钮/终端按钮与内边距，实测）
            avail = max(10, w - 279 - max(0, name_w - 49))
            for units in range(self._TERM_PATH_DISPLAY_MAX, 0, -1):
                txt = "📁 " + self._term_short_path_label(path, units)
                if f.measure(txt) <= avail:
                    return txt
            return "📁"
        except Exception:
            return "📁 " + self._term_short_path_label(path, self._TERM_PATH_DISPLAY_MAX)

    def _term_refresh_card(self, idx):
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t:
            return
        name = self._term_names[idx].strip() if idx < len(self._term_names) else ""
        t["name_label"].config(text=("🖥 " + name) if name else f"🖥 终端 {idx + 1}")
        path = self._term_paths[idx].strip() if idx < len(self._term_paths) else ""
        if path:
            t["path_label"].config(text=self._term_fit_path_label(t, path), fg="#4f9cf9")
        else:
            hint = "📁 双击选择路径"
            try:
                w = int(t["card"].winfo_width())
                if w >= 60:
                    import tkinter.font as tkfont
                    f = tkfont.Font(font=t["path_label"].cget("font"))
                    avail = max(10, w - 279 - max(0, t["name_label"].winfo_reqwidth() - 49))
                    if f.measure(hint) > avail:
                        hint = "📁 选择路径"
                    if f.measure(hint) > avail:
                        hint = "📁"
            except Exception:
                pass
            t["path_label"].config(text=hint, fg=DIM)

    def _term_refresh_path_labels(self):
        """卡片尺寸变化后按新的卡片宽度刷新各终端路径截断长度。"""
        cards = getattr(self, "_term_cards", None) or []
        n = min(int(getattr(self, "_term_count", 1)), len(cards))
        for i in range(n):
            try:
                self._term_refresh_card(i)
            except Exception:
                pass

    def _term_layout_for(self, n, w=None, h=None):
        """按终端数量 + 容器尺寸算最优 (cols, rows)：优先多列（少行 → 每个终端更高、显示更多行），
        同时保证单卡宽度 >= _TERM_MIN_CARD_W（标题行/终端可读）且高度 >= _TERM_MIN_CELL_H。
        同一行数下取最少列（单卡最宽、空格最少）。"""
        n = max(1, min(self._TERM_MAX, int(n)))
        if w is None or h is None:
            try:
                w = int(self._term_container.winfo_width())
                h = int(self._term_container.winfo_height())
            except Exception:
                w, h = 0, 0
        if w < 50 or h < 50:
            w, h = self._TERM_FALLBACK_WH
        best = None
        for rows in range(1, n + 1):
            cols = (n + rows - 1) // rows
            if (n + cols - 1) // cols != rows:
                continue  # 该 cols 实际行数更少，已在前面的 rows 检查过
            cell_w = (w - 12 * cols) / cols
            cell_h = (h - 12 * rows) / rows
            if cell_w >= self._TERM_MIN_CARD_W and cell_h >= self._TERM_MIN_CELL_H:
                return cols, rows
            # 都不满足阈值时选最接近可用的方案（缺口越小越好，其次行数越少越好）
            deficit = (max(0.0, self._TERM_MIN_CARD_W - cell_w) / self._TERM_MIN_CARD_W
                       + max(0.0, self._TERM_MIN_CELL_H - cell_h) / self._TERM_MIN_CELL_H)
            score = (deficit, rows)
            if best is None or score < best[0]:
                best = (score, cols, rows)
        return best[1], best[2]

    def _term_on_container_resize(self, event=None):
        """容器尺寸变化 → 防抖后重算行列（窗口拉伸/最大化自动换布局）。"""
        if getattr(self, "_term_relayout_job", None):
            try:
                self.after_cancel(self._term_relayout_job)
            except Exception:
                pass
        self._term_relayout_job = self.after(200, self._term_relayout_if_needed)

    def _term_relayout_if_needed(self):
        self._term_relayout_job = None
        if not getattr(self, "_term_cards", None) or not getattr(self, "_term_container", None):
            return
        n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
        if getattr(self, "_term_zoom_idx", None) is not None:
            # 悬停放大中：保持主从布局（列/行权重自适应容器尺寸），只刷新路径截断
            self._term_refresh_path_labels()
            return
        layout = self._term_layout_for(n)
        if layout != getattr(self, "_term_last_layout", None):
            self._terminal_refresh_ui()
        else:
            self._term_refresh_path_labels()

    def _terminal_refresh_ui(self):
        """按终端数量 + 容器尺寸排卡片网格（优先多列：见 _term_layout_for）。"""
        if not getattr(self, "_term_container", None) or not self._term_cards:
            return
        # 任何常规重排（数量变化/窗口尺寸变化/关闭悬停放大）都退出悬停放大态
        self._term_zoom_idx = None
        self._term_zoom_slots = []
        self._term_reset_hover_tracking()
        self._term_apply_normal_layout()

    def _term_reset_hover_tracking(self):
        self._term_hover_card = None
        self._term_hover_since = 0.0
        self._term_hover_suppress = None
        self._term_hover_leave_since = 0.0

    def _term_apply_normal_layout(self):
        n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
        cols, rows = self._term_layout_for(n)
        self._term_last_layout = (cols, rows)
        for c in range(self._TERM_MAX):
            self._term_container.columnconfigure(c, weight=0, uniform="")
            self._term_container.rowconfigure(c, weight=0, uniform="")
        # uniform：同组列/行强制等宽等高，避免路径标签截断后的请求宽度差异导致列宽不均
        for c in range(cols):
            self._term_container.columnconfigure(c, weight=1, uniform="termcol")
        for r in range(rows):
            self._term_container.rowconfigure(r, weight=1, uniform="termrow")
        last_count = n % cols or cols  # 最后一行终端个数（整除则=cols）
        for i, card in enumerate(self._term_cards):
            if i >= n:
                card["card"].grid_remove()
                continue
            r, c = divmod(i, cols)
            if r == rows - 1 and last_count < cols and cols % last_count == 0:
                span = cols // last_count
                c = c * span
            else:
                span = 1
            card["card"].grid(row=r, column=c, columnspan=span, rowspan=1,
                              sticky="nsew", padx=6, pady=6)
            self._term_refresh_card(i)
            self._term_refresh_light(i)
        for k, b in self._term_count_btns.items():
            try:
                b.config(bg=ACCENT if k == n else ENTRY)
            except Exception:
                pass
        # 布局生效后按实际卡片宽度刷新路径截断（等几何管理器完成重排后再刷新）
        try:
            self.after_idle(self._term_refresh_path_labels)
            self.after(80, self._term_refresh_path_labels)
        except Exception:
            pass

    # ── 悬停放大（主从布局）──
    #   鼠标停在某个终端卡片上达 _TERM_HOVER_DWELL_MS → 该卡片放大到容器左半、全高；
    #   其余终端在右半排成 2 列紧凑网格，悬停右侧任一卡片即与放大窗交换位置；
    #   鼠标离开终端容器（或窗口被其他程序盖住 / 切走页签）→ _TERM_HOVER_LEAVE_MS 后恢复原网格。

    def _term_refresh_zoom_btn(self):
        btn = getattr(self, "_term_zoom_btn", None)
        if not btn:
            return
        try:
            on = bool(getattr(self, "_term_hover_zoom_enabled", True))
            btn.config(bg=ACCENT if on else ENTRY)
        except Exception:
            pass

    def _term_refresh_pin_btn(self):
        btn = getattr(self, "_term_pin_btn", None)
        if not btn:
            return
        try:
            on = bool(getattr(self, "_term_hover_zoom_pinned", False))
            btn.config(bg=ACCENT if on else ENTRY)
        except Exception:
            pass

    def _term_pin_default_idx(self, n):
        """固定放大时若当前没有放大窗，选上次放大过的终端；没有则选第 1 个。"""
        li = getattr(self, "_term_zoom_last_idx", None)
        if isinstance(li, int) and 0 <= li < n:
            return li
        return 0

    def _term_toggle_pin(self):
        self._term_hover_zoom_pinned = not bool(
            getattr(self, "_term_hover_zoom_pinned", False))
        self._term_refresh_pin_btn()
        if self._term_hover_zoom_pinned:
            if not self._term_hover_zoom_enabled:
                self._term_hover_zoom_enabled = True
                self._term_refresh_zoom_btn()
            n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
            if n >= 2 and self._term_zoom_idx is None:
                self._term_hover_leave_since = 0.0
                self._term_enter_hover_zoom(self._term_pin_default_idx(n))
            self._term_set_status(
                "📌 固定放大已开启：始终有一个终端占左半放大，悬停右侧卡片可切换；再点按钮取消固定")
        else:
            self._term_set_status("📌 固定放大已关闭")
        self._save_config()

    def _term_freeze_hover_for_menu(self, menu):
        """菜单弹出期间冻结悬停放大：菜单是独立 X 窗口，XQueryPointer 会把指针
        判成「不在本程序/离开终端区域」，导致放大窗在右键时缩回原网格。"""
        self._term_menu_open = True
        self._term_popup_menu = menu
        def _unfreeze(_e=None):
            self._term_unfreeze_hover_for_menu(menu)
        try:
            menu.bind("<Unmap>", _unfreeze, add="+")
            menu.bind("<Destroy>", _unfreeze, add="+")
        except Exception:
            pass

    def _term_unfreeze_hover_for_menu(self, menu=None):
        cur = getattr(self, "_term_popup_menu", None)
        if menu is None or cur is menu:
            self._term_menu_open = False
            self._term_popup_menu = None

    def _term_toggle_hover_zoom(self):
        self._term_hover_zoom_enabled = not bool(
            getattr(self, "_term_hover_zoom_enabled", True))
        self._term_refresh_zoom_btn()
        if not self._term_hover_zoom_enabled:
            if self._term_hover_zoom_pinned:
                self._term_hover_zoom_pinned = False
                self._term_refresh_pin_btn()
            if self._term_zoom_idx is not None:
                self._term_exit_hover_zoom()
        self._save_config()
        if self._term_hover_zoom_enabled:
            self._term_set_status(
                f"⤢ 悬停放大已开启：鼠标停在终端上 {self._TERM_HOVER_DWELL_MS} ms 放大到左半，"
                "悬停右侧卡片可切换，移出终端区域恢复原网格")
        else:
            self._term_set_status("⤢ 悬停放大已关闭")

    def _term_hover_zoom_schedule(self):
        job = getattr(self, "_term_hover_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._term_hover_job = None
        try:
            self._term_hover_job = self.after(self._TERM_HOVER_POLL_MS,
                                              self._term_hover_zoom_tick)
        except Exception:
            self._term_hover_job = None

    def _term_hover_zoom_tick(self):
        self._term_hover_job = None
        try:
            self._term_hover_zoom_step()
        except Exception:
            pass
        self._term_hover_zoom_schedule()

    def _term_pointer_root_child(self):
        """当前鼠标位置：返回 (root_xid, 指针下顶层窗口 xid, 本程序顶层窗口 xid)。"""
        lib, dpy = self._term_xlib_ensure()
        if not lib or not dpy:
            return 0, 0, 0
        from ctypes import c_ulong, c_int, c_uint, byref
        try:
            root_id = int(lib.XDefaultRootWindow(dpy))
        except Exception:
            return 0, 0, 0
        r = c_ulong(); ch = c_ulong()
        rx = c_int(); ry = c_int(); wx = c_int(); wy = c_int(); mask = c_uint()
        ok = lib.XQueryPointer(dpy, root_id, byref(r), byref(ch),
                               byref(rx), byref(ry), byref(wx), byref(wy), byref(mask))
        if not ok:
            return 0, 0, 0
        return root_id, int(ch.value), int(self._term_app_top_xid(root_id) or 0)

    def _term_app_top_xid(self, root_w):
        """本程序顶层窗口在 root 下的那一层（WM 框架或本窗口本身）。"""
        cached = getattr(self, "_term_app_top_cache", None)
        if cached:
            return cached
        lib, dpy = self._term_xlib_ensure()
        if not lib or not dpy:
            return 0
        from ctypes import c_ulong, c_uint, byref, POINTER
        try:
            cur = int(self.winfo_id())
        except Exception:
            return 0
        for _ in range(64):
            rootq = c_ulong(); parent = c_ulong()
            children = POINTER(c_ulong)(); n = c_uint()
            if not lib.XQueryTree(dpy, cur, byref(rootq), byref(parent),
                                  byref(children), byref(n)):
                return 0
            par = int(parent.value)
            if par == 0 or par == root_w:
                self._term_app_top_cache = cur
                return cur
            cur = par
        return 0

    def _term_pointer_in_app(self):
        """判断鼠标处最上层窗口是否属于本程序（X11 XQueryPointer），
        避免被其他程序窗口盖住时仍误判为「鼠标在终端区域」。"""
        try:
            root_id, child, top = self._term_pointer_root_child()
            if root_id and top:
                return bool(child) and child == top
        except Exception:
            pass
        try:
            return self.focus_displayof() is not None
        except Exception:
            return True

    def _term_container_rect_contains(self, px, py):
        try:
            c = self._term_container
            if not c.winfo_ismapped():
                return False
            x, y = c.winfo_rootx(), c.winfo_rooty()
            w, h = c.winfo_width(), c.winfo_height()
            return x <= px < x + w and y <= py < y + h
        except Exception:
            return False

    def _term_card_at_screen_pos(self, px, py, n=None):
        if n is None:
            n = min(int(getattr(self, "_term_count", 1)), len(self._term_cards))
        cards = getattr(self, "_term_cards", None) or []
        for i in range(min(n, len(cards))):
            card = cards[i].get("card")
            try:
                if not card.winfo_ismapped():
                    continue
                x, y = card.winfo_rootx(), card.winfo_rooty()
                w, h = card.winfo_width(), card.winfo_height()
            except Exception:
                continue
            if x <= px < x + w and y <= py < y + h:
                return i
        return None

    def _term_hover_zoom_active_ok(self):
        n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
        if getattr(self, "_term_hover_zoom_pinned", False):
            # 固定放大：≥2 个终端就保持主从布局（2 个终端时左右各一半）
            if n < 2:
                return False
        elif n < 3 or not getattr(self, "_term_hover_zoom_enabled", True):
            return False
        try:
            return str(self._notebook.select()) == str(self._tab_terminal)
        except Exception:
            return False

    def _term_hover_zoom_step(self):
        if not getattr(self, "_term_cards", None) or not getattr(self, "_term_container", None):
            return
        n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
        if not self._term_hover_zoom_active_ok():
            if self._term_zoom_idx is not None:
                self._term_exit_hover_zoom()
            self._term_reset_hover_tracking()
            return
        if getattr(self, "_term_menu_open", False):
            # 右键菜单弹出期间冻结悬停放大：不切换、不因菜单窗覆盖指针而恢复原网格
            self._term_hover_card = None
            self._term_hover_since = 0.0
            self._term_hover_leave_since = 0.0
            return
        if (getattr(self, "_term_hover_zoom_pinned", False)
                and self._term_zoom_idx is None and n >= 2):
            # 固定模式下始终保证有一个放大窗（启动/改数量后自动补上）
            self._term_enter_hover_zoom(self._term_pin_default_idx(n))
            return
        try:
            px, py = self.winfo_pointerxy()
        except Exception:
            return
        inside = (self._term_container_rect_contains(px, py)
                  and self._term_pointer_in_app())
        now = time.monotonic()
        if not inside:
            self._term_hover_card = None
            self._term_hover_since = 0.0
            if getattr(self, "_term_hover_zoom_pinned", False):
                # 固定放大：鼠标离开终端区域/被盖住也不恢复
                self._term_hover_leave_since = 0.0
                return
            if self._term_zoom_idx is None:
                self._term_hover_suppress = None
                self._term_hover_leave_since = 0.0
                return
            # 放大中：鼠标离开终端区域，宽限 _TERM_HOVER_LEAVE_MS 后恢复原网格
            if not self._term_hover_leave_since:
                self._term_hover_leave_since = now
            elif (now - self._term_hover_leave_since) * 1000.0 >= self._TERM_HOVER_LEAVE_MS:
                self._term_exit_hover_zoom()
            return
        self._term_hover_leave_since = 0.0
        idx = self._term_card_at_screen_pos(px, py, n)
        # 刚切换后指针原地落在换过来的卡片上：须先移开，避免来回抖动切换
        if self._term_hover_suppress is not None:
            if idx == self._term_hover_suppress:
                self._term_hover_since = 0.0
                return
            self._term_hover_suppress = None
        if idx is None:
            self._term_hover_card = None
            self._term_hover_since = 0.0
            return
        if idx != self._term_hover_card:
            self._term_hover_card = idx
            self._term_hover_since = now
            return
        if (now - self._term_hover_since) * 1000.0 < self._TERM_HOVER_DWELL_MS:
            return
        if idx == self._term_zoom_idx:
            return
        self._term_enter_hover_zoom(idx)

    def _term_enter_hover_zoom(self, idx):
        n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
        if idx is None or idx < 0 or idx >= n:
            return
        cur = self._term_zoom_idx
        if cur is None:
            slots = [i for i in range(n) if i != idx]
        else:
            if idx == cur:
                return
            old = list(self._term_zoom_slots or [])
            slots = [cur if x == idx else x for x in old if x != cur]
            if idx not in old:
                slots = [i for i in range(n) if i != idx]
        self._term_zoom_idx = idx
        self._term_zoom_last_idx = idx
        self._term_zoom_slots = slots
        self._term_apply_zoom_layout()
        try:
            self._term_container.update_idletasks()
        except Exception:
            pass
        try:
            px, py = self.winfo_pointerxy()
            under = self._term_card_at_screen_pos(px, py, n)
        except Exception:
            under = None
        self._term_hover_card = under
        self._term_hover_since = 0.0
        self._term_hover_suppress = under if (under is not None and under != idx) else None
        self._term_hover_leave_since = 0.0
        # 放大窗即当前操作对象：程序有焦点时把键盘焦点交给放大窗的 xterm
        try:
            if self.focus_displayof() is not None:
                self._term_focus(idx)
        except Exception:
            pass

    def _term_exit_hover_zoom(self):
        if self._term_zoom_idx is None:
            self._term_reset_hover_tracking()
            return
        self._term_zoom_idx = None
        self._term_zoom_slots = []
        self._term_reset_hover_tracking()
        self._terminal_refresh_ui()

    def _term_apply_zoom_layout(self):
        if not getattr(self, "_term_container", None) or not self._term_cards:
            return
        n = max(1, min(self._TERM_MAX, int(getattr(self, "_term_count", 1))))
        zi = self._term_zoom_idx
        if zi is None or zi < 0 or zi >= n:
            self._term_zoom_idx = None
            self._term_zoom_slots = []
            self._term_apply_normal_layout()
            return
        # 兜底整理右侧槽位：恰好包含除放大窗外的所有终端
        slots = []
        for i in (self._term_zoom_slots or []):
            if isinstance(i, int) and 0 <= i < n and i != zi and i not in slots:
                slots.append(i)
        for i in range(n):
            if i != zi and i not in slots:
                slots.append(i)
        self._term_zoom_slots = slots
        right_n = len(slots)
        right_cols = 2 if right_n >= 2 else 1
        right_rows = max(1, (right_n + right_cols - 1) // right_cols)
        for c in range(self._TERM_MAX):
            self._term_container.columnconfigure(c, weight=0, uniform="")
        for r in range(self._TERM_MAX):
            self._term_container.rowconfigure(r, weight=0, uniform="")
        if right_cols == 2:
            # 左半（权重 2）+ 右半两列（权重 1）同组 uniform → 精确 50% / 25% / 25%
            self._term_container.columnconfigure(0, weight=2, uniform="zoomcol")
            self._term_container.columnconfigure(1, weight=1, uniform="zoomcol")
            self._term_container.columnconfigure(2, weight=1, uniform="zoomcol")
        else:
            self._term_container.columnconfigure(0, weight=1, uniform="zoomcol")
            self._term_container.columnconfigure(1, weight=1, uniform="zoomcol")
        for r in range(right_rows):
            self._term_container.rowconfigure(r, weight=1, uniform="zoomrow")
        last_single = (right_cols == 2 and right_n % 2 == 1)
        for i, card in enumerate(self._term_cards):
            if i >= n:
                card["card"].grid_remove()
        zcard = self._term_cards[zi]["card"]
        zcard.grid(row=0, column=0, rowspan=right_rows, columnspan=1,
                   sticky="nsew", padx=6, pady=6)
        for s, ci in enumerate(slots):
            ccard = self._term_cards[ci]["card"]
            r = s // right_cols
            c = 1 + (s % right_cols)
            span = 2 if (last_single and s == right_n - 1) else 1
            ccard.grid(row=r, column=c, columnspan=span, rowspan=1,
                       sticky="nsew", padx=6, pady=6)
        for i in range(n):
            self._term_refresh_card(i)
            self._term_refresh_light(i)
        for k, b in self._term_count_btns.items():
            try:
                b.config(bg=ACCENT if k == n else ENTRY)
            except Exception:
                pass
        try:
            self.after_idle(self._term_refresh_path_labels)
            self.after(80, self._term_refresh_path_labels)
        except Exception:
            pass

    def _term_set_status(self, text):
        try:
            if self._term_status_var is not None:
                self._term_status_var.set(text)
        except Exception:
            pass

    def _term_set_count(self, n):
        try:
            n = max(1, min(self._TERM_MAX, int(n)))
        except (TypeError, ValueError):
            return
        if n == self._term_count:
            return
        self._term_count = n
        self._terminal_refresh_ui()
        self._save_config()
        self.after(150, self._term_start_visible)

    def _term_pick_path(self, idx):
        old = self._term_paths[idx] if idx < len(self._term_paths) else ""
        init = old if (old and os.path.isdir(old)) else os.path.expanduser("~")
        path = filedialog.askdirectory(
            parent=self, title=f"终端 {idx + 1} 子项目路径",
            initialdir=init, mustexist=True)
        if not path:
            return
        path = os.path.normpath(path)
        if idx >= len(self._term_paths):
            self._term_paths.extend([""] * (idx + 1 - len(self._term_paths)))
        self._term_paths[idx] = path
        self._term_refresh_card(idx)
        self._save_config()
        self._term_set_status(f"📁 终端 {idx + 1} 子项目路径已保存：{path}")

    def _term_clear_path(self, idx):
        if idx >= len(self._term_paths):
            return
        self._term_paths[idx] = ""
        self._term_refresh_card(idx)
        self._save_config()
        self._term_set_status(f"已清除终端 {idx + 1} 的子项目路径")

    def _term_rename(self, idx):
        old = self._term_names[idx] if idx < len(self._term_names) else ""
        new = simpledialog.askstring(
            f"终端 {idx + 1} 名称",
            "给这个终端起个名字（如 电源项目、笔记库），留空恢复默认：",
            initialvalue=old, parent=self)
        if new is None:
            return
        if idx >= len(self._term_names):
            self._term_names.extend([""] * (idx + 1 - len(self._term_names)))
        self._term_names[idx] = new.strip()
        self._term_refresh_card(idx)
        self._save_config()

    def _term_context_menu(self, idx, event=None, x_root=None, y_root=None):
        """终端右键菜单：只显示常用语（点击发送）+ 添加/管理入口。
        终端标题、路径、左右标记轨道、以及 xterm 终端文字区域内右键都弹这个菜单。"""
        if idx < 0 or idx >= len(self._term_cards):
            return
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="📋 粘贴",
                         command=lambda i=idx: self._term_paste_clipboard(i))
        menu.add_separator()
        phrases = getattr(self, "_term_quick_phrases", [])
        if not phrases:
            menu.add_command(label="（还没有常用语）", state="disabled")
        else:
            for i, p in enumerate(phrases):
                menu.add_command(
                    label=self._term_quick_label(p),
                    command=lambda i=i: self._term_quick_send(idx, i))
        menu.add_separator()
        menu.add_command(label="＋ 添加常用语…",
                         command=lambda: self._term_quick_add_edit(None))
        menu.add_command(label="✎ 管理常用语…", command=self._term_quick_manage)
        if x_root is None or y_root is None:
            if event is not None:
                x_root, y_root = event.x_root, event.y_root
            else:
                x_root, y_root = self.winfo_pointerx(), self.winfo_pointery()
        # X11 下 tk_popup 是异步的（内部 grab -global 后立即返回），
        # 不能紧接着 grab_release，否则菜单失去关闭用的抓取、点别处不会消失
        self._term_freeze_hover_for_menu(menu)
        try:
            menu.tk_popup(int(x_root), int(y_root))
        except Exception:
            self._term_unfreeze_hover_for_menu(menu)

    def _term_on_path_dblclick(self, idx):
        """双击路径：空 → 选择目录；已设置 → 在该内嵌终端 cd 到该目录并运行 claude。"""
        path = self._term_paths[idx].strip() if idx < len(self._term_paths) else ""
        if not path:
            self._term_pick_path(idx)
            return
        if not os.path.isdir(path):
            messagebox.showwarning(
                f"终端 {idx + 1} 子项目路径",
                f"路径不存在：\n{path}\n\n请点 ✎ 重新选择。", parent=self)
            return
        self._term_run_claude(idx)

    def _term_get_path_or_warn(self, idx, allow_home=False):
        path = self._term_paths[idx].strip() if idx < len(self._term_paths) else ""
        if not path:
            if allow_home:
                return os.path.expanduser("~")
            self._term_pick_path(idx)
            return None
        if not os.path.isdir(path):
            messagebox.showwarning(
                f"终端 {idx + 1} 子项目路径",
                f"路径不存在：\n{path}\n\n请点 ✎ 重新选择。", parent=self)
            return None
        return path

    def _term_run_claude(self, idx):
        path = self._term_get_path_or_warn(idx)
        if path:
            self._term_start(idx, with_claude=True, path=path)

    def _term_run_agent(self, idx, agent):
        """通用 AI 工具按钮：在当前终端项目路径运行 claude/codebuddy/codex/opencode。"""
        path = self._term_get_path_or_warn(idx)
        if not path:
            return
        if agent == "claude":
            self._term_start(idx, with_claude=True, path=path)
        elif agent == "codebuddy":
            self._term_start(idx, with_codebuddy=True, path=path)
        else:
            self._term_start(idx, with_agent=agent, path=path)

    def _term_run_codebuddy(self, idx):
        """点 codebuddy 标志：在终端 idx 的当前项目路径直接运行 codebuddy（WorkBuddy CLI）。"""
        self._term_run_agent(idx, "codebuddy")

    def _term_open_shell(self, idx):
        path = self._term_get_path_or_warn(idx, allow_home=True)
        if path:
            self._term_start(idx, with_claude=False, path=path)

    # ── 每终端「💬 常用语」：点击常用语自动输入到该终端并回车发送 ──

    @staticmethod
    def _term_quick_label(text, limit=24):
        s = (text or "").replace("\r", "").replace("\n", " ⏎ ")
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) > limit:
            s = s[:limit].rstrip() + "…"
        return s or "（空）"

    def _term_paste_clipboard(self, idx):
        """把系统剪贴板文本粘贴进该终端输入框（不走回车，括号粘贴由 tmux -p 处理）。"""
        try:
            text = self.clipboard_get()
        except Exception:
            text = ""
        if not text:
            self._term_set_status("⚠ 剪贴板为空，无法粘贴")
            return
        t = self._term_cards[idx] if 0 <= idx < len(self._term_cards) else None
        sock = (t or {}).get("tmux_sock") or ""
        if not t or not sock:
            self._term_set_status(
                "⚠ 该终端未运行在 tmux 会话里，无法粘贴")
            return
        try:
            r = subprocess.run(
                ["tmux", "-L", sock, "load-buffer", "-b", "bjzy_paste", "-"],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            if r.returncode != 0:
                raise RuntimeError("load-buffer 失败")
            r = subprocess.run(
                ["tmux", "-L", sock, "paste-buffer", "-p", "-d",
                 "-b", "bjzy_paste", "-t", "main"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            if r.returncode != 0:
                raise RuntimeError("paste-buffer 失败")
        except Exception as e:
            self._term_set_status(f"⚠ 粘贴失败：{e}")
            return
        try:
            self._term_focus(idx)
        except Exception:
            pass
        self._term_set_status(f"📋 已粘贴 {len(text)} 个字符")

    def _term_quick_send(self, idx, pi):
        """把第 pi 条常用语粘贴进该终端输入框并回车发送给 claude。"""
        phrases = getattr(self, "_term_quick_phrases", [])
        if pi < 0 or pi >= len(phrases):
            return
        text = phrases[pi]
        t = self._term_cards[idx] if 0 <= idx < len(self._term_cards) else None
        sock = (t or {}).get("tmux_sock") or ""
        if not t or not sock:
            self._term_set_status(
                "⚠ 该终端未运行在 tmux 会话里（请重新点 🤖 claude 启动），无法发送常用语")
            return
        # load-buffer 走 stdin（中文/引号/换行不经命令行转义）；paste-buffer -p 括号粘贴进输入框；再回车发送
        try:
            r = subprocess.run(
                ["tmux", "-L", sock, "load-buffer", "-b", "bjzy_quick", "-"],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            if r.returncode != 0:
                raise RuntimeError("load-buffer 失败")
            r = subprocess.run(
                ["tmux", "-L", sock, "paste-buffer", "-p", "-d",
                 "-b", "bjzy_quick", "-t", "main"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            if r.returncode != 0:
                raise RuntimeError("paste-buffer 失败")
            time.sleep(0.12)   # 等 claude 处理完粘贴再回车，避免文字还没进输入框
            r = subprocess.run(
                ["tmux", "-L", sock, "send-keys", "-t", "main", "Enter"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            if r.returncode != 0:
                raise RuntimeError("send-keys 失败")
        except Exception as e:
            self._term_set_status(f"⚠ 发送常用语失败：{e}")
            return
        try:
            self._term_focus(idx)
        except Exception:
            pass
        self._term_set_status(
            f"💬 已发送常用语：{self._term_quick_label(text, 40)}")

    def _term_quick_add_edit(self, edit_index, parent=None):
        """新增/编辑一条常用语（多行文本框，Ctrl+Enter 或点保存）。"""
        is_edit = edit_index is not None
        phrases = getattr(self, "_term_quick_phrases", None)
        if not isinstance(phrases, list):
            phrases = []
            self._term_quick_phrases = phrases
        init = phrases[edit_index] if (is_edit and 0 <= edit_index < len(phrases)) else ""
        win = tk.Toplevel(self)
        win.title("编辑常用语" if is_edit else "添加常用语")
        win.configure(bg=BG)
        win.transient(parent or self)
        win.bind("<Escape>", lambda e: win.destroy())
        tk.Label(win, text="常用语内容（点击后自动输入到终端并回车发送给 Claude）：",
                 bg=BG, fg=TEXT, font=("Microsoft YaHei UI", 9)).pack(
            anchor="w", padx=12, pady=(10, 4))
        txt = tk.Text(win, width=52, height=5, bg=ENTRY, fg=TEXT,
                      insertbackground=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 10), wrap=tk.WORD)
        txt.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))
        if init:
            txt.insert("1.0", init)

        def save(_e=None):
            val = txt.get("1.0", "end").strip()
            if not val:
                messagebox.showwarning("常用语", "内容不能为空", parent=win)
                return
            if is_edit:
                if 0 <= edit_index < len(phrases):
                    phrases[edit_index] = val
            else:
                phrases.append(val)
            self._term_quick_phrases = phrases
            self._save_config()
            self._term_set_status(
                f"💬 常用语已保存：{self._term_quick_label(val, 40)}")
            win.destroy()

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill=tk.X, padx=12, pady=(0, 10))
        RoundedButton(btns, text="保存", bg=ACCENT, fg="white", relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 9), padx=12, pady=3,
                      cursor="hand2", command=save).pack(side=tk.RIGHT)
        RoundedButton(btns, text="取消", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 9), padx=12, pady=3,
                      cursor="hand2", command=win.destroy).pack(
            side=tk.RIGHT, padx=(0, 6))
        txt.bind("<Control-Return>", save)
        try:
            txt.focus_set()
        except Exception:
            pass
        try:
            win.update_idletasks()
            x = self.winfo_rootx() + (self.winfo_width() - win.winfo_width()) // 2
            y = self.winfo_rooty() + (self.winfo_height() - win.winfo_height()) // 2
            win.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass
        return win

    def _term_quick_manage(self):
        """管理常用语：添加/编辑/删除/上移/下移。"""
        if not isinstance(getattr(self, "_term_quick_phrases", None), list):
            self._term_quick_phrases = []
        phrases = self._term_quick_phrases
        win = tk.Toplevel(self)
        win.title("管理常用语")
        win.configure(bg=BG)
        win.transient(self)
        win.geometry("480x340")
        win.bind("<Escape>", lambda e: win.destroy())
        tk.Label(win, text="常用语在各终端「💬 常用语」按钮菜单里直接点击发送；双击条目可编辑",
                 bg=BG, fg=DIM, font=("Microsoft YaHei UI", 8)).pack(
            anchor="w", padx=10, pady=(8, 4))
        body = tk.Frame(win, bg=BG)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        lb = tk.Listbox(body, bg=ENTRY, fg=TEXT, selectbackground=ACCENT,
                        selectforeground="white", relief=tk.FLAT,
                        font=("Microsoft YaHei UI", 9), activestyle="none",
                        exportselection=False)
        vsb = SlimScrollbar(body, orient=tk.VERTICAL, command=lb.yview)
        lb.configure(yscrollcommand=vsb.set)
        lb.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        btn_col = tk.Frame(body, bg=BG)
        btn_col.grid(row=0, column=2, sticky="ns", padx=(8, 0))

        def refresh(select=None):
            lb.delete(0, tk.END)
            for p in phrases:
                lb.insert(tk.END, self._term_quick_label(p, 44))
            if select is not None and 0 <= select < lb.size():
                lb.selection_set(select)
                lb.activate(select)

        def sel_index():
            s = lb.curselection()
            return s[0] if s else None

        def add():
            dlg = self._term_quick_add_edit(None, parent=win)
            try:
                win.wait_window(dlg)
            except Exception:
                pass
            refresh(len(phrases) - 1 if phrases else None)

        def edit():
            i = sel_index()
            if i is None:
                return
            dlg = self._term_quick_add_edit(i, parent=win)
            try:
                win.wait_window(dlg)
            except Exception:
                pass
            refresh(i)

        def delete():
            i = sel_index()
            if i is None:
                return
            del phrases[i]
            self._save_config()
            refresh(min(i, len(phrases) - 1) if phrases else None)

        def move(delta):
            i = sel_index()
            if i is None:
                return
            j = i + delta
            if j < 0 or j >= len(phrases):
                return
            phrases[i], phrases[j] = phrases[j], phrases[i]
            self._save_config()
            refresh(j)

        lb.bind("<Double-Button-1>", lambda e: edit())
        btn_specs = [
            ("＋ 添加", add), ("✎ 编辑", edit), ("🗑 删除", delete),
            ("↑ 上移", lambda: move(-1)), ("↓ 下移", lambda: move(1)),
        ]
        for label, cmd in btn_specs:
            RoundedButton(btn_col, text=label, bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                          font=("Microsoft YaHei UI", 9), padx=8, pady=3,
                          cursor="hand2", command=cmd).pack(fill=tk.X, pady=2)
        RoundedButton(btn_col, text="关闭", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 9), padx=8, pady=3,
                      cursor="hand2", command=win.destroy).pack(
            fill=tk.X, pady=(12, 2))
        refresh()
        return win

    # ── X11 嵌入（xterm -into 宿主 Frame 的 XID；ctypes 调 libX11）──

    def _term_xlib_ensure(self):
        if getattr(self, "_term_x11", None) is not None and getattr(self, "_term_dpy", None):
            return self._term_x11, self._term_dpy
        try:
            import ctypes
            from ctypes import c_void_p, c_ulong, c_uint, c_int, c_char_p, POINTER
            lib = ctypes.CDLL("libX11.so.6")
            lib.XOpenDisplay.argtypes = [c_char_p]
            lib.XOpenDisplay.restype = c_void_p
            dpy = lib.XOpenDisplay(None)
            if not dpy:
                return None, None
            lib.XQueryTree.argtypes = [c_void_p, c_ulong, POINTER(c_ulong),
                                       POINTER(c_ulong), POINTER(POINTER(c_ulong)),
                                       POINTER(c_uint)]
            lib.XQueryTree.restype = ctypes.c_int
            lib.XMoveResizeWindow.argtypes = [c_void_p, c_ulong, c_int, c_int, c_uint, c_uint]
            lib.XMoveResizeWindow.restype = ctypes.c_int
            lib.XQueryPointer.argtypes = [
                c_void_p, c_ulong, POINTER(c_ulong), POINTER(c_ulong),
                POINTER(c_int), POINTER(c_int), POINTER(c_int), POINTER(c_int),
                POINTER(c_uint)]
            lib.XQueryPointer.restype = ctypes.c_int
            lib.XDefaultRootWindow.argtypes = [c_void_p]
            lib.XDefaultRootWindow.restype = c_ulong
            lib.XSetInputFocus.argtypes = [c_void_p, c_ulong, c_int, c_ulong]
            lib.XSetInputFocus.restype = ctypes.c_int
            lib.XGetInputFocus.argtypes = [c_void_p, POINTER(c_ulong), POINTER(c_int)]
            lib.XGetInputFocus.restype = ctypes.c_int
            lib.XSync.argtypes = [c_void_p, c_int]
            lib.XSync.restype = ctypes.c_int
            lib.XPending.argtypes = [c_void_p]
            lib.XPending.restype = c_int
            lib.XNextEvent.argtypes = [c_void_p, c_void_p]
            lib.XNextEvent.restype = c_int
            lib.XGrabButton.argtypes = [c_void_p, c_uint, c_uint, c_ulong,
                                        c_int, c_uint, c_int, c_int, c_ulong, c_ulong]
            lib.XGrabButton.restype = c_int
            lib.XUngrabButton.argtypes = [c_void_p, c_uint, c_uint, c_ulong]
            lib.XUngrabButton.restype = c_int
            self._term_x11 = lib
            self._term_dpy = dpy
            return lib, dpy
        except Exception as e:
            print("[term] X11 初始化失败:", e)
            return None, None

    def _term_find_child_xid(self, host_hwnd):
        lib, dpy = self._term_xlib_ensure()
        if not lib or not host_hwnd:
            return None
        try:
            from ctypes import c_ulong, c_uint, POINTER, byref
            root = c_ulong()
            parent = c_ulong()
            children = POINTER(c_ulong)()
            n = c_uint()
            ok = lib.XQueryTree(dpy, int(host_hwnd), byref(root),
                                byref(parent), byref(children), byref(n))
            if not ok or n.value == 0:
                return None
            return int(children[0])
        except Exception:
            return None

    def _term_fit(self, idx):
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t or not t.get("xid"):
            return
        lib, dpy = self._term_xlib_ensure()
        if not lib:
            return
        try:
            w = max(10, int(t["host"].winfo_width()))
            h = max(10, int(t["host"].winfo_height()))
            lib.XMoveResizeWindow(dpy, int(t["xid"]), 0, 0, w, h)
            lib.XSync(dpy, 0)
        except Exception:
            pass

    def _term_focus(self, idx):
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t or not t.get("xid"):
            return
        lib, dpy = self._term_xlib_ensure()
        if not lib:
            return
        try:
            lib.XSetInputFocus(dpy, int(t["xid"]), 2, 0)  # RevertToParent, CurrentTime
            lib.XSync(dpy, 0)
        except Exception:
            pass

    def _term_x_focus_window(self):
        lib, dpy = self._term_xlib_ensure()
        if not lib:
            return 0
        try:
            from ctypes import c_ulong, c_int, byref
            fx = c_ulong()
            rev = c_int()
            lib.XGetInputFocus(dpy, byref(fx), byref(rev))
            return int(fx.value)
        except Exception:
            return 0

    def _term_on_host_resize(self, idx):
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if t and t.get("xid"):
            self._term_fit(idx)

    # ── xterm 区域内右键菜单：XGrabButton 抓取 Button3，轮询事件→弹 Tk 菜单 ──

    def _term_grab_right_click(self, xid):
        lib, dpy = self._term_xlib_ensure()
        if not lib or not dpy or not xid:
            return
        try:
            # 被动抓取 Button3（AnyModifier）：事件投递到本进程的 X 连接队列，不再给 xterm
            lib.XGrabButton(dpy, 3, 0x8000, int(xid), 0, 4 | 8, 1, 1, 0, 0)
            lib.XSync(dpy, 0)
        except Exception:
            pass

    def _term_ungrab_right_click(self, xid):
        lib, dpy = self._term_xlib_ensure()
        if not lib or not dpy or not xid:
            return
        try:
            lib.XUngrabButton(dpy, 3, 0x8000, int(xid))
            lib.XSync(dpy, 0)
        except Exception:
            pass

    def _term_click_poll_schedule(self):
        job = getattr(self, "_term_click_poll_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._term_click_poll_job = None
        try:
            self._term_click_poll_job = self.after(40, self._term_click_poll_tick)
        except Exception:
            self._term_click_poll_job = None

    def _term_click_poll_tick(self):
        self._term_click_poll_job = None
        try:
            if str(self._notebook.select()) == str(self._tab_terminal):
                self._term_x11_poll_clicks()
        except Exception:
            pass
        self._term_click_poll_schedule()

    def _term_x11_poll_clicks(self):
        lib, dpy = self._term_xlib_ensure()
        if not lib or not dpy:
            return
        try:
            from ctypes import byref, c_long, cast, POINTER
            buf = (c_long * 24)()   # XEvent = 192 字节 union
            while lib.XPending(dpy) > 0:
                lib.XNextEvent(dpy, byref(buf))
                ev = cast(buf, POINTER(_XButtonEvent)).contents
                etype = int(ev.type)
                if int(ev.button) != 3:
                    continue
                wid = int(ev.window)
                if etype == 4:          # ButtonPress：记录，抬起后再弹菜单（避免抢 Tk 的抓取）
                    self._term_x11_pressed = wid
                elif etype == 5:        # ButtonRelease
                    if getattr(self, "_term_x11_pressed", None) != wid:
                        continue
                    self._term_x11_pressed = None
                    for i, t in enumerate(getattr(self, "_term_cards", []) or []):
                        if t.get("xid") and int(t["xid"]) == wid:
                            self._term_context_menu(
                                i, x_root=int(ev.x_root), y_root=int(ev.y_root))
                            break
        except Exception:
            pass

    def _term_stop(self, idx):
        """停止指定终端的内嵌 xterm 进程（含其 shell/claude 子进程）。"""
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t:
            return
        proc = t.get("proc")
        old_xid = t.get("xid")
        if old_xid:
            self._term_ungrab_right_click(old_xid)
        t["xid"] = None
        t["proc"] = None
        t["started"] = False
        t["mode"] = ""
        sock = t.get("tmux_sock") or ""
        t["tmux_sock"] = ""
        if sock:
            self._term_tmux_kill(sock)
        t["transcript_key"] = None
        t["transcript"] = ""
        t["turns"] = []
        t["marker_sig"] = None
        t["rail_ys"] = {}
        t["rail_hover"] = None
        t["rail_active"] = None
        try:
            for _side in ("a", "q"):
                self._term_rail_draw(idx, _side)
        except Exception:
            pass
        if proc is not None and proc.poll() is None:
            try:
                import signal
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _term_start(self, idx, with_claude=False, path=None, with_codebuddy=False,
                    with_agent=None):
        """在指定卡片的内嵌宿主 Frame 里启动 xterm（cd path，可选 exec 对应 AI CLI）。"""
        if idx >= len(self._term_cards):
            return
        t = self._term_cards[idx]
        if not path:
            path = self._term_paths[idx].strip() if idx < len(self._term_paths) else ""
        if not path or not os.path.isdir(path):
            path = os.path.expanduser("~")
        import shlex
        import shutil
        q = shlex.quote(path)
        agent = ("claude" if with_claude else
                 "codebuddy" if with_codebuddy else (with_agent or ""))
        if agent not in ("", "claude", "codebuddy", "codex", "opencode"):
            agent = ""
        hset = None
        if agent in ("claude", "codebuddy"):
            # 为本次会话附加临时 --settings（仅本会话生效，不改用户全局配置）
            # 其中的 hooks 把 AI 工作/完成/阻塞事件写入 BJZY_TERM_STATE 状态文件
            hset = self._term_hook_settings_path(idx)
        if agent == "claude":
            claude_cmd = ("claude"
                          + (f" --settings {shlex.quote(hset)}" if hset else "")
                          + " --permission-mode auto")
            inner = (f"cd {q} || exec bash; "
                     f"if command -v claude >/dev/null 2>&1; then exec {claude_cmd}; "
                     "else echo '[终端] 未找到 claude 命令，已进入项目目录，可手动运行 claude'; "
                     "exec bash; fi")
        elif agent == "codebuddy":
            cb_cmd = "codebuddy" + (f" --settings {shlex.quote(hset)}" if hset else "")
            inner = (f"cd {q} || exec bash; "
                     f"if command -v codebuddy >/dev/null 2>&1; then exec {cb_cmd}; "
                     "else echo '[终端] 未找到 codebuddy 命令，已进入项目目录，可手动运行 codebuddy'; "
                     "exec bash; fi")
        elif agent == "codex":
            cx_args = self._term_codex_hook_args()
            cx_cmd = "codex" + ((" " + " ".join(shlex.quote(a) for a in cx_args))
                                if cx_args else "")
            inner = (f"cd {q} || exec bash; "
                     f"if command -v codex >/dev/null 2>&1; then exec {cx_cmd}; "
                     "else echo '[终端] 未找到 codex 命令，已进入项目目录，可手动运行 codex'; "
                     "exec bash; fi")
        elif agent:
            inner = (f"cd {q} || exec bash; "
                     f"if command -v {agent} >/dev/null 2>&1; then exec {agent}; "
                     f"else echo '[终端] 未找到 {agent} 命令，已进入项目目录，可手动运行 {agent}'; "
                     "exec bash; fi")
        else:
            inner = f"cd {q} && exec bash"
        name = self._term_names[idx].strip() if idx < len(self._term_names) else ""
        label = name or f"终端 {idx + 1}"
        base = os.path.basename(path.rstrip("/")) or path
        title = f"{label} — {base}"
        xterm = shutil.which("xterm")
        if not xterm:
            # 无 xterm 时回退外部终端，保证功能仍可用
            self._term_launch_external(idx, path, with_claude, with_codebuddy,
                                       with_agent)
            return
        self._term_stop(idx)
        old_sock = t.get("tmux_sock") or ""
        if old_sock:
            self._term_tmux_kill(old_sock)
            t["tmux_sock"] = ""
        try:
            t["host"].update_idletasks()
            fid = int(t["host"].winfo_id())
        except Exception:
            fid = 0
        if not fid:
            self._term_set_status("⚠ 无法获取终端宿主窗口")
            return
        palette = {}
        try:
            palette = self._app_themes.get(self._app_theme.get(), {}) or {}
        except Exception:
            palette = {}
        bg = palette.get("CANVAS", "#0a0b12")
        fg = palette.get("TEXT", "#e9eaf5")
        if agent == "claude":
            # 运行 claude 的终端固定纯黑底浅色字（亮色主题下 Claude Code TUI 可读性差）
            bg, fg = "#000000", "#e9eaf5"
        # 优先用 tmux 包一层：方便程序截图/滚动终端内容，实现左右标记点击跳转
        tmux = shutil.which("tmux")
        sock = ""
        tmux_conf = ""
        if tmux:
            sock = f"bjzy_t{os.getpid()}_{idx}"
            tmux_conf = self._term_tmux_conf_path(idx, mouse_on=(agent == "codebuddy"))
        if tmux and tmux_conf:
            self._term_tmux_kill(sock)
            argv = [xterm, "-into", hex(fid), "-T", title, "-u8",
                    "-fa", "Monospace", "-fs", "10",
                    "-bg", bg, "-fg", fg, "-sl", "3000", "-bw", "0",
                    "-e", tmux, "-L", sock, "-f", tmux_conf,
                    "new-session", "-s", "main", "bash", "-lc", inner]
        else:
            sock = ""
            argv = [xterm, "-into", hex(fid), "-T", title, "-u8",
                    "-fa", "Monospace", "-fs", "10",
                    "-bg", bg, "-fg", fg, "-sl", "3000", "-bw", "0",
                    "-e", "bash", "-lc", inner]
        env = _env_with_cli_path(dict(os.environ))
        env.setdefault("LANG", "C.UTF-8")
        env["TERM"] = "xterm-256color"
        # 每终端独立状态文件：claude hooks 通过 BJZY_TERM_STATE 定位并写状态
        sf = t.get("state_file") or self._term_state_file(idx)
        try:
            with open(sf, "w", encoding="utf-8") as f:
                f.write("")
        except Exception:
            pass
        t["state_file"] = sf
        t["hook_state"] = ""
        # 新会话：清掉上一轮 hook 写下的会话定位文件，重新开始记录
        try:
            sess_f = sf + ".session"
            if os.path.exists(sess_f):
                os.remove(sess_f)
        except Exception:
            pass
        now_started = time.time() if agent else 0.0
        t["claude_started_ts"] = now_started if agent == "claude" else 0.0
        t["agent_started_ts"] = now_started
        env["BJZY_TERM_STATE"] = sf
        if agent == "opencode":
            pp = self._term_opencode_plugin_path()
            if pp:
                raw = env.get("OPENCODE_CONFIG_CONTENT", "")
                try:
                    cfg = json.loads(raw) if raw.strip() else {}
                except Exception:
                    cfg = {}
                if not isinstance(cfg, dict):
                    cfg = {}
                plugins = cfg.get("plugin")
                if not isinstance(plugins, list):
                    plugins = []
                spec = "file://" + pp
                if spec not in plugins:
                    plugins.append(spec)
                cfg["plugin"] = plugins
                env["OPENCODE_CONFIG_CONTENT"] = json.dumps(cfg, ensure_ascii=False)
        try:
            proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    start_new_session=True, cwd=path, env=env)
        except Exception as e:
            messagebox.showerror("启动内嵌终端失败", str(e), parent=self)
            self._term_set_status(f"⚠ 启动内嵌终端失败：{e}")
            return
        t["proc"] = proc
        t["host_hwnd"] = fid
        t["xid"] = None
        t["started"] = True
        t["mode"] = agent or "shell"
        t["cur_path"] = path
        t["tmux_sock"] = sock
        t["transcript_key"] = None
        t["transcript"] = ""
        t["turns"] = []
        t["marker_sig"] = None
        t["rail_ys"] = {}
        t["rail_hover"] = None
        t["rail_active"] = None
        for _side in ("a", "q"):
            try:
                self._term_rail_draw(idx, _side)
            except Exception:
                pass
        if agent:
            # 运行任意 AI 工具 = 进行中：自动点亮绿灯+红灯闪烁
            if idx >= len(self._term_light_states):
                self._term_light_states.extend([""] * (idx + 1 - len(self._term_light_states)))
            self._term_light_states[idx] = "ongoing"
            self._term_refresh_light(idx)
            try:
                self._save_config()
            except Exception:
                pass
        what = f"正在运行 {agent}" if agent else "已打开终端"
        self._term_set_status(f"✅ {label}：{what} — {path}")
        self._term_wait_xterm(idx, 40)

    def _term_wait_xterm(self, idx, tries):
        """等待 xterm 子窗口在宿主 Frame 下创建成功，然后贴合尺寸并聚焦。"""
        t = self._term_cards[idx] if idx < len(self._term_cards) else None
        if not t or not t.get("proc"):
            return
        if t["proc"].poll() is not None:
            t["started"] = False
            self._term_set_status("⚠ 内嵌终端进程已退出（xterm 启动失败？）")
            return
        xk = self._term_find_child_xid(t.get("host_hwnd") or 0)
        if xk:
            t["xid"] = xk
            self._term_grab_right_click(xk)
            self._term_fit(idx)
            self._term_focus(idx)
            return
        if tries > 0:
            self.after(100, lambda: self._term_wait_xterm(idx, tries - 1))

    def _term_start_visible(self):
        """首次切到终端页签 / 数量变化后：为可见终端启动内嵌 bash（位于其记住路径）。"""
        if not getattr(self, "_term_cards", None):
            return
        try:
            if str(self._notebook.select()) != str(self._tab_terminal):
                return
        except Exception:
            return
        for i in range(min(int(getattr(self, "_term_count", 1)), len(self._term_cards))):
            t = self._term_cards[i]
            if t.get("started") and t.get("proc") is not None and t["proc"].poll() is None:
                continue
            p = self._term_paths[i].strip() if i < len(self._term_paths) else ""
            path = p if (p and os.path.isdir(p)) else os.path.expanduser("~")
            self._term_start(i, with_claude=False, path=path)

    def _term_on_tab_changed(self, event=None):
        try:
            if str(self._notebook.select()) == str(self._tab_terminal):
                self.after(120, self._term_start_visible)
        except Exception:
            pass

    _TERM_WATCH_MS = 200

    def _term_watchdog_schedule(self):
        try:
            self._term_watchdog_job = self.after(self._TERM_WATCH_MS,
                                                 self._term_focus_watchdog)
        except Exception:
            pass

    def _term_focus_watchdog(self):
        """鼠标停在哪个内嵌终端上 + 焦点在 Tk 控件（刚点进终端区）→ 把 X 焦点交给该 xterm。
        参考 Windows 版焦点看门狗：无 WM 环境下点击嵌入窗口不会自动拿 X 输入焦点。"""
        self._term_watchdog_job = None
        try:
            if (getattr(self, "_term_cards", None)
                    and str(self._notebook.select()) == str(self._tab_terminal)):
                px, py = self.winfo_pointerxy()
                cur_focus = self._term_x_focus_window()
                n = min(int(getattr(self, "_term_count", 1)), len(self._term_cards))
                zoom_idx = getattr(self, "_term_zoom_idx", None)
                for i in range(n):
                    t = self._term_cards[i]
                    xid = t.get("xid")
                    if not xid:
                        continue
                    h = t["host"]
                    try:
                        if not h.winfo_ismapped():
                            continue
                        rx, ry = h.winfo_rootx(), h.winfo_rooty()
                        hw, hh = h.winfo_width(), h.winfo_height()
                    except Exception:
                        continue
                    if rx <= px < rx + hw and ry <= py < ry + hh:
                        # 悬停放大中：键盘焦点跟随放大窗，而不是停在鼠标下被换过来的小窗
                        focus_i = (zoom_idx if (zoom_idx is not None
                                                and 0 <= zoom_idx < n) else i)
                        fxid = self._term_cards[focus_i].get("xid") or xid
                        if int(cur_focus or 0) != int(fxid):
                            try:
                                app_has_focus = self.focus_displayof() is not None
                            except Exception:
                                app_has_focus = False
                            if app_has_focus:
                                self._term_focus(focus_i)
                        break
        except Exception:
            pass
        self._term_watchdog_schedule()

    def _term_cleanup_all(self):
        """退出程序时关闭全部内嵌终端进程并停止看门狗。"""
        job = getattr(self, "_term_watchdog_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            self._term_watchdog_job = None
        hjob = getattr(self, "_term_hover_job", None)
        if hjob:
            try:
                self.after_cancel(hjob)
            except Exception:
                pass
            self._term_hover_job = None
        ljob = getattr(self, "_term_light_job", None)
        if ljob:
            try:
                self.after_cancel(ljob)
            except Exception:
                pass
            self._term_light_job = None
        bjob = getattr(self, "_term_matrix_job", None)
        if bjob:
            try:
                self.after_cancel(bjob)
            except Exception:
                pass
            self._term_matrix_job = None
        mjob = getattr(self, "_term_marker_job", None)
        if mjob:
            try:
                self.after_cancel(mjob)
            except Exception:
                pass
            self._term_marker_job = None
        cjob = getattr(self, "_term_click_poll_job", None)
        if cjob:
            try:
                self.after_cancel(cjob)
            except Exception:
                pass
            self._term_click_poll_job = None
        sjob = getattr(self, "_dir_sync_job", None)
        if sjob:
            try:
                self.after_cancel(sjob)
            except Exception:
                pass
            self._dir_sync_job = None
        try:
            self._term_rail_hide_tip()
        except Exception:
            pass
        for i in range(len(getattr(self, "_term_cards", []) or [])):
            try:
                self._term_stop(i)
            except Exception:
                pass
        try:
            if getattr(self, "_term_dpy", None):
                d = ctypes.CDLL("libX11.so.6")
                d.XCloseDisplay.argtypes = [ctypes.c_void_p]
                d.XCloseDisplay(self._term_dpy)
                self._term_dpy = None
                self._term_x11 = None
        except Exception:
            pass

    # ── 回退：没有 xterm 时用系统外部终端 ──

    def _term_terminal_argv(self, title, inner, bg=None, fg=None):
        """按可用终端模拟器构造 argv（优先 Ubuntu 原生 gnome-terminal）。"""
        import shutil
        exe = shutil.which("gnome-terminal")
        if exe:
            return [exe, "--window", "--title", title, "--", "bash", "-lc", inner]
        exe = shutil.which("konsole")
        if exe:
            return [exe, "--title", title, "-e", "bash", "-lc", inner]
        exe = shutil.which("xfce4-terminal")
        if exe:
            return [exe, "--title", title, "-x", "bash", "-lc", inner]
        exe = shutil.which("xterm")
        if exe:
            argv = [exe, "-T", title]
            if bg:
                argv += ["-bg", bg]
            if fg:
                argv += ["-fg", fg]
            return argv + ["-e", "bash", "-lc", inner]
        exe = shutil.which("x-terminal-emulator")
        if exe:
            return [exe, "-e", "bash", "-lc", inner]
        return None

    def _term_launch_external(self, idx, path, with_claude, with_codebuddy=False,
                              with_agent=None):
        """无 xterm 时回退：用系统外部终端在 path 打开窗口。"""
        import shlex
        q = shlex.quote(path)
        agent = ("claude" if with_claude else
                 "codebuddy" if with_codebuddy else (with_agent or ""))
        if agent not in ("", "claude", "codebuddy", "codex", "opencode"):
            agent = ""
        if agent == "claude":
            # OSC 11/10 把外部终端的默认背景设纯黑、前景设浅色（不支持时终端会忽略）
            inner = ("printf '\\033]11;#000000\\007\\033]10;#e9eaf5\\007'; "
                     f"cd {q} || exec bash; "
                     "if command -v claude >/dev/null 2>&1; then exec claude --permission-mode auto; "
                     "else echo '[终端] 未找到 claude 命令，已进入项目目录，可手动运行 claude'; "
                     "exec bash; fi")
        elif agent:
            inner = (f"cd {q} || exec bash; "
                     f"if command -v {agent} >/dev/null 2>&1; then exec {agent}; "
                     f"else echo '[终端] 未找到 {agent} 命令，已进入项目目录，可手动运行 {agent}'; "
                     "exec bash; fi")
        else:
            inner = f"cd {q} && exec bash"
        name = self._term_names[idx].strip() if idx < len(self._term_names) else ""
        label = name or f"终端 {idx + 1}"
        base = os.path.basename(path.rstrip("/")) or path
        title = f"{label} — {base}"
        bg = fg = None
        if agent == "claude":
            bg, fg = "#000000", "#e9eaf5"
        argv = self._term_terminal_argv(title, inner, bg=bg, fg=fg)
        if not argv:
            messagebox.showinfo(
                "未找到终端",
                "未检测到 xterm（sudo apt install xterm），也未检测到其他终端模拟器。",
                parent=self)
            self._term_set_status("⚠ 未找到可用的终端")
            return
        try:
            subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True,
                             cwd=path if os.path.isdir(path) else None,
                             env=_env_with_cli_path(dict(os.environ)))
        except Exception as e:
            messagebox.showerror("启动终端失败", str(e), parent=self)
            self._term_set_status(f"⚠ 启动终端失败：{e}")
            return
        what = (f"已打开外部终端并运行 {agent}" if agent else "已打开外部终端")
        self._term_set_status(f"✅ {what}：{label} — {path}")


def main():
    if not sys.platform.startswith("linux"):
        print("此版本面向 Linux；Windows / macOS 请使用各自目录下的版本。")
    app = TerminalApp()
    app.mainloop()


if __name__ == "__main__":
    main()
