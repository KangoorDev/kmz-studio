from studio_text import tr, both
"""Line colours and locally saved user swatches."""
from collections import Counter
import json
import os
import re
import tempfile
import tkinter as tk
from tkinter import colorchooser, messagebox, simpledialog, ttk

def layer_legend(model):
    """Use the current document's line styles, in layer and frequency order."""
    result = []
    if model is None:
        return result
    for index, name in enumerate(model.layer_names):
        colors = Counter()
        for raw, count in model.layer_colors.get(index, {}).items():
            value = raw.strip().upper()
            if re.fullmatch('[0-9A-F]{8}', value):
                colors['#'+value[6:8]+value[4:6]+value[2:4]] += count
        from studio_profiles import lookup
        _,info=lookup(getattr(model,'profile',{}),name)
        assigned=getattr(model,'layer_defaults',{}).get(index)
        if assigned:
            from studio_profiles import rgb
            colors[rgb(assigned).upper()]=max(colors.values(),default=0)+1
        elif info.get('color'):colors.setdefault(info['color'].upper(),0)
        if info.get('meaning') and info['meaning']!=name:name+=' · '+info['meaning']
        if colors:
            result.append((name, tuple(color for color, _ in colors.most_common())))
    return result


BASIC = """
FFFFFF E0E0E0 BDBDBD 9E9E9E 757575 424242 212121 000000
FFCDD2 FFCCBC FFE0B2 FFF9C4 C8E6C9 B2EBF2 BBDEFB E1BEE7
FF0000 FF5722 FF9800 FFFF00 00FF00 00FFFF 0000FF FF00FF
C62828 D84315 EF6C00 FBC02D 008000 008080 1565C0 800080
800000 795548 A0522D 808000 1B5E20 006064 000080 4527A0
""".split()


def normalize(text):
    if isinstance(text, str) and re.fullmatch(r'#?[0-9a-fA-F]{6}', text.strip()):
        return '#' + text.strip().lstrip('#').upper()


def load_colors(path):
    try:
        values = json.loads(path.read_text('utf8'))
    except (OSError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(c for c in map(normalize, values) if c))


