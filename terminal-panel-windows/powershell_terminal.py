#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
独立版 🖥 PowerShell 终端（Windows）

从 excel_pdf_sync.py 的「🖥 PowerShell」页签中独立抽出的单程序：
  - 最多 12 个终端同屏平铺（自适应网格），每个终端用 conhost.exe 包一层把
    经典 PowerShell 控制台窗口 SetParent 嵌进 tkinter Frame
  - 每终端：AI 工具按钮（Claude / CodeBuddy / Codex / OpenCode）+ >_ 终端
  - 每终端子项目路径（双击路径 → 在该终端直达运行 claude，可选 Windows Terminal）
  - 每终端状态灯（手动循环/右键；Claude Code hooks 自动同步：工作=绿红闪/完成=绿/需处理=红）
  - 每终端常用文本片段（ps_snippets/终端N/*.txt，hover 浮层双击粘贴，片段编辑窗）
  - 每终端备注、自定义名称、背景色、字号自动/固定、字体、目标列数设置
  - Ctrl+V / Shift+Insert 低层键盘钩子全局粘贴进当前持焦点终端；📋 粘贴按钮
  - 配置持久化在同目录 config.json

依赖：pip install -r requirements.txt   （Pillow；tkinter 随 Python 安装）
运行：python powershell_terminal.py
仅支持 Windows。
"""

import os
import sys
import re
import json
import math
import random
import time
import datetime
import shutil
import ctypes
import tempfile
import threading
import subprocess
from ctypes import wintypes

import tkinter as tk
from tkinter import filedialog, messagebox, ttk, colorchooser, simpledialog
from PIL import Image, ImageTk, ImageDraw

import ui_theme
from ui_theme import (BASE_THEMES, derive_secondary_colors,
                      _lighten_color, _darken_color, _hex_to_rgb, _rgb_to_hex)
from widgets import RoundedButton, SlimScrollbar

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

# ── AI CLI 路径补全（资源管理器启动时进程 PATH 可能缺 npm 全局目录或已过期）──
_CLI_DIRS_CACHE = None


def _expand_env_vars(s):
    """展开 %VAR% 形式的 Windows 环境变量（注册表 PATH 的 REG_EXPAND_SZ 常带未展开变量）。"""
    if not s or "%" not in s:
        return s
    out = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "%":
            j = s.find("%", i + 1)
            if j > i:
                name = s[i + 1:j]
                val = (os.environ.get(name) or os.environ.get(name.upper())
                       or os.environ.get(name.lower()))
                if val is not None:
                    out.append(val)
                    i = j + 1
                    continue
        out.append(s[i])
        i += 1
    return "".join(out)


def _extra_cli_dirs(refresh=False):
    """收集用户/系统 PATH（含注册表最新值）及常见 CLI 安装目录并缓存。
    refresh=True 时忽略旧缓存重新探测（程序运行期间新装了 claude 也能找到）。"""
    global _CLI_DIRS_CACHE
    if _CLI_DIRS_CACHE is not None and not refresh:
        return list(_CLI_DIRS_CACHE)
    home = os.path.expanduser("~")
    appdata = os.environ.get("APPDATA") or os.path.join(home, "AppData", "Roaming")
    local = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    dirs = [
        os.path.join(appdata, "npm"),
        os.path.join(home, "AppData", "Roaming", "npm"),
        os.path.join(home, ".local", "bin"),
        os.path.join(home, "bin"),
        os.path.join(local, "Programs", "claude"),
        os.path.join(home, ".bun", "bin"),
        os.path.join(home, "scoop", "shims"),
        os.path.join(home, ".volta", "bin"),
        os.path.join(local, "Volta", "bin"),
        os.path.join(local, "pnpm"),
        os.path.join(appdata, "pnpm"),
        os.path.join(home, ".npm-global", "bin"),
    ]
    # 从注册表重新读取用户/系统 PATH（Explorer 常驻进程可能带着旧 PATH 启动本程序）
    try:
        import winreg
        for root, key in (
                (winreg.HKEY_CURRENT_USER, "Environment"),
                (winreg.HKEY_LOCAL_MACHINE,
                 r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(root, key) as k:
                    val, _ = winreg.QueryValueEx(k, "Path")
            except OSError:
                continue
            for p in str(val).split(os.pathsep):
                p = _expand_env_vars(p)
                if p:
                    dirs.append(p)
    except Exception:
        pass
    # nvm-windows / fnm 的 node 版本目录（claude 常是 npm 全局包）
    try:
        import glob as _glob
        nvm_link = os.environ.get("NVM_SYMLINK", os.path.join(local, "nvm"))
        nvm_home = os.environ.get("NVM_HOME", os.path.join(appdata, "nvm"))
        for pat in (
                nvm_link,
                os.path.join(local, "fnm_multishells", "*"),
                os.path.join(appdata, "fnm", "node-versions", "*", "installation")):
            dirs.extend(_glob.glob(pat))
        dirs.extend(sorted(_glob.glob(os.path.join(nvm_home, "v*")), reverse=True))
    except Exception:
        pass
    uniq = []
    seen = set()
    for d in dirs:
        d = str(d).strip().strip('"')
        key = d.lower()
        if d and key not in seen:
            seen.add(key)
            uniq.append(d)
    _CLI_DIRS_CACHE = uniq
    return list(uniq)


def _env_with_cli_path(env, dirs=None):
    """把常见 CLI 安装目录补进子进程 PATH 头部（内嵌 PowerShell 继承该环境）。"""
    cur = env.get("PATH") or env.get("Path") or ""
    parts = [p for p in cur.split(os.pathsep) if p]
    low = {p.lower() for p in parts}
    all_dirs = _extra_cli_dirs() if dirs is None else dirs
    prepend = [d for d in all_dirs if d.lower() not in low]
    if prepend:
        val = os.pathsep.join(prepend + parts)
    else:
        val = cur
    env["PATH"] = val
    env["Path"] = val
    return env


_CLI_EXE_EXTS = (".exe", ".cmd", ".bat", ".com")


def _resolve_cli_exe(name, env=None):
    """在补全后的 PATH 及各常见目录里定位 CLI 可执行文件，返回绝对路径；找不到返回 None。
    第一次没找到会刷新目录缓存再试一次，覆盖「程序启动后才装/才改 PATH」的情况。"""
    import shutil
    base_env = dict(os.environ) if env is None else dict(env)
    for attempt in (0, 1):
        dirs = _extra_cli_dirs(refresh=(attempt == 1))
        search_env = _env_with_cli_path(dict(base_env), dirs=dirs)
        search_path = search_env.get("PATH") or search_env.get("Path") or ""
        try:
            p = shutil.which(name, path=search_path)
        except Exception:
            p = None
        if p and os.path.isfile(p):
            return p
        seen = set()
        for d in search_path.split(os.pathsep):
            d = str(d).strip().strip('"')
            key = d.lower()
            if not d or key in seen:
                continue
            seen.add(key)
            try:
                for ext in _CLI_EXE_EXTS:
                    cand = os.path.join(d, name + ext)
                    if os.path.isfile(cand):
                        return cand
            except OSError:
                continue
    return None


def _ps_quote(s):
    """PowerShell 单引号字符串字面量（' → ''）。"""
    return "'" + str(s).replace("'", "''") + "'"


def _ps_cli_branch(name, args, env, not_found_msg):
    """生成在 PowerShell 中运行 CLI 的命令片段：
    能解析出绝对路径就直接调用（不依赖子进程 PATH / profile），否则回退 Get-Command。"""
    exe = _resolve_cli_exe(name, env)
    if exe:
        inv = "& " + _ps_quote(exe) + ((" " + args) if args else "")
        return inv, True
    inv = "& " + name + ((" " + args) if args else "")
    branch = ("if (Get-Command " + name + " -ErrorAction SilentlyContinue) { "
              + inv + " } else { Write-Host " + _ps_quote(not_found_msg) + "; "
              "Write-Host '[提示] 未在 PATH 中找到 " + name + "，可在本窗口运行 where.exe "
              + name + " 检查安装目录' }")
    return branch, False


def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


# ════════════════════════════════════════════════════════════════
# AI 会话记录解析（终端左右问答标记轨道用）
#   Claude/CodeBuddy: ~/.claude|~/.codebuddy/projects/<slug>/<session>.jsonl
#   OpenCode: ~/.local/share/opencode/opencode.db（SQLite）
# ════════════════════════════════════════════════════════════════

def claude_projects_root():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


def _ai_project_slug(path):
    try:
        abspath = os.path.abspath(path or "")
    except Exception:
        abspath = ""
    return re.sub(r"[^A-Za-z0-9]", "-", abspath)


def claude_project_dir_for_path(path):
    return os.path.join(claude_projects_root(), _ai_project_slug(path))


def _claude_fmt_time(ts):
    if not isinstance(ts, str) or not ts:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%m-%d %H:%M")
    except Exception:
        return ts[11:16] if len(ts) >= 16 else ""


def _fmt_ms_time(ms):
    try:
        return datetime.datetime.fromtimestamp(float(ms) / 1000.0).strftime("%m-%d %H:%M")
    except Exception:
        return ""


def _qa_match_norm(text):
    """终端跳转匹配用的归一化：只保留文字/数字/汉字，去掉空白、标点和 markdown 符号。"""
    if not isinstance(text, str) or not text:
        return ""
    return re.sub(r"[\W_]+", "", text)


def _pane_is_prompt_line(line):
    """判断终端画面行是否是用户提问行（ASCII/UNICODE 提示符）。"""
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
                "q": text, "a": "",
                "q_time": _claude_fmt_time(d.get("timestamp")), "a_time": "",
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
                turns.append({"q": "（会话开始）", "a": text,
                              "q_time": ts, "a_time": ts})
    return turns


def _find_latest_jsonl(project_dir, min_mtime=0.0):
    try:
        names = [n for n in os.listdir(project_dir) if n.endswith(".jsonl")]
    except Exception:
        return ""
    best, best_t = "", 0.0
    for n in names:
        p = os.path.join(project_dir, n)
        try:
            mt = os.path.getmtime(p)
        except Exception:
            continue
        if mt < min_mtime:
            continue
        if mt > best_t:
            best_t, best = mt, p
    return best


def find_latest_claude_transcript(project_path, min_mtime=0.0):
    return _find_latest_jsonl(claude_project_dir_for_path(project_path), min_mtime)


def codebuddy_projects_root():
    base = os.environ.get("CODEBUDDY_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".codebuddy")
    return os.path.join(base, "projects")


def codebuddy_project_dir_for_path(path):
    """CodeBuddy 项目目录名：路径斜杠→'-'（保留空格），兼容非字母数字→'-'的旧版。"""
    try:
        abspath = os.path.abspath(path or "")
    except Exception:
        abspath = ""
    root = codebuddy_projects_root()
    dashed = abspath.lstrip("/\\").replace("/", "-").replace("\\", "-")
    safe = re.sub(r"[^A-Za-z0-9]", "-", abspath)
    for slug in (dashed, safe, safe.lstrip("-")):
        if slug:
            d = os.path.join(root, slug)
            if os.path.isdir(d):
                return d
    return os.path.join(root, dashed or safe)


def find_latest_codebuddy_transcript(project_path, min_mtime=0.0):
    return _find_latest_jsonl(codebuddy_project_dir_for_path(project_path), min_mtime)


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
    """定位 OpenCode 的 SQLite 数据库（兼容 Windows/Linux/macOS 常见位置）。"""
    cands = []
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        cands.append(os.path.join(xdg, "opencode", "opencode.db"))
    home = os.path.expanduser("~")
    cands.append(os.path.join(home, ".local", "share", "opencode", "opencode.db"))
    for env in ("LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "opencode", "opencode.db"))
    for p in cands:
        try:
            if p and os.path.isfile(p):
                return p
        except Exception:
            pass
    return cands[0] if cands else ""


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


def _apply_theme_to_globals(palette):
    """把主题色同步到模块级颜色常量 + ui_theme + widgets。"""
    g = globals()
    for k in ("BG", "PANEL", "CARD", "ENTRY", "BORDER", "ACCENT", "GREEN", "TEXT", "DIM", "CANVAS"):
        if k in palette:
            g[k] = palette[k]
    try:
        ui_theme.set_active(palette)
    except Exception:
        pass
    try:
        import widgets as _w
        for k in ("BG", "PANEL", "CARD", "ENTRY", "BORDER", "ACCENT", "GREEN", "TEXT", "DIM", "CANVAS"):
            if k in palette:
                setattr(_w, k, palette[k])
    except Exception:
        pass

# ════════════════════════════════════════════════════════════════
# Win32 结构体（PowerShell 终端用）
# ════════════════════════════════════════════════════════════════
class _MSG(ctypes.Structure):
    _fields_ = [
        ("hWnd", wintypes.HWND), ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD), ("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long),
    ]

# ── ConPTY 伪控制台相关结构体（PowerShell 终端页签用）──
class _PS_COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class _SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short),
                ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]


class _GUITHREADINFO(ctypes.Structure):
    """winuser.h GUITHREADINFO（GetGUIThreadInfo 用）。

    必须定义在模块级：若在函数内定义，ctypes 会为每次调用创建新的类型对象，
    已设置的 argtypes（POINTER(旧类型)）和 byref(新类型) 不匹配，报
    「expected LP__GUITHREADINFO instead of pointer to _GUITHREADINFO」。
    """
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT)]


class _CONSOLE_SCREEN_BUFFER_INFO(ctypes.Structure):
    _fields_ = [("dwSize", _PS_COORD), ("dwCursorPosition", _PS_COORD),
                ("wAttributes", wintypes.WORD), ("srWindow", _SMALL_RECT),
                ("dwMaximumWindowSize", _PS_COORD)]


class _COLORREF(ctypes.Structure):
    """COLORREF（0x00bbggrr 字节序）。"""
    _fields_ = [("R", wintypes.BYTE), ("G", wintypes.BYTE),
                ("B", wintypes.BYTE), ("_pad", wintypes.BYTE)]


class _CONSOLE_SCREEN_BUFFER_INFOEX(ctypes.Structure):
    """扩展控制台信息：含 16 色 ColorTable，用于自定义背景/前景色。"""
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("dwSize", _PS_COORD),
        ("dwCursorPosition", _PS_COORD),
        ("wAttributes", wintypes.WORD),
        ("srWindow", _SMALL_RECT),
        ("dwMaximumWindowSize", _PS_COORD),
        ("wPopupAttributes", wintypes.WORD),
        ("bFullscreenSupported", wintypes.BOOL),
        ("ColorTable", _COLORREF * 16),
    ]


class _PS_HPCON(ctypes.c_void_p):
    pass


class _PS_SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]


class _PS_STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p), ("lpTitle", ctypes.c_wchar_p),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_ubyte)),
        ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _PS_STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", _PS_STARTUPINFOW),
                ("lpAttributeList", ctypes.c_void_p)]


class _PS_PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


# ── PowerShell 终端：控制台字体 / 输入注入 / 键盘钩子 结构体 ──
class _CONSOLE_FONT_INFOEX(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("nFont", wintypes.DWORD),
                ("dwFontSize", _PS_COORD), ("FontFamily", wintypes.UINT),
                ("FontWeight", wintypes.UINT), ("FaceName", wintypes.WCHAR * 32)]


class _KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD),
                ("wVirtualKeyCode", wintypes.WORD), ("wVirtualScanCode", wintypes.WORD),
                ("UnicodeChar", wintypes.WCHAR), ("dwControlKeyState", wintypes.DWORD)]


class _INPUT_RECORD(ctypes.Structure):
    _fields_ = [("EventType", wintypes.WORD), ("KeyEvent", _KEY_EVENT_RECORD)]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    """WH_MOUSE_LL 钩子回调的 MSLLHOOKSTRUCT（仅取屏幕坐标 pt）。"""
    _fields_ = [("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long),
                ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _GUITHREADINFO(ctypes.Structure):
    """GUI 线程焦点信息（GetGUIThreadInfo 用，定位当前持焦点的终端）。"""
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
                ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT)]

# ════════════════════════════════════════════════════════════════
# AI 工具小图标
# ════════════════════════════════════════════════════════════════
def _make_agent_icon(kind, size=20):
    """生成 AI 工具小图标（透明底、4x 超采样后缩小）：claude/codebuddy/codex/opencode。"""
    import math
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
# Win32 user32 句柄签名配置（64 位安全）
# ════════════════════════════════════════════════════════════════
def _get_user32():
    """配置64位安全的窗口API签名并返回user32。"""
    user32 = ctypes.windll.user32
    if getattr(user32, "_excel_pdf_sync_configured", False):
        return user32
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.SetParent.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [
        wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowLongW.restype = ctypes.c_long
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.SetFocus.argtypes = [wintypes.HWND]
    user32.SetFocus.restype = wintypes.HWND
    user32.GetFocus.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.argtypes = [
        wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.MoveWindow.argtypes = [
        wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.BOOL]
    user32.PostMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.InvalidateRect.argtypes = [
        wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
    user32.InvalidateRect.restype = wintypes.BOOL
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.UpdateWindow.restype = wintypes.BOOL
    user32.keybd_event.argtypes = [
        wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, wintypes.ULONG]
    user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    user32.VkKeyScanW.restype = ctypes.c_short
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT]
    # ── 全局快捷键相关 ──
    user32.RegisterHotKey.argtypes = [
        wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(_MSG), wintypes.HWND,
        wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    # WH_GETMESSAGE 键盘钩子：64位下必须显式声明指针宽度的参数类型
    user32.SetWindowsHookExW.argtypes = [
        ctypes.c_int, ctypes.c_void_p, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.CallNextHookEx.argtypes = [
        wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = ctypes.c_longlong
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    # ── PowerShell 终端：焦点判断 / 键盘钩子相关 ──
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetGUIThreadInfo.argtypes = [
        wintypes.DWORD, ctypes.POINTER(_GUITHREADINFO)]
    user32.GetGUIThreadInfo.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(_MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    user32._excel_pdf_sync_configured = True
    return user32

# ════════════════════════════════════════════════════════════════
# 全局快捷键 - 任何时候按下都能隐藏/恢复主窗口
# ════════════════════════════════════════════════════════════════



class _FakeNotebook:
    """单页签替身：让原 _ps_* 代码里的页签可见性判断始终成立。"""
    def __init__(self, tab):
        self._tab = tab

    def select(self):
        return str(self._tab)

    def tab(self, which, opt=None):
        if opt == "text":
            return "🖥 PowerShell"
        return ""


class PowerShellTerminalApp(tk.Tk):
    """独立窗口：只承载 PowerShell 终端页签。"""

    _get_user32 = staticmethod(_get_user32)

    def __init__(self):
        super().__init__()
        self.title("🖥 PowerShell 终端")
        self.geometry("1500x900")
        self.minsize(900, 600)

        self._config_file = os.path.join(_app_dir(), "config.json")
        # ── 状态（与原程序初始化一致）──
        self._ps_count = 1
        self._ps_active = 0
        self._ps_terminals = []
        self._ps_term_btns = {}
        self._ps_count_btns = {}
        self._ps_tab_built = False
        self._ps_watchdog_active = False
        self._ps_watchdog_id = None
        self._ps_tab_active = True
        self._ps_hook_alive = False
        self._ps_hook_handle = None
        self._ps_mouse_hook_handle = None
        self._ps_hook_thread_id = None
        self._ps_toplevel_hwnd = None
        self._ps_paste_requested = False
        self._ps_click_pt = None
        self._ps_right_click_pt = None
        self._ps_marker_job = None
        self._ps_marker_tip = None
        self._ps_snippets = [[] for _ in range(12)]
        self._ps_notes = [""] * 12
        self._ps_names = [""] * 12
        self._ps_paths = [""] * 12
        self._ps_light_states = [""] * 12
        self._ps_light_phase = False
        self._ps_light_job = None
        self._ps_matrix_last = 0.0
        self._ps_matrix_job = None
        self._ps_bg = "auto"
        self._ps_font_mode = "auto"
        self._ps_font_size = 14
        self._ps_target_cols = 0
        self._ps_font_face = ""
        self._ps_claude_in_wt = False
        self._ps_settings_win = None
        self._ps_snippet_btns = {}
        self._ps_snippet_win = None
        self._ps_snippet_open = False
        self._ps_hover_popup = None
        self._ps_hover_popup_idx = None
        self._ps_hover_job = None
        self._ps_hover_close_job = None
        self._ps_relayout_job = None
        self._ps_last_layout = None
        # 固定放大（主从布局）：默认始终均匀网格；点「📌 固定放大」后锁定主从布局
        self._ps_pinned = False
        self._ps_zoom_idx = None
        self._ps_zoom_slots = []
        self._ps_zoom_last_idx = None
        self._ps_pin_hover_job = None
        self._ps_pin_hover_card = None
        self._ps_pin_hover_since = 0.0
        self._ps_pin_hover_suppress = None
        # 右键菜单弹出期间冻结悬停切换
        self._ps_menu_open = False
        self._ps_popup_menu = None
        # 本目录同步按钮（Syncthing REST API，绿=已同步到所有电脑 / 红=有电脑未同步）
        self._dir_sync_btn = None
        self._dir_sync_job = None            # 轮询 after 句柄
        self._dir_sync_fetching = False
        self._dir_sync_seq = 0
        self._dir_sync_result = None
        self._dir_sync_win = None
        self._dir_sync_detail_text = None

        self._ps_bg = "auto"
        self._app_theme = tk.StringVar(value="pure_black")
        self._app_themes = dict(BASE_THEMES)
        self._load_config()
        palette = self._app_themes.get(self._app_theme.get()) or self._app_themes["pure_black"]
        self._active_app_palette = dict(palette)
        self._color_panel_win = None
        self._color_preset_btns = {}
        self._color_swatches = {}
        self._color_hexvars = {}
        _apply_theme_to_globals(palette)
        self.configure(bg=BG)

        self._tab_ps = tk.Frame(self, bg=BG)
        self._tab_ps.pack(fill=tk.BOTH, expand=True)
        self._notebook = _FakeNotebook(self._tab_ps)
        self._ps_tab_built = True
        self._ps_tab_active = True
        self._build_ps_tab(self._tab_ps)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def report_callback_exception(self, exc, val, tb):
        """Tk 回调异常统一写日志文件（程序带控制台脱离后 stderr 不可见，避免静默丢失）。"""
        try:
            import traceback
            detail = "".join(traceback.format_exception(exc, val, tb))
            log_path = os.path.join(_app_dir(), "powershell_terminal_error.log")
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n") + detail + "\n")
        except Exception:
            pass

    def _on_close(self):
        try:
            self._ps_cleanup(silent=True)
        except Exception:
            pass
        try:
            self._save_config()
        except Exception:
            pass
        self.destroy()

    # ── 配置读写（仅 PowerShell 终端相关键）──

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
        ps_count = data.get("powershell_terminal_count", 1)
        if isinstance(ps_count, int) and 1 <= ps_count <= 12:
            self._ps_count = ps_count
        ps_notes = data.get("powershell_terminal_notes", [])
        if isinstance(ps_notes, list):
            for i, v in enumerate(ps_notes[:12]):
                if isinstance(v, str):
                    self._ps_notes[i] = v
        ps_names = data.get("powershell_terminal_names", [])
        if isinstance(ps_names, list):
            for i, v in enumerate(ps_names[:12]):
                if isinstance(v, str):
                    self._ps_names[i] = v
        ps_paths = data.get("powershell_terminal_paths", [])
        if isinstance(ps_paths, list):
            for i, v in enumerate(ps_paths[:12]):
                if isinstance(v, str):
                    self._ps_paths[i] = v
        ps_lights = data.get("powershell_terminal_lights", [])
        if isinstance(ps_lights, list):
            for i, v in enumerate(ps_lights[:12]):
                if isinstance(v, str) and v in ("", "ongoing", "done", "issue"):
                    self._ps_light_states[i] = v
        ps_bg = data.get("powershell_terminal_bg", "auto")
        if isinstance(ps_bg, str) and ps_bg:
            self._ps_bg = ps_bg
        ps_font_mode = data.get("powershell_terminal_font_mode", "auto")
        if ps_font_mode in ("auto", "fixed"):
            self._ps_font_mode = ps_font_mode
        ps_font_size = data.get("powershell_terminal_font_size", 14)
        if isinstance(ps_font_size, (int, float)) and 6 <= ps_font_size <= 40:
            self._ps_font_size = int(ps_font_size)
        ps_target_cols = data.get("powershell_terminal_target_cols", 0)
        if isinstance(ps_target_cols, int) and 0 <= ps_target_cols <= 400:
            self._ps_target_cols = ps_target_cols
        ps_font_face = data.get("powershell_terminal_font_face", "")
        if isinstance(ps_font_face, str):
            self._ps_font_face = ps_font_face.strip()
        self._ps_claude_in_wt = bool(data.get("powershell_claude_in_wt", False))
        pz = data.get("powershell_terminal_pinned", False)
        if isinstance(pz, bool):
            self._ps_pinned = pz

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
                "app_theme": self._app_theme.get() if hasattr(self, "_app_theme") else "pure_black",
                "app_theme_custom": _custom_out,
                "powershell_terminal_count": getattr(self, "_ps_count", 1),
                "powershell_terminal_notes": getattr(self, "_ps_notes", [""] * 12),
                "powershell_terminal_names": getattr(self, "_ps_names", [""] * 12),
                "powershell_terminal_paths": getattr(self, "_ps_paths", [""] * 12),
                "powershell_terminal_lights": getattr(self, "_ps_light_states", [""] * 12),
                "powershell_terminal_bg": getattr(self, "_ps_bg", "auto"),
                "powershell_terminal_font_mode": getattr(self, "_ps_font_mode", "auto"),
                "powershell_terminal_font_size": getattr(self, "_ps_font_size", 14),
                "powershell_terminal_target_cols": getattr(self, "_ps_target_cols", 0),
                "powershell_terminal_font_face": getattr(self, "_ps_font_face", ""),
                "powershell_claude_in_wt": bool(getattr(self, "_ps_claude_in_wt", False)),
                "powershell_terminal_pinned": bool(getattr(self, "_ps_pinned", False)),
            })
            tmp = self._config_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._config_file)
        except Exception as e:
            print("[config] 保存失败:", e)

    # ════════════════════════════════════════════════════════════════
    # PowerShell 终端（以下方法从 excel_pdf_sync.py 原样抽出）
    # ════════════════════════════════════════════════════════════════

    # ════════════════════════════════════════════════════════════════
    # PowerShell 终端（嵌入真实 conhost 控制台窗口）
    # ════════════════════════════════════════════════════════════════


    def _build_ps_tab(self, parent):
        """构建「🖥 PowerShell」页签：数量选择 + 终端切换 + 宿主区 + 状态栏。"""
        parent.rowconfigure(2, weight=1)
        parent.columnconfigure(0, weight=1)

        # ── 顶部工具条：数量选择 1..12 + 粘贴 + 重启 ──
        bar = tk.Frame(parent, bg=PANEL)
        bar.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        tk.Label(bar, text="🖥 PowerShell 终端", bg=PANEL, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side=tk.LEFT)
        RoundedButton(bar, text="🎨 颜色", bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                      font=("Microsoft YaHei UI", 8), padx=8, cursor="hand2",
                      command=self._open_color_panel).pack(side=tk.LEFT, padx=(8, 0))
        self._dir_sync_btn = tk.Button(
            bar, text="⇄ 本目录同步", command=self._dir_sync_show_detail,
            bg=self._DIR_SYNC_RED, fg="white", activebackground="#c0392b",
            activeforeground="white", relief=tk.FLAT, bd=0,
            font=("Microsoft YaHei UI", 8, "bold"), padx=10, pady=2,
            cursor="hand2")
        self._dir_sync_btn.pack(side=tk.LEFT, padx=(12, 0))
        self._ps_pin_btn = RoundedButton(
            bar, text="📌 固定放大", bg=ENTRY, fg="white", relief=tk.FLAT,
            font=("Microsoft YaHei UI", 8), padx=8, cursor="hand2",
            command=self._ps_toggle_pin)
        self._ps_pin_btn.pack(side=tk.LEFT, padx=(8, 0))
        self._ps_refresh_pin_btn()
        self._ps_bg_var = tk.StringVar(value=getattr(self, "_ps_bg", "auto"))
        self._ps_bg_btn = RoundedButton(
            bar, text="🎨 背景", bg=ENTRY, fg="white", relief=tk.FLAT,
            font=("Microsoft YaHei UI", 8), padx=8, cursor="hand2",
            command=self._ps_show_bg_menu)
        self._ps_bg_btn.pack(side=tk.LEFT, padx=(8, 0))
        RoundedButton(bar, text="⚙ 设置", bg="#454b63", fg="white",
                      relief=tk.FLAT, font=("Microsoft YaHei UI", 8), padx=8,
                      cursor="hand2", command=self._ps_open_settings).pack(side=tk.LEFT, padx=(4, 0))
        RoundedButton(bar, text="📋 粘贴", bg="#454b63", fg="white",
                      relief=tk.FLAT, font=("Microsoft YaHei UI", 8), padx=8,
                      cursor="hand2", command=self._ps_paste_clipboard).pack(side=tk.RIGHT)
        RoundedButton(bar, text="🌐 Windows Terminal", bg="#2b5f8f", fg="white",
                      relief=tk.FLAT, font=("Microsoft YaHei UI", 8), padx=8,
                      cursor="hand2",
                      command=lambda: self._ps_launch_claude_in_wt(self._ps_active)).pack(side=tk.RIGHT, padx=(0, 4))
        RoundedButton(bar, text="🔄 重启终端", bg="#454b63", fg="white",
                      relief=tk.FLAT, font=("Microsoft YaHei UI", 8), padx=8,
                      cursor="hand2", command=self._ps_restart).pack(side=tk.RIGHT)
        for n in range(12, 0, -1):
            b = RoundedButton(bar, text=str(n), bg=ENTRY, fg="white", relief=tk.FLAT,
                              font=("Microsoft YaHei UI", 8, "bold"), padx=6,
                              cursor="hand2", command=lambda n=n: self._ps_set_count(n))
            b.pack(side=tk.RIGHT, padx=(0, 3))
            self._ps_count_btns[n] = b
        tk.Label(bar, text="数量:", bg=PANEL, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).pack(side=tk.RIGHT, padx=(0, 2))

        # ── 终端切换条 ──
        self._ps_term_bar = tk.Frame(parent, bg=BG)
        self._ps_term_bar.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))

        # ── 宿主区：每个终端一个宿主 Frame，只 grid 激活的那个 ──
        self._ps_hosts_container = tk.Frame(parent, bg=CARD,
                                            highlightbackground=BORDER,
                                            highlightthickness=1)
        self._ps_hosts_container.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self._ps_hosts_container.rowconfigure(0, weight=1)
        self._ps_hosts_container.columnconfigure(0, weight=1)
        # 容器尺寸变化 → 防抖后按新宽高比重算最优行列（窗口拉伸自动换布局）
        self._ps_hosts_container.bind("<Configure>", self._ps_on_hosts_resize)

        self._ps_status_var = tk.StringVar(value="正在启动终端…")
        tk.Label(parent, textvariable=self._ps_status_var, bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).grid(
                 row=3, column=0, sticky="w", padx=8, pady=(0, 4))

        # 按持久化数量创建终端（进程惰性启动），默认激活终端 1
        self._ps_terminals = [self._ps_new_terminal(i) for i in range(self._ps_count)]
        self._ps_rebuild_term_buttons()
        self._ps_refresh_count_buttons()
        self._ps_apply_layout()
        self._ps_refresh_term_buttons()
        self._ps_light_schedule()
        self._ps_matrix_schedule(self._PS_MATRIX_IDLE_MS)
        self._ps_buffer_guard_schedule()
        self._ps_marker_schedule()
        self._ps_pin_hover_schedule()
        self.after(300, lambda: self._ps_start(0))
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
        try:
            _apply_theme_to_globals(new)
        except Exception:
            pass
        try:
            if getattr(self, "_ps_bg", "auto") == "auto" and getattr(self, "_ps_terminals", None):
                for _i in range(getattr(self, "_ps_count", 0)):
                    _t = self._ps_term(_i)
                    if _t and _t.get("started") and _t.get("hwnd"):
                        self._ps_set_background(_i)
        except Exception:
            pass
        self._active_app_palette = dict(new)
        self.configure(bg=new["BG"])
        if persist:
            try:
                self._save_config()
            except Exception:
                pass

    def _find_pwsh(self):
        """定位 pwsh.exe（PowerShell 7），找不到回退 powershell.exe（5.1）。"""
        import shutil
        for exe in ("pwsh", "powershell"):
            p = shutil.which(exe)
            if p:
                return p
        for p in (r"C:\Program Files\PowerShell\7\pwsh.exe",
                  r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"):
            if os.path.isfile(p):
                return p
        return None

    def _ps_enum_console_windows(self):
        """枚举当前所有类名 ConsoleWindowClass 的顶层窗口句柄。"""
        user32 = self._get_user32()
        result = set()
        WNDENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        @WNDENUMPROC
        def cb(hwnd, lparam):
            try:
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, cls, 64)
                if cls.value == "ConsoleWindowClass":
                    result.add(int(hwnd))
            except Exception:
                pass
            return True

        user32.EnumWindows(cb, 0)
        return result

    def _ps_find_new_console(self, before):
        for hwnd in self._ps_enum_console_windows():
            if hwnd not in before:
                return hwnd
        return None

    def _ps_term(self, idx=None):
        """返回指定（默认激活）终端状态 dict；越界/未建则 None。"""
        if idx is None:
            idx = self._ps_active
        try:
            return self._ps_terminals[idx]
        except (IndexError, TypeError):
            return None

    def _ps_focused_terminal(self):
        """返回当前持有键盘焦点的终端索引（含子窗口）；无则回退激活索引。"""
        try:
            info = _GUITHREADINFO()
            info.cbSize = ctypes.sizeof(_GUITHREADINFO)
            user32 = self._get_user32()
            if not user32.GetGUIThreadInfo(0, ctypes.byref(info)):
                return self._ps_active
            hwnd = int(info.hwndFocus) if info.hwndFocus else 0
            if not hwnd:
                return self._ps_active
            for i, t in enumerate(self._ps_terminals):
                root = t["hwnd"]
                if not root:
                    continue
                cur = hwnd
                for _ in range(8):
                    if cur == root:
                        return i
                    cur = user32.GetParent(cur)
                    if not cur:
                        break
        except Exception:
            pass
        return self._ps_active

    def _ps_agent_icon(self, kind, size=20):
        """缓存并返回 AI 工具图标 PhotoImage（PIL 生成，透明底）。"""
        cache = getattr(self, "_ps_agent_icons", None)
        if cache is None:
            cache = self._ps_agent_icons = {}
        key = (kind, size)
        if key not in cache:
            try:
                cache[key] = ImageTk.PhotoImage(_make_agent_icon(kind, size))
            except Exception:
                cache[key] = None
        return cache[key]

    def _ps_agent_button(self, parent, kind, label, command):
        """AI 工具图标按钮（只显示标志，省面积）；悬停状态栏显示名称与命令。"""
        photo = self._ps_agent_icon(kind, 20)
        try:
            bg = parent["bg"]
        except Exception:
            bg = CARD
        def tip():
            try:
                self._ps_status_var.set(f"▶ {label}：在当前终端项目路径运行 {kind}")
            except Exception:
                pass
        if photo is not None:
            b = tk.Button(parent, image=photo, command=command, bd=0,
                          relief=tk.FLAT, bg=bg, activebackground=ENTRY,
                          highlightthickness=0, padx=2, pady=0,
                          cursor="hand2", takefocus=0)
            b._keep_img = photo
            b.bind("<Enter>", lambda e, w=b: (w.configure(bg=ENTRY), tip()))
            b.bind("<Leave>", lambda e, w=b: w.configure(bg=bg))
        else:
            glyph = {"claude": "✻", "codebuddy": "☺", "codex": "⌬",
                     "opencode": "</>"}.get(kind, "AI")
            color = {"claude": "#d97757", "codebuddy": GREEN,
                     "codex": TEXT, "opencode": "#f59e0b"}.get(kind, TEXT)
            b = RoundedButton(parent, text=glyph, bg=color, fg="white",
                              relief=tk.FLAT, font=("Microsoft YaHei UI", 8, "bold"),
                              padx=4, pady=1, cursor="hand2", command=command)
            b.bind("<Enter>", lambda e: tip(), add="+")
        return b

    def _ps_new_terminal(self, idx):
        """新建一个终端：外层 cell（标题行[含备注/路径/AI按钮] + 宿主 Frame）+ 状态 dict（进程惰性启动）。"""
        cell = tk.Frame(self._ps_hosts_container, bg=CARD)
        cell.rowconfigure(1, weight=1)
        cell.columnconfigure(0, weight=1)
        hdr = tk.Frame(cell, bg=CARD)
        hdr.grid(row=0, column=0, sticky="ew", padx=6, pady=(2, 1))
        # 状态灯（圆灯）：左键循环 无→进行中(绿红闪)→完成(绿)→问题(红)；右键直接选
        light = tk.Canvas(hdr, width=18, height=18, bg=CARD,
                          highlightthickness=0, cursor="hand2")
        light.pack(side=tk.LEFT, padx=(0, 4))
        light.bind("<Button-1>", lambda e, i=idx: self._ps_light_cycle(i))
        light.bind("<Button-3>", lambda e, i=idx: self._ps_light_menu(i, e))
        # 右到左排：OpenCode → Codex → CodeBuddy → Claude（图标按钮省面积，与 Linux 版一致）
        self._ps_agent_button(hdr, "opencode", "OpenCode",
                              lambda i=idx: self._ps_on_agent_btn(i, "opencode")).pack(
            side=tk.RIGHT, padx=(0, 2))
        self._ps_agent_button(hdr, "codex", "Codex",
                              lambda i=idx: self._ps_on_agent_btn(i, "codex")).pack(
            side=tk.RIGHT, padx=(0, 2))
        self._ps_agent_button(hdr, "codebuddy", "CodeBuddy",
                              lambda i=idx: self._ps_on_codebuddy_btn(i)).pack(
            side=tk.RIGHT, padx=(0, 2))
        self._ps_agent_button(hdr, "claude", "Claude",
                              lambda i=idx: self._ps_run_claude_button(i)).pack(
            side=tk.RIGHT, padx=(0, 2))
        # 路径与 ✎ 并入标题行（AI 按钮这一行），不再单独占一行，省出终端垂直面积
        edit_b = tk.Label(hdr, text="✎", bg=CARD, fg=DIM,
                          font=("Microsoft YaHei UI", 8), cursor="hand2")
        edit_b.pack(side=tk.RIGHT, padx=(2, 4))
        edit_b.bind("<Button-1>", lambda e, i=idx: self._ps_pick_project_path(i))
        note = tk.Label(hdr, bg=CARD, fg=DIM, anchor="w",
                        font=("Microsoft YaHei UI", 8), cursor="hand2")
        note.pack(side=tk.LEFT, fill=tk.X, expand=False)
        note.bind("<Button-1>", lambda e, i=idx: self._ps_edit_note(i))
        # 子项目路径：双击文字 → cd 该路径并运行 claude；右键菜单；✎ → 选择/更换目录
        path_lbl = tk.Label(hdr, bg=ENTRY, fg=DIM, anchor="w", padx=5, pady=1,
                            font=("Microsoft YaHei UI", 8), cursor="hand2")
        path_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))
        path_lbl.bind("<Double-Button-1>", lambda e, i=idx: self._ps_on_path_dblclick(i))
        path_lbl.bind("<Button-3>", lambda e, i=idx: self._ps_path_menu(i, e))
        path_lbl.bind("<Enter>", lambda e, i=idx: self._ps_show_full_path(i))
        # 主体：左标记轨道（AI 回复）+ 内嵌控制台宿主 Frame + 右标记轨道（我的提问）
        body = tk.Frame(cell, bg=CARD)
        body.grid(row=1, column=0, sticky="nsew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=0)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=0)
        left_rail = tk.Canvas(body, width=16, bg=CARD, highlightthickness=0,
                              cursor="hand2", takefocus=0)
        left_rail.grid(row=0, column=0, sticky="ns")
        host = tk.Frame(body, bg=CARD)
        host.grid(row=0, column=1, sticky="nsew")
        right_rail = tk.Canvas(body, width=16, bg=CARD, highlightthickness=0,
                               cursor="hand2", takefocus=0)
        right_rail.grid(row=0, column=2, sticky="ns")
        for _side, _rail in (("a", left_rail), ("q", right_rail)):
            _rail.bind("<Configure>",
                       lambda e, i=idx, s=_side: self._ps_rail_draw(i, s))
            _rail.bind("<Motion>",
                       lambda e, i=idx, s=_side: self._ps_rail_hover(i, s, e))
            _rail.bind("<Leave>",
                       lambda e, i=idx, s=_side: self._ps_rail_leave(i, s))
            _rail.bind("<Button-1>",
                       lambda e, i=idx, s=_side: self._ps_rail_click(i, s, e))
            _rail.bind("<Button-3>",
                       lambda e, i=idx: self._ps_path_menu(i, e))
        matrix = tk.Canvas(cell, bg="#000000", highlightthickness=0, bd=0,
                           takefocus=0)
        matrix.bind("<Button-1>", lambda e, i=idx: self._ps_matrix_dismiss(i))
        matrix.bind("<Configure>",
                    lambda e, i=idx: self._ps_matrix_resize(i, e.width, e.height))
        t = {"cell": cell, "note_label": note, "path_label": path_lbl,
             "light": light, "matrix": matrix, "hdr": hdr, "edit_btn": edit_b,
             "matrix_active": False, "matrix_dismissed": False,
             "matrix_cols": None, "matrix_geom": None,
             "left_rail": left_rail, "right_rail": right_rail,
             "transcript_key": None, "transcript": "", "turns": [],
             "marker_sig": None, "rail_ys": {}, "rail_hover": None,
             "rail_active": None, "jumping": False,
             "agent_started_ts": 0.0, "cur_path": "",
             "host_frame": host,
             "host_hwnd": None, "hwnd": None, "process": None,
             "orig_parent": None, "orig_style": None, "orig_exstyle": None,
             "status": "未启动", "started": False, "font_size": None,
             "agent": "", "hook_state": ""}
        hdr.bind("<Configure>", lambda e, i=idx: self._ps_on_hdr_resize(i))
        host.bind("<Configure>", lambda e, i=idx: self._ps_on_resize(i))
        host.bind("<Button-1>", lambda e, i=idx: self._ps_select_focus(i))
        self._ps_refresh_note_text(t, idx)
        self._ps_refresh_path_text(t, idx)
        self._ps_refresh_light(t, idx)
        return t

    # ── 终端状态灯（圆灯）：""无 / ongoing 绿红闪烁 / done 绿 / issue 红 ──

    _PS_LIGHT_GREEN = "#2ecc71"
    _PS_LIGHT_RED = "#e74c3c"
    _PS_LIGHT_OFF = "#4a5066"
    _PS_LIGHT_ORDER = ["", "ongoing", "done", "issue"]
    # 完成后外圈跑马灯绿色边框（track=底轨暗绿，run=绕圈亮绿）
    # ── 完成后：黑客帝国数字代码雨（整窗黑底绿码翻动）──
    _PS_MATRIX_MS = 50
    _PS_MATRIX_IDLE_MS = 120
    _PS_MATRIX_BG = "#000000"
    _PS_MATRIX_HEAD = "#d9ffe4"
    _PS_MATRIX_C1 = "#00ff66"
    _PS_MATRIX_C2 = "#00c853"
    _PS_MATRIX_C3 = "#0a6b2d"
    _PS_MATRIX_GLYPHS = ("ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉ"
                         "ﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜﾝ0123456789")

    def _ps_matrix_font(self):
        if getattr(self, "_ps_matrix_font_obj", None) is not None:
            return self._ps_matrix_font_obj
        import tkinter.font as tkfont
        try:
            fams = set(tkfont.families())
        except Exception:
            fams = set()
        fam = None
        for cand in ("MS Gothic", "Microsoft YaHei UI", "Consolas", "Courier New"):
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
        self._ps_matrix_font_obj = f
        return f

    def _ps_matrix_schedule(self, delay=None):
        try:
            if getattr(self, "_ps_matrix_job", None):
                try:
                    self.after_cancel(self._ps_matrix_job)
                except Exception:
                    pass
            self._ps_matrix_job = self.after(
                self._PS_MATRIX_MS if delay is None else delay,
                self._ps_matrix_tick)
        except Exception:
            self._ps_matrix_job = None

    def _ps_matrix_kick(self):
        try:
            if getattr(self, "_ps_matrix_job", None):
                try:
                    self.after_cancel(self._ps_matrix_job)
                except Exception:
                    pass
            self._ps_matrix_job = self.after(0, self._ps_matrix_tick)
        except Exception:
            pass

    def _ps_matrix_init_cols(self, idx, w, h, t=None):
        if t is None:
            try:
                t = self._ps_terminals[idx]
            except Exception:
                return
        font = self._ps_matrix_font()
        try:
            cw = max(10, int(font.measure("0") * 1.55)) if font else 12
            ch = max(13, int(font.metrics("linespace")) + 1) if font else 16
        except Exception:
            cw, ch = 12, 16
        ncols = max(1, int(w // cw))
        rows = max(2, int(h // ch) + 2)
        glyphs = self._PS_MATRIX_GLYPHS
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

    def _ps_matrix_start(self, idx, t=None):
        if t is None:
            try:
                t = self._ps_terminals[idx]
            except Exception:
                return False
        c = (t or {}).get("matrix")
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
        w = max(int(c.winfo_width()), int(t["cell"].winfo_width()))
        h = max(int(c.winfo_height()), int(t["cell"].winfo_height()))
        if w < 24 or h < 24:
            return False
        t["matrix_active"] = True
        self._ps_matrix_init_cols(idx, w, h, t)
        return True

    def _ps_matrix_stop(self, idx, t=None):
        if t is None:
            try:
                t = self._ps_terminals[idx]
            except Exception:
                return
        if not t:
            return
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

    def _ps_matrix_dismiss(self, idx):
        try:
            t = self._ps_terminals[idx]
        except Exception:
            return
        t["matrix_dismissed"] = True
        self._ps_matrix_stop(idx, t)
        try:
            self._ps_activate(idx)
        except Exception:
            pass

    def _ps_matrix_resize(self, idx, w, h):
        try:
            t = self._ps_terminals[idx]
        except Exception:
            return
        if not t.get("matrix_active"):
            return
        geom = t.get("matrix_geom")
        if geom and abs(geom[0] - w) <= 2 and abs(geom[1] - h) <= 2:
            return
        if w >= 24 and h >= 24:
            self._ps_matrix_init_cols(idx, w, h, t)

    def _ps_matrix_draw(self, idx, dt, t=None):
        if t is None:
            try:
                t = self._ps_terminals[idx]
            except Exception:
                return
        c = (t or {}).get("matrix")
        cols = t.get("matrix_cols")
        geom = t.get("matrix_geom")
        if c is None or not cols or not geom:
            return
        w, h, cw, ch, font, rows = geom
        glyphs = self._PS_MATRIX_GLYPHS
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

                draw_seg(0, 0, self._PS_MATRIX_HEAD)
                draw_seg(1, 3, self._PS_MATRIX_C1)
                draw_seg(4, 7, self._PS_MATRIX_C2)
                draw_seg(8, length - 1, self._PS_MATRIX_C3)
        except Exception:
            pass

    def _ps_matrix_tick(self):
        self._ps_matrix_job = None
        active = False
        try:
            now = time.time()
            last = float(getattr(self, "_ps_matrix_last", now) or now)
            dt = max(0.0, min(0.2, now - last))
            self._ps_matrix_last = now
            terms = getattr(self, "_ps_terminals", None) or []
            states = getattr(self, "_ps_light_states", []) or []
            n = min(int(getattr(self, "_ps_count", 1)), len(terms))
            for i, t in enumerate(terms):
                st = states[i] if (i < n and i < len(states)) else ""
                if st != "done":
                    if t.get("matrix_dismissed"):
                        t["matrix_dismissed"] = False
                    if t.get("matrix_active"):
                        self._ps_matrix_stop(i, t)
                    continue
                if t.get("matrix_dismissed"):
                    continue
                active = True
                if not t.get("matrix_active"):
                    if not self._ps_matrix_start(i, t):
                        continue
                self._ps_matrix_draw(i, dt, t)
        except Exception:
            pass
        self._ps_matrix_schedule(self._PS_MATRIX_MS if active
                                 else self._PS_MATRIX_IDLE_MS)

    def _ps_light_cycle(self, idx, event=None):
        cur = self._ps_light_states[idx] if idx < len(self._ps_light_states) else ""
        try:
            nxt = self._PS_LIGHT_ORDER[
                (self._PS_LIGHT_ORDER.index(cur) + 1) % len(self._PS_LIGHT_ORDER)]
        except ValueError:
            nxt = "ongoing"
        self._ps_set_light(idx, nxt)

    def _ps_set_light(self, idx, state):
        if idx >= len(self._ps_light_states):
            self._ps_light_states.extend([""] * (idx + 1 - len(self._ps_light_states)))
        self._ps_light_states[idx] = state
        t = self._ps_term(idx)
        if t:
            self._ps_refresh_light(t, idx)
        try:
            self._save_config()
        except Exception:
            pass
        label = {"ongoing": "进行中（绿红闪烁）", "done": "完成（绿）",
                 "issue": "问题（红）", "": "无状态"}.get(state, state)
        if t:
            t["status"] = f"🟢🔴 终端 {idx + 1} 状态灯：{label}"
            if idx == self._ps_active:
                try:
                    self._ps_status_var.set(t["status"])
                except Exception:
                    pass

    def _ps_refresh_light(self, t, idx):
        """重绘终端 idx 的圆形状态灯（t 为终端 dict，创建期也可直接调用）。"""
        if not t or not t.get("light"):
            return
        state = self._ps_light_states[idx] if idx < len(self._ps_light_states) else ""
        c = t["light"]
        try:
            c.delete("all")
            if state == "ongoing":
                color = (self._PS_LIGHT_GREEN if getattr(self, "_ps_light_phase", False)
                         else self._PS_LIGHT_RED)
            elif state == "done":
                color = self._PS_LIGHT_GREEN
            elif state == "issue":
                color = self._PS_LIGHT_RED
            else:
                color = self._PS_LIGHT_OFF
            c.create_oval(1, 1, 17, 17, outline=color, width=2)
            c.create_oval(4, 4, 14, 14, fill=color, outline=color)
        except Exception:
            pass
        if (self._ps_light_states[idx]
                if idx < len(self._ps_light_states) else "") == "done":
            self._ps_matrix_kick()
        else:
            self._ps_matrix_stop(idx, t)

    def _ps_light_menu(self, idx, event):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="🟢 完成", command=lambda: self._ps_set_light(idx, "done"))
        menu.add_command(label="🔴 问题", command=lambda: self._ps_set_light(idx, "issue"))
        menu.add_command(label="🟢🔴 进行中（闪烁）",
                         command=lambda: self._ps_set_light(idx, "ongoing"))
        menu.add_separator()
        menu.add_command(label="⚪ 无状态", command=lambda: self._ps_set_light(idx, ""))
        self._ps_freeze_menu(menu)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        except Exception:
            self._ps_unfreeze_menu(menu)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
            try:
                if not menu.winfo_ismapped():
                    self._ps_unfreeze_menu(menu)
            except Exception:
                self._ps_unfreeze_menu(menu)

    def _ps_light_schedule(self):
        try:
            self._ps_light_job = self.after(500, self._ps_light_tick)
        except Exception:
            pass

    def _ps_light_tick(self):
        self._ps_light_job = None
        self._ps_light_phase = not getattr(self, "_ps_light_phase", False)
        try:
            for i, t in enumerate(getattr(self, "_ps_terminals", []) or []):
                self._ps_poll_hook_state(i)
                st = self._ps_light_states[i] if i < len(self._ps_light_states) else ""
                if st == "ongoing":
                    self._ps_refresh_light(t, i)
        except Exception:
            pass
        self._ps_light_schedule()

    # ── Claude Code hooks：自动同步终端状态灯 ──
    #   claude 工作(UserPromptSubmit/PreToolUse/PostToolUse) → working（绿红闪）
    #   claude 完成(Stop) → done（绿）
    #   需要用户处理(Notification: permission_prompt/elicitation_dialog / PostToolUseFailure) → blocked（红）
    #   会话退出(SessionEnd) → idle（灭）
    #   启动 claude 时用 --settings 传临时 hooks 文件（不改全局 ~/.claude/settings.json）；
    #   终端环境变量 BJZY_TERM_STATE 指向本终端状态文件，hooks 写入，本程序 500ms 轮询读取。

    # 写入状态文件的 hook 脚本（由 claude/codebuddy/codex 的 hook 调用）：
    #   stdin 收到 hook 事件 JSON；argv[1] 为映射后的状态或事件名。
    _PS_HOOK_SCRIPT = '''import json, os, sys, time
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
# 记录 claude/codebuddy 会话元数据（session_id / transcript_path），供侧边问答标记定位 JSONL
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

    def _ps_hook_python(self):
        import shutil
        exe = sys.executable or ""
        base = os.path.basename(exe).lower()
        if exe and base.startswith("python") and not getattr(sys, "frozen", False):
            return exe
        return (shutil.which("python") or shutil.which("python3")
                or shutil.which("py"))

    def _ps_hook_settings_path(self, idx):
        """生成临时 claude --settings 文件（含状态 hooks），返回路径；失败返回 None。"""
        import json
        import tempfile
        try:
            py = self._ps_hook_python()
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
            if old != self._PS_HOOK_SCRIPT:
                with open(script, "w", encoding="utf-8") as f:
                    f.write(self._PS_HOOK_SCRIPT)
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
            print("[PS] 生成 claude 状态 hook 设置失败:", e)
            return None

    def _ps_ensure_hook_script(self):
        import tempfile
        try:
            py = self._ps_hook_python()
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
            if old != self._PS_HOOK_SCRIPT:
                with open(script, "w", encoding="utf-8") as f:
                    f.write(self._PS_HOOK_SCRIPT)
            return py, script
        except Exception:
            return None, None

    def _ps_codex_hook_args(self):
        try:
            py, script = self._ps_ensure_hook_script()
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
            print("[PS] 生成 codex hooks 参数失败:", e)
            return []

    _PS_OPENCODE_PLUGIN = r'''import fs from "node:fs"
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

    def _ps_opencode_plugin_path(self):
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
            if old != self._PS_OPENCODE_PLUGIN:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(self._PS_OPENCODE_PLUGIN)
            return p
        except Exception as e:
            print("[PS] 生成 opencode 状态插件失败:", e)
            return None

    def _ps_state_file(self, idx):
        import tempfile
        d = os.path.join(tempfile.gettempdir(), "bjzy_term_states")
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        return os.path.join(d, f"term_{os.getpid()}_{idx}.state")

    def _ps_poll_hook_state(self, idx):
        """轮询本终端状态文件（claude hooks 写入）→ 自动更新状态灯。"""
        terms = getattr(self, "_ps_terminals", []) or []
        t = terms[idx] if idx < len(terms) else None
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
        if idx >= len(self._ps_light_states):
            self._ps_light_states.extend([""] * (idx + 1 - len(self._ps_light_states)))
        self._ps_light_states[idx] = mapped
        self._ps_refresh_light(t, idx)
        try:
            self._save_config()
        except Exception:
            pass
        label = {"ongoing": "进行中（绿红闪烁）", "done": "完成（绿）",
                 "issue": "问题（红）", "": "无状态"}.get(mapped, mapped)
        if st in ("working", "done", "blocked", "idle"):
            who = t.get("agent") or "AI"
            t["status"] = f"🟢🔴 终端 {idx + 1} {who}：{label}"
            if idx == self._ps_active:
                try:
                    self._ps_status_var.set(t["status"])
                except Exception:
                    pass

    def _ps_set_status(self, msg):
        try:
            self._ps_status_var.set(msg)
        except Exception:
            pass

    def _ps_select_focus(self, idx):
        """把 idx 设为激活终端并立即抢焦点（点击终端区域用，不重设尺寸避免抖动）。"""
        if idx < 0 or idx >= self._ps_count:
            return
        if (getattr(self, "_ps_pinned", False) and self._ps_count >= 2
                and idx != getattr(self, "_ps_zoom_idx", None)):
            self._ps_enter_pin_zoom(idx)
        self._ps_active = idx
        self._ps_refresh_term_buttons()
        t = self._ps_term()
        if not t:
            return
        self._ps_status_var.set(t["status"])
        if not t["started"]:
            self._ps_start(idx)
        else:
            self._ps_activate(idx)

    # ── 终端左右问答标记轨道（左=AI 回复 / 右=我的提问；悬停预览，点击跳转）──
    #   每终端卡片内嵌控制台左右各一条窄轨道：刻线按轮次顺序映射到轨道高度；
    #   数据来自 Claude/CodeBuddy JSONL 与 OpenCode SQLite 会话记录。

    _PS_MARKER_MS = 1000

    def _ps_marker_schedule(self):
        job = getattr(self, "_ps_marker_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._ps_marker_job = None
        try:
            self._ps_marker_job = self.after(self._PS_MARKER_MS,
                                             self._ps_marker_tick)
        except Exception:
            self._ps_marker_job = None

    def _ps_marker_tick(self):
        self._ps_marker_job = None
        try:
            if getattr(self, "_ps_tab_active", False):
                terms = getattr(self, "_ps_terminals", None) or []
                n = min(int(getattr(self, "_ps_count", 1)), len(terms))
                for i in range(n):
                    try:
                        self._ps_marker_refresh(i)
                    except Exception:
                        pass
        except Exception:
            pass
        self._ps_marker_schedule()

    def _ps_resolve_transcript(self, idx):
        """确定该终端当前对应的会话记录（claude/codebuddy JSONL）：优先 hooks 写下的 transcript_path，回退目录最新文件。"""
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return "", ""
        t = terms[idx]
        mode = t.get("agent") or ""
        path = t.get("cur_path") or ""
        if not path and idx < len(self._ps_paths):
            path = self._ps_paths[idx].strip()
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
        started = float(t.get("agent_started_ts") or 0.0)
        if mode == "codebuddy":
            tp = find_latest_codebuddy_transcript(
                path, min_mtime=(started - 3.0 if started else 0.0))
        else:
            tp = find_latest_claude_transcript(
                path, min_mtime=(started - 3.0 if started else 0.0))
        return tp, ("latest" if tp else "")

    def _ps_turns(self, idx, force=False):
        """读取并缓存该终端会话的 turns（按记录文件 mtime/size 判断是否变化）。"""
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return []
        t = terms[idx]
        mode = t.get("agent") or ""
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
            if not path and idx < len(self._ps_paths):
                path = self._ps_paths[idx].strip()
            started = float(t.get("agent_started_ts") or 0.0)
            min_ms = int(started * 1000) - 3000 if started else 0
            turns = parse_opencode_transcript(db, path, min_ms=min_ms)
            t["transcript_key"] = key
            t["transcript"] = db
            t["turns"] = turns
            return turns
        if mode not in ("claude", "codebuddy"):
            if t.get("turns") or t.get("transcript_key"):
                t["transcript_key"] = None
                t["transcript"] = ""
                t["turns"] = []
            return []
        tp, _src = self._ps_resolve_transcript(idx)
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

    def _ps_marker_refresh(self, idx, force=False):
        """会话 JSONL 有变化时重画该终端左右轨道上的标记。"""
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        turns = self._ps_turns(idx, force=force)
        last = turns[-1] if turns else None
        sig = (len(turns),
               len(last.get("q") or "") if last else 0,
               len(last.get("a") or "") if last else 0,
               (last.get("q_time") or "") if last else "")
        if force or sig != t.get("marker_sig"):
            t["marker_sig"] = sig
            for side in ("a", "q"):
                self._ps_rail_draw(idx, side)

    @staticmethod
    def _ps_rail(t, side):
        return t.get("left_rail" if side == "a" else "right_rail")

    @staticmethod
    def _ps_rail_ys(rail, n):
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

    def _ps_rail_draw(self, idx, side):
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        rail = self._ps_rail(t, side)
        if rail is None:
            return
        try:
            rail.delete("all")
            w = max(2, int(rail.winfo_width()))
        except Exception:
            return
        turns = t.get("turns") or []
        ys = self._ps_rail_ys(rail, len(turns))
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
    def _ps_rail_hit(t, side, y):
        ys = (t.get("rail_ys") or {}).get(side) or []
        if not ys:
            return None
        best_i, best_d = None, 1e9
        for i, yy in enumerate(ys):
            d = abs(y - yy)
            if d < best_d:
                best_i, best_d = i, d
        return best_i if best_d <= 6.0 else None

    def _ps_rail_hover(self, idx, side, event):
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        hit = self._ps_rail_hit(t, side, int(event.y))
        cur = t.get("rail_hover")
        nxt = (side, hit) if hit is not None else None
        if nxt == cur:
            return
        t["rail_hover"] = nxt
        self._ps_rail_draw(idx, side)
        if nxt is None:
            self._ps_rail_hide_tip()
        else:
            self._ps_rail_show_tip(idx, side, hit)

    def _ps_rail_leave(self, idx, side):
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        if t.get("rail_hover") is not None:
            t["rail_hover"] = None
            self._ps_rail_draw(idx, side)
        self._ps_rail_hide_tip()

    def _ps_rail_hide_tip(self):
        tip = getattr(self, "_ps_marker_tip", None)
        self._ps_marker_tip = None
        if tip is not None:
            try:
                tip.destroy()
            except Exception:
                pass

    @staticmethod
    def _ps_marker_preview(text, limit=180):
        s = re.sub(r"\s+", " ", (text or "")).strip()
        if len(s) > limit:
            s = s[:limit].rstrip() + "…"
        return s or "（空）"

    @staticmethod
    def _ps_agent_label(t):
        return {"claude": "Claude", "codebuddy": "CodeBuddy",
                "opencode": "OpenCode", "codex": "Codex"}.get(
                    (t or {}).get("agent") or "", "AI")

    def _ps_rail_show_tip(self, idx, side, ti):
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        turns = t.get("turns") or []
        if ti < 0 or ti >= len(turns):
            return
        turn = turns[ti]
        if side == "a":
            title = f"🤖 {self._ps_agent_label(t)} 回复 · 第 {ti + 1} 轮"
            tm = turn.get("a_time") or ""
            body = self._ps_marker_preview(turn.get("a"))
        else:
            title = f"🙋 我的提问 · 第 {ti + 1} 问"
            tm = turn.get("q_time") or ""
            body = self._ps_marker_preview(turn.get("q"))
        if tm:
            title += f"  {tm}"
        self._ps_rail_hide_tip()
        try:
            tip = tk.Toplevel(self)
            tip.withdraw()
            tip.overrideredirect(True)
            try:
                tip.attributes("-topmost", True)
            except Exception:
                pass
            frm = tk.Frame(tip, bg=PANEL, highlightbackground=ACCENT,
                           highlightthickness=1)
            frm.pack(fill=tk.BOTH, expand=True)
            tk.Label(frm, text=title, bg=PANEL, fg=ACCENT, anchor="w",
                     justify=tk.LEFT,
                     font=("Microsoft YaHei UI", 9, "bold")).pack(
                fill=tk.X, padx=8, pady=(6, 2))
            tk.Label(frm, text=body, bg=PANEL, fg=TEXT, anchor="w",
                     justify=tk.LEFT, wraplength=340,
                     font=("Microsoft YaHei UI", 9)).pack(
                fill=tk.X, padx=8, pady=(0, 2))
            tk.Label(frm, text="点击跳转到终端对应位置", bg=PANEL, fg=DIM,
                     anchor="w", font=("Microsoft YaHei UI", 8)).pack(
                fill=tk.X, padx=8, pady=(0, 5))
            px, py = self.winfo_pointerxy()
            tip.update_idletasks()
            tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            x = px + 16
            if x + tw > sw - 4:
                x = max(4, px - tw - 16)
            y = py + 12
            if y + th > sh - 4:
                y = max(4, py - th - 12)
            tip.geometry(f"+{int(x)}+{int(y)}")
            tip.deiconify()
            self._ps_marker_tip = tip
        except Exception:
            pass

    def _ps_rail_click(self, idx, side, event):
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        hit = self._ps_rail_hit(t, side, int(event.y))
        if hit is None:
            return
        self._ps_rail_hide_tip()
        t["rail_active"] = (side, hit)
        self._ps_rail_draw(idx, side)
        self._ps_marker_jump(idx, side, hit)

    # ── 标记点击跳转（Windows 控制台：读屏 + 注入翻页键 / 回滚缓冲定位）──

    @staticmethod
    def _pane_prompt_block(lines, norms, i):
        """提示符行 + 其后（最多3行）非提示符续行拼成的归一化块，避免串到下一轮提问。"""
        cand = norms[i]
        for j in range(i + 1, min(len(lines), i + 4)):
            if _pane_is_prompt_line(lines[j]):
                break
            cand += norms[j]
        return cand

    @classmethod
    def _pane_contains(cls, cap_raw, side, sig):
        if not cap_raw or not sig:
            return False
        lines = cap_raw.splitlines()
        if side == "q":
            norms = [_qa_match_norm(ln) for ln in lines]
            for i, ln in enumerate(lines):
                if _pane_is_prompt_line(ln):
                    cand = cls._pane_prompt_block(lines, norms, i)
                    if sig in cand:
                        return True
        return sig in _qa_match_norm(cap_raw)

    @classmethod
    def _pane_match_row(cls, cap_raw, side, sig):
        lines = cap_raw.splitlines()
        if side == "q":
            norms = [_qa_match_norm(ln) for ln in lines]
            for i, ln in enumerate(lines):
                if _pane_is_prompt_line(ln):
                    cand = cls._pane_prompt_block(lines, norms, i)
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

    def _ps_console_read_window(self, idx):
        """读取该终端当前可见窗口文本（失败/非 Windows 返回 None）。"""
        if os.name != "nt":
            return None
        t = self._ps_term(idx)
        if not t or not t.get("hwnd"):
            return None
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hout:
                return None
            csbi = _CONSOLE_SCREEN_BUFFER_INFO()
            if not k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(csbi)):
                return None
            left = max(0, int(csbi.srWindow.Left))
            top = max(0, int(csbi.srWindow.Top))
            right = min(int(csbi.dwSize.X) - 1, int(csbi.srWindow.Right))
            bottom = min(int(csbi.dwSize.Y) - 1, int(csbi.srWindow.Bottom))
            if right < left or bottom < top:
                return ""
            width = right - left + 1
            buf = ctypes.create_unicode_buffer(width + 1)
            nread = wintypes.DWORD(0)
            lines = []
            for y in range(top, bottom + 1):
                coord = _PS_COORD(left, y)
                ok = k32.ReadConsoleOutputCharacterW(
                    hout, ctypes.cast(buf, ctypes.c_void_p), width,
                    coord, ctypes.byref(nread))
                if not ok:
                    lines.append("")
                    continue
                s = buf.value[:nread.value] if nread.value else ""
                lines.append(s.rstrip())
            return "\n".join(lines)
        except Exception:
            return None
        finally:
            try:
                if hin:
                    k32.CloseHandle(hin)
                if hout:
                    k32.CloseHandle(hout)
            except Exception:
                pass
            try:
                self._ps_detach_console()
            except Exception:
                pass

    def _ps_console_send_key(self, idx, vk, ctrl=False):
        """向终端注入一个按键（keydown+keyup）；用于翻页键驱动 TUI 滚动。"""
        if os.name != "nt":
            return False
        t = self._ps_term(idx)
        if not t or not t.get("hwnd"):
            return False
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hin:
                return False
            recs = []
            for down in (True, False):
                r = _INPUT_RECORD()
                r.EventType = 0x0001
                ke = r.KeyEvent
                ke.bKeyDown = down
                ke.wRepeatCount = 1
                ke.wVirtualKeyCode = int(vk)
                ke.wVirtualScanCode = 0
                ke.UnicodeChar = "\x00"
                ke.dwControlKeyState = 0x0008 if ctrl else 0
                recs.append(r)
            arr = (_INPUT_RECORD * len(recs))(*recs)
            written = wintypes.DWORD()
            return bool(k32.WriteConsoleInputW(
                hin, arr, len(recs), ctypes.byref(written)))
        except Exception:
            return False
        finally:
            try:
                if hin:
                    k32.CloseHandle(hin)
                if hout:
                    k32.CloseHandle(hout)
            except Exception:
                pass
            try:
                self._ps_detach_console()
            except Exception:
                pass

    def _ps_console_jump_buffer(self, idx, side, sig):
        """在控制台回滚缓冲（含历史行）里找签名并直接把窗口滚到该行。
        适用于非 alt-screen 的命令行 AI（如 CodeBuddy）。返回 True 表示找到并已滚动。"""
        if os.name != "nt" or not sig:
            return False
        t = self._ps_term(idx)
        if not t or not t.get("hwnd"):
            return False
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hout:
                return False
            csbi = _CONSOLE_SCREEN_BUFFER_INFO()
            if not k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(csbi)):
                return False
            width = max(1, int(csbi.dwSize.X))
            total_rows = max(1, int(csbi.dwSize.Y))
            buf = ctypes.create_unicode_buffer(width + 1)
            nread = wintypes.DWORD(0)
            lines = []
            for y in range(total_rows):
                coord = _PS_COORD(0, y)
                ok = k32.ReadConsoleOutputCharacterW(
                    hout, ctypes.cast(buf, ctypes.c_void_p), width,
                    coord, ctypes.byref(nread))
                if not ok:
                    lines.append("")
                    continue
                s = buf.value[:nread.value] if nread.value else ""
                lines.append(s.rstrip())
            target = -1
            if side == "q":
                norms = [_qa_match_norm(ln) for ln in lines]
                for i, ln in enumerate(lines):
                    if _pane_is_prompt_line(ln):
                        cand = self._pane_prompt_block(lines, norms, i)
                        if sig in cand:
                            target = i
                            break
            if target < 0:
                target = self._pane_match_row("\n".join(lines), "a", sig)
            if target < 0:
                return False
            win_h = max(1, int(csbi.srWindow.Bottom) - int(csbi.srWindow.Top) + 1)
            max_top = max(0, total_rows - win_h)
            new_top = max(0, min(max_top, target - 2))
            rect = _SMALL_RECT()
            rect.Left = csbi.srWindow.Left
            rect.Right = csbi.srWindow.Right
            rect.Top = new_top
            rect.Bottom = new_top + win_h - 1
            return bool(k32.SetConsoleWindowInfo(hout, True, ctypes.byref(rect)))
        except Exception:
            return False
        finally:
            try:
                if hin:
                    k32.CloseHandle(hin)
                if hout:
                    k32.CloseHandle(hout)
            except Exception:
                pass
            try:
                self._ps_detach_console()
            except Exception:
                pass

    def _ps_jump_finish(self, idx, ti, label, ok, t):
        if t is not None:
            t["jumping"] = False
        if ok:
            self._ps_set_status(f"✅ 已跳转到第 {ti + 1} 轮 · {label}")
        else:
            self._ps_set_status(
                f"⚠ 未在终端里找到第 {ti + 1} 轮 · {label}（可能已滚出滚动缓存或仍在输出）")

    def _ps_jump_step(self, idx, side, ti, label, candidates, st):
        """异步单步：读屏 → 命中则可选对齐，否则 Ctrl+Home/PageDown 逐页扫描。"""
        t = self._ps_term(idx)
        if not t or not t.get("hwnd"):
            self._ps_jump_finish(idx, ti, label, False, t)
            return
        ci = st["ci"]
        if ci >= len(candidates):
            self._ps_jump_finish(idx, ti, label, False, t)
            return
        c_side, sig = candidates[ci]
        phase = st["phase"]
        if phase == "home_wait":
            st["phase"] = "scan"
            self.after(25, lambda: self._ps_jump_step(
                idx, side, ti, label, candidates, st))
            return
        if phase == "align_wait":
            raw = self._ps_console_read_window(idx) or ""
            if not self._pane_contains(raw, c_side, sig):
                self._ps_console_send_key(idx, 0x21)  # PageUp 回退
            self._ps_jump_finish(idx, ti, label, True, t)
            return
        raw = self._ps_console_read_window(idx)
        if raw is None:
            self._ps_jump_finish(idx, ti, label, False, t)
            return
        if self._pane_contains(raw, c_side, sig):
            try:
                row = self._pane_match_row(raw, c_side, sig)
                if row >= 15 and len(raw.splitlines()) >= 26:
                    self._ps_console_send_key(idx, 0x22)  # PageDown
                    st["phase"] = "align_wait"
                    self.after(30, lambda: self._ps_jump_step(
                        idx, side, ti, label, candidates, st))
                    return
            except Exception:
                pass
            self._ps_jump_finish(idx, ti, label, True, t)
            return
        if phase == "initial":
            st["phase"] = "scan"
            st["prev"] = None
            st["tries"] = 0
            self._ps_console_send_key(idx, 0x24, ctrl=True)  # Ctrl+Home 滚回顶部
            self.after(70, lambda: self._ps_jump_step(
                idx, side, ti, label, candidates, st))
            return
        # scan
        if st.get("prev") is not None and raw == st.get("prev"):
            # 本候选扫到底：换下一个候选
            st["ci"] += 1
            st["phase"] = "initial"
            st["prev"] = None
            st["tries"] = 0
            if st["ci"] < len(candidates):
                self._ps_console_send_key(idx, 0x24, ctrl=True)
                self.after(70, lambda: self._ps_jump_step(
                    idx, side, ti, label, candidates, st))
            else:
                self._ps_jump_finish(idx, ti, label, False, t)
            return
        st["prev"] = raw
        st["tries"] += 1
        if st["tries"] > 500:
            st["ci"] += 1
            st["phase"] = "initial"
            st["prev"] = None
            st["tries"] = 0
            if st["ci"] < len(candidates):
                self.after(10, lambda: self._ps_jump_step(
                    idx, side, ti, label, candidates, st))
            else:
                self._ps_jump_finish(idx, ti, label, False, t)
            return
        self._ps_console_send_key(idx, 0x22)  # PageDown
        self.after(25, lambda: self._ps_jump_step(
            idx, side, ti, label, candidates, st))

    def _ps_marker_jump(self, idx, side, ti):
        """点击标记：把终端滚动到第 ti 轮对应位置。"""
        terms = getattr(self, "_ps_terminals", None) or []
        if idx < 0 or idx >= len(terms):
            return
        t = terms[idx]
        if not t.get("hwnd"):
            self._ps_set_status("⚠ 该终端尚未启动，无法跳转")
            return
        if t.get("jumping"):
            return
        if os.name != "nt":
            self._ps_set_status("⚠ 标记跳转仅支持 Windows 嵌入控制台")
            return
        turns = self._ps_turns(idx, force=True)
        if ti < 0 or ti >= len(turns):
            return
        self._ps_marker_refresh(idx, force=True)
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
            self._ps_set_status(f"⚠ 第 {ti + 1} 轮没有可定位的文字")
            return
        label = (f"{self._ps_agent_label(t)} 回复"
                 if side == "a" else "我的提问")
        mode = t.get("agent") or ""
        t["jumping"] = True
        self._ps_set_status(f"🔎 正在跳转到第 {ti + 1} 轮 · {label}…")
        if mode == "codebuddy":
            ok = False
            try:
                sig = _qa_match_norm(turn.get("q") if side == "q" else turn.get("a"))
                sig = sig[:20 if side == "q" else 14]
                if sig:
                    ok = self._ps_console_jump_buffer(idx, side, sig)
                if not ok and side == "a":
                    sig_q = _qa_match_norm(turn.get("q") or "")[:20]
                    if sig_q:
                        ok = self._ps_console_jump_buffer(idx, "q", sig_q)
            except Exception:
                ok = False
            self._ps_jump_finish(idx, ti, label, ok, t)
            return
        st = {"ci": 0, "phase": "initial", "prev": None, "tries": 0}
        self._ps_jump_step(idx, side, ti, label, candidates, st)

    _PS_PATH_DISPLAY_MAX = 24
    _PS_PATH_LABEL_WIDTH = 28

    @staticmethod
    def _ps_short_path_label(path, max_units=24):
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

    def _ps_show_full_path(self, idx):
        path = self._ps_paths[idx].strip() if idx < len(self._ps_paths) else ""
        if not path:
            return
        msg = f"📁 终端 {idx + 1} 完整路径：{path}"
        t = self._ps_term(idx)
        if t:
            t["status"] = msg
        try:
            self._ps_status_var.set(msg)
        except Exception:
            pass

    def _ps_fit_header_text(self, idx, t=None):
        """按卡片实际像素宽度截断备注/路径文字（与 Linux 版一致）。
        长文字若不截断，会撑大 grid 列的最小请求宽度 → 终端数量多时内容溢出/挤压。"""
        t = t or self._ps_term(idx)
        if not t:
            return
        note = t.get("note_label")
        path_lbl = t.get("path_label")
        hdr = t.get("hdr")
        try:
            raw_note = self._ps_notes[idx].strip()
        except (IndexError, AttributeError):
            raw_note = ""
        try:
            raw_path = self._ps_paths[idx].strip()
        except (IndexError, AttributeError):
            raw_path = ""
        note_full = ("🔖 " + raw_note) if raw_note else "✎ 点此添加备注"
        path_full = ("📁 " + self._ps_short_path_label(raw_path, self._PS_PATH_DISPLAY_MAX)
                     if raw_path else "📁 双击选择路径")
        inner = 0
        try:
            inner = int(hdr.winfo_width()) if hdr is not None else 0
            if inner < 60:
                inner = int(t["cell"].winfo_width()) - 12
        except Exception:
            inner = 0
        if not note or not path_lbl or not hdr or inner < 80:
            # 尚未布局（建卡片阶段）：先按固定上限显示，布局后 Configure 再精修
            if note:
                note.config(text=note_full, fg=TEXT if raw_note else DIM)
            if path_lbl:
                path_lbl.config(text=path_full,
                                fg="#6fb3ff" if raw_path else DIM)
            return
        try:
            import tkinter.font as tkfont
            fonts = t.get("_hdr_fonts")
            if fonts is None:
                fonts = (tkfont.Font(font=note.cget("font")),
                         tkfont.Font(font=path_lbl.cget("font")))
                t["_hdr_fonts"] = fonts
            nf, pf = fonts
            fixed = 0
            for ch in hdr.winfo_children():
                if ch in (note, path_lbl):
                    continue
                fixed += int(ch.winfo_reqwidth())
            # 灯/图标按钮/✎/路径标签的 pack padx 合计 ≈ 22
            avail = max(16, inner - fixed - 22)

            def _ellipsis(font, text, cap):
                if font.measure(text) <= cap:
                    return text
                lo, hi = 0, len(text)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if font.measure(text[:mid].rstrip() + "…") <= cap:
                        lo = mid
                    else:
                        hi = mid - 1
                return (text[:lo].rstrip() + "…") if lo > 0 else "…"

            # 备注最多占 35% 可用宽度；路径用剩余宽度按像素截断
            note_cap = max(nf.measure("✎"), int(avail * 0.35))
            note_txt = _ellipsis(nf, note_full, note_cap)
            path_avail = max(pf.measure("📁"),
                             avail - nf.measure(note_txt) - 6)
            if raw_path:
                path_txt = "📁"
                for units in range(self._PS_PATH_DISPLAY_MAX, 0, -1):
                    cand = "📁 " + self._ps_short_path_label(raw_path, units)
                    if pf.measure(cand) <= path_avail:
                        path_txt = cand
                        break
            else:
                path_txt = "📁"
                for cand in ("📁 双击选择路径", "📁 选择路径", "📁"):
                    if pf.measure(cand) <= path_avail:
                        path_txt = cand
                        break
        except Exception:
            note_txt, path_txt = note_full, path_full
        if str(note.cget("text")) != note_txt:
            note.config(text=note_txt, fg=TEXT if raw_note else DIM)
        if str(path_lbl.cget("text")) != path_txt:
            path_lbl.config(text=path_txt, fg="#6fb3ff" if raw_path else DIM)

    def _ps_on_hdr_resize(self, idx):
        """标题行宽度变化 → 防抖后按新宽度重截断备注/路径。"""
        t = self._ps_term(idx)
        if not t:
            return
        job = t.get("hdr_job")
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        def _run():
            t["hdr_job"] = None
            try:
                self._ps_fit_header_text(idx, t)
            except Exception:
                pass
        try:
            t["hdr_job"] = self.after(20, _run)
        except Exception:
            t["hdr_job"] = None

    def _ps_refresh_header_texts(self):
        """布局/窗口尺寸变化后重刷所有可见终端标题行的备注与路径截断。"""
        terms = getattr(self, "_ps_terminals", None) or []
        n = min(max(1, min(12, int(getattr(self, "_ps_count", 1)))), len(terms))
        for i in range(n):
            try:
                self._ps_fit_header_text(i)
            except Exception:
                pass

    def _ps_refresh_path_text(self, t, idx):
        """把终端 idx 的子项目路径显示到路径行（只显示末级文件夹名；空路径显示提示）。"""
        self._ps_fit_header_text(idx, t)

    def _ps_pick_project_path(self, idx):
        """选择该终端的子项目路径并持久化。"""
        t = self._ps_term(idx)
        if not t:
            return
        old = self._ps_paths[idx] if idx < len(self._ps_paths) else ""
        init = old if (old and os.path.isdir(old)) else os.path.expanduser("~")
        path = filedialog.askdirectory(
            parent=self, title=f"终端 {idx + 1} 子项目路径", initialdir=init,
            mustexist=True)
        if not path:
            return
        path = os.path.normpath(path)
        if idx >= len(self._ps_paths):
            self._ps_paths.extend([""] * (idx + 1 - len(self._ps_paths)))
        self._ps_paths[idx] = path
        self._ps_refresh_path_text(t, idx)
        self._save_config()

    def _ps_build_term_menu(self, idx):
        """终端/路径右键菜单：粘贴到该终端 + 子项目路径与 AI 运行入口。"""
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="📋 粘贴",
                         command=lambda i=idx: self._ps_paste_clipboard_to(i))
        menu.add_separator()
        full_path = self._ps_paths[idx].strip() if idx < len(self._ps_paths) else ""
        menu.add_command(label=f"📁 {full_path or '(未设置路径)'}",
                         state="disabled", command=lambda: None)
        menu.add_command(label="选择/更换子项目路径…",
                         command=lambda: self._ps_pick_project_path(idx))
        menu.add_command(label="清除路径", command=lambda: self._ps_clear_project_path(idx))
        menu.add_separator()
        menu.add_command(label="🌐 在 Windows Terminal 中运行 Claude（图标完整）",
                         command=lambda: self._ps_launch_claude_in_wt(idx))
        menu.add_command(label="🤖 运行 codebuddy（WorkBuddy）",
                         command=lambda: self._ps_on_codebuddy_btn(idx))
        menu.add_command(label="🧩 运行 codex",
                         command=lambda: self._ps_on_agent_btn(idx, "codex"))
        menu.add_command(label="🧩 运行 opencode",
                         command=lambda: self._ps_on_agent_btn(idx, "opencode"))
        return menu

    def _ps_path_menu(self, idx, event):
        """右键路径行：弹出终端右键菜单。"""
        menu = self._ps_build_term_menu(idx)
        self._ps_freeze_menu(menu)
        try:
            menu.tk_popup(int(event.x_root), int(event.y_root))
        except Exception:
            self._ps_unfreeze_menu(menu)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
            try:
                if not menu.winfo_ismapped():
                    self._ps_unfreeze_menu(menu)
            except Exception:
                self._ps_unfreeze_menu(menu)

    def _ps_term_menu_at(self, idx, x_root, y_root):
        menu = self._ps_build_term_menu(idx)
        self._ps_freeze_menu(menu)
        try:
            menu.tk_popup(int(x_root), int(y_root))
        except Exception:
            self._ps_unfreeze_menu(menu)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
            try:
                if not menu.winfo_ismapped():
                    self._ps_unfreeze_menu(menu)
            except Exception:
                self._ps_unfreeze_menu(menu)

    def _ps_clear_project_path(self, idx):
        t = self._ps_term(idx)
        if not t or idx >= len(self._ps_paths):
            return
        self._ps_paths[idx] = ""
        self._ps_refresh_path_text(t, idx)
        self._save_config()

    def _ps_on_path_dblclick(self, idx):
        """双击路径行：空 → 选择目录；已设置 → 在该终端 cd 到路径并运行 claude。"""
        path = self._ps_paths[idx] if idx < len(self._ps_paths) else ""
        path = path.strip()
        if not path:
            self._ps_pick_project_path(idx)
            return
        if not os.path.isdir(path):
            messagebox.showwarning(
                f"终端 {idx + 1} 子项目路径",
                f"路径不存在：\n{path}\n\n请点 ✎ 重新选择。", parent=self)
            return
        self._ps_run_claude_in_project(idx, path)

    def _ps_find_wt(self):
        """定位 Windows Terminal 的 wt.exe；找不到返回 None。"""
        import shutil
        for name in ("wt", "wt.exe"):
            p = shutil.which(name)
            if p:
                return p
        la = os.environ.get("LOCALAPPDATA", "")
        if la:
            p = os.path.join(la, "Microsoft", "WindowsApps", "wt.exe")
            if os.path.isfile(p):
                return p
        return None

    def _ps_launch_claude_in_wt(self, idx=None, path=None):
        """在 Windows Terminal 新窗口中运行 claude（推荐：现代渲染器 DirectWrite
        有字体回退，Claude 图标完整；按可见宽度自动换行不溢出；仍通过同一 hooks
        状态文件联动本终端的圆形状态灯）。经典 conhost 嵌不进去的正是这个渲染器。"""
        import base64
        idx = self._ps_active if idx is None else idx
        t = self._ps_term(idx)
        if not t:
            return
        if path is None:
            path = self._ps_paths[idx].strip() if idx < len(self._ps_paths) else ""
        path = (path or "").strip()
        if not path:
            path = os.path.expanduser("~")
        if not os.path.isdir(path):
            messagebox.showwarning(
                f"终端 {idx + 1} 子项目路径",
                f"路径不存在：\n{path}\n\n请点 ✎ 重新选择。", parent=self)
            return
        wt = self._ps_find_wt()
        if not wt:
            messagebox.showinfo(
                "未找到 Windows Terminal",
                "未找到 wt.exe（Windows Terminal）。\n\n"
                "请先从微软商店安装「Windows 终端」，安装后即可右键路径行"
                "选择「在 Windows Terminal 中运行 Claude」。", parent=self)
            return
        shell = self._find_pwsh() or "pwsh.exe"
        # 状态文件 + claude hooks（与嵌入终端共用同一套状态灯联动）
        sf = t.get("state_file") or self._ps_state_file(idx)
        try:
            with open(sf, "w", encoding="utf-8") as f:
                f.write("")
        except Exception:
            pass
        t["state_file"] = sf
        t["hook_state"] = ""
        hset = self._ps_hook_settings_path(idx)

        def _sq(s):
            return str(s).replace("'", "''")

        # Windows Terminal 可能由已运行的进程托管新窗口，环境变量不一定透传：
        # 把 BJZY_TERM_STATE 和完整 PATH 直接写进 PowerShell 命令里，
        # 不依赖已运行 wt 进程的旧环境。
        env = _env_with_cli_path(dict(os.environ))
        # 先解析绝对路径（必要时会刷新目录缓存），再按最新目录拼 PATH
        claude_exe = _resolve_cli_exe("claude", env)
        if claude_exe:
            env = _env_with_cli_path(dict(os.environ))
        parts = ["$env:BJZY_TERM_STATE = '" + _sq(sf) + "'"]
        # 运行 claude 的终端固定纯黑底浅色字（OSC 11/10 设置终端默认背景/前景）
        parts.append("try { [Console]::Write([char]27 + ']11;#000000' + [char]7"
                     " + [char]27 + ']10;#e9eaf5' + [char]7) } catch {}")
        full_path = env.get("PATH") or env.get("Path") or ""
        if full_path:
            parts.append("$env:Path = '" + _sq(full_path) + ";' + $env:Path")
        parts.append("Set-Location -LiteralPath '" + _sq(path) + "'")
        if hset:
            claude_args = ("--settings '" + _sq(hset)
                           + "' --permission-mode auto")
        else:
            claude_args = "--permission-mode auto"
        if claude_exe:
            # 绝对路径已解析：直接调用，不依赖子进程 PATH/profile
            parts.append("& " + _ps_quote(claude_exe) + " " + claude_args)
        else:
            branch, _ = _ps_cli_branch(
                "claude", claude_args, env,
                "[终端] 未找到 claude 命令，已进入项目目录，可手动运行 claude")
            parts.append(branch)
        ps_cmd = "; ".join(parts)
        enc = base64.b64encode(ps_cmd.encode("utf-16-le")).decode("ascii")
        cmd = [wt, "-d", path, shell, "-NoLogo", "-NoExit",
               "-EncodedCommand", enc]
        env["BJZY_TERM_STATE"] = sf
        try:
            subprocess.Popen(cmd, cwd=path, env=env)
        except Exception as e:
            messagebox.showerror(
                "Windows Terminal 启动失败", f"无法启动 {wt}：\n{e}", parent=self)
            return
        if idx >= len(self._ps_light_states):
            self._ps_light_states.extend([""] * (idx + 1 - len(self._ps_light_states)))
        self._ps_light_states[idx] = "ongoing"
        self._ps_refresh_light(t, idx)
        msg = f"🌐 已在 Windows Terminal 打开终端 {idx + 1} 的 Claude：{path}"
        t["status"] = msg
        if idx == self._ps_active:
            try:
                self._ps_status_var.set(msg)
            except Exception:
                pass
        try:
            self._save_config()
        except Exception:
            pass

    def _ps_run_claude_in_project(self, idx, path):
        """双击路径：在该终端槽位重启嵌入 PowerShell，cwd=项目路径并直接运行 claude
        （等价 Ubuntu 版内嵌终端 cd <path> && claude；不再向现有 shell 粘贴命令，
        避免终端正在跑 claude 时把命令打进 claude 输入框）。
        设置里勾选「双击路径用 Windows Terminal 运行 Claude」时改为在 Windows
        Terminal 打开（图标完整、自动换行）。"""
        t = self._ps_term(idx)
        if not t:
            return
        self._ps_active = idx
        self._ps_refresh_term_buttons()
        if getattr(self, "_ps_claude_in_wt", False):
            self._ps_launch_claude_in_wt(idx, path)
            return
        # 运行 claude = 项目进行中：自动点亮绿灯+红灯闪烁
        if idx >= len(self._ps_light_states):
            self._ps_light_states.extend([""] * (idx + 1 - len(self._ps_light_states)))
        self._ps_light_states[idx] = "ongoing"
        self._ps_refresh_light(t, idx)
        try:
            self._save_config()
        except Exception:
            pass
        self._ps_cleanup_terminal(idx, silent=True)
        self._ps_start(idx, cwd=path, run_claude=True)

    def _ps_run_claude_button(self, idx):
        """点终端卡片「🤖 claude」按钮：按该终端路径直接运行 claude（等同双击路径）。"""
        self._ps_on_path_dblclick(idx)

    def _ps_on_agent_btn(self, idx, agent):
        """点终端卡片 AI 工具图标：按该终端子项目路径直接运行对应 CLI。"""
        path = self._ps_paths[idx].strip() if idx < len(self._ps_paths) else ""
        if not path:
            self._ps_pick_project_path(idx)
            return
        if not os.path.isdir(path):
            messagebox.showwarning(
                f"终端 {idx + 1} 子项目路径",
                f"路径不存在：\n{path}\n\n请点 ✎ 重新选择。", parent=self)
            return
        self._ps_run_agent_in_project(idx, path, agent)

    def _ps_run_agent_in_project(self, idx, path, agent):
        """在该终端槽位重启嵌入 PowerShell/Windows Terminal 并运行对应 AI CLI。"""
        t = self._ps_term(idx)
        if not t:
            return
        if agent == "claude":
            self._ps_run_claude_in_project(idx, path)
            return
        self._ps_active = idx
        self._ps_refresh_term_buttons()
        self._ps_cleanup_terminal(idx, silent=True)
        self._ps_start(idx, cwd=path, run_agent=agent)

    def _ps_on_codebuddy_btn(self, idx):
        """点终端卡片 CodeBuddy 标志：按该终端子项目路径直接运行 codebuddy（WorkBuddy CLI）。"""
        self._ps_on_agent_btn(idx, "codebuddy")

    def _ps_run_codebuddy_in_project(self, idx, path):
        """在该终端槽位重启嵌入 PowerShell，cwd=项目路径并直接运行 codebuddy。"""
        self._ps_run_agent_in_project(idx, path, "codebuddy")

    def _ps_refresh_note_text(self, t, idx):
        """把终端 idx 的备注显示到其备注行（空备注显示为可点的提示文案）。
        直接传终端 dict t（而非按 idx 回查），避免列表推导建终端时 _ps_terminals 尚未赋值。"""
        self._ps_fit_header_text(idx, t)

    def _ps_edit_note(self, idx):
        """点击备注行 → 弹窗编辑该终端的备注（说明它在跑什么工作）。"""
        t = self._ps_term(idx)
        if not t:
            return
        old = self._ps_notes[idx] if idx < len(self._ps_notes) else ""
        new = simpledialog.askstring(
            f"终端 {idx + 1} 备注", "这行备注显示在该终端上方，写清它主要跑什么工作：",
            initialvalue=old, parent=self)
        if new is None:
            return
        new = new.strip()
        if idx >= len(self._ps_notes):
            self._ps_notes.extend([""] * (idx + 1 - len(self._ps_notes)))
        self._ps_notes[idx] = new
        self._ps_refresh_note_text(t, idx)
        self._save_config()

    def _ps_rebuild_term_buttons(self):
        # 整条切换条一次性清空（含每个 cell 容器 Frame），否则旧 cell 未销毁会累积空白，
        # 点击多次「数量」后把「终端/片段」按钮越推越右甚至顶出可视区。
        self._ps_close_snippet_popup()
        for child in self._ps_term_bar.winfo_children():
            child.destroy()
        self._ps_term_btns.clear()
        self._ps_snippet_btns = {}
        for i in range(self._ps_count):
            cell = tk.Frame(self._ps_term_bar, bg=BG)
            cell.pack(side=tk.LEFT, padx=(0, 4))
            name = self._ps_names[i].strip() if i < len(self._ps_names) else ""
            label = name or f"终端 {i+1}"
            b = RoundedButton(cell, text=label, bg=ENTRY,
                              fg="white", relief=tk.FLAT,
                              font=("Microsoft YaHei UI", 8, "bold"), padx=10,
                              cursor="hand2", command=lambda i=i: self._ps_switch(i))
            b.pack(side=tk.LEFT)
            # 右键重命名（add="+" 保留按钮自身左键点击/悬停）
            b.bind("<Button-3>", lambda e, i=i: self._ps_rename_terminal(i), add="+")
            sb = RoundedButton(cell, text="📝", bg=ENTRY, fg="white", relief=tk.FLAT,
                               font=("Microsoft YaHei UI", 8), padx=6,
                               cursor="hand2", command=lambda i=i: self._ps_open_snippets(i))
            sb.pack(side=tk.LEFT, padx=(2, 0))
            # hover 弹片段列表（add="+" 保留按钮自身的 hover 高亮），单击仍打开编辑窗
            sb.bind("<Enter>", lambda e, i=i: self._ps_on_snippet_hover(i), add="+")
            sb.bind("<Leave>", lambda e: self._ps_on_snippet_leave(), add="+")
            self._ps_term_btns[i] = b
            self._ps_snippet_btns[i] = sb

    def _ps_refresh_term_buttons(self):
        for i, b in self._ps_term_btns.items():
            b.config(bg=ACCENT if i == self._ps_active else ENTRY)

    def _ps_refresh_count_buttons(self):
        for n, b in self._ps_count_btns.items():
            b.config(bg=ACCENT if n == self._ps_count else ENTRY)

    # 网格布局阈值（1500x900 默认窗口下 4 列单卡宽约 354px 仍可正常显示；
    # 5 列约 280px 过窄，因此以 340px 为可用下限；高度下限保证终端可见行数）
    _PS_MIN_CARD_W = 340
    _PS_MIN_CELL_H = 200
    _PS_FALLBACK_WH = (1462, 760)
    _PS_PIN_POLL_MS = 80      # 固定放大时悬停切换的指针轮询间隔
    _PS_PIN_DWELL_MS = 150    # 鼠标停在右侧卡片上多久切换到左半放大

    def _ps_layout_for(self, n):
        """按终端数量 + 容器尺寸算最优 (cols, rows)：优先多列（少行 → 终端更高、显示更多行），
        保证单卡宽度 >= _PS_MIN_CARD_W 且高度 >= _PS_MIN_CELL_H；同一行数下取最少列
        （单卡最宽、空格最少）。窗口拉伸/最大化会自动重排。"""
        nc = max(1, min(12, int(n)))
        try:
            w = int(self._ps_hosts_container.winfo_width())
            h = int(self._ps_hosts_container.winfo_height())
        except Exception:
            w, h = 0, 0
        if w < 50 or h < 50:
            w, h = self._PS_FALLBACK_WH
        best = None
        for rows in range(1, nc + 1):
            cols = (nc + rows - 1) // rows
            if (nc + cols - 1) // cols != rows:
                continue  # 该 cols 实际行数更少，已在前面的 rows 检查过
            cell_w = (w - 4 * cols) / cols      # 每格左右 padx=2
            cell_h = (h - 4 * rows) / rows      # 每格上下 pady=2
            if cell_w >= self._PS_MIN_CARD_W and cell_h >= self._PS_MIN_CELL_H:
                return cols, rows
            deficit = (max(0.0, self._PS_MIN_CARD_W - cell_w) / self._PS_MIN_CARD_W
                       + max(0.0, self._PS_MIN_CELL_H - cell_h) / self._PS_MIN_CELL_H)
            score = (deficit, rows)
            if best is None or score < best[0]:
                best = (score, cols, rows)
        return best[1], best[2]

    def _ps_apply_layout(self):
        """按当前模式排布：固定放大=主从布局（左半放大 + 右半缩略），否则原均匀网格。"""
        n = self._ps_count
        if getattr(self, "_ps_pinned", False) and n >= 2:
            if (not isinstance(self._ps_zoom_idx, int)
                    or not (0 <= self._ps_zoom_idx < n)):
                zi = self._ps_pin_default_idx(n)
                self._ps_zoom_idx = zi
                self._ps_zoom_last_idx = zi
                self._ps_zoom_slots = [i for i in range(n) if i != zi]
            self._ps_apply_zoom_layout()
        else:
            self._ps_zoom_idx = None
            self._ps_zoom_slots = []
            self._ps_apply_normal_layout()

    def _ps_apply_normal_layout(self):
        """按数量 + 容器尺寸把前 _ps_count 个终端平铺进网格，其余 grid_remove 隐藏
        （保留已运行进程）；最后一行不满时用 columnspan 拉伸填满（可整除时）。"""
        n = self._ps_count
        cols, rows = self._ps_layout_for(n)
        self._ps_last_layout = (cols, rows)
        for c in range(13):
            self._ps_hosts_container.columnconfigure(c, weight=0, uniform="")
            self._ps_hosts_container.rowconfigure(c, weight=0, uniform="")
        # uniform：同组列/行强制等宽等高，避免内容请求宽度差异导致列宽不均
        for c in range(cols):
            self._ps_hosts_container.columnconfigure(c, weight=1, uniform="pscol")
        for r in range(rows):
            self._ps_hosts_container.rowconfigure(r, weight=1, uniform="psrow")
        last_count = n % cols or cols   # 最后一行终端个数（整除则=cols）
        for i, t in enumerate(self._ps_terminals):
            if i >= n:
                t["cell"].grid_remove()
                continue
            r, c = divmod(i, cols)
            if r == rows - 1 and last_count < cols and cols % last_count == 0:
                span = cols // last_count
                c = c * span
            else:
                span = 1
            t["cell"].grid(row=r, column=c, columnspan=span, rowspan=1,
                           sticky="nsew", padx=2, pady=2)

    def _ps_apply_zoom_layout(self):
        """固定放大主从布局：左半（权重 2）放大窗全高，右半两列（权重 1）缩略。"""
        if not getattr(self, "_ps_hosts_container", None) or not getattr(self, "_ps_terminals", None):
            return
        n = max(1, min(12, int(getattr(self, "_ps_count", 1))))
        zi = self._ps_zoom_idx
        if not isinstance(zi, int) or zi < 0 or zi >= n:
            self._ps_zoom_idx = None
            self._ps_zoom_slots = []
            self._ps_apply_normal_layout()
            return
        slots = []
        for i in (self._ps_zoom_slots or []):
            if isinstance(i, int) and 0 <= i < n and i != zi and i not in slots:
                slots.append(i)
        for i in range(n):
            if i != zi and i not in slots:
                slots.append(i)
        self._ps_zoom_slots = slots
        right_n = len(slots)
        right_cols = 2 if right_n >= 2 else 1
        right_rows = max(1, (right_n + right_cols - 1) // right_cols)
        for c in range(13):
            self._ps_hosts_container.columnconfigure(c, weight=0, uniform="")
            self._ps_hosts_container.rowconfigure(c, weight=0, uniform="")
        if right_cols == 2:
            self._ps_hosts_container.columnconfigure(0, weight=2, uniform="pszoomcol")
            self._ps_hosts_container.columnconfigure(1, weight=1, uniform="pszoomcol")
            self._ps_hosts_container.columnconfigure(2, weight=1, uniform="pszoomcol")
        else:
            self._ps_hosts_container.columnconfigure(0, weight=1, uniform="pszoomcol")
            self._ps_hosts_container.columnconfigure(1, weight=1, uniform="pszoomcol")
        for r in range(right_rows):
            self._ps_hosts_container.rowconfigure(r, weight=1, uniform="pszoomrow")
        last_single = (right_cols == 2 and right_n % 2 == 1)
        for i, t in enumerate(self._ps_terminals):
            if i >= n:
                t["cell"].grid_remove()
        zcell = self._ps_terminals[zi]["cell"]
        zcell.grid(row=0, column=0, rowspan=right_rows, columnspan=1,
                   sticky="nsew", padx=2, pady=2)
        for s, ci in enumerate(slots):
            ccell = self._ps_terminals[ci]["cell"]
            r = s // right_cols
            c = 1 + (s % right_cols)
            span = 2 if (last_single and s == right_n - 1) else 1
            ccell.grid(row=r, column=c, columnspan=span, rowspan=1,
                       sticky="nsew", padx=2, pady=2)

    # ── 固定放大（主从布局，仅点击「📌 固定放大」后生效）──

    def _ps_refresh_pin_btn(self):
        btn = getattr(self, "_ps_pin_btn", None)
        if not btn:
            return
        try:
            on = bool(getattr(self, "_ps_pinned", False))
            btn.config(bg=ACCENT if on else ENTRY)
        except Exception:
            pass

    def _ps_pin_default_idx(self, n):
        """固定放大时若当前没有放大窗，优先当前激活终端，其次上次放大过的，最后第 1 个。"""
        ai = getattr(self, "_ps_active", None)
        if isinstance(ai, int) and 0 <= ai < n:
            return ai
        li = getattr(self, "_ps_zoom_last_idx", None)
        if isinstance(li, int) and 0 <= li < n:
            return li
        return 0

    def _ps_reset_pin_hover_tracking(self):
        self._ps_pin_hover_card = None
        self._ps_pin_hover_since = 0.0
        self._ps_pin_hover_suppress = None

    def _ps_toggle_pin(self):
        self._ps_pinned = not bool(getattr(self, "_ps_pinned", False))
        self._ps_refresh_pin_btn()
        n = max(1, min(12, int(getattr(self, "_ps_count", 1))))
        if self._ps_pinned:
            if n >= 2:
                if (not isinstance(self._ps_zoom_idx, int)
                        or not (0 <= self._ps_zoom_idx < n)):
                    zi = self._ps_pin_default_idx(n)
                    self._ps_zoom_idx = zi
                    self._ps_zoom_last_idx = zi
                    self._ps_zoom_slots = [i for i in range(n) if i != zi]
                self._ps_apply_layout()
                self.after(50, self._ps_resize_visible)
                self._ps_set_status(
                    "📌 固定放大已开启：一个终端占左半放大、其余缩略在右侧，"
                    "悬停右侧卡片可切换；再点按钮恢复均匀网格")
            else:
                self._ps_set_status("📌 固定放大已开启：至少需要 2 个终端后生效")
        else:
            self._ps_zoom_idx = None
            self._ps_zoom_slots = []
            self._ps_reset_pin_hover_tracking()
            self._ps_apply_layout()
            self.after(50, self._ps_resize_visible)
            self._ps_set_status("📌 固定放大已关闭：恢复均匀网格排布")
        self._save_config()

    def _ps_freeze_menu(self, menu):
        """菜单弹出期间冻结悬停切换：菜单是独立窗口，避免指针落在菜单上误触发切换"""
        self._ps_menu_open = True
        self._ps_popup_menu = menu
        def _unfreeze(_e=None):
            self._ps_unfreeze_menu(menu)
        try:
            menu.bind("<Unmap>", _unfreeze, add="+")
            menu.bind("<Destroy>", _unfreeze, add="+")
        except Exception:
            pass

    def _ps_unfreeze_menu(self, menu=None):
        cur = getattr(self, "_ps_popup_menu", None)
        if menu is None or cur is menu:
            self._ps_menu_open = False
            self._ps_popup_menu = None

    def _ps_pin_hover_schedule(self):
        job = getattr(self, "_ps_pin_hover_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._ps_pin_hover_job = None
        try:
            self._ps_pin_hover_job = self.after(self._PS_PIN_POLL_MS,
                                                self._ps_pin_hover_tick)
        except Exception:
            self._ps_pin_hover_job = None

    def _ps_pin_hover_tick(self):
        self._ps_pin_hover_job = None
        try:
            self._ps_pin_hover_step()
        except Exception:
            pass
        self._ps_pin_hover_schedule()

    def _ps_app_foreground(self):
        """主窗口是否前台（用于悬停切换时不误操作被其他窗口盖住的区域）。"""
        try:
            top = getattr(self, "_ps_toplevel_hwnd", None)
            if top:
                return int(self._get_user32().GetForegroundWindow() or 0) == int(top)
        except Exception:
            pass
        return True

    def _ps_container_rect_contains(self, px, py):
        try:
            c = self._ps_hosts_container
            if not c.winfo_ismapped():
                return False
            x, y = c.winfo_rootx(), c.winfo_rooty()
            w, h = c.winfo_width(), c.winfo_height()
            return x <= px < x + w and y <= py < y + h
        except Exception:
            return False

    def _ps_cell_at_screen_pos(self, px, py, n=None):
        if n is None:
            n = min(int(getattr(self, "_ps_count", 1)), len(self._ps_terminals))
        terms = getattr(self, "_ps_terminals", None) or []
        for i in range(min(n, len(terms))):
            cell = terms[i].get("cell")
            try:
                if not cell.winfo_ismapped():
                    continue
                x, y = cell.winfo_rootx(), cell.winfo_rooty()
                w, h = cell.winfo_width(), cell.winfo_height()
            except Exception:
                continue
            if x <= px < x + w and y <= py < y + h:
                return i
        return None

    def _ps_pin_hover_step(self):
        if not getattr(self, "_ps_terminals", None) or not getattr(self, "_ps_hosts_container", None):
            return
        n = max(1, min(12, int(getattr(self, "_ps_count", 1))))
        if (not getattr(self, "_ps_pinned", False) or n < 2
                or not getattr(self, "_ps_tab_active", True)):
            self._ps_reset_pin_hover_tracking()
            return
        if getattr(self, "_ps_menu_open", False):
            # 右键菜单弹出期间冻结悬停切换
            self._ps_pin_hover_card = None
            self._ps_pin_hover_since = 0.0
            return
        if (not isinstance(getattr(self, "_ps_zoom_idx", None), int)
                or not (0 <= self._ps_zoom_idx < n)):
            # 固定模式下始终保证有一个放大窗（启动/改数量后自动补上）
            self._ps_apply_layout()
            self.after(50, self._ps_resize_visible)
            self._ps_reset_pin_hover_tracking()
            return
        try:
            px, py = self.winfo_pointerxy()
        except Exception:
            return
        now = time.monotonic()
        if (not self._ps_container_rect_contains(px, py)
                or not self._ps_app_foreground()):
            # 固定放大：鼠标离开终端区域/窗口不在前台也不恢复，只是不触发切换
            self._ps_pin_hover_card = None
            self._ps_pin_hover_since = 0.0
            return
        idx = self._ps_cell_at_screen_pos(px, py, n)
        # 刚切换后指针原地落在换过来的卡片上：须先移开，避免来回抖动切换
        if self._ps_pin_hover_suppress is not None:
            if idx == self._ps_pin_hover_suppress:
                self._ps_pin_hover_since = 0.0
                return
            self._ps_pin_hover_suppress = None
        if idx is None:
            self._ps_pin_hover_card = None
            self._ps_pin_hover_since = 0.0
            return
        if idx != self._ps_pin_hover_card:
            self._ps_pin_hover_card = idx
            self._ps_pin_hover_since = now
            return
        if (now - self._ps_pin_hover_since) * 1000.0 < self._PS_PIN_DWELL_MS:
            return
        if idx == self._ps_zoom_idx:
            return
        self._ps_enter_pin_zoom(idx)

    def _ps_enter_pin_zoom(self, idx):
        n = max(1, min(12, int(getattr(self, "_ps_count", 1))))
        if idx is None or idx < 0 or idx >= n:
            return
        cur = self._ps_zoom_idx
        if cur is None:
            slots = [i for i in range(n) if i != idx]
        else:
            if idx == cur:
                return
            old = list(self._ps_zoom_slots or [])
            slots = [cur if x == idx else x for x in old if x != cur]
            if idx not in old:
                slots = [i for i in range(n) if i != idx]
        self._ps_zoom_idx = idx
        self._ps_zoom_last_idx = idx
        self._ps_zoom_slots = slots
        self._ps_apply_zoom_layout()
        self._ps_active = idx
        try:
            self._ps_refresh_term_buttons()
        except Exception:
            pass
        t = self._ps_term(idx)
        if t:
            try:
                self._ps_status_var.set(t["status"])
            except Exception:
                pass
        try:
            self._ps_hosts_container.update_idletasks()
        except Exception:
            pass
        try:
            px, py = self.winfo_pointerxy()
            under = self._ps_cell_at_screen_pos(px, py, n)
        except Exception:
            under = None
        self._ps_pin_hover_card = under
        self._ps_pin_hover_since = 0.0
        self._ps_pin_hover_suppress = under if (under is not None and under != idx) else None
        # 放大窗即当前操作对象：程序在前台且控制台已嵌入时把键盘焦点交给它
        try:
            if self._ps_app_foreground() and t and t.get("hwnd"):
                self._ps_activate(idx)
        except Exception:
            pass
        try:
            self.after(50, self._ps_resize_visible)
        except Exception:
            pass

    def _ps_on_hosts_resize(self, event=None):
        """容器尺寸变化 → 防抖后重算最优行列并应用（窗口拉伸自动换布局）。"""
        if getattr(self, "_ps_relayout_job", None):
            try:
                self.after_cancel(self._ps_relayout_job)
            except Exception:
                pass
        self._ps_relayout_job = self.after(250, self._ps_relayout_if_needed)

    def _ps_relayout_if_needed(self):
        self._ps_relayout_job = None
        if not self._ps_terminals:
            return
        if (getattr(self, "_ps_pinned", False)
                and isinstance(getattr(self, "_ps_zoom_idx", None), int)):
            # 固定放大中：保持主从布局（列/行权重自适应容器尺寸）
            return
        cols, rows = self._ps_layout_for(self._ps_count)
        if (cols, rows) != getattr(self, "_ps_last_layout", None):
            self._ps_apply_layout()
            self.after(50, self._ps_resize_visible)
        else:
            # 行列数没变但窗口尺寸变了：终端宽度变了，标题文字也要按新宽度重截断
            try:
                self._ps_hosts_container.update_idletasks()
            except Exception:
                pass
            self._ps_refresh_header_texts()

    def _ps_resize_visible(self):
        """重刷所有可见终端的控制台窗口尺寸（数量/布局变化后调用，含重新显示被隐藏的终端）。"""
        # 先让 Tk 完成新布局的几何计算，再按新卡片宽度重截断标题文字
        try:
            self._ps_hosts_container.update_idletasks()
        except Exception:
            pass
        self._ps_refresh_header_texts()
        for i in range(self._ps_count):
            t = self._ps_term(i)
            if t and t["started"] and t["hwnd"]:
                self._ps_resize(i)

    def _ps_set_count(self, n):
        """切换终端数量 1..12：增多复用/惰性追加，减少仅隐藏（保留已运行终端）。
        修复：减少数量不再销毁进程，切回原数量（如 4→2→4）后终端 3/4 仍保留运行。"""
        try:
            n = int(n)
        except (TypeError, ValueError):
            return
        n = max(1, min(12, n))
        if n == self._ps_count:
            return
        old = self._ps_count
        if n < old:
            # 减少数量：只隐藏多余终端，不销毁进程/状态，便于切回时恢复
            for idx in range(n, old):
                t = self._ps_term(idx)
                if t:
                    try:
                        t["cell"].grid_remove()
                    except Exception:
                        pass
            if self._ps_active >= n:
                self._ps_active = n - 1
        else:
            # 增多数量：优先复用已存在的（可能隐藏）终端，不足再惰性新建
            while len(self._ps_terminals) < n:
                self._ps_terminals.append(self._ps_new_terminal(len(self._ps_terminals)))
        self._ps_count = n
        self._ps_rebuild_term_buttons()
        self._ps_refresh_count_buttons()
        self._ps_apply_layout()
        self._ps_reset_pin_hover_tracking()
        self._ps_refresh_term_buttons()
        # 布局变化后重刷各可见终端尺寸（重新显示被隐藏的终端也要撑满格子）
        self.after(50, self._ps_resize_visible)
        t = self._ps_term()
        if t:
            self._ps_status_var.set(t["status"])
        self._save_config()

    def _ps_switch(self, idx):
        """切换/聚焦终端：未启动则惰性启动，已启动则刷尺寸+抢焦点。"""
        if idx < 0 or idx >= self._ps_count:
            return
        if (getattr(self, "_ps_pinned", False) and self._ps_count >= 2
                and idx != getattr(self, "_ps_zoom_idx", None)):
            self._ps_enter_pin_zoom(idx)
        self._ps_active = idx
        self._ps_refresh_term_buttons()
        t = self._ps_term()
        if not t:
            return
        self._ps_status_var.set(t["status"])
        if not t["started"]:
            self._ps_start(idx)
        else:
            self._ps_resize(idx)
            self.after(50, lambda: self._ps_activate(idx))

    def _ps_start(self, idx=None, cwd=None, run_claude=False, run_codebuddy=False,
                  run_agent=None):
        """启动指定（默认激活）终端的 pwsh 新控制台并嵌入。
        cwd 缺省取该终端记住的子项目路径（有效时），否则用户主目录；
        run_claude/run_codebuddy/run_agent 指定启动时直接运行的 AI CLI
        （claude/codebuddy/codex/opencode），退出后保留 PowerShell。"""
        idx = self._ps_active if idx is None else idx
        t = self._ps_term(idx)
        if not t:
            return
        user32 = self._get_user32()
        if t["hwnd"] and user32.IsWindow(t["hwnd"]):
            self._ps_resize(idx)
            return
        self._ps_cleanup_terminal(idx, silent=True)

        if not cwd:
            saved = self._ps_paths[idx].strip() if idx < len(self._ps_paths) else ""
            cwd = saved if (saved and os.path.isdir(saved)) else os.path.expanduser("~")
        if not os.path.isdir(cwd):
            cwd = os.path.expanduser("~")

        before = self._ps_enum_console_windows()
        exe = self._find_pwsh()
        if not exe:
            t["status"] = "⚠ 未找到 PowerShell（pwsh/powershell），请安装"
            if idx == self._ps_active:
                self._ps_status_var.set(t["status"])
            return

        CREATE_NEW_CONSOLE = 0x00000010
        # Win11 把默认终端设为 Windows Terminal 时，直接起 pwsh/powershell 会经
        # ConPTY 产出 CASCADIA_HOSTING_WINDOW_CLASS + PseudoConsoleWindow，而非可嵌入的
        # ConsoleWindowClass → EnumWindows 找不到窗口、嵌入超时。用 conhost.exe 包一层
        # 强制经典控制台窗口（Store 版 pwsh 与 MSI 版都适用）。
        conhost = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                               "System32", "conhost.exe")
        cmd = [conhost, exe, "-NoLogo"] if os.path.isfile(conhost) else [exe, "-NoLogo"]
        # 每终端独立状态文件：claude hooks 通过 BJZY_TERM_STATE 定位并写状态
        sf = t.get("state_file") or self._ps_state_file(idx)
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
        env = _env_with_cli_path(dict(os.environ))
        env["BJZY_TERM_STATE"] = sf
        agent = ("claude" if run_claude else
                 "codebuddy" if run_codebuddy else (run_agent or ""))
        if agent not in ("", "claude", "codebuddy", "codex", "opencode"):
            agent = ""
        t["agent"] = agent
        t["cur_path"] = cwd
        t["agent_started_ts"] = time.time() if agent else 0.0
        t["transcript_key"] = None
        t["transcript"] = ""
        t["turns"] = []
        t["marker_sig"] = None
        t["rail_ys"] = {}
        t["rail_hover"] = None
        t["rail_active"] = None
        for _side in ("a", "q"):
            try:
                self._ps_rail_draw(idx, _side)
            except Exception:
                pass
        if agent == "opencode":
            pp = self._ps_opencode_plugin_path()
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
                spec = "file:///" + os.path.abspath(pp).replace("\\", "/")
                if spec not in plugins:
                    plugins.append(spec)
                cfg["plugin"] = plugins
                env["OPENCODE_CONFIG_CONTENT"] = json.dumps(cfg, ensure_ascii=False)
        if agent == "claude":
            # PowerShell 单引号字符串转义：' → ''；Set-Location -LiteralPath 支持任意路径
            esc = cwd.replace("'", "''")
            # 为本次 claude 会话附加临时 --settings（仅本会话生效，不改用户全局配置）
            # 其中的 hooks 把 AI 工作/完成/阻塞事件写入 BJZY_TERM_STATE 状态文件
            hset = self._ps_hook_settings_path(idx)
            if hset:
                hset_esc = hset.replace("'", "''")
                claude_args = ("--settings '" + hset_esc
                               + "' --permission-mode auto")
            else:
                claude_args = "--permission-mode auto"
            branch, _ = _ps_cli_branch(
                "claude", claude_args, env,
                "[终端] 未找到 claude 命令，已进入项目目录，可手动运行 claude")
            ps_cmd = "Set-Location -LiteralPath '" + esc + "'; " + branch
            cmd += ["-NoExit", "-Command", ps_cmd]
        elif agent == "codebuddy":
            esc = cwd.replace("'", "''")
            hset = self._ps_hook_settings_path(idx)
            if hset:
                hset_esc = hset.replace("'", "''")
                cb_args = "--settings '" + hset_esc + "'"
            else:
                cb_args = ""
            branch, _ = _ps_cli_branch(
                "codebuddy", cb_args, env,
                "[终端] 未找到 codebuddy 命令，已进入项目目录，可手动运行 codebuddy")
            ps_cmd = "Set-Location -LiteralPath '" + esc + "'; " + branch
            cmd += ["-NoExit", "-Command", ps_cmd]
        elif agent == "codex":
            esc = cwd.replace("'", "''")
            cx_args = self._ps_codex_hook_args()
            cx_argstr = " ".join("'" + str(a).replace("'", "''") + "'" for a in cx_args)
            branch, _ = _ps_cli_branch(
                "codex", cx_argstr, env,
                "[终端] 未找到 codex 命令，已进入项目目录，可手动运行 codex")
            ps_cmd = "Set-Location -LiteralPath '" + esc + "'; " + branch
            cmd += ["-NoExit", "-Command", ps_cmd]
        elif agent:
            esc = cwd.replace("'", "''")
            branch, _ = _ps_cli_branch(
                agent, "", env,
                "[终端] 未找到 " + agent + " 命令，已进入项目目录，可手动运行 " + agent)
            ps_cmd = "Set-Location -LiteralPath '" + esc + "'; " + branch
            cmd += ["-NoExit", "-Command", ps_cmd]
        # 解析过程中若刷新了目录缓存，把最新目录补进子进程环境
        env = _env_with_cli_path(env)
        try:
            t["process"] = subprocess.Popen(
                cmd, cwd=cwd, creationflags=CREATE_NEW_CONSOLE, env=env)
        except Exception as e:
            t["status"] = f"⚠ 启动失败：{e}"
            if idx == self._ps_active:
                self._ps_status_var.set(t["status"])
            return

        if agent:
            if idx >= len(self._ps_light_states):
                self._ps_light_states.extend([""] * (idx + 1 - len(self._ps_light_states)))
            self._ps_light_states[idx] = "ongoing"
            self._ps_refresh_light(t, idx)
            try:
                self._save_config()
            except Exception:
                pass
        t["status"] = "正在启动终端…"
        if idx == self._ps_active:
            self._ps_status_var.set(t["status"])
        self._ps_wait_console(before, tries_left=60, idx=idx)

    def _ps_wait_console(self, before, tries_left, idx):
        """轮询等待指定终端新建的控制台窗口出现（约 6s 超时）。"""
        t = self._ps_term(idx)
        if tries_left <= 0:
            if t:
                t["status"] = "⚠ 未检测到终端窗口，点「重启终端」重试"
                if idx == self._ps_active:
                    self._ps_status_var.set(t["status"])
            return
        hwnd = self._ps_find_new_console(before)
        if hwnd:
            self._ps_embed(hwnd, idx)
            return
        self.after(100, lambda: self._ps_wait_console(before, tries_left - 1, idx))

    def _ps_embed(self, hwnd, idx):
        """把控制台窗口 SetParent 进指定终端的宿主 Frame，并调整样式/大小/焦点。"""
        t = self._ps_term(idx)
        if not t:
            return
        user32 = self._get_user32()
        kernel32 = ctypes.windll.kernel32

        try:
            t["host_frame"].update_idletasks()
            host_hwnd = t["host_frame"].winfo_id()
        except Exception:
            t["status"] = "⚠ 获取宿主句柄失败"
            if idx == self._ps_active:
                self._ps_status_var.set(t["status"])
            return

        original_parent = user32.GetParent(hwnd)
        old_style = user32.GetWindowLongW(hwnd, -16)
        old_exstyle = user32.GetWindowLongW(hwnd, -20)

        WS_CHILD = 0x40000000
        WS_VISIBLE = 0x10000000
        WS_CAPTION = 0x00C00000
        WS_THICKFRAME = 0x00040000
        WS_MAXIMIZEBOX = 0x00010000
        WS_MINIMIZEBOX = 0x00020000
        WS_POPUP = 0x80000000
        WS_EX_APPWINDOW = 0x00040000

        new_style = old_style & ~(WS_CAPTION | WS_THICKFRAME |
                                  WS_MAXIMIZEBOX | WS_MINIMIZEBOX | WS_POPUP)
        new_style |= WS_CHILD | WS_VISIBLE
        user32.SetWindowLongW(hwnd, -16, new_style)

        new_exstyle = old_exstyle & ~WS_EX_APPWINDOW
        user32.SetWindowLongW(hwnd, -20, new_exstyle)

        kernel32.SetLastError(0)
        result = user32.SetParent(hwnd, host_hwnd)
        err = kernel32.GetLastError()
        if not result and err:
            user32.SetWindowLongW(hwnd, -16, old_style)
            user32.SetWindowLongW(hwnd, -20, old_exstyle)
            t["status"] = f"⚠ 嵌入失败（错误码 {err}）"
            if idx == self._ps_active:
                self._ps_status_var.set(t["status"])
            return

        SWP_FRAMECHANGED = 0x0020
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)

        t["hwnd"] = hwnd
        t["host_hwnd"] = host_hwnd
        t["orig_parent"] = original_parent
        t["orig_style"] = old_style
        t["orig_exstyle"] = old_exstyle
        t["started"] = True

        self._ps_resize(idx)
        self._ps_set_utf8(idx)   # 先切 UTF-8 代码页，再设 CJK 字体（避免代码页切换重置字体）
        self._ps_set_font(idx)
        self._ps_set_background(idx)  # 应用背景/前景色（跟随主题或预设）
        self._ps_activate(idx)
        t["status"] = "✅ PowerShell 已就绪（点击终端区域输入）"
        if idx == self._ps_active:
            self._ps_status_var.set(t["status"])

        # 启动焦点看门狗（防切走再切回卡死）+ Ctrl+V 粘贴钩子（全局单例）
        self._ps_watchdog_active = True
        if not self._ps_watchdog_id:
            self._ps_start_focus_watchdog()
        self._ps_start_key_hook()

    def _ps_resize(self, idx=None):
        """调整指定（默认激活）终端控制台窗口大小以填满宿主 Frame，并让字号随窗口缩放。"""
        idx = self._ps_active if idx is None else idx
        t = self._ps_term(idx)
        if not t or not t["hwnd"]:
            return
        user32 = self._get_user32()
        try:
            if not user32.IsWindow(t["hwnd"]):
                t["hwnd"] = None
                return
            t["host_frame"].update_idletasks()
            rect = wintypes.RECT()
            user32.GetClientRect(t["host_hwnd"], ctypes.byref(rect))
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w > 10 and h > 10:
                # 字号随窗口缩放：目标约 80 列；变化时才重设（_ps_set_font 末尾会回call _ps_resize 拟合缓冲）
                new_size = self._ps_auto_font_size(t)
                if new_size and new_size != t.get("font_size"):
                    self._ps_set_font(idx, size=new_size)
                    return
                SWP_NOZORDER = 0x0004
                SWP_NOACTIVATE = 0x0010
                # 先按宿主像素尺寸放好 conhost 窗口，再延迟一点同步控制台字符网格：
                # SetWindowPos 触发的 conhost 自身 WM_SIZE 是异步的，若在同一拍立刻
                # SetConsoleWindowInfo，conhost 随后处理 WM_SIZE 会把字符网格改回旧宽 →
                # 长行溢出/换行宽度错乱。延迟 25ms 再对齐并二次收像素窗口。
                user32.SetWindowPos(t["hwnd"], 0, 0, 0, w, h,
                                    SWP_NOZORDER | SWP_NOACTIVATE)
                self._ps_schedule_fit(idx, 25)
        except Exception:
            pass

    def _ps_cell_size(self, k32, hout, font):
        """控制台字符单元实际像素宽高 (cw, ch)。"""
        try:
            fs = k32.GetConsoleFontSize(hout, int(getattr(font, "nFont", 0)))
            cw, ch = int(fs.X), int(fs.Y)
            if cw > 0 and ch > 0:
                return cw, ch
        except Exception:
            pass
        cw = int(font.dwFontSize.X) or max(1, int(font.dwFontSize.Y) // 2) or 8
        ch = int(font.dwFontSize.Y) or 16
        return cw, ch

    def _ps_pin_console_pixels(self, idx):
        """把 conhost 像素窗口重新贴到宿主 Frame 的 client 区域（防 SetConsoleWindowInfo
        让 conhost 自改窗口尺寸「漂移」出宿主）。"""
        t = self._ps_term(idx)
        if not t or not t.get("hwnd") or not t.get("host_hwnd"):
            return
        user32 = self._get_user32()
        try:
            fr = wintypes.RECT()
            user32.GetClientRect(t["host_hwnd"], ctypes.byref(fr))
            w = fr.right - fr.left
            h = fr.bottom - fr.top
            if w > 10 and h > 10:
                user32.SetWindowPos(t["hwnd"], 0, 0, 0, w, h,
                                    0x0004 | 0x0010)  # SWP_NOZORDER | SWP_NOACTIVATE
        except Exception:
            pass

    def _ps_schedule_fit(self, idx, delay=25):
        """防抖后做一次「贴像素窗口 → 同步缓冲 → 再贴像素窗口」。
        同一终端短时间内多次触发只跑最后一次，避免拖拽窗口时反复 AttachConsole。"""
        t = self._ps_term(idx)
        if not t:
            return
        job = t.get("fit_job")
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        def _run():
            t["fit_job"] = None
            if not t.get("hwnd"):
                return
            try:
                self._ps_pin_console_pixels(idx)
                self._ps_fit_buffer(idx)
                self._ps_pin_console_pixels(idx)
            except Exception:
                pass
        try:
            t["fit_job"] = self.after(max(0, int(delay)), _run)
        except Exception:
            t["fit_job"] = None

    def _ps_fit_buffer(self, idx):
        """同步 conhost 可见窗口(srWindow)与屏幕缓冲到宿主 Frame 的实际像素尺寸。

        只 SetWindowPos 会改像素窗口、不更新控制台 srWindow → 字符网格只渲染上半部分、
        下面空一片（「隐形分割线」）。必须按字体单元尺寸把 srWindow 撑满；高度保留回滚
        历史、底部锚定（提示符不跳回顶部），缩缓冲宽去掉水平滚动条。"""
        t = self._ps_term(idx)
        if not t or not t["hwnd"]:
            return
        user32 = self._get_user32()
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hout:
                return
            # 实际字体单元宽高：优先 GetConsoleFontSize 读真实像素格宽（TrueType 字体
            # GetCurrentConsoleFontEx.dwFontSize.X 常为 0，用 Y//2 只是猜测，猜大/猜小
            # 1~2px 会让算出的列数偏差 2~3 列 → 渲染宽度与窗口对不上）。
            font = _CONSOLE_FONT_INFOEX()
            font.cbSize = ctypes.sizeof(_CONSOLE_FONT_INFOEX)
            if not k32.GetCurrentConsoleFontEx(hout, False, ctypes.byref(font)):
                return
            cw, ch = self._ps_cell_size(k32, hout, font)
            fr = wintypes.RECT()
            user32.GetClientRect(t["host_hwnd"], ctypes.byref(fr))
            client_w = fr.right - fr.left
            client_h = fr.bottom - fr.top
            if client_w <= 0 or client_h <= 0:
                return
            # 优先用 conhost 自身的 client 尺寸（已排除滚动条）算列/行；
            # 旧代码用「宿主宽 - 猜测的17px滚动条」在滚动条实际宽度/缩放取整不一致时
            # 会多算 1 列：SetConsoleWindowInfo 后 conhost 又扩回该列 → 缩缓冲失败并
            # 每秒循环报「缩缓冲宽失败/缓冲宽未同步」。SetWindowPos 已同步生效（历史
            # ps_fix_test 实证 clientW=363=380-17），读不到时才回退宿主尺寸。
            cr = wintypes.RECT()
            user32.GetClientRect(t["hwnd"], ctypes.byref(cr))
            cc_w = cr.right - cr.left
            cc_h = cr.bottom - cr.top
            if cc_w > 0:
                cols = max(1, cc_w // cw)
            else:
                vscroll = user32.GetSystemMetrics(2) or 17  # SM_CXVSCROLL
                cols = max(1, max(1, client_w - vscroll) // cw)
            # 高度同样优先用 conhost client 高（水平滚动条出现时会占掉一行高度；
            # 用宿主高度会多算 1 行 → SetConsoleWindowInfo 被拒）
            rows = max(1, (cc_h if cc_h > 0 else client_h) // ch)
            csbi = _CONSOLE_SCREEN_BUFFER_INFO()
            if not k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(csbi)):
                return
            old_w = int(csbi.dwSize.X)
            old_h = int(csbi.dwSize.Y)
            # 控制台窗口字符尺寸有硬上限 dwMaximumWindowSize（受字体×宿主/屏幕约束）。
            # 嵌入后 conhost 窗口像素会漂移超出宿主 Frame，按漂移后 client 算出的
            # cols/rows 可能超过上限 → SetConsoleWindowInfo 报 ERROR_INVALID_PARAMETER(87)
            # → 窗口没收成功 → 缓冲宽也缩不下来 → guard 每秒刷「缓冲宽未同步」。
            # 先钳到上限（缓冲本身不受此限，只限窗口）。
            max_cols = int(csbi.dwMaximumWindowSize.X)
            max_rows = int(csbi.dwMaximumWindowSize.Y)
            if max_cols > 0:
                cols = min(cols, max_cols)
            if max_rows > 0:
                rows = min(rows, max_rows)
            cols = max(1, cols)
            rows = max(1, rows)
            new_h = max(old_h, rows)   # 高度保留回滚历史
            # 扩大方向先扩缓冲（缓冲必须能容纳窗口），缩小方向先缩窗口再缩缓冲。
            # 注意：Claude Code 等 TUI 用缓冲区宽度(dwSize.X)当"终端列数"渲染；
            # 这里必须把缓冲宽压到和可见窗口一致，否则长行会溢出到右边被相邻终端盖住。
            if cols > old_w or new_h > old_h:
                ok_exp = k32.SetConsoleScreenBufferSize(
                    hout, _PS_COORD(max(cols, old_w), new_h))
                if not ok_exp:
                    self._ps_fit_warn(
                        t, f"expand_fail got={old_w} want={cols} err={k32.GetLastError()}",
                        f"[PS] 扩缓冲失败 want_cols={cols} old_w={old_w} rows={rows} "
                        f"err={k32.GetLastError()}")

            def _clamp_cursor():
                sc = _CONSOLE_SCREEN_BUFFER_INFO()
                if not k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(sc)):
                    return int(csbi.dwCursorPosition.Y)
                cx = int(sc.dwCursorPosition.X)
                cy = int(sc.dwCursorPosition.Y)
                if cx >= cols or cy >= new_h:
                    cx = min(cx, max(0, cols - 1))
                    cy = min(cy, max(0, new_h - 1))
                    k32.SetConsoleCursorPosition(hout, _PS_COORD(cx, cy))
                return cy

            # 缩缓冲前先把光标收进目标范围：Claude 等 TUI 画满宽行后光标会停在
            # 第 cols 列（== 新缓冲宽，越界），直接 SetConsoleScreenBufferSize 会失败
            # → 缓冲宽永远缩不小 → 长行不换行溢出。
            cursor_y = _clamp_cursor()
            # 以「光标」为锚，而非旧 srWindow.Bottom：窗口要长大时（rows > 当前窗口行数），
            # 锚在旧 Bottom 会把窗口钉死在旧行数 → 只填上半部分。光标贴窗口底部（正常终端
            # 体验），上方缓冲不足则从顶部铺满。
            new_top = max(0, cursor_y - rows + 1)
            new_bottom = min(new_top + rows - 1, new_h - 1)
            new_top = max(0, new_bottom - rows + 1)
            winrect = _SMALL_RECT(0, new_top, cols - 1, new_bottom)
            ok_win = k32.SetConsoleWindowInfo(hout, True, ctypes.byref(winrect))
            if not ok_win:
                self._ps_fit_warn(
                    t, f"win_fail cols={cols} rows={rows} err={k32.GetLastError()}",
                    f"[PS] SetConsoleWindowInfo 失败 cols={cols} rows={rows} "
                    f"err={k32.GetLastError()}")
            if cols < old_w:
                ok_buf = k32.SetConsoleScreenBufferSize(hout, _PS_COORD(cols, new_h))
                # 活跃 TUI（如 OpenCode 的界面刷新）可能在两次调用之间把光标重新写到
                # 第 cols 列，导致缩缓冲失败；快速收光标 + 重收 srWindow 重试数次。
                tries = 0
                while not ok_buf and tries < 12:
                    tries += 1
                    _clamp_cursor()
                    k32.SetConsoleWindowInfo(hout, True, ctypes.byref(
                        _SMALL_RECT(0, new_top, cols - 1, new_bottom)))
                    ok_buf = k32.SetConsoleScreenBufferSize(
                        hout, _PS_COORD(cols, new_h))
                    if not ok_buf:
                        time.sleep(0.004)
                if not ok_buf:
                    cur = _CONSOLE_SCREEN_BUFFER_INFO()
                    k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(cur))
                    detail = (f"want_cols={cols} old_w={old_w} rows={rows} "
                              f"max={int(csbi.dwMaximumWindowSize.X)}x"
                              f"{int(csbi.dwMaximumWindowSize.Y)} "
                              f"win={int(cur.srWindow.Left)}-"
                              f"{int(cur.srWindow.Right)} "
                              f"cursor={int(cur.dwCursorPosition.X)},"
                              f"{int(cur.dwCursorPosition.Y)} "
                              f"err={k32.GetLastError()}")
                    self._ps_fit_warn(
                        t, f"shrink_fail {detail}",
                        f"[PS] 缩缓冲宽失败 {detail}")
            t["buf_cols"] = cols
            csbi2 = _CONSOLE_SCREEN_BUFFER_INFO()
            if k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(csbi2)):
                got_w = int(csbi2.dwSize.X)
                vis_w = int(csbi2.srWindow.Right) - int(csbi2.srWindow.Left) + 1
                if got_w != cols or vis_w != cols:
                    detail = (f"got_buf={got_w} vis={vis_w} want={cols} "
                              f"sr={int(csbi2.srWindow.Left)}-"
                              f"{int(csbi2.srWindow.Right)} "
                              f"max={int(csbi2.dwMaximumWindowSize.X)}")
                    self._ps_fit_warn(
                        t, f"unsync {detail}",
                        f"[PS] 缓冲宽未同步 {detail}")
                else:
                    t["_fit_warn_key"] = ""
        except Exception as e:
            print(f"[PS] 同步控制台窗口失败: {e}")
        finally:
            if hin:
                k32.CloseHandle(hin)
            if hout:
                k32.CloseHandle(hout)
            self._ps_detach_console()

    def _ps_on_resize(self, idx):
        """宿主 Frame 尺寸变化 → 防抖后重排控制台（拖拽窗口时避免每像素都 AttachConsole）。"""
        t = self._ps_term(idx)
        if not t:
            return
        job = t.get("resize_job")
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        def _run():
            t["resize_job"] = None
            try:
                self._ps_resize(idx)
            except Exception:
                pass
        try:
            t["resize_job"] = self.after(30, _run)
        except Exception:
            t["resize_job"] = None

    @staticmethod
    def _ps_fit_warn(t, key, msg):
        """同一终端同一种失败状态只报一次，避免 guard 每秒巡检刷屏。"""
        try:
            if t.get("_fit_warn_key") == key:
                return
            t["_fit_warn_key"] = key
        except Exception:
            pass
        print(msg)

    def _ps_buffer_guard_schedule(self):
        try:
            self._ps_buffer_guard_job = self.after(500, self._ps_buffer_guard_tick)
        except Exception:
            pass

    def _ps_buffer_guard_tick(self):
        """每 0.5s 巡检可见终端的 conhost 缓冲区宽/可见高是否仍等于宿主列/行数；
        被 claude/PowerShell 或异步窗口变化改宽改高时重新对齐并拉回像素窗口，
        防止长行不换行溢出到右侧被相邻终端盖住、或底部空一片（xterm 的换行由
        可见宽度决定，Windows 经典控制台必须手动把 dwSize/srWindow 对齐）。"""
        self._ps_buffer_guard_job = None
        try:
            if getattr(self, "_ps_tab_active", False):
                user32 = self._get_user32()
                k32 = self._ps_console_api()
                for i in range(int(getattr(self, "_ps_count", 0))):
                    t = self._ps_term(i)
                    if not t or not t.get("started") or not t.get("hwnd"):
                        continue
                    if t.get("fit_job") or t.get("resize_job"):
                        continue  # 正在防抖重排，别跟它抢
                    if not user32.IsWindow(t["hwnd"]):
                        continue
                    try:
                        if not t["host_frame"].winfo_ismapped():
                            continue  # 数量减少后隐藏的终端不用巡检
                    except Exception:
                        continue
                    need_fit = False
                    hin = hout = None
                    try:
                        hin, hout = self._ps_attach_console(i)
                        if not hout:
                            continue
                        font = _CONSOLE_FONT_INFOEX()
                        font.cbSize = ctypes.sizeof(_CONSOLE_FONT_INFOEX)
                        if not k32.GetCurrentConsoleFontEx(hout, False, ctypes.byref(font)):
                            continue
                        cw, ch = self._ps_cell_size(k32, hout, font)
                        # 与 _ps_fit_buffer 同口径：优先用 conhost 自身 client 尺寸
                        # （已扣除滚动条），读不到才回退宿主。
                        cr = wintypes.RECT()
                        user32.GetClientRect(t["hwnd"], ctypes.byref(cr))
                        cc_w = cr.right - cr.left
                        cc_h = cr.bottom - cr.top
                        fr = wintypes.RECT()
                        user32.GetClientRect(t["host_hwnd"], ctypes.byref(fr))
                        client_w = fr.right - fr.left
                        client_h = fr.bottom - fr.top
                        if cc_w >= 20:
                            want_cols = max(1, cc_w // cw)
                        else:
                            if client_w < 20:
                                continue
                            vscroll = user32.GetSystemMetrics(2) or 17
                            want_cols = max(1, max(1, client_w - vscroll) // cw)
                        want_rows = max(1, (cc_h if cc_h > 0 else client_h) // ch)
                        csbi = _CONSOLE_SCREEN_BUFFER_INFO()
                        if not k32.GetConsoleScreenBufferInfo(hout, ctypes.byref(csbi)):
                            continue
                        # 与 _ps_fit_buffer 同口径：want_cols/rows 也钳到窗口上限，
                        # 否则 fit 已收在上限、guard 仍拿未钳值比对 → 每秒误触发重 fit。
                        max_cols = int(csbi.dwMaximumWindowSize.X)
                        max_rows = int(csbi.dwMaximumWindowSize.Y)
                        if max_cols > 0:
                            want_cols = min(want_cols, max_cols)
                        if max_rows > 0:
                            want_rows = min(want_rows, max_rows)
                        buf_w = int(csbi.dwSize.X)
                        win_w = int(csbi.srWindow.Right) - int(csbi.srWindow.Left) + 1
                        win_h = int(csbi.srWindow.Bottom) - int(csbi.srWindow.Top) + 1
                        if (abs(buf_w - want_cols) > 1
                                or abs(win_w - want_cols) > 1
                                or abs(win_h - want_rows) > 1):
                            need_fit = True
                    finally:
                        if hin:
                            k32.CloseHandle(hin)
                        if hout:
                            k32.CloseHandle(hout)
                        self._ps_detach_console()
                    if need_fit:
                        self._ps_pin_console_pixels(i)
                        self._ps_fit_buffer(i)
                        self._ps_pin_console_pixels(i)
        except Exception:
            pass
        self._ps_buffer_guard_schedule()

    def _ps_activate(self, idx=None):
        """给指定（默认激活）终端控制台窗口焦点，使其能接收键盘输入。"""
        idx = self._ps_active if idx is None else idx
        t = self._ps_term(idx)
        if not t:
            return
        hwnd = t["hwnd"]
        if not hwnd:
            return
        user32 = self._get_user32()
        kernel32 = ctypes.windll.kernel32
        if not user32.IsWindow(hwnd):
            t["hwnd"] = None
            return
        attached = False
        try:
            user32.ShowWindow(hwnd, 5)  # SW_SHOW
            cur_thread = kernel32.GetCurrentThreadId()
            ps_thread = user32.GetWindowThreadProcessId(hwnd, None)
            if cur_thread != ps_thread:
                attached = bool(user32.AttachThreadInput(cur_thread, ps_thread, True))
            user32.SetFocus(hwnd)
            user32.SendMessageW(hwnd, 0x0007, 0, 0)  # WM_SETFOCUS
            user32.SendMessageW(hwnd, 0x0006, 2, 0)  # WM_ACTIVATE
            try:
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        except Exception:
            pass
        finally:
            if attached:
                try:
                    user32.AttachThreadInput(cur_thread, ps_thread, False)
                except Exception:
                    pass

    _PS_FONT_SIZE = 14  # 控制台字号（像素高度，默认 16，改小更紧凑）
    _PS_FONT_MIN = 13   # 字号随窗口缩放的上下限（像素高度；≥13 避免 CJK 小字号发虚看不清）
    _PS_FONT_MAX = 22
    _PS_TARGET_COLS = 80  # 自适应字号的"目标列数"：约 80 列一屏
    _PS_BG_PRESETS = [    # 控制台背景色预设：("配置值", "显示名")
        ("auto", "跟随主题"),
        ("#000000", "纯黑"),
        ("#1e1e1e", "深灰"),
        ("#0d1117", "蓝黑"),
        ("#0a1929", "深蓝"),
        ("#0d1f17", "深绿"),
        ("#1a0f0a", "深棕"),
        ("#ffffff", "纯白"),
    ]

    def _ps_console_api(self):
        """配置并返回 kernel32 的控制台 API（附加/字体/输入注入）。"""
        k32 = ctypes.windll.kernel32
        if getattr(k32, "_ps_console_configured", False):
            return k32
        k32.AttachConsole.argtypes = [wintypes.DWORD]
        k32.AttachConsole.restype = wintypes.BOOL
        k32.FreeConsole.restype = wintypes.BOOL
        k32.GetConsoleWindow.restype = wintypes.HWND
        k32.CreateFileW.argtypes = [
            ctypes.c_wchar_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.SetCurrentConsoleFontEx.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_CONSOLE_FONT_INFOEX)]
        k32.SetCurrentConsoleFontEx.restype = wintypes.BOOL
        k32.GetCurrentConsoleFontEx.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_CONSOLE_FONT_INFOEX)]
        k32.GetCurrentConsoleFontEx.restype = wintypes.BOOL
        k32.GetConsoleFontSize.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.GetConsoleFontSize.restype = _PS_COORD
        k32.WriteConsoleInputW.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_INPUT_RECORD), wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD)]
        k32.WriteConsoleInputW.restype = wintypes.BOOL
        k32.ReadConsoleOutputCharacterW.argtypes = [
            wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, _PS_COORD,
            ctypes.POINTER(wintypes.DWORD)]
        k32.ReadConsoleOutputCharacterW.restype = wintypes.BOOL
        k32.GetConsoleScreenBufferInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_CONSOLE_SCREEN_BUFFER_INFO)]
        k32.GetConsoleScreenBufferInfo.restype = wintypes.BOOL
        k32.SetConsoleScreenBufferSize.argtypes = [wintypes.HANDLE, _PS_COORD]
        k32.SetConsoleScreenBufferSize.restype = wintypes.BOOL
        k32.SetConsoleWindowInfo.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_SMALL_RECT)]
        k32.SetConsoleWindowInfo.restype = wintypes.BOOL
        k32.SetConsoleCursorPosition.argtypes = [wintypes.HANDLE, _PS_COORD]
        k32.SetConsoleCursorPosition.restype = wintypes.BOOL
        k32.GetConsoleScreenBufferInfoEx.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_CONSOLE_SCREEN_BUFFER_INFOEX)]
        k32.GetConsoleScreenBufferInfoEx.restype = wintypes.BOOL
        k32.SetConsoleScreenBufferInfoEx.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(_CONSOLE_SCREEN_BUFFER_INFOEX)]
        k32.SetConsoleScreenBufferInfoEx.restype = wintypes.BOOL
        k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        k32.GetModuleHandleW.restype = ctypes.c_void_p
        k32.GetCurrentThreadId.restype = wintypes.DWORD
        k32.SetConsoleOutputCP.argtypes = [wintypes.UINT]
        k32.SetConsoleOutputCP.restype = wintypes.BOOL
        k32.SetConsoleCP.argtypes = [wintypes.UINT]
        k32.SetConsoleCP.restype = wintypes.BOOL
        k32._ps_console_configured = True
        return k32

    def _ps_attach_console(self, idx=None):
        """附加到指定（默认激活）终端进程的 console，返回 (hIn, hOut)；失败 (None, None)。
        调用后必须 _ps_detach_console() 释放（GUI 进程本身无 console，附加/释放无副作用）。"""
        t = self._ps_term(idx)
        hwnd = t["hwnd"] if t else None
        user32 = self._get_user32()
        if not hwnd or not user32.IsWindow(hwnd):
            return None, None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None, None
        k32 = self._ps_console_api()
        if not k32.AttachConsole(pid.value):
            # 宿主进程若自带控制台（从 cmd/PowerShell/python.exe 启动），AttachConsole
            # 会失败；先脱离自身控制台再重试，否则所有控制台 API 调用都会静默失效
            # （字体/缓冲宽度都改不了 → 终端长行不换行）。
            k32.FreeConsole()
            if not k32.AttachConsole(pid.value):
                return None, None
        GENERIC_READ = 0x80000000
        GENERIC_WRITE = 0x40000000
        FILE_SHARE_READ = 0x1
        FILE_SHARE_WRITE = 0x2
        OPEN_EXISTING = 3
        share = FILE_SHARE_READ | FILE_SHARE_WRITE
        hin = k32.CreateFileW("CONIN$", GENERIC_READ | GENERIC_WRITE, share,
                              None, OPEN_EXISTING, 0, None)
        hout = k32.CreateFileW("CONOUT$", GENERIC_READ | GENERIC_WRITE, share,
                               None, OPEN_EXISTING, 0, None)
        return hin, hout

    def _ps_detach_console(self):
        ctypes.windll.kernel32.FreeConsole()

    def _ps_set_font(self, idx=None, size=None):
        """把指定终端控制台字号改为 size px（缺省用已存字号/默认 14），并刷新窗口尺寸。"""
        idx = self._ps_active if idx is None else idx
        t = self._ps_term(idx)
        if not t or not t["hwnd"]:
            return
        if size is None:
            if getattr(self, "_ps_font_mode", "auto") == "fixed":
                size = int(getattr(self, "_ps_font_size", self._PS_FONT_SIZE))
            else:
                size = t.get("font_size") or self._PS_FONT_SIZE
        t["font_size"] = size
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hout:
                return
            font = _CONSOLE_FONT_INFOEX()
            font.cbSize = ctypes.sizeof(_CONSOLE_FONT_INFOEX)
            font.dwFontSize.X = 0
            font.dwFontSize.Y = size
            font.FontFamily = 0
            font.FontWeight = 400  # FW_NORMAL
            # 经典 conhost 单选一个字体、没有逐字回退（不像 Windows Terminal/DirectWrite
            # 或 Linux xterm/Xft），所以必须用同时覆盖中文 + 符号图标的等宽字体；
            # 新宋体/SimSun 缺 Claude Code 用的 ⏺⎿✻ 等符号 → 图标显示不全。
            # 优先尝试装了的「中文 + 图标」等宽字体（Sarasa/Maple/Noto CJK Mono），
            # 再回退系统自带 CJK 字体；SetCurrentConsoleFontEx 对未安装字体返回失败，
            # 成功即停，因此未安装时行为与原来一致。自定义字体（_ps_font_face）最优先。
            faces = []
            custom = (getattr(self, "_ps_font_face", "") or "").strip()
            if custom:
                faces.append(custom)
            faces.extend((
                "Sarasa Mono SC", "Sarasa Term SC", "等距更纱黑体 SC",
                "更纱黑体 Mono SC", "Maple Mono NF CN", "Maple Mono CN",
                "Noto Sans Mono CJK SC",
                "新宋体", "NSimSun", "宋体", "SimSun", "黑体", "SimHei",
            ))
            for face in dict.fromkeys(faces):
                font.FaceName = face
                if k32.SetCurrentConsoleFontEx(hout, False, ctypes.byref(font)):
                    break
        except Exception as e:
            print(f"[PS] 设置字体失败: {e}")
        finally:
            if hin:
                k32.CloseHandle(hin)
            if hout:
                k32.CloseHandle(hout)
            self._ps_detach_console()
            self._ps_resize(idx)

    def _ps_set_utf8(self, idx=None):
        """把终端控制台「输出」代码页设为 UTF-8（65001）。中文 Windows 控制台默认 GBK(936)，
        Claude Code 等按 UTF-8 输出的 CLI 在此控制台里回复会乱码；只改输出 CP（等效 chcp 65001），
        不改输入 CP——输入 CP 65001 会干扰 WriteConsoleInputW 注入中文（粘贴乱码）。"""
        t = self._ps_term(idx)
        if not t or not t["hwnd"]:
            return
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hout:
                return
            k32.SetConsoleOutputCP(65001)
        except Exception as e:
            print(f"[PS] 设置 UTF-8 代码页失败: {e}")
        finally:
            if hin:
                k32.CloseHandle(hin)
            if hout:
                k32.CloseHandle(hout)
            self._ps_detach_console()

    def _ps_target_cols_for(self):
        """每终端目标列数：手动设置 >0 用之；否则按终端数量自适应（越多列数越少，字号保持可读）。"""
        if getattr(self, "_ps_target_cols", 0) > 0:
            return self._ps_target_cols
        n = max(1, getattr(self, "_ps_count", 1))
        return max(40, min(220, int(round(130 / (n ** 0.5)))))

    def _ps_auto_font_size(self, t):
        """按宿主 Frame 宽度 + 字号模式算目标字号，clamp 到 [MIN, MAX]。
        固定模式返回固定字号；自适应模式按「目标列数」缩放（列数随终端数量自适应）。
        布局未完成（宽 < 50）返回 None，保持当前字号。"""
        if getattr(self, "_ps_font_mode", "auto") == "fixed":
            size = int(getattr(self, "_ps_font_size", self._PS_FONT_SIZE))
            return max(self._PS_FONT_MIN, min(self._PS_FONT_MAX, size))
        try:
            w = t["host_frame"].winfo_width()
        except Exception:
            w = 0
        if w < 50:
            return None
        cols = self._ps_target_cols_for()
        if cols <= 0:
            cols = 80
        # CJK 全角字体的半角格宽 ≈ 字高的一半（中文占 2 格）→ 列数 ≈ 2*w/字高；
        # 旧公式 w/cols 把字高当格宽，算出的字号只有正确值一半（9~11px 发虚看不清）。
        size = int(round(2 * w / cols))
        return max(self._PS_FONT_MIN, min(self._PS_FONT_MAX, size))

    def _ps_resolve_bg(self):
        """解析当前背景色：'auto' → 当前主题 CANVAS 色，否则校验 #rrggbb。"""
        bg = getattr(self, "_ps_bg", "auto")
        if bg == "auto":
            try:
                return self._app_themes[self._app_theme.get()].get("CANVAS", CANVAS)
            except Exception:
                return CANVAS
        if isinstance(bg, str) and len(bg) == 7 and bg[0] == "#":
            return bg
        return CANVAS

    @staticmethod
    def _ps_hex_to_colorref(h):
        h = h.lstrip("#")
        return _COLORREF(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 0)

    @staticmethod
    def _ps_fg_for_bg(bg):
        """按背景亮度返回可读前景色（暗底白字/亮底黑字）。"""
        try:
            r, g, b = int(bg[1:3], 16), int(bg[3:5], 16), int(bg[5:7], 16)
        except Exception:
            return "#f0f0f0"
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        return "#f0f0f0" if lum < 140 else "#1a1a1a"

    def _ps_set_background(self, idx=None):
        """把指定终端控制台背景/默认前景色设为当前配置（ColorTable[0]/[7]）。"""
        idx = self._ps_active if idx is None else idx
        t = self._ps_term(idx)
        if not t or not t["hwnd"]:
            return
        if t.get("agent") == "claude":
            # 运行 claude 的终端固定纯黑底浅色字（亮色主题下 Claude Code TUI 可读性差）
            bg, fg = "#000000", "#f0f0f0"
        else:
            bg = self._ps_resolve_bg()
            fg = self._ps_fg_for_bg(bg)
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(idx)
            if not hout:
                return
            info = _CONSOLE_SCREEN_BUFFER_INFOEX()
            info.cbSize = ctypes.sizeof(_CONSOLE_SCREEN_BUFFER_INFOEX)
            if not k32.GetConsoleScreenBufferInfoEx(hout, ctypes.byref(info)):
                return
            info.ColorTable[0] = self._ps_hex_to_colorref(bg)
            info.ColorTable[7] = self._ps_hex_to_colorref(fg)
            k32.SetConsoleScreenBufferInfoEx(hout, ctypes.byref(info))
        except Exception as e:
            print(f"[PS] 设置背景色失败: {e}")
        finally:
            if hin:
                k32.CloseHandle(hin)
            if hout:
                k32.CloseHandle(hout)
            self._ps_detach_console()

    def _ps_apply_bg(self):
        """应用当前背景色配置到所有已启动终端 + 持久化。"""
        self._ps_bg = self._ps_bg_var.get()
        self._save_config()
        for i in range(self._ps_count):
            t = self._ps_term(i)
            if t and t.get("started") and t.get("hwnd"):
                self._ps_set_background(i)

    def _ps_show_bg_menu(self):
        """弹出背景色预设菜单（跟随主题 + 7 档预设）。"""
        menu = tk.Menu(self, tearoff=0)
        for val, name in self._PS_BG_PRESETS:
            menu.add_radiobutton(label=name, variable=self._ps_bg_var,
                                 value=val, command=self._ps_apply_bg)
        self._ps_freeze_menu(menu)
        try:
            x = self._ps_bg_btn.winfo_rootx()
            y = self._ps_bg_btn.winfo_rooty() + self._ps_bg_btn.winfo_height()
            menu.tk_popup(x, y)
        except Exception:
            self._ps_unfreeze_menu(menu)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
            try:
                if not menu.winfo_ismapped():
                    self._ps_unfreeze_menu(menu)
            except Exception:
                self._ps_unfreeze_menu(menu)

    def _ps_apply_font(self):
        """字体/字号设置变化后：强制重刷所有已启动终端（字体族也可能变了）。"""
        for i in range(self._ps_count):
            t = self._ps_term(i)
            if t and t.get("started") and t.get("hwnd"):
                t["font_size"] = None  # 强制 _ps_resize 走 _ps_set_font 重设字体
                self._ps_resize(i)

    def _ps_open_settings(self):
        """打开 PowerShell 终端设置窗：字号模式/固定字号/目标列数 + 背景色。"""
        win = getattr(self, "_ps_settings_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return
        win = tk.Toplevel(self)
        win.title("PowerShell 终端设置")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self)
        self._ps_settings_win = win

        mode_var = tk.StringVar(value=getattr(self, "_ps_font_mode", "auto"))
        fixed_var = tk.IntVar(value=int(getattr(self, "_ps_font_size", 14)))
        auto_cols_var = tk.BooleanVar(value=(getattr(self, "_ps_target_cols", 0) <= 0))
        cols_var = tk.IntVar(value=(getattr(self, "_ps_target_cols", 0) if getattr(self, "_ps_target_cols", 0) > 0
                                    else self._ps_target_cols_for()))
        bg_var = tk.StringVar(value=getattr(self, "_ps_bg", "auto"))
        face_var = tk.StringVar(value=getattr(self, "_ps_font_face", ""))
        wt_var = tk.BooleanVar(value=bool(getattr(self, "_ps_claude_in_wt", False)))

        body = tk.Frame(win, bg=BG)
        body.pack(fill=tk.BOTH, expand=True, padx=16, pady=12)

        # ── 字号 ──
        tk.Label(body, text="🔤 字号", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).grid(
                 row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        tk.Radiobutton(body, text="自动适应窗口（按终端数量调整列数，字号保持可读）",
                       variable=mode_var, value="auto", bg=BG, fg=TEXT,
                       selectcolor=ENTRY, activebackground=BG, activeforeground=TEXT,
                       anchor="w", font=("Microsoft YaHei UI", 9)).grid(
                       row=1, column=0, columnspan=2, sticky="w")
        tk.Radiobutton(body, text="固定字号", variable=mode_var, value="fixed",
                       bg=BG, fg=TEXT, selectcolor=ENTRY, activebackground=BG,
                       activeforeground=TEXT, anchor="w",
                       font=("Microsoft YaHei UI", 9)).grid(
                       row=2, column=0, columnspan=2, sticky="w")

        # 固定字号 slider（9~22 px）
        fixed_row = tk.Frame(body, bg=BG)
        fixed_row.grid(row=3, column=0, columnspan=2, sticky="w", padx=(24, 0), pady=(2, 0))
        tk.Label(fixed_row, text="字号(px):", bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).pack(side=tk.LEFT)
        tk.Label(fixed_row, textvariable=fixed_var, bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 8, "bold"), width=3).pack(side=tk.LEFT, padx=(4, 0))
        tk.Scale(fixed_row, from_=9, to=22, resolution=1, orient=tk.HORIZONTAL,
                 variable=fixed_var, length=180, bg=BG, fg=TEXT, troughcolor=ENTRY,
                 highlightthickness=0, showvalue=0).pack(side=tk.LEFT, padx=(4, 0))

        # 目标列数（自动模式）：默认「自动按窗口数量」，取消勾选则手动指定
        cols_row = tk.Frame(body, bg=BG)
        cols_row.grid(row=4, column=0, columnspan=2, sticky="w", padx=(24, 0), pady=(2, 0))
        tk.Checkbutton(cols_row, text="自动按窗口数量", variable=auto_cols_var,
                       bg=BG, fg=TEXT, selectcolor=ENTRY, activebackground=BG,
                       activeforeground=TEXT,
                       font=("Microsoft YaHei UI", 8)).pack(side=tk.LEFT)
        tk.Label(cols_row, text="每终端列数:", bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(cols_row, textvariable=cols_var, bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 8, "bold"), width=3).pack(side=tk.LEFT, padx=(2, 0))
        tk.Scale(cols_row, from_=40, to=220, resolution=5, orient=tk.HORIZONTAL,
                 variable=cols_var, length=180, bg=BG, fg=TEXT, troughcolor=ENTRY,
                 highlightthickness=0, showvalue=0).pack(side=tk.LEFT, padx=(4, 0))

        # ── 字体（空=自动：优先含符号图标的等宽 CJK 字体，如 Sarasa Mono SC）──
        tk.Label(body, text="🔤 字体", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).grid(
                 row=5, column=0, columnspan=2, sticky="w", pady=(12, 2))
        face_row = tk.Frame(body, bg=BG)
        face_row.grid(row=6, column=0, columnspan=2, sticky="w")
        tk.Label(face_row, text="字体名:", bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).pack(side=tk.LEFT)
        face_entry = tk.Entry(face_row, textvariable=face_var, bg=ENTRY, fg=TEXT,
                              insertbackground=TEXT, relief=tk.FLAT, width=24,
                              font=("Microsoft YaHei UI", 8))
        face_entry.pack(side=tk.LEFT, padx=(4, 0), ipady=2)
        tk.Label(face_row, text="留空自动（推荐装 Sarasa Mono SC / Maple Mono NF CN）",
                 bg=BG, fg=DIM, font=("Microsoft YaHei UI", 7)).pack(
                 side=tk.LEFT, padx=(6, 0))

        # ── Claude 启动方式 ──
        tk.Label(body, text="🚀 Claude 启动方式", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).grid(
                 row=7, column=0, columnspan=2, sticky="w", pady=(12, 2))
        tk.Checkbutton(
            body,
            text="双击路径用 Windows Terminal 运行 Claude（推荐：图标完整、自动换行）",
            variable=wt_var, bg=BG, fg=TEXT, selectcolor=ENTRY,
            activebackground=BG, activeforeground=TEXT,
            font=("Microsoft YaHei UI", 8)).grid(
            row=8, column=0, columnspan=2, sticky="w")

        # ── 背景色 ──
        tk.Label(body, text="🎨 背景色", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).grid(
                 row=9, column=0, columnspan=2, sticky="w", pady=(12, 4))
        bg_row = tk.Frame(body, bg=BG)
        bg_row.grid(row=10, column=0, columnspan=2, sticky="w")
        for i, (val, name) in enumerate(self._PS_BG_PRESETS):
            tk.Radiobutton(bg_row, text=name, variable=bg_var, value=val,
                           bg=BG, fg=TEXT, selectcolor=ENTRY, activebackground=BG,
                           activeforeground=TEXT,
                           font=("Microsoft YaHei UI", 8)).grid(
                           row=i // 3, column=i % 3, sticky="w", padx=(0, 10), pady=1)

        def _pick_bg():
            cur = bg_var.get()
            color = colorchooser.askcolor(
                color=cur if (isinstance(cur, str) and cur.startswith("#")) else "#0d1117",
                title="选择背景色")
            if color and color[1]:
                bg_var.set(color[1].lower())

        tk.Button(bg_row, text="自定义…", command=_pick_bg, bg=ENTRY, fg=TEXT,
                  relief=tk.FLAT, font=("Microsoft YaHei UI", 8), cursor="hand2",
                  padx=8).grid(row=len(self._PS_BG_PRESETS) // 3,
                               column=len(self._PS_BG_PRESETS) % 3, sticky="w",
                               padx=(0, 10), pady=1)

        # ── 按钮 ──
        btn_row = tk.Frame(win, bg=BG)
        btn_row.pack(fill=tk.X, padx=16, pady=(0, 12))

        def _apply():
            self._ps_font_mode = mode_var.get()
            self._ps_font_size = int(fixed_var.get())
            self._ps_target_cols = 0 if auto_cols_var.get() else int(cols_var.get())
            self._ps_font_face = face_var.get().strip()
            self._ps_claude_in_wt = bool(wt_var.get())
            self._ps_bg = bg_var.get()
            # 同步顶部「🎨 背景」按钮绑定的变量，避免旧值覆盖
            if hasattr(self, "_ps_bg_var"):
                self._ps_bg_var.set(bg_var.get())
            self._save_config()
            self._ps_apply_font()
            for i in range(self._ps_count):
                t = self._ps_term(i)
                if t and t.get("started") and t.get("hwnd"):
                    self._ps_set_background(i)
            win.destroy()
            self._ps_settings_win = None

        def _reset():
            mode_var.set("auto")
            fixed_var.set(14)
            auto_cols_var.set(True)
            cols_var.set(80)
            face_var.set("")
            wt_var.set(False)
            bg_var.set("auto")

        RoundedButton(btn_row, text="恢复默认", command=_reset, bg="#454b63", fg="white",
                      relief=tk.FLAT, cursor="hand2",
                      font=("Microsoft YaHei UI", 9), padx=10).pack(side=tk.LEFT)
        RoundedButton(btn_row, text="应用", command=_apply, bg=ACCENT, fg="white",
                      relief=tk.FLAT, cursor="hand2",
                      font=("Microsoft YaHei UI", 9), padx=14).pack(side=tk.RIGHT)

        try:
            win.geometry(f"+{self.winfo_rootx() + 120}+{self.winfo_rooty() + 120}")
        except Exception:
            pass
        win.grab_set()
        win.focus_force()

    def _ps_rename_terminal(self, idx):
        """重命名终端（按钮显示名），留空恢复默认「终端 N」。"""
        t = self._ps_term(idx)
        if not t:
            return
        old = self._ps_names[idx] if idx < len(self._ps_names) else ""
        new = simpledialog.askstring(
            f"终端 {idx + 1} 名称",
            "给这个终端起个名字（如 BMS调试、网口），留空恢复默认：",
            initialvalue=old, parent=self)
        if new is None:
            return
        new = new.strip()
        if idx >= len(self._ps_names):
            self._ps_names.extend([""] * (idx + 1 - len(self._ps_names)))
        self._ps_names[idx] = new
        self._ps_rebuild_term_buttons()
        self._save_config()

    def _ps_paste_text(self, text, idx=None):
        """把给定文本注入到指定（默认持焦点）终端（等价于把该文本 Ctrl+V 进去）。"""
        target = self._ps_focused_terminal() if idx is None else idx
        t = self._ps_term(target)
        if not t or not t["hwnd"]:
            return
        if not text:
            return
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        k32 = self._ps_console_api()
        hin = hout = None
        try:
            hin, hout = self._ps_attach_console(target)
            if not hin:
                return
            records = []
            for ch in text:
                if ch == "\n":
                    ch = "\r"  # 换行 → VK_RETURN
                for down in (True, False):
                    r = _INPUT_RECORD()
                    r.EventType = 0x0001  # KEY_EVENT
                    ke = r.KeyEvent
                    ke.bKeyDown = down
                    ke.wRepeatCount = 1
                    ke.dwControlKeyState = 0
                    if ch == "\r":
                        ke.wVirtualKeyCode = 0x0D  # VK_RETURN
                        ke.UnicodeChar = "\r"
                    elif ch == "\t":
                        ke.wVirtualKeyCode = 0x09  # VK_TAB
                        ke.UnicodeChar = "\t"
                    else:
                        ke.wVirtualKeyCode = 0
                        ke.UnicodeChar = ch
                    records.append(r)
            if not records:
                return
            arr = (_INPUT_RECORD * len(records))(*records)
            written = wintypes.DWORD()
            k32.WriteConsoleInputW(hin, arr, len(records), ctypes.byref(written))
        except Exception as e:
            print(f"[PS] 粘贴失败: {e}")
        finally:
            if hin:
                k32.CloseHandle(hin)
            if hout:
                k32.CloseHandle(hout)
            self._ps_detach_console()

    def _ps_paste_clipboard(self):
        """把剪贴板文本注入到当前持焦点的终端（等价于 Ctrl+V）。"""
        try:
            text = self.clipboard_get()
        except Exception:
            return
        self._ps_paste_text(text)

    def _ps_paste_clipboard_to(self, idx):
        """把系统剪贴板文本粘贴进指定终端（右键菜单「📋 粘贴」）。"""
        try:
            text = self.clipboard_get()
        except Exception:
            text = ""
        if not text:
            try:
                self._ps_status_var.set("⚠ 剪贴板为空，无法粘贴")
            except Exception:
                pass
            return
        t = self._ps_term(idx)
        if not t or not t.get("hwnd"):
            try:
                self._ps_status_var.set("⚠ 该终端尚未启动，无法粘贴")
            except Exception:
                pass
            return
        if idx != self._ps_active:
            self._ps_active = idx
            self._ps_refresh_term_buttons()
        self._ps_activate(idx)
        self._ps_paste_text(text, idx)
        try:
            self._ps_status_var.set(f"📋 已粘贴 {len(text)} 个字符")
        except Exception:
            pass

    # ── 常用文本片段（每终端独立一套，每个片段一个 .txt 文本文件）──

    def _ps_snippet_dir(self, idx):
        """返回终端 idx 的片段 .txt 存放目录。"""
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ps_snippets")
        return os.path.join(base, f"终端{idx+1}")

    def _ps_load_snippets(self, idx):
        """从磁盘 .txt 读回终端 idx 的片段列表 [{name,text}]（文件名即名称）。"""
        d = self._ps_snippet_dir(idx)
        out = []
        if os.path.isdir(d):
            try:
                for fn in sorted(os.listdir(d)):
                    if not fn.lower().endswith(".txt"):
                        continue
                    p = os.path.join(d, fn)
                    try:
                        with open(p, "r", encoding="utf-8-sig") as f:
                            text = f.read()
                    except Exception:
                        text = ""
                    out.append({"name": fn[:-4], "text": text})
            except Exception:
                pass
        return out

    def _ps_save_snippets(self, idx):
        """把终端 idx 的片段列表落盘：一个片段一个 .txt（文件名=名称），并删除已移除的旧文件。"""
        d = self._ps_snippet_dir(idx)
        try:
            os.makedirs(d, exist_ok=True)
            for fn in os.listdir(d):
                if fn.lower().endswith(".txt"):
                    try:
                        os.remove(os.path.join(d, fn))
                    except Exception:
                        pass
        except Exception:
            return
        for i, it in enumerate(self._ps_snippets[idx]):
            name = (it.get("name") or "").strip()
            if not name:
                name = f"片段{i+1}"
            safe = "".join(c for c in name if c not in '\\/:*?"<>|').strip() or f"片段{i+1}"
            p = os.path.join(d, safe + ".txt")
            n = 2
            while os.path.exists(p):
                p = os.path.join(d, f"{safe}_{n}.txt")
                n += 1
            try:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(it.get("text", ""))
            except Exception:
                pass

    def _ps_open_snippets(self, idx):
        """打开指定终端的「常用文本片段」编辑窗（BJYZ 风格：PanedWindow 左右分栏，
        左侧列表 + 顶部搜索实时过滤，右侧名称/内容编辑 + 防抖自动保存）。
        双击片段直接粘贴到终端；打开期间暂停焦点看门狗，避免抢走输入光标。"""
        if idx < 0 or idx >= 12:
            return
        win = getattr(self, "_ps_snippet_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            return
        # 打开前从磁盘 .txt 刷新该终端片段（一个片段一个文本文件）
        self._ps_snippets[idx] = self._ps_load_snippets(idx)
        win = tk.Toplevel(self)
        win.title(f"终端 {idx+1} 常用文本片段")
        win.geometry("780x500")
        win.configure(bg=BG)
        win.transient(self)
        self._ps_snippet_win = win
        self._ps_snippet_open = True   # 暂停焦点看门狗，防止抢走 Text 输入光标

        st = {"cur": None, "save_job": None, "search_job": None, "loading": False}
        lb_map = {}   # listbox 显示行 -> 真实片段 index

        def _snippets():
            return self._ps_snippets[idx]

        def _label(it):
            name = (it.get("name") or "").strip()
            if not name:
                name = (it.get("text") or "").splitlines()[0].strip() if it.get("text") else ""
            return (name[:40] + "…") if len(name) > 40 else (name or "(空)")

        def _flush_cur(save=True):
            c = st["cur"]
            if c is None or not (0 <= c < len(_snippets())):
                return
            it = _snippets()[c]
            it["name"] = name_var.get().strip()
            it["text"] = txt.get("1.0", "end-1c")
            if save:
                self._ps_save_snippets(idx)

        def _close():
            _flush_cur(save=True)
            for k in ("save_job", "search_job"):
                if st.get(k):
                    try:
                        self.after_cancel(st[k])
                    except Exception:
                        pass
            self._ps_snippet_open = False
            self._ps_snippet_win = None
            win.destroy()

        def _match(it):
            q = search_var.get().strip()
            kws = [k.lower() for k in q.split()] if q else []
            if not kws:
                return True
            hay = ((it.get("name") or "") + "\n" + (it.get("text") or "")).lower()
            return all(kw in hay for kw in kws)

        def _refresh_list():
            _flush_cur(save=True)
            lb.delete(0, tk.END)
            lb_map.clear()
            for i, it in enumerate(_snippets()):
                if _match(it):
                    lb.insert(tk.END, _label(it))
                    lb_map[lb.size() - 1] = i
            search_count_var.set(f"{len(lb_map)} 条" if search_var.get().strip() else "")
            c = st["cur"]
            sel_line = None
            for line, real in lb_map.items():
                if real == c:
                    sel_line = line
                    break
            if sel_line is not None:
                lb.selection_set(sel_line)
                lb.see(sel_line)
            elif lb.size() > 0:
                lb.selection_set(0)
                lb.see(0)

        def _refresh_cur_label():
            c = st["cur"]
            if c is None:
                return
            for line, real in lb_map.items():
                if real == c:
                    lb.delete(line)
                    lb.insert(line, _label(_snippets()[c]))
                    break

        def _load_cur():
            c = st["cur"]
            st["loading"] = True
            name_var.set("")
            txt.delete("1.0", tk.END)
            if c is not None and 0 <= c < len(_snippets()):
                it = _snippets()[c]
                name_var.set(it.get("name", ""))
                txt.insert("1.0", it.get("text", ""))
            txt.edit_modified(False)
            st["loading"] = False

        def _on_select(event=None):
            sel = lb.curselection()
            if not sel:
                return
            _flush_cur(save=True)
            st["cur"] = lb_map.get(sel[0])
            _load_cur()
            txt.focus_set()

        def _do_save():
            st["save_job"] = None
            _flush_cur(save=True)
            _refresh_cur_label()
            import time
            save_state_lbl.config(text=f"已自动保存 {time.strftime('%H:%M:%S')}")

        def _schedule_save():
            if st["loading"]:
                return
            if st["save_job"]:
                try:
                    self.after_cancel(st["save_job"])
                except Exception:
                    pass
            save_state_lbl.config(text="• 编辑中…")
            st["save_job"] = self.after(1500, _do_save)

        def _on_modified(event=None):
            txt.edit_modified(False)
            _schedule_save()

        def _on_name_change(*a):
            _schedule_save()

        def _do_search():
            st["search_job"] = None
            _refresh_list()

        def _search_debounce():
            if st.get("search_job"):
                try:
                    self.after_cancel(st["search_job"])
                except Exception:
                    pass
            st["search_job"] = self.after(300, _do_search)

        def _add():
            _flush_cur(save=True)
            _snippets().append({"name": "", "text": ""})
            st["cur"] = len(_snippets()) - 1
            self._ps_save_snippets(idx)
            _refresh_list()
            _load_cur()
            name_entry.focus_set()

        def _delete():
            c = st["cur"]
            if c is None or not (0 <= c < len(_snippets())):
                return
            del _snippets()[c]
            self._ps_save_snippets(idx)
            st["cur"] = None
            _refresh_list()
            _load_cur()

        def _paste():
            _flush_cur(save=True)
            text = txt.get("1.0", "end-1c")
            if text.strip():
                self._ps_paste_text(text, idx)

        def _on_dbl(event=None):
            sel = lb.curselection()
            if not sel:
                return
            _flush_cur(save=True)
            st["cur"] = lb_map.get(sel[0])
            _load_cur()
            it = _snippets()[st["cur"]]
            if it.get("text", "").strip():
                self._ps_paste_text(it.get("text", ""), idx)

        # ── PanedWindow 左右分栏（可拖拽调宽）──
        paned = tk.PanedWindow(win, orient=tk.HORIZONTAL, bg=BORDER,
                               sashwidth=3, sashrelief=tk.FLAT, opaqueresize=True)
        paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        left = tk.Frame(paned, bg=PANEL)
        paned.add(left, minsize=180, width=250, stretch="never")
        right = tk.Frame(paned, bg=BG)
        paned.add(right, minsize=360, stretch="always")

        # ── 左侧：标题 + 搜索 + 工具条 + 列表 ──
        left.rowconfigure(3, weight=1)
        left.columnconfigure(0, weight=1)
        hdr = tk.Frame(left, bg=PANEL)
        hdr.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        tk.Label(hdr, text="📝 片段", bg=PANEL, fg=TEXT,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side=tk.LEFT)

        search_row = tk.Frame(left, bg=PANEL)
        search_row.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 2))
        search_var = tk.StringVar()
        search_var.trace_add("write", lambda *a: _search_debounce())
        s_e = tk.Entry(search_row, textvariable=search_var, bg=ENTRY, fg=TEXT,
                       insertbackground=TEXT, relief=tk.FLAT,
                       font=("Microsoft YaHei UI", 8))
        s_e.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
        s_e.bind("<Return>", lambda e: _do_search())
        search_count_var = tk.StringVar(value="")
        tk.Label(search_row, textvariable=search_count_var, bg=PANEL, fg=DIM,
                 font=("Microsoft YaHei UI", 7), width=10, anchor="e").pack(side=tk.LEFT, padx=(4, 0))

        tb = tk.Frame(left, bg=PANEL)
        tb.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 2))
        RoundedButton(tb, text="+ 片段", command=_add, bg=GREEN, fg="white",
                      relief=tk.FLAT, cursor="hand2",
                      font=("Microsoft YaHei UI", 8, "bold"), padx=6).pack(side=tk.LEFT, padx=(0, 3))
        RoundedButton(tb, text="🗑 删除", command=_delete, bg="#454b63", fg="white",
                      relief=tk.FLAT, cursor="hand2",
                      font=("Microsoft YaHei UI", 8), padx=6).pack(side=tk.LEFT, padx=3)

        tree_outer = tk.Frame(left, bg=PANEL)
        tree_outer.grid(row=3, column=0, sticky="nsew", padx=8, pady=(0, 8))
        tree_outer.rowconfigure(0, weight=1)
        tree_outer.columnconfigure(0, weight=1)
        lb = tk.Listbox(tree_outer, bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                        selectbackground=ACCENT, selectforeground="white",
                        activestyle="none", highlightthickness=0,
                        font=("Microsoft YaHei UI", 9))
        lb_sb = ttk.Scrollbar(tree_outer, command=lb.yview)
        lb.configure(yscrollcommand=lb_sb.set)
        lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        lb_sb.pack(side=tk.RIGHT, fill=tk.Y)

        # ── 右侧：工具条（保存状态 + 粘贴）+ 名称 + 内容 ──
        right.rowconfigure(4, weight=1)
        right.columnconfigure(0, weight=1)
        toolbar = tk.Frame(right, bg=BG)
        toolbar.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 2))
        save_state_lbl = tk.Label(toolbar, text="", bg=BG, fg=DIM,
                                  font=("Microsoft YaHei UI", 7))
        save_state_lbl.pack(side=tk.LEFT)
        RoundedButton(toolbar, text="粘贴到终端", command=_paste, bg=ACCENT, fg="white",
                      relief=tk.FLAT, cursor="hand2",
                      font=("Microsoft YaHei UI", 8, "bold"), padx=10).pack(side=tk.RIGHT)

        tk.Label(right, text="名称（可重命名）", bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).grid(row=1, column=0, sticky="w", padx=8, pady=(0, 2))
        name_var = tk.StringVar()
        name_var.trace_add("write", _on_name_change)
        name_entry = tk.Entry(right, textvariable=name_var, bg=ENTRY, fg=TEXT,
                              insertbackground=TEXT, relief=tk.FLAT,
                              font=("Microsoft YaHei UI", 9))
        name_entry.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 4))

        tk.Label(right, text="内容（编辑后自动保存）", bg=BG, fg=DIM,
                 font=("Microsoft YaHei UI", 8)).grid(row=3, column=0, sticky="w", padx=8, pady=(0, 2))
        body = tk.Frame(right, bg=CARD)
        body.grid(row=4, column=0, sticky="nsew", padx=8, pady=(0, 8))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        txt = tk.Text(body, bg=CARD, fg=TEXT, insertbackground=TEXT, relief=tk.FLAT,
                      wrap="none", undo=True, font=("Consolas", 10), padx=6, pady=6)
        t_sb = ttk.Scrollbar(body, command=txt.yview)
        txt.configure(yscrollcommand=t_sb.set)
        txt.grid(row=0, column=0, sticky="nsew")
        t_sb.grid(row=0, column=1, sticky="ns")

        lb.bind("<<ListboxSelect>>", _on_select)
        lb.bind("<Double-Button-1>", _on_dbl)
        txt.bind("<<Modified>>", _on_modified)

        _refresh_list()
        if _snippets():
            st["cur"] = lb_map.get(0, 0)
            _load_cur()
        win.protocol("WM_DELETE_WINDOW", _close)
        # 给窗口焦点，让输入光标可见
        win.after(50, lambda: (win.focus_force(), txt.focus_set()))

    # ── 片段按钮 hover 浮层：弹列表，双击直接粘贴到对应终端 ──

    def _ps_cancel_hover_jobs(self):
        """取消 hover 弹出/关闭的两个防抖 after，防止旧任务在浮层已关后误触发。"""
        for attr in ("_ps_hover_job", "_ps_hover_close_job"):
            j = getattr(self, attr, None)
            if j:
                try:
                    self.after_cancel(j)
                except Exception:
                    pass
                setattr(self, attr, None)

    def _ps_on_snippet_hover(self, idx):
        """鼠标移入片段按钮：150ms 防抖后弹出该终端的片段列表浮层。"""
        self._ps_cancel_hover_jobs()
        self._ps_hover_job = self.after(150, lambda: self._ps_show_snippet_popup(idx))

    def _ps_on_snippet_leave(self):
        """鼠标移出片段按钮：延迟关闭浮层（若期间进入浮层会被复检拦截）。"""
        self._ps_schedule_popup_close()

    def _ps_popup_enter(self, event=None):
        """鼠标进入浮层：立即取消即将关闭的延迟，让用户能在列表里操作。"""
        if self._ps_hover_close_job:
            try:
                self.after_cancel(self._ps_hover_close_job)
            except Exception:
                pass
            self._ps_hover_close_job = None

    def _ps_popup_leave(self, event=None):
        """鼠标移出浮层：延迟关闭（复检确认真的离开后才关）。"""
        self._ps_schedule_popup_close()

    def _ps_schedule_popup_close(self):
        self._ps_cancel_hover_jobs()
        self._ps_hover_close_job = self.after(300, self._ps_close_popup_if_outside)

    def _ps_point_in_popup(self, px, py):
        pop = self._ps_hover_popup
        if pop is None or not pop.winfo_exists():
            return False
        x0, y0 = pop.winfo_rootx(), pop.winfo_rooty()
        return x0 <= px <= x0 + pop.winfo_width() and y0 <= py <= y0 + pop.winfo_height()

    def _ps_close_popup_if_outside(self):
        """复检鼠标真实位置：仍在浮层或片段按钮内则暂不关，否则关闭。
        用坐标复检而非 Enter/Leave，是因为 Tk 的 Leave 在鼠标进入子控件时也会触发，
        单靠事件会误判成“已移出”。"""
        self._ps_hover_close_job = None
        pop = self._ps_hover_popup
        if pop is None or not pop.winfo_exists():
            return
        try:
            px, py = self.winfo_pointerx(), self.winfo_pointery()
            if self._ps_point_in_popup(px, py):
                self._ps_hover_close_job = self.after(300, self._ps_close_popup_if_outside)
                return
            idx = self._ps_hover_popup_idx
            btn = self._ps_snippet_btns.get(idx)
            if btn is not None and btn.winfo_exists():
                bx0, by0 = btn.winfo_rootx(), btn.winfo_rooty()
                if bx0 <= px <= bx0 + btn.winfo_width() and \
                        by0 <= py <= by0 + btn.winfo_height():
                    self._ps_hover_close_job = self.after(300, self._ps_close_popup_if_outside)
                    return
        except Exception:
            pass
        self._ps_close_snippet_popup()

    def _ps_close_snippet_popup(self):
        """关闭片段 hover 浮层并清空引用。"""
        self._ps_cancel_hover_jobs()
        pop = self._ps_hover_popup
        self._ps_hover_popup = None
        self._ps_hover_popup_idx = None
        if pop is not None:
            try:
                pop.destroy()
            except Exception:
                pass

    def _ps_paste_when_ready(self, idx, text, tries=20):
        """终端就绪后把 text 粘贴进去；未启动时每 300ms 重试（最多 tries 次），
        适配刚点击数量/切换后 conhost 窗口还在异步创建的情况。"""
        t = self._ps_term(idx)
        user32 = self._get_user32()
        if t and t["hwnd"] and user32.IsWindow(t["hwnd"]):
            self._ps_paste_text(text, idx)
            return
        if tries > 0:
            self.after(300, lambda: self._ps_paste_when_ready(idx, text, tries - 1))

    def _ps_show_snippet_popup(self, idx):
        """在片段按钮正下方弹出该终端的片段列表浮层；双击列表项直接粘贴到该终端。"""
        btn = self._ps_snippet_btns.get(idx)
        if btn is None:
            return
        # 同一终端浮层已在显示则不再重建
        if self._ps_hover_popup is not None and self._ps_hover_popup_idx == idx \
                and self._ps_hover_popup.winfo_exists():
            return
        self._ps_close_snippet_popup()

        self._ps_snippets[idx] = self._ps_load_snippets(idx)
        snippets = self._ps_snippets[idx]

        try:
            btn.update_idletasks()
            x = btn.winfo_rootx()
            y = btn.winfo_rooty() + btn.winfo_height() + 2
        except Exception:
            return

        w = 300
        est_h = min(46 + min(max(1, len(snippets)), 10) * 22 + 8, 300)
        sh = self.winfo_screenheight()
        sw = self.winfo_screenwidth()
        if y + est_h > sh:
            y = btn.winfo_rooty() - est_h - 2
        if x + w > sw:
            x = max(0, sw - w - 4)

        pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        pop.configure(bg=CARD)
        pop.withdraw()
        self._ps_hover_popup = pop
        self._ps_hover_popup_idx = idx

        hdr = tk.Frame(pop, bg=PANEL)
        hdr.pack(fill=tk.X, padx=6, pady=(6, 2))
        tk.Label(hdr, text=f"📝 终端 {idx + 1} 片段", bg=PANEL, fg=TEXT,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(side=tk.LEFT)
        RoundedButton(hdr, text="✎ 编辑", bg=ACCENT, fg="white", relief=tk.FLAT,
                      cursor="hand2", font=("Microsoft YaHei UI", 8), padx=8,
                      command=lambda: (self._ps_close_snippet_popup(),
                                       self._ps_open_snippets(idx))).pack(side=tk.RIGHT)

        body = tk.Frame(pop, bg=CARD)
        body.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 6))
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        lb = tk.Listbox(body, bg=ENTRY, fg=TEXT, relief=tk.FLAT,
                        selectbackground=ACCENT, selectforeground="white",
                        activestyle="none", highlightthickness=0,
                        font=("Microsoft YaHei UI", 9))
        lb_sb = ttk.Scrollbar(body, command=lb.yview)
        lb.configure(yscrollcommand=lb_sb.set)
        lb.grid(row=0, column=0, sticky="nsew")
        lb_sb.grid(row=0, column=1, sticky="ns")

        lb_map = {}

        def _label(it):
            name = (it.get("name") or "").strip()
            if not name:
                name = (it.get("text") or "").splitlines()[0].strip() if it.get("text") else ""
            return (name[:40] + "…") if len(name) > 40 else (name or "(空)")

        for i, it in enumerate(snippets):
            lb.insert(tk.END, _label(it))
            lb_map[lb.size() - 1] = i
        if not snippets:
            lb.insert(tk.END, "（暂无片段，点右上角「✎ 编辑」新建）")

        def _on_dbl(event=None):
            sel = lb.curselection()
            if not sel:
                return
            real = lb_map.get(sel[0])
            if real is None:
                return
            it = snippets[real]
            text = (it.get("text") or "").strip()
            self._ps_close_snippet_popup()
            if text:
                # 激活对应终端（未启动则启动），就绪后自动粘贴到该终端输入位置
                self._ps_switch(idx)
                self._ps_paste_when_ready(idx, text)

        lb.bind("<Double-Button-1>", _on_dbl)
        pop.bind("<Enter>", self._ps_popup_enter)
        pop.bind("<Leave>", self._ps_popup_leave)

        pop.geometry(f"{w}x{est_h}+{x}+{y}")
        pop.deiconify()

    def _ps_start_key_hook(self):
        """启动 WH_KEYBOARD_LL 钩子线程，捕获 Ctrl+V / Shift+Insert 触发粘贴。
        钩子回调只置位 _ps_paste_requested（不调 Tk），主线程 after 轮询消费。"""
        if self._ps_hook_alive:
            return
        self._ps_hook_alive = True
        self._ps_paste_requested = False
        try:
            t = self._ps_term()
            h = (t["host_hwnd"] or t["hwnd"]) if t else None
            self._ps_toplevel_hwnd = self._get_user32().GetAncestor(
                h or self.winfo_id(), 2)  # GA_ROOT
        except Exception:
            self._ps_toplevel_hwnd = self.winfo_id()
        th = threading.Thread(target=self._ps_hook_thread, daemon=True,
                              name="ps-key-hook")
        th.start()
        if not getattr(self, "_ps_poll_started", False):
            self._ps_poll_started = True
            self._ps_poll_paste()

    def _ps_hook_thread(self):
        user32 = self._get_user32()
        k32 = self._ps_console_api()
        HOOKPROC = ctypes.WINFUNCTYPE(
            ctypes.c_longlong, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        self._ps_hook_callback = HOOKPROC(self._ps_low_level_key_proc)
        self._ps_hook_handle = user32.SetWindowsHookExW(
            13, self._ps_hook_callback, k32.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
        # 鼠标钩子：点进任一已嵌入终端窗口 → 激活该终端并交还键盘焦点
        self._ps_mouse_hook_callback = HOOKPROC(self._ps_low_level_mouse_proc)
        self._ps_mouse_hook_handle = user32.SetWindowsHookExW(
            14, self._ps_mouse_hook_callback, k32.GetModuleHandleW(None), 0)  # WH_MOUSE_LL
        self._ps_hook_thread_id = k32.GetCurrentThreadId()
        msg = _MSG()
        while self._ps_hook_alive:
            r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        if self._ps_hook_handle:
            user32.UnhookWindowsHookEx(self._ps_hook_handle)
            self._ps_hook_handle = None
        if self._ps_mouse_hook_handle:
            user32.UnhookWindowsHookEx(self._ps_mouse_hook_handle)
            self._ps_mouse_hook_handle = None

    def _ps_low_level_key_proc(self, nCode, wParam, lParam):
        if nCode == 0:  # HC_ACTION
            try:
                kb = ctypes.cast(lParam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if wParam in (0x0100, 0x0104):  # WM_KEYDOWN / WM_SYSKEYDOWN
                    user32 = self._get_user32()
                    ctrl = (user32.GetAsyncKeyState(0x11) & 0x8000) != 0
                    shift = (user32.GetAsyncKeyState(0x10) & 0x8000) != 0
                    is_paste = (kb.vkCode == 0x56 and ctrl) or \
                               (kb.vkCode == 0x2D and shift)
                    if is_paste and self._ps_hook_should_handle():
                        self._ps_paste_requested = True
                        return 1  # 吞掉本次按键，避免重复粘贴
            except Exception:
                pass
        return self._get_user32().CallNextHookEx(
            self._ps_hook_handle, nCode, wParam, lParam)

    def _ps_low_level_mouse_proc(self, nCode, wParam, lParam):
        """全局鼠标钩子：左键记录坐标供主线程激活终端；右键在终端窗口内吞掉
        conhost 默认 QuickEdit 粘贴/选择，交给主线程弹 Tk 右键菜单。"""
        if nCode == 0:
            try:
                if wParam == 0x0201:  # WM_LBUTTONDOWN
                    ms = ctypes.cast(lParam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                    self._ps_click_pt = (int(ms.pt_x), int(ms.pt_y))
                elif wParam in (0x0204, 0x0205):  # WM_RBUTTONDOWN / UP
                    ms = ctypes.cast(lParam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                    pt = (int(ms.pt_x), int(ms.pt_y))
                    if self._ps_point_over_terminal(pt):
                        if wParam == 0x0204:
                            self._ps_right_click_pt = pt
                        return 1  # 吞掉，避免 conhost 自己处理右键
            except Exception:
                pass
        return self._get_user32().CallNextHookEx(
            self._ps_mouse_hook_handle, nCode, wParam, lParam)

    def _ps_point_over_terminal(self, pt):
        """判断屏幕坐标是否落在某个已嵌入的 conhost 窗口上（钩子线程可用）。"""
        try:
            user32 = self._get_user32()
            wnd = user32.WindowFromPoint(wintypes.POINT(int(pt[0]), int(pt[1])))
            if not wnd:
                return False
            terms = list(getattr(self, "_ps_terminals", None) or [])
            cur = int(wnd)
            for _ in range(10):
                if not cur:
                    break
                for t in terms:
                    th = t.get("hwnd") if isinstance(t, dict) else None
                    if th and int(th) == cur:
                        return True
                cur = int(user32.GetParent(cur) or 0)
        except Exception:
            pass
        return False

    def _ps_hook_should_handle(self):
        """仅当主窗口前台 + PowerShell 页签可见 + 存在已嵌入终端时才拦截。"""
        if not any(t["hwnd"] for t in self._ps_terminals):
            return False
        if not getattr(self, "_ps_tab_active", False):
            return False
        top = getattr(self, "_ps_toplevel_hwnd", None)
        if not top:
            return False
        try:
            return self._get_user32().GetForegroundWindow() == top
        except Exception:
            return False

    def _ps_poll_paste(self):
        """主线程轮询钩子置位的粘贴请求 / 终端点击请求，消费后执行。"""
        if getattr(self, "_ps_paste_requested", False):
            self._ps_paste_requested = False
            if self._ps_tab_active and any(
                    t["hwnd"] for t in self._ps_terminals):
                self._ps_paste_clipboard()
        pt = getattr(self, "_ps_click_pt", None)
        if pt is not None:
            self._ps_click_pt = None
            if getattr(self, "_ps_tab_active", False):
                self._ps_handle_terminal_click(pt)
        rpt = getattr(self, "_ps_right_click_pt", None)
        if rpt is not None:
            self._ps_right_click_pt = None
            if getattr(self, "_ps_tab_active", False):
                self._ps_handle_terminal_right_click(rpt)
        self.after(60, self._ps_poll_paste)

    def _ps_terminal_hit_at(self, pt):
        """返回屏幕坐标命中的终端下标（未命中 None）。"""
        try:
            px, py = pt
            user32 = self._get_user32()
            for i in range(len(self._ps_terminals)):
                t = self._ps_term(i)
                if not t or not t.get("started") or not t.get("hwnd"):
                    continue
                if not user32.IsWindow(t["hwnd"]):
                    continue
                frame = t["host_frame"]
                try:
                    if not frame.winfo_ismapped():
                        continue
                    fx, fy = frame.winfo_rootx(), frame.winfo_rooty()
                    fw, fh = frame.winfo_width(), frame.winfo_height()
                except Exception:
                    continue
                if fw > 10 and fh > 10 and fx <= px <= fx + fw and fy <= py <= fy + fh:
                    return i
        except Exception:
            pass
        return None

    def _ps_handle_terminal_right_click(self, pt):
        """右键点在已嵌入终端窗口内 → 激活该终端并弹出右键菜单（含 📋 粘贴）。"""
        try:
            hit = self._ps_terminal_hit_at(pt)
            if hit is None:
                return
            t = self._ps_term(hit)
            if hit != self._ps_active:
                self._ps_active = hit
                self._ps_refresh_term_buttons()
                self._ps_status_var.set(t["status"])
            self._ps_activate(hit)
            self._ps_term_menu_at(hit, pt[0], pt[1])
        except Exception:
            pass

    def _ps_handle_terminal_click(self, pt):
        """点在某个已嵌入终端窗口内 → 激活该终端（更新顶部标签高亮）并把键盘
        焦点交给它的控制台；这样无需先点顶部「终端 N」按钮即可直接打字。"""
        try:
            user32 = self._get_user32()
            top = getattr(self, "_ps_toplevel_hwnd", None)
            if top and int(user32.GetForegroundWindow() or 0) != int(top):
                return
            hit = self._ps_terminal_hit_at(pt)
            if hit is None:
                return
            if (getattr(self, "_ps_pinned", False) and self._ps_count >= 2
                    and hit != getattr(self, "_ps_zoom_idx", None)):
                self._ps_enter_pin_zoom(hit)
            t = self._ps_term(hit)
            if hit != self._ps_active:
                self._ps_active = hit
                self._ps_refresh_term_buttons()
                self._ps_status_var.set(t["status"])
            self._ps_activate(hit)
            # 点击后 conhost 自身可能再处理一次焦点，延迟补一次确保焦点落在它上面
            self.after(80, lambda i=hit: self._ps_reactivate_clicked(i))
        except Exception:
            pass

    def _ps_reactivate_clicked(self, idx):
        try:
            if idx != self._ps_active:
                return
            t = self._ps_term(idx)
            if not t or not t.get("hwnd"):
                return
            user32 = self._get_user32()
            top = getattr(self, "_ps_toplevel_hwnd", None)
            if top and int(user32.GetForegroundWindow() or 0) != int(top):
                return
            if user32.IsWindow(t["hwnd"]):
                self._ps_activate(idx)
        except Exception:
            pass

    def _ps_start_focus_watchdog(self):
        """焦点看门狗：每 200ms 检查鼠标所停终端的控制台是否仍持键盘焦点。
        修复「切到别的窗口再切回，PowerShell 卡住不能输入」：切走后 conhost 子窗口
        丢焦点且不会自动抢回（原生子窗口点击不一定触发 WM_MOUSEACTIVATE 复位），
        这里在鼠标停留在某终端区域、且焦点不在该控制台时主动 SetFocus 抢回。"""
        if not getattr(self, "_ps_watchdog_active", False):
            return
        if getattr(self, "_ps_snippet_open", False):
            # 片段窗打开期间暂停抢焦点，避免 Text 输入框光标被抢走
            self._ps_watchdog_id = self.after(200, self._ps_start_focus_watchdog)
            return
        user32 = self._get_user32()
        if not any(t["hwnd"] and user32.IsWindow(t["hwnd"])
                   for t in self._ps_terminals):
            # 所有终端均未嵌入/已被清理，停止看门狗
            self._ps_watchdog_active = False
            return
        try:
            tab_text = self._notebook.tab(self._notebook.select(), "text").strip()
        except Exception:
            tab_text = ""
        if tab_text == "🖥 PowerShell":
            try:
                px = self.winfo_pointerx()
                py = self.winfo_pointery()
                for i, t in enumerate(self._ps_terminals):
                    if not t["hwnd"] or not user32.IsWindow(t["hwnd"]):
                        continue
                    frame = t["host_frame"]
                    fx, fy = frame.winfo_rootx(), frame.winfo_rooty()
                    fw = max(frame.winfo_width(), 1)
                    fh = max(frame.winfo_height(), 1)
                    if fx <= px <= fx + fw and fy <= py <= fy + fh:
                        # 固定放大中：键盘焦点跟随左半放大窗，而不是鼠标下被换过来的小窗
                        target = i
                        zi = getattr(self, "_ps_zoom_idx", None)
                        if (getattr(self, "_ps_pinned", False)
                                and isinstance(zi, int)
                                and 0 <= zi < len(self._ps_terminals)):
                            target = zi
                        tt = self._ps_terminals[target] if target < len(self._ps_terminals) else t
                        if not tt or not tt["hwnd"] or not user32.IsWindow(tt["hwnd"]):
                            break
                        # 焦点在别的线程/窗口时 GetFocus() 返回 0（falsy），说明控制台
                        # 已持焦点或焦点已移走；只有本线程某控件抢了焦点才需要抢回。
                        focused = user32.GetFocus()
                        if focused and focused != tt["hwnd"]:
                            self._ps_activate(target)
                        break
            except Exception:
                pass
        self._ps_watchdog_id = self.after(200, self._ps_start_focus_watchdog)

    def _ps_stop_focus_watchdog(self):
        """停止焦点看门狗。"""
        self._ps_watchdog_active = False
        wid = getattr(self, "_ps_watchdog_id", None)
        if wid:
            try:
                self.after_cancel(wid)
            except Exception:
                pass
            self._ps_watchdog_id = None

    def _ps_restart(self):
        """重启激活终端。"""
        self._ps_cleanup_terminal(self._ps_active, silent=True)
        self._ps_start(self._ps_active)

    def _ps_cleanup_terminal(self, idx, silent=False):
        """终止/释放单个终端控制台（重启某终端或减少数量时调用）。"""
        t = self._ps_term(idx)
        if not t:
            return
        user32 = self._get_user32()
        hwnd = t["hwnd"]
        if hwnd and user32.IsWindow(hwnd):
            try:
                if t["orig_parent"] is not None:
                    user32.SetParent(hwnd, t["orig_parent"])
                if t["orig_style"] is not None:
                    user32.SetWindowLongW(hwnd, -16, t["orig_style"])
                if t["orig_exstyle"] is not None:
                    user32.SetWindowLongW(hwnd, -20, t["orig_exstyle"])
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            except Exception:
                pass
        if t["process"] and t["process"].poll() is None:
            try:
                t["process"].terminate()
            except Exception:
                pass
        t["hwnd"] = None
        t["process"] = None
        t["host_hwnd"] = None
        t["orig_parent"] = None
        t["orig_style"] = None
        t["orig_exstyle"] = None
        t["started"] = False
        t["agent"] = ""
        t["hook_state"] = ""
        t["status"] = "未启动"
        t["cur_path"] = ""
        t["agent_started_ts"] = 0.0
        t["transcript_key"] = None
        t["transcript"] = ""
        t["turns"] = []
        t["marker_sig"] = None
        t["rail_ys"] = {}
        t["rail_hover"] = None
        t["rail_active"] = None
        t["jumping"] = False
        try:
            for _side in ("a", "q"):
                self._ps_rail_draw(idx, _side)
        except Exception:
            pass

    def _ps_cleanup(self, silent=False):
        """终止/释放全部终端控制台（程序关闭时调用）。"""
        self._ps_stop_focus_watchdog()
        ljob = getattr(self, "_ps_light_job", None)
        if ljob:
            try:
                self.after_cancel(ljob)
            except Exception:
                pass
            self._ps_light_job = None
        brjob = getattr(self, "_ps_matrix_job", None)
        if brjob:
            try:
                self.after_cancel(brjob)
            except Exception:
                pass
            self._ps_matrix_job = None
        bjob = getattr(self, "_ps_buffer_guard_job", None)
        if bjob:
            try:
                self.after_cancel(bjob)
            except Exception:
                pass
            self._ps_buffer_guard_job = None
        sjob = getattr(self, "_dir_sync_job", None)
        if sjob:
            try:
                self.after_cancel(sjob)
            except Exception:
                pass
            self._dir_sync_job = None
        mjob = getattr(self, "_ps_marker_job", None)
        if mjob:
            try:
                self.after_cancel(mjob)
            except Exception:
                pass
            self._ps_marker_job = None
        phjob = getattr(self, "_ps_pin_hover_job", None)
        if phjob:
            try:
                self.after_cancel(phjob)
            except Exception:
                pass
            self._ps_pin_hover_job = None
        try:
            self._ps_rail_hide_tip()
        except Exception:
            pass
        for idx in range(len(self._ps_terminals)):
            self._ps_cleanup_terminal(idx, silent=silent)



class _SafeStream:
    """无控制台/控制台句柄失效时（pythonw 启动，或嵌入终端时 FreeConsole 脱离原
    cmd 控制台之后），对 sys.stdout/sys.stderr 的写操作会抛 OSError[WinError 6]
    「句柄无效」，事件回调里的任何 print 都会把整个程序带崩；这里吞掉写错误。"""
    __slots__ = ("_real",)

    def __init__(self, real):
        self._real = real

    def _call(self, name, *a, **k):
        if self._real is None:
            return None
        try:
            return getattr(self._real, name)(*a, **k)
        except (OSError, ValueError, AttributeError):
            return None

    def write(self, s):
        return self._call("write", s)

    def flush(self):
        return self._call("flush")

    def isatty(self):
        return bool(self._call("isatty"))

    def fileno(self):
        return self._call("fileno")

    def __getattr__(self, name):
        if self._real is None:
            raise AttributeError(name)
        return getattr(self._real, name)


def main():
    if os.name != "nt":
        print("此版本仅支持 Windows。macOS / Linux 请用各自目录下的版本。")
        sys.exit(1)
    sys.stdout = _SafeStream(sys.stdout)
    sys.stderr = _SafeStream(sys.stderr)
    try:
        app = PowerShellTerminalApp()
        app.mainloop()
    except Exception:
        import traceback
        detail = traceback.format_exc()
        try:
            messagebox.showerror(
                "程序异常退出",
                f"程序遇到错误即将退出，请把以下信息截图反馈：\n\n{detail[:2000]}")
        except Exception:
            pass
        try:
            log_path = os.path.join(_app_dir(), "powershell_terminal_crash.txt")
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(detail)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
