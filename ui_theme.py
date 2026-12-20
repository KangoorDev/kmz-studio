from studio_text import tr, both
"""Visual styles and the scrollable toolbox used by the desktop editor."""
import tkinter as tk
from tkinter import font, ttk


SURFACE = '#FFFFFF'
SHELL = '#EDF2F3'
PANEL = '#F5F8F9'
BORDER = '#D8E3E5'
INK = '#172A31'
MUTED = '#50666D'
ACCENT = '#087866'
ACCENT_DARK = '#056454'
ACCENT_LIGHT = '#DDF3ED'
DISABLED = '#75868C'
MAP_BACKGROUND = '#E5EBE9'


def install_theme(root):
    root.configure(background=SHELL)
    for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
        font.nametofont(name, root=root).configure(family='Segoe UI', size=10)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background=SURFACE, foreground=INK, font='TkDefaultFont',
                    bordercolor=BORDER, darkcolor=BORDER, lightcolor=SURFACE, focuscolor=ACCENT)
    style.configure('Shell.TFrame', background=SHELL)
    style.configure('Page.TFrame', background=PANEL)
    style.configure('Panel.TFrame', background=SURFACE, borderwidth=1, relief='solid')
    style.configure('Title.TLabel', font=('Segoe UI', 19, 'bold'))
    style.configure('Section.TLabel', font=('Segoe UI', 11, 'bold'))
    style.configure('Muted.TLabel', foreground=MUTED)
    style.configure('Small.TLabel', foreground=MUTED, font=('Segoe UI', 9))
    style.configure('Status.TLabel', background=SHELL, foreground=MUTED)
    style.configure('TButton', background=SURFACE, borderwidth=1, padding=(10, 5),
                    lightcolor=SURFACE, darkcolor=BORDER)
    style.map('TButton', background=[('disabled', PANEL), ('pressed', ACCENT_LIGHT), ('active', '#EFF7F5')],
              foreground=[('disabled', DISABLED)],
              bordercolor=[('focus', ACCENT), ('active', '#9AC9BE')])
    style.configure('Accent.TButton', background=ACCENT, foreground=SURFACE,
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
                    font=('Segoe UI', 10, 'bold'), focuscolor=SURFACE)
    style.map('Accent.TButton',
              background=[('disabled', PANEL), ('pressed', '#064F43'), ('active', ACCENT_DARK)],
              foreground=[('disabled', DISABLED), ('!disabled', SURFACE)],
              bordercolor=[('disabled', BORDER), ('focus', '#064F43'), ('!disabled', ACCENT)],
              lightcolor=[('disabled', PANEL), ('!disabled', ACCENT)],
              darkcolor=[('disabled', BORDER), ('!disabled', ACCENT)])
    style.configure('SaveDefault.TButton', font=('Segoe MDL2 Assets', 11), padding=(4, 3),
                    foreground=MUTED, bordercolor=SURFACE, darkcolor=SURFACE, relief='flat')
    style.map('SaveDefault.TButton', foreground=[('active', ACCENT), ('focus', ACCENT)],
              bordercolor=[('focus', ACCENT), ('active', ACCENT_LIGHT)],
              background=[('pressed', ACCENT_LIGHT), ('active', PANEL)])
    style.configure('Compact.TButton', padding=(8, 3))
    style.configure('Compact.TMenubutton', padding=(7, 3))
    style.configure('TEntry', fieldbackground=SURFACE, padding=(7, 4))
    style.configure('TCombobox', fieldbackground=SURFACE, background=SURFACE, padding=(7, 4),
                    arrowsize=13, arrowcolor=MUTED)
    style.map('TEntry', bordercolor=[('focus', ACCENT)], fieldbackground=[('disabled', PANEL)])
    style.map('TCombobox', bordercolor=[('focus', ACCENT), ('active', '#9AC9BE')],
              fieldbackground=[('disabled', PANEL), ('readonly', SURFACE)],
              background=[('disabled', PANEL), ('readonly', SURFACE)],
              foreground=[('disabled', DISABLED), ('readonly', INK)])
    for name in ('TCheckbutton', 'TRadiobutton'):
        style.configure(name, indicatorbackground=SURFACE, indicatorforeground=ACCENT)
        style.map(name, indicatorbackground=[('selected', ACCENT_LIGHT), ('active', PANEL)],
                  foreground=[('disabled', DISABLED)])
    # The routing choices remain keyboard-accessible radio controls.
    style.layout('Choice.TRadiobutton', style.layout('TButton'))
    style.configure('Choice.TRadiobutton', padding=(6, 4), borderwidth=1, anchor='center')
    style.configure('Engine.TRadiobutton',padding=(2,4),font=('Segoe UI',9),anchor='center')
    style.layout('Engine.TRadiobutton',style.layout('Choice.TRadiobutton'))
    style.map('Choice.TRadiobutton',
              background=[('selected', ACCENT_LIGHT), ('active', PANEL)],
              foreground=[('selected', ACCENT_DARK)],
              bordercolor=[('focus', ACCENT), ('selected', '#9AC9BE')])
    style.configure('TLabelframe', borderwidth=1, relief='solid')
    style.configure('TLabelframe.Label', foreground=INK, font=('Segoe UI', 10, 'bold'))
    style.configure('TNotebook', background=SURFACE, borderwidth=0, tabmargins=(10, 0, 10, 1))
    style.configure('TNotebook.Tab', padding=(11, 6), borderwidth=0, foreground=MUTED, background=PANEL)
    style.map('TNotebook.Tab', background=[('selected', ACCENT_LIGHT), ('active', '#EAF2F1')],
              foreground=[('selected', ACCENT_DARK), ('active', INK)])
    style.configure('Treeview', background=SURFACE, fieldbackground=SURFACE, foreground=INK,
                    borderwidth=0, rowheight=max(29, int(root.winfo_fpixels('1i')*.31)))
    style.configure('Treeview.Heading', background=PANEL, foreground=MUTED,
                    font=('Segoe UI', 9, 'bold'), padding=(8, 7), relief='flat')
    style.map('Treeview', background=[('selected', ACCENT_LIGHT)],
              foreground=[('selected', INK)])
    style.configure('TPanedwindow', background=SHELL)
    style.configure('Sash', sashthickness=7, gripcount=0, sashrelief='flat', background=SHELL)
    for direction in ('Horizontal', 'Vertical'):
        style.configure(f'{direction}.TScrollbar', width=11, gripcount=0, arrowsize=9,
                        background='#C0CED1', troughcolor=PANEL, bordercolor=PANEL,
                        lightcolor='#C0CED1', darkcolor='#C0CED1', arrowcolor=MUTED)
    root.option_add('*TCombobox*Listbox.background', SURFACE)
    root.option_add('*TCombobox*Listbox.foreground', INK)
    root.option_add('*TCombobox*Listbox.selectBackground', ACCENT_LIGHT)
    root.option_add('*TCombobox*Listbox.selectForeground', INK)
    root.option_add('*Menu.background', SURFACE)
    root.option_add('*Menu.foreground', INK)
    root.option_add('*Menu.activeBackground', ACCENT_LIGHT)
    root.option_add('*Menu.activeForeground', INK)
    style.map('Engine.TRadiobutton',**style.map('Choice.TRadiobutton'))


