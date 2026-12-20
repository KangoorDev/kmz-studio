from studio_text import tr, both
"""A compact, collapsible tool card placed above the map, outside its scene."""
import tkinter as tk
from tkinter import ttk
from ui_theme import SURFACE


class MapTools(ttk.Frame):
    def __init__(self, canvas):
        super().__init__(canvas, style='Panel.TFrame', padding=10)
        self.canvas = canvas
        self.collapsed = False
        header = ttk.Frame(self)
        header.pack(fill='x')
        ttk.Label(header, text=tr('Rysowanie i edycja'), style='Section.TLabel').pack(side='left')
        self.toggle_button = ttk.Button(header, text=tr('Zwiń'), width=7, style='Compact.TButton', command=self.toggle)
        self.toggle_button.pack(side='right', padx=(8, 0))
        self.body = ttk.Frame(self)
        self.body.pack(fill='both', expand=True, pady=(7, 0))
        self.scroller = tk.Canvas(self.body, highlightthickness=0, width=300, background=SURFACE)
        self.scrollbar = ttk.Scrollbar(self.body, orient='vertical', command=self.scroller.yview)
        self.scroller.configure(yscrollcommand=self.scrollbar.set)
        self.scroller.pack(side='left', fill='both', expand=True)
        self.content = ttk.Frame(self.scroller)
        self.content_window = self.scroller.create_window(0, 0, anchor='nw', window=self.content)
        self.scroller.bind('<Configure>', self.resize_content)
        self.content.bind('<Configure>', self.layout)
        canvas.bind('<Configure>', self.layout, add='+')
        self.place(x=12, y=12, width=330, height=60)

    def resize_content(self, event):
        self.scroller.itemconfigure(self.content_window, width=event.width)
        self.layout()

    def layout(self, event=None):
        width = min(330, max(1, self.canvas.winfo_width()-24))
        available = max(1, self.canvas.winfo_height()-24)
        header = self.toggle_button.winfo_reqheight()+22
        requested = header if self.collapsed else header+7+self.content.winfo_reqheight()
        self.place_configure(width=width, height=min(available, requested))
        if self.collapsed:
            return
        content = self.content.winfo_reqheight()
        height = self.scroller.winfo_height()
        self.scroller.configure(scrollregion=(0, 0, self.scroller.winfo_width(), max(height, content)))
        if content > height+1:
            self.scrollbar.pack(side='right', fill='y')
        else:
            self.scrollbar.pack_forget()
            self.scroller.yview_moveto(0)
        self.lift()

    def toggle(self):
        self.collapsed = not self.collapsed
        self.toggle_button.configure(text=tr('Rozwiń') if self.collapsed else tr('Zwiń'))
        if self.collapsed:
            self.body.pack_forget()
        else:
            self.body.pack(fill='both', expand=True, pady=(7, 0))
        self.layout()

    def reveal(self):
        if self.collapsed:
            self.toggle()
        self.scroller.yview_moveto(0)
        self.layout()

    def bind_wheel(self):
        def wheel(event):
            if self.content.winfo_reqheight() > self.scroller.winfo_height():
                step = -int(event.delta/120) or (-1 if event.delta > 0 else 1)
                self.scroller.yview_scroll(step, 'units')
            return 'break'

        def visit(widget):
            # Keep combobox choices stable while scrolling the tool card.
            widget.bind('<MouseWheel>', wheel)
            for child in widget.winfo_children():
                visit(child)
        visit(self)
