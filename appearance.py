"""Session-only Tk preferences. No writing to indexed projects."""

import os
import tkinter as tk
from tkinter import font

MONO = "Consolas" if os.name == "nt" else "DejaVu Sans Mono"

DARK = ("#101419", "#1a212a", "#e1e9f1", "#6ee2c4", "#295c53", "#213f40", "#475864")
LIGHT = ("#f9fbfd", "#e8eef4", "#182434", "#006555", "#a3e8d9", "#d6f5ef", "#637589")


class GraphCanvas(tk.Canvas):
    """Translate the graph's original dark palette for new and existing items."""

    palette = DARK

    def recolor(self, palette):
        colors = dict(zip(self.palette, palette))
        for item in self.find_all():
            for key in ("fill", "outline") if self.type(item) == "rectangle" else ("fill",):
                old = self.itemcget(item, key)
                self.itemconfigure(item, **{key: colors.get(old, old)})
        self.palette = palette

    def themed(self, kwargs):
        colors = dict(zip(DARK, self.palette))
        return {k: colors.get(v, v) if k in ("fill", "outline") else v for k, v in kwargs.items()}

    def create_text(self, *args, **kwargs):
        return super().create_text(*args, **self.themed(kwargs))

    def create_line(self, *args, **kwargs):
        return super().create_line(*args, **self.themed(kwargs))

    def create_rectangle(self, *args, **kwargs):
        return super().create_rectangle(*args, **self.themed(kwargs))


class Appearance:
    def __init__(self, app, toolbar):
        self.app = app
        self.bar = toolbar
        self.light = tk.BooleanVar(app.window, False)
        self.wrap = tk.BooleanVar(app.window, False)
        self.size = tk.IntVar(app.window, 10)
        self.face = font.Font(root=app.window, family=MONO, size=10)
        self.button = tk.Menubutton(toolbar, text="Settings", padx=10, pady=5, takefocus=True)
        self.button.pack(side="right", padx=2)
        self.menu = tk.Menu(self.button, tearoff=False)
        self.button.configure(menu=self.menu)
        self.menu.add_checkbutton(label="Light theme", variable=self.light, command=self.apply)
        self.menu.add_checkbutton(label="Wrap source lines", variable=self.wrap, command=self.apply)
        self.menu.add_separator()
        for size in (10, 12, 14, 16):
            self.menu.add_radiobutton(
                label=f"Source size {size} pt", variable=self.size, value=size, command=self.apply
            )
        app.window.bind(
            "<Control-comma>",
            lambda _: self.menu.tk_popup(
                self.button.winfo_rootx(), self.button.winfo_rooty() + self.button.winfo_height()
            ),
        )
        self.apply()

    def apply(self):
        app = self.app
        palette = LIGHT if self.light.get() else DARK
        bg, panel, fg, accent, selected, match, _ = palette
        app.window.configure(bg=bg)
        self.bar.configure(bg=bg)
        for widget in self.bar.winfo_children():
            if isinstance(widget, tk.Label):
                widget.configure(bg=bg, fg=accent)
            elif isinstance(widget, tk.Entry):
                widget.configure(
                    bg=panel,
                    fg=fg,
                    insertbackground=accent,
                    selectbackground=selected,
                    selectforeground=fg,
                )
            else:
                widget.configure(bg=panel, fg=fg, activebackground=selected, activeforeground=fg)
        self.menu.configure(
            bg=panel, fg=fg, activebackground=selected, activeforeground=fg, selectcolor=accent
        )
        app.list.configure(bg=panel, fg=fg, selectbackground=selected, selectforeground=fg)
        self.face.configure(size=self.size.get())
        app.text.configure(
            bg=bg,
            fg=fg,
            font=self.face,
            wrap="word" if self.wrap.get() else "none",
            selectbackground=selected,
            selectforeground=fg,
        )
        app.text.tag_configure("match", background=match)
        app.text.tag_configure("keyword", foreground=accent)
        app.canvas.configure(bg=bg)
        app.canvas.recolor(palette)
