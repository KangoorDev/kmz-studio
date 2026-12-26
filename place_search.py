from studio_text import tr, both
"""Transient place search for the map. No KML features are created."""
import json
import os
import queue
import threading
import tkinter as tk
from functools import lru_cache
from tkinter import ttk
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ui_theme import ACCENT, BORDER, INK, SURFACE


def parse_places(data):
    results = []
    seen = set()
    for feature in data['features']:
        try:
            p = feature['properties']
            lon, lat = map(float, feature['geometry']['coordinates'][:2])
            if not (-180 <= lon <= 180 and -85 <= lat <= 85):
                continue
            street = ' '.join(str(v) for v in (p.get('street'), p.get('housenumber')) if v)
            parts = [p.get('name'), street, p.get('city'), p.get('district'),
                     p.get('state'), p.get('country')]
            label = ', '.join(dict.fromkeys(v for v in parts if isinstance(v,str) and v))
            if not label or label in seen:
                continue
            seen.add(label)
            zoom = {'country':6,'state':8,'county':10,'city':13,'district':15,
                    'locality':15,'street':17}.get(p.get('type'),18)
            results.append((label,lon,lat,zoom))
        except (KeyError,TypeError,ValueError,AttributeError):
            continue
    return results[:6]


@lru_cache(maxsize=64)
def lookup(query):
    # Never send the active map or viewport coordinates.
    params = urlencode(dict(q=query,limit=8))
    server = os.environ.get('KMZ_PHOTON_URL','https://photon.komoot.io/api/')
    req = Request(server+'?'+params,headers={'User-Agent':'KMZ-Studio/148 (Windows desktop)',
                                           'Accept-Language':both('pl','en')})
    with urlopen(req, timeout=16) as response:
        return parse_places(json.loads(response.read(1024*1024)))