class ColorDialog(simpledialog.Dialog):
    def __init__(self, parent, path, initial=None, *, source=None, title=None):
        self.path = path
        self.saved = load_colors(path)
        self.legend = layer_legend((source if source is not None else parent).map)
        self.initial = normalize(initial) or (self.legend[0][1][0] if self.legend else '#000000')
        self.page = 0
        super().__init__(parent, title or tr('Kolor zaznaczonych tras'))

    def swatch(self, parent, color, row, column):
        button = tk.Button(parent, bg=color, activebackground=color, width=2,
                           relief='flat', bd=1, cursor='hand2', highlightthickness=1,
                           highlightbackground='#CCDADC', command=lambda: self.choose(color))
        button.grid(row=row, column=column, padx=2, pady=2, sticky='nsew')
        button.bind('<Double-Button-1>', lambda e: self.accept_color(color))

    def accept_color(self, color):
        self.choose(color)
        self.ok()
        return 'break'

    def build_legend(self, parent):
        canvas = tk.Canvas(parent, width=310, height=150, bg='white', highlightthickness=0)
        bar = ttk.Scrollbar(parent, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set, yscrollincrement=12)
        canvas.pack(side='left', fill='both', expand=True)
        body = ttk.Frame(canvas)
        window = canvas.create_window(0, 0, window=body, anchor='nw')

        def fit(event=None):
            canvas.itemconfigure(window, width=canvas.winfo_width())
            canvas.configure(scrollregion=canvas.bbox('all'))
            if body.winfo_reqheight() > canvas.winfo_height():
                bar.pack(side='right', fill='y')
            else:
                bar.pack_forget()

        def wheel(event):
            if body.winfo_reqheight() > canvas.winfo_height():
                canvas.yview_scroll(-3 if event.delta > 0 else 3, 'units')
            return 'break'

        canvas.bind('<Configure>', fit)
        body.bind('<Configure>', fit)
        if not self.legend:
            ttk.Label(body, text=tr('Brak linii z przypisanym kolorem w tej karcie.'),
                      style='Small.TLabel', wraplength=265).pack(anchor='w', pady=8)
        for name, colors in self.legend:
            row = ttk.Frame(body)
            row.pack(fill='x', anchor='w')
            self.swatch(row, colors[0], 0, 0)
            label = ttk.Label(row, text=name, wraplength=245, cursor='hand2')
            label.grid(row=0, column=1, padx=6, sticky='w')
            label.bind('<Button-1>', lambda e, c=colors[0]: self.choose(c))
            if len(colors) > 1:
                extra = ttk.Frame(body)
                extra.pack(anchor='w', padx=(32, 0), pady=(0, 4))
                for i, color in enumerate(colors[1:]):
                    self.swatch(extra, color, i//7, i%7)
        canvas.bind('<MouseWheel>', wheel)
        for row in body.winfo_children():
            row.bind('<MouseWheel>', wheel)
            for item in row.winfo_children():
                item.bind('<MouseWheel>', wheel)

    def body(self, master):
        frame = ttk.Frame(master, padding=10)
        frame.pack()
        basic = ttk.LabelFrame(frame, text=tr('Kolory podstawowe'), padding=8)
        basic.grid(row=0, column=0, sticky='nsew')
        for i, code in enumerate(BASIC):
            self.swatch(basic, '#'+code, i//8, i%8)
        legend = ttk.LabelFrame(frame, text=tr('Legenda mapy'), padding=8)
        legend.grid(row=0, column=1, padx=(10, 0), sticky='nsew')
        self.build_legend(legend)

        custom = ttk.LabelFrame(frame, text=tr('Kolory niestandardowe'), padding=10)
        custom.grid(row=1, column=0, columnspan=2, sticky='ew', pady=10)
        self.preview = tk.Label(custom, width=5, relief='solid', bd=1)
        self.preview.pack(side='left', fill='y')
        ttk.Label(custom, text='HEX').pack(side='left', padx=(10, 4))
        self.code = tk.StringVar(self)
        self.entry = ttk.Entry(custom, textvariable=self.code, width=11)
        self.entry.pack(side='left')
        ttk.Button(custom, text=tr('Więcej kolorów…'), command=self.more).pack(side='right')

        saved = ttk.LabelFrame(frame, text=tr('Moje kolory domyślne'), padding=10)
        saved.grid(row=2, column=0, columnspan=2, sticky='ew')
        self.tiles = ttk.Frame(saved)
        self.tiles.pack(fill='x', pady=(0, 8))
        self.add = ttk.Button(saved, text=tr('+ Dodaj kolor'), command=lambda: self.change(True))
        self.add.pack(side='left')
        self.remove = ttk.Button(saved, text=tr('Usuń kolor'), command=lambda: self.change(False))
        self.remove.pack(side='left', padx=6)
        self.code.trace_add('write', self.sync)
        self.choose(self.initial)
        self.refresh()
        return self.entry

    def buttonbox(self):
        bar = ttk.Frame(self, padding=(15, 0, 15, 12))
        bar.pack(fill='x')
        ttk.Button(bar, text=tr('Anuluj'), command=self.cancel).pack(side='right')
        ttk.Button(bar, text=tr('Wybierz'), style='Accent.TButton', command=self.ok).pack(side='right', padx=6)
        self.bind('<Return>', self.ok)
        self.bind('<Escape>', self.cancel)

    def choose(self, color):
        self.code.set(color)
        self.entry.selection_range(0, 'end')

    def sync(self, *_):
        color = normalize(self.code.get())
        self.preview.configure(bg=color or 'white', text='' if color else '?')
        self.add.configure(state='normal' if color and color not in self.saved else 'disabled')
        self.remove.configure(state='normal' if color in self.saved else 'disabled')

    def more(self):
        _, color = colorchooser.askcolor(color=normalize(self.code.get()) or self.initial,
                                         parent=self, title=tr('Kolor niestandardowy'))
        if color:
            self.choose(color.upper())

    def refresh(self):
        for child in self.tiles.winfo_children():
            child.destroy()
        if not self.saved:
            ttk.Label(self.tiles, text=tr('Wybierz kolor i kliknij „+ Dodaj kolor”.'),
                      style='Small.TLabel').grid(ipady=5)
        for i, color in enumerate(self.saved[self.page*10:self.page*10+10]):
            self.swatch(self.tiles, color, 0, i)
        if len(self.saved) > 10:
            for col, delta, text in ((10, -1, '‹'), (11, 1, '›')):
                ttk.Button(self.tiles, text=text, width=2, style='Compact.TButton',
                           command=lambda d=delta: self.turn(d)).grid(row=0, column=col)
        self.sync()

    def turn(self, delta):
        self.page = (self.page + delta) % ((len(self.saved)+9)//10)
        self.refresh()

    def change(self, adding):
        color = normalize(self.code.get())
        if not color or (color in self.saved) == adding:
            return
        colors = self.saved + [color] if adding else [c for c in self.saved if c != color]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', dir=self.path.parent, delete=False, encoding='utf8') as f:
                json.dump(colors, f)
            os.replace(f.name, self.path)
        except OSError as exc:
            messagebox.showerror('Nie zapisano palety', str(exc), parent=self)
            return
        self.saved = colors
        last = max(0, (len(colors)-1)//10)
        self.page = last if adding else min(self.page, last)
        self.refresh()

    def validate(self):
        if normalize(self.code.get()):
            return True
        messagebox.showwarning(tr('Kolor'), 'Wpisz kod HEX, np. #0288D1.', parent=self)
        return False

    def apply(self):
        self.result = normalize(self.code.get())
