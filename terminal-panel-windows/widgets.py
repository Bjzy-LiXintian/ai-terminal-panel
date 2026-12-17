"""通用 tkinter 组件（RoundedButton / SlimScrollbar），从 excel_pdf_sync.py 拆出。

依赖 theme 模块的运行时颜色常量（ui_theme.XXX）与颜色工具函数。
"""

import tkinter as tk
import ui_theme
from ui_theme import _lighten_color, _darken_color, _hex_to_rgb, _rgb_to_hex

# 按钮圆角半径（像素）：改这一个数字统一调整全部按钮弧度，0=纯方角
BUTTON_CORNER_RADIUS = 8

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
            parent_bg = ui_theme.BG
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)

        self._text = text
        self._command = command
        self._parent_bg = parent_bg
        # ── VS Code 风格：bg 参数转为文字颜色 ──
        raw_bg = bg or ui_theme.TEXT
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
                   ui_theme.ENTRY, ui_theme.CARD, ui_theme.PANEL, ui_theme.BG, ui_theme.CANVAS, ui_theme.BORDER}
        if raw_bg in DARK_UI:
            return ui_theme.TEXT
        # 暗色 → 普通文字
        try:
            r, g, b = _hex_to_rgb(raw_bg)
            brightness = 0.299 * r + 0.587 * g + 0.114 * b
            if brightness < 90:
                return ui_theme.TEXT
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
            return self._parent_bg, ui_theme.DIM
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
            self._parent_bg = (new_palette or {}).get("PANEL", ui_theme.BG)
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
        self._bg = ui_theme.CANVAS
        self._thumb = ui_theme.DIM
        self._thumb_active = ui_theme.ACCENT
        if orient == "vertical":
            super().__init__(parent, width=width, bg=ui_theme.CANVAS,
                             highlightthickness=0, bd=0)
        else:
            super().__init__(parent, height=width, bg=ui_theme.CANVAS,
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