class PlaceSearch:
    def __init__(self, view, project):
        self.view, self.project = view, project
        canvas = view.canvas
        self.pin = None
        self.pending = False
        self.button = tk.Canvas(canvas,width=36,height=36,bg=SURFACE,
                                highlightthickness=1,highlightbackground=BORDER,
                                cursor='hand2',takefocus=True)
        self.button.create_oval(9,8,22,21,width=3,outline=ACCENT)
        self.button.create_line(21,20,28,27,width=3,fill=ACCENT,capstyle='round')
        self.button.place(relx=1,x=-12,y=12,anchor='ne')
        self.button.help_text=both('Wyszukaj ulicę, miejscowość lub adres na mapie.','Find a street, town or address on the map.')
        self.button.bind('<Button-1>', self.toggle)
        self.button.bind('<Return>', self.toggle)
        self.box = ttk.Frame(canvas,style='Panel.TFrame',padding=9)
        row = ttk.Frame(self.box)
        row.pack(fill='x')
        ttk.Button(row,text='×',width=2,style='Compact.TButton',command=self.hide).pack(side='right')
        self.go = ttk.Button(row,text=tr('Szukaj'),style='Accent.TButton',command=self.search)
        self.go.pack(side='right',padx=4)
        self.entry = ttk.Entry(row,width=15)
        self.entry.pack(side='left',fill='x',expand=True)
        self.entry.bind('<Return>',self.search)
        self.entry.bind('<Escape>',self.hide)
        self.info = ttk.Label(self.box,style='Small.TLabel',text=tr('Miejsce, ulica z numerem lub miasto'))
        self.info.pack(anchor='w',pady=(5,2))
        self.results = tk.Listbox(self.box,activestyle='none',exportselection=False,
                                  bg=SURFACE,fg=INK,selectbackground=ACCENT,selectforeground='white',
                                  highlightthickness=0,bd=0,font=('Segoe UI',10))
        self.results.bind('<ButtonRelease-1>',self.choose)
        self.results.bind('<Return>',self.choose)
        self.results.bind('<Escape>',self.hide)
        self.results.bind('<BackSpace>',lambda e:'break')
        self.entry.bind('<Down>',self.focus_results)
        self.entry.bind('<KeyRelease>',self.changed)
        self.matches = []
        self.query = ''
        self.clear = ttk.Button(self.box,text=tr('Usuń pinezkę'),style='Compact.TButton',command=self.remove)
        ttk.Label(self.box,text=tr('Wyszukiwanie online · Photon · © OpenStreetMap contributors'),
                  style='Small.TLabel',wraplength=360).pack(anchor='w',side='bottom',pady=(4,0))
        canvas.bind('<Configure>', self.layout, add='+')
        canvas.bind('<Escape>',self.escape,add='+')

    def layout(self,event=None):
        if self.box.winfo_manager():
            canvas=self.view.canvas
            self.box.place_configure(width=min(450,max(1,canvas.winfo_width()-24)))
            self.results.configure(height=max(1,min(len(self.matches),(canvas.winfo_height()-170)//22)))

    def toggle(self,event=None):
        self.button.place_forget()
        self.box.place(relx=1,x=-12,y=12,anchor='ne')
        self.layout()
        self.box.lift()
        self.entry.focus_set()
        self.entry.selection_range(0,'end')
        return 'break'

    def hide(self,event=None):
        self.box.place_forget()
        self.button.place(relx=1,x=-12,y=12,anchor='ne')
        self.button.tk.call('raise', self.button)
        self.view.canvas.focus_set()
        return 'break'

    def escape(self,event):
        if self.box.winfo_manager():return self.hide()
        if self.pin is not None:return self.remove()

    def remove(self):
        self.pin=None
        self.clear.pack_forget()
        self.view.canvas.delete('place-pin')
        self.view.schedule()
        return self.hide()

    def changed(self,event=None):
        if self.entry.get().strip()!=self.query:
            self.matches=[]
            self.results.pack_forget()
            self.info.configure(text=tr('Wpisz miejsce i naciśnij Enter'))

    def focus_results(self,event):
        if self.matches:
            self.results.focus_set()
            self.results.selection_set(0)
            self.results.activate(0)
        return 'break'

    def search(self,event=None):
        query=' '.join(self.entry.get().split())
        if self.pending:return 'break'
        if len(query)<2:
            self.info.configure(text=tr('Wpisz co najmniej dwa znaki.'))
            return 'break'
        self.entry.delete(0,'end')
        self.entry.insert(0,query)
        self.query=query
        self.matches=[]
        self.results.pack_forget()
        self.pending=True
        self.go.configure(state='disabled')
        self.info.configure(text=tr('Szukam…'))
        answers=queue.SimpleQueue()
        def worker():
            try:answers.put(lookup(query))
            except Exception:answers.put(None)
        def poll():
            if answers.empty():
                self.box.after(80,poll)
                return
            values=answers.get()
            self.pending=False
            self.go.configure(state='normal')
            if self.entry.get().strip()!=query:return
            if values is None:
                self.info.configure(text=tr('Nie udało się połączyć. Spróbuj ponownie.'))
                return
            self.matches=values
            self.info.configure(text='Wybierz miejsce' if values else 'Brak wyników. Dopisz miejscowość lub zmień nazwę.')
            self.results.delete(0,'end')
            if values:
                for label,*_ in values:self.results.insert('end',label)
                self.results.pack(fill='x',pady=4)
                self.layout()
        threading.Thread(target=worker,daemon=True).start()
        self.box.after(80,poll)
        return 'break'

    def choose(self,event):
        picked=self.results.curselection()
        if not picked or self.entry.get().strip()!=self.query:return 'break'
        label,lon,lat,zoom=self.matches[picked[0]]
        self.pin=self.view.center=self.project(lon,lat)
        self.view.zoom=zoom
        self.view.basemap.set(True)
        self.clear.pack(anchor='w',pady=(4,0))
        self.hide()
        self.view.schedule()
        return 'break'

    def draw(self,left,top,scale):
        c=self.view.canvas
        c.delete('place-pin')
        if self.pin is None:return
        x,y=self.pin[0]*scale-left,self.pin[1]*scale-top
        if not (-15<x<c.winfo_width()+15 and 0<y<c.winfo_height()+36):return
        opts=dict(tags=('map-content','place-pin'),state='disabled')
        c.create_polygon(x-9,y-15,x,y,x+9,y-15,fill='#D33141',outline='white',width=2,**opts)
        c.create_oval(x-11,y-32,x+11,y-10,fill='#D33141',outline='white',width=2,**opts)
        c.create_oval(x-4,y-25,x+4,y-17,fill='white',outline='',**opts)
