"""Select the line rows in the current table by their displayed RGB color."""
import colorsys
import tkinter as tk
from tkinter import simpledialog, ttk

from map_view import line_rgb
from studio_text import both, tr
from ui_theme import BORDER, SURFACE


def color_groups(rows):
    groups = {}
    for row in rows:
        if row['groupable'] and row['kind'] == 'line':
            color = line_rgb(row['color']).upper()
            groups.setdefault(color, set()).add(row['id'])
    return dict(sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])))


def color_name(rgb):
    hue, saturation, light = colorsys.rgb_to_hsv(*(v / 255 for v in bytes.fromhex(rgb[1:])))
    if light < .10:
        return both('Czarny', 'Black')
    if saturation < .10:
        return both('Biały', 'White') if light > .94 else both('Szary', 'Gray')
    if 15 <= hue * 360 < 50 and light < .68:
        return both('Brązowy', 'Brown')
    for limit, pl, en in (
        (15, 'Czerwony', 'Red'), (44, 'Pomarańczowy', 'Orange'),
        (70, 'Żółty', 'Yellow'), (161, 'Zielony', 'Green'),
        (193, 'Turkusowy', 'Turquoise'), (253, 'Niebieski', 'Blue'),
        (294, 'Fioletowy', 'Purple'), (345, 'Różowy', 'Pink'),
        (361, 'Czerwony', 'Red'),
    ):
        if hue * 360 < limit:
            return both(pl, en)


class ColorSelection(simpledialog.Dialog):
    def __init__(self, parent, groups):
        self.groups = groups
        self.chosen = set()
        self.images = []
        self.total = sum(map(len, groups.values()))
        super().__init__(parent, both('Zaznacz według koloru', 'Select by color'))

    def body(self, master):
        self.configure(background=SURFACE)
        master.configure(background=SURFACE, padx=10, pady=5)
        ttk.Label(master, text=both('Wybierz jeden lub kilka kolorów', 'Choose one or more colors'),
                  style='Section.TLabel').pack(anchor='w', pady=(0, 3))
        ttk.Label(master, text=both(
            'Lista uwzględnia wybraną warstwę i wyszukiwanie. Nowe zaznaczenie zastąpi poprzednie.',
            'The list follows the layer and search filters. This will replace your previous selection.'),
            wraplength=410, style='Small.TLabel').pack(anchor='w', pady=(0, 10))
        frame = ttk.Frame(master)
        frame.pack(fill='both', expand=True)
        self.table = tree = ttk.Treeview(frame, columns=('code', 'count'), selectmode='none',
                                         height=min(10, len(self.groups)))
        tree.heading('#0', text=tr('Kolor'), anchor='w')
        tree.heading('code', text='RGB', anchor='w')
        tree.heading('count', text=both('Odcinki', 'Lines'), anchor='e')
        tree.column('#0', width=216, minwidth=170)
        tree.column('code', width=106, anchor='w')
        tree.column('count', width=85, anchor='e')
        if len(self.groups) > 10:
            scroll = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
            tree.configure(yscrollcommand=scroll.set)
            scroll.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True)
        for rgb, ids in self.groups.items():
            swatch = tk.PhotoImage(master=self, width=30, height=16)
            swatch.put(BORDER, to=(0, 0, 30, 16))
            swatch.put(rgb, to=(1, 1, 29, 15))
            self.images.append(swatch)
            tree.insert('', 'end', iid=rgb, image=swatch, text='  ☐  ' + color_name(rgb),
                        values=(rgb, len(ids)))
        tree.focus(next(iter(self.groups)))
        tree.bind('<Button-1>', self.click_row)
        tree.bind('<space>', lambda event: self.toggle(tree.focus()))
        tree.bind('<Up>', lambda event: self.step(tree.prev))
        tree.bind('<Down>', lambda event: self.step(tree.next))
        return tree

    def buttonbox(self):
        bar = ttk.Frame(self, padding=(16, 3, 16, 14))
        bar.pack(fill='x')
        self.summary = ttk.Label(bar, style='Muted.TLabel')
        self.summary.pack(side='left')
        self.confirm = ttk.Button(bar, text=both('Zaznacz', 'Select'), style='Accent.TButton', command=self.ok)
        self.confirm.pack(side='right')
        ttk.Button(bar, text=tr('Anuluj'), command=self.cancel).pack(side='right', padx=6)
        self.bind('<Return>', self.ok)
        self.bind('<Escape>', self.cancel)
        self.update_summary()

    def update_summary(self):
        n = sum(len(self.groups[c]) for c in self.chosen)
        self.summary.configure(text=both(f'Wybrano {n} z {self.total}', f'Selected {n} of {self.total}'))
        self.confirm.configure(state='normal' if n else 'disabled')

    def step(self, direction):
        rgb = direction(self.table.focus())
        if rgb:
            self.table.focus(rgb)
            self.table.see(rgb)
        return 'break'

    def click_row(self, event):
        return self.toggle(self.table.identify_row(event.y))

    def toggle(self, rgb):
        if rgb in self.groups:
            self.table.focus(rgb)
            self.chosen.symmetric_difference_update((rgb,))
            check = '☑' if rgb in self.chosen else '☐'
            self.table.item(rgb, text=f'  {check}  {color_name(rgb)}')
            self.table.selection_toggle(rgb)
            self.update_summary()
        return 'break'

    def validate(self):
        return bool(self.chosen)

    def apply(self):
        self.result = set().union(*(self.groups[c] for c in self.chosen))