class ToolPage(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, style='Page.TFrame')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, width=298, highlightthickness=0, background=PANEL, yscrollincrement=18)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self.scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.body = ttk.Frame(self.canvas, style='Page.TFrame', padding=10)
        self.window = self.canvas.create_window(0, 0, window=self.body, anchor='nw')
        self.canvas.bind('<Configure>', self.resize)
        self.body.bind('<Configure>', self.update_scroll)

    def resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        self.update_scroll()

    def update_scroll(self, event=None):
        height = self.canvas.winfo_height()
        content = self.body.winfo_reqheight()
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), max(height, content)))
        if content > height + 1:
            self.scrollbar.grid(row=0, column=1, sticky='ns')
        else:
            self.scrollbar.grid_remove()
            self.canvas.yview_moveto(0)

    def bind_wheel(self):
        def wheel(event):
            step = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
            self.canvas.yview_scroll(step, 'units')
            return 'break'

        def visit(widget):
            widget.bind('<MouseWheel>', wheel, add='+')
            for child in widget.winfo_children():
                visit(child)

        visit(self.canvas)


def save_default_button(parent, command):
    button = ttk.Button(parent, text='\ue74e', width=2, cursor='hand2',
                        style='SaveDefault.TButton', command=command)
    button.grid(row=1, column=2, padx=(5, 0), pady=(2, 0))
    return tooltip(button, tr('Ustaw jako domyślne'))


def tooltip(button, text):
    button.studio_tip=text
    return button
