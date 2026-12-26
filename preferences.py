from studio_text import tr, both, EN
"""Settings shared between Windows sessions. Only map profiles are portable."""
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog,filedialog
from color_palette import ColorDialog, normalize
from pathlib import Path
from copy import deepcopy
import json,webbrowser,os
import studio_profiles as profiles
from ui_theme import BORDER, SURFACE, tooltip

WINDOWS=[
 (tr('Start edytora'),[tr('Automatycznie'),tr('Maksymalizacja'),tr('Lewa połowa'),tr('Prawa połowa'),tr('Ostatnie położenie')]),
 (tr('Street View w Chrome'),[tr('Automatycznie'),tr('Obok edytora'),tr('Osobne zmaksymalizowane okno'),tr('Zwykła karta'),tr('Drugi monitor'),tr('Ostatnie położenie')]),
 (tr('Zdjęcie i mapa Google'),[tr('Automatycznie'),'50/50','70/30',tr('Tylko zdjęcie'),tr('Układ Google')])]

def layout(windows,resolution,w,h):
    editor,chrome,ratio=windows
    if not editor:editor=2 if resolution in ((3440,1440),(3840,2160)) or w>=3000 and h>=900 else 1
    if not chrome:chrome=1 if editor in (2,3) else 2
    if not ratio:ratio=1 if chrome==1 else 2
    return editor,chrome,ratio

def apply_windows(app):
    width,height,left,top,fw,fh,res=app.desktop
    editor,chrome,ratio=layout(app.preferences['windows'],res,width,height)
    app.window_mode=(editor,chrome,ratio)
    app.split_desktop=editor in (2,3)
    app.state('normal')
    if app.split_desktop:
        inset=max(0,fw//2-1)
        w,h=width//2-fw+2*inset,height-fh+inset
        x=left-inset+(width//2 if editor==3 else 0)
        app.geometry(f'{w}x{h}+{x}+{top}')
    else:
        w,h=min(1500,width-20),min(900,height-50)
        x,y=left+(width-w)//2,top+max(0,(height-h-fh)//2)
        last=app.preferences.get('last')
        if editor==4 and last:
            w,h,x,y=last
            import ctypes
            from ctypes.wintypes import POINT
            if not ctypes.windll.user32.MonitorFromPoint(POINT(x+50,y+20),0):
                x,y=left,top
            w,h=min(w,width-fw),min(h,height-fh)
        app.geometry(f'{w}x{h}+{x}+{y}')
        if editor==1 or (editor==4 and app.preferences.get('maximized')):app.state('zoomed')
    return w,h

def remember(app):
    data=app.preferences
    data['maximized']=app.state()=='zoomed'
    if app.state()=='normal':
        data['last']=[app.winfo_width(),app.winfo_height(),app.winfo_x(),app.winfo_y()]
    try:profiles.save(data)
    except OSError:pass

def button(parent,label,cmd,side='left',accent=False):
    b=ttk.Button(parent,text=label,command=cmd,style='Accent.TButton' if accent else 'Compact.TButton')
    b.pack(side=side,padx=3,pady=3)
    return b

def row(parent):
    box=ttk.Frame(parent)
    box.pack(fill='x',pady=4)
    return box

def entry(master,i,title,value='',values=None,readonly=False):
    caption=ttk.Label(master,text=title)
    caption.grid(row=i,column=0,sticky='w',pady=5,padx=5)
    field=ttk.Entry(master,width=32) if values is None else ttk.Combobox(master,width=31,values=values,state='readonly' if readonly else 'normal')
    field.caption=caption
    if values is None:field.insert(0,value)
    else:field.set(value)
    field.grid(row=i,column=1,sticky='ew',pady=5,padx=5)
    return field

def choose(field,settings):
    owner=field.winfo_toplevel()
    host=settings.host
    color=ColorDialog(owner,host.markings_path.with_name('palette.json'),field.get(),
                      source=host,title=tr('Wybierz kolor…')).result
    owner.grab_set()
    if color:
        field.delete(0,'end')
        field.insert(0,color)


class ProfileLayer(simpledialog.Dialog):
    def __init__(self,parent):
        super().__init__(parent,tr('Warstwa profilu'))
    def body(self,master):
        self.name=entry(master,0,tr('Nazwa warstwy'))
        self.color=entry(master,1,tr('Kolor (#RRGGBB)'))
        ttk.Button(master,text=tr('Wybierz kolor…'),command=lambda:choose(self.color,self.parent)).grid(row=1,column=2,padx=4)
        ttk.Label(master,text=both('„Zapisz profil” zachowa warstwę w profilu. „Zastosuj profil” doda ją do mapy.',
                                    'Save profile stores this layer. Apply profile adds it to the map.'),
                  wraplength=415,style='Small.TLabel').grid(row=2,columnspan=3,pady=(5,0),sticky='w')
        return self.name
    def validate(self):
        name=self.name.get().strip()
        raw=self.color.get().strip()
        if not name or len(name)>512 or any(ord(c)<32 for c in name):
            messagebox.showwarning(tr('Warstwa profilu'),tr('Podaj nazwę warstwy.'),parent=self)
            return False
        if raw and not normalize(raw):
            messagebox.showwarning(tr('Kolor'),tr('Wpisz kolor w formacie #RRGGBB.'),parent=self)
            return False
        return True
    def apply(self):
        self.result=(self.name.get().strip(),normalize(self.color.get()))

class RenameProfileLayer(simpledialog.Dialog):
    dialog_title=both('Zmień nazwę warstwy profilu','Rename profile layer')
    caption=both('Nowa nazwa warstwy','New layer name')
    hint=both('Kliknij „Zapisz profil” w ustawieniach, aby zachować zmianę. Nazwy warstw w plikach KMZ pozostaną bez zmian.',
              'Click Save profile in Settings to keep the change. Layer names in KMZ files will stay unchanged.')
    def __init__(self,parent,old):
        self.old=old
        super().__init__(parent,self.dialog_title)
    def body(self,master):
        master.configure(bg=SURFACE)
        self.configure(bg=SURFACE)
        ttk.Label(master,text=self.caption).pack(anchor='w',padx=10,pady=(8,4))
        self.name=ttk.Entry(master,width=52)
        self.name.pack(fill='x',padx=10)
        self.name.insert(0,self.old)
        self.name.selection_range(0,'end')
        ttk.Label(master,text=self.hint,wraplength=390,style='Small.TLabel').pack(anchor='w',padx=10,pady=(8,4))
        return self.name
    def buttonbox(self):
        bar=ttk.Frame(self,padding=(10,4,10,8))
        bar.pack(fill='x')
        button(bar,both('Zmień nazwę','Rename'),self.ok,'right',True)
        button(bar,tr('Anuluj'),self.cancel,'right')
        self.bind('<Return>',self.ok)
        self.bind('<Escape>',self.cancel)
    def check_name(self,value):
        return profiles.profile_layer_name(self.parent.profile,self.old,value)
    def validate(self):
        try:self.check_name(self.name.get())
        except ValueError as exc:
            messagebox.showwarning(self.title(),str(exc),parent=self)
            self.name.selection_range(0,'end')
            return False
        return True
    def apply(self):
        self.result=self.name.get().strip()


class RenameProfile(RenameProfileLayer):
    dialog_title=both('Zmień nazwę profilu','Rename profile')
    caption=both('Nowa nazwa profilu','New profile name')
    hint=both('Kliknij „Zapisz profil”, aby zachować nową nazwę. Profil pozostanie przypisany do tych samych map.',
              'Click Save profile to keep the new name. The profile will stay linked to the same maps.')
    def check_name(self,value):
        return profiles.checked_profile_name(self.parent.profiles,value,self.old)


class Action(simpledialog.Dialog):
    # Both arrow variants share the same controls. Other markings have their own drafts.
    GROUPS=(None,None,'dash','stairs','arrows','arrows')
    def __init__(self,parent,name,item):
        self.initial=name
        self.item=item
        super().__init__(parent,tr('Podpowiedź i akcja'))
    def body(self,master):
        self.configure(background=SURFACE)
        master.configure(background=SURFACE,padx=8,pady=5)
        master.columnconfigure(1,weight=1)
        a=self.item
        self.name=entry(master,0,tr('Nazwa'),self.initial)
        self.kind=entry(master,1,tr('Rodzaj linii'),'',profiles.LABELS,True)
        self.kind.current(a.get('kind',0))
        self.params={}
        initial_group=self.GROUPS[self.kind.current()]
        for group,titles in (
            ('dash',(tr('Przerwy do (m)'),)),
            ('stairs',(tr('Odstęp (m)'),tr('Wychylenie (m)'))),
            ('arrows',(tr('Odstęp (m)'),tr('Grot (m)')))):
            rows=[]
            for row,(key,label) in enumerate(zip('ab',titles),start=2):
                value=a.get(key,'') if group==initial_group else ''
                field=entry(master,row,label,value)
                rows.append((key,field.caption,field))
            self.params[group]=rows
        self.reverse=tk.BooleanVar(value=initial_group=='arrows' and a.get('reverse',False))
        self.flip=ttk.Checkbutton(master,text=tr('Odwróć kierunek grotów'),variable=self.reverse)
        self.flip.grid(row=4,column=1,sticky='w',padx=5,pady=(0,4))
        self.defaults=ttk.Label(master,style='Small.TLabel')
        self.defaults.grid(row=5,column=0,columnspan=3,sticky='w',padx=5,pady=(1,3))
        tk.Frame(master,height=1,background=BORDER).grid(row=6,columnspan=4,sticky='ew',padx=5,pady=7)
        self.color=entry(master,7,tr('Kolor (#RRGGBB)'),a.get('color',''))
        self.palette=ttk.Button(master,text=tr('Wybierz kolor…'),command=lambda:choose(self.color,self.parent))
        self.palette.grid(row=7,column=2,padx=4)
        width=a.get('width')
        self.width=entry(master,8,tr('Grubość (px)'),''
                         if width is None else both(f'{width:g}'.replace('.',','),f'{width:g}'))
        self.target=entry(master,9,tr('Przenieś do warstwy'),a.get('target',''),self.parent.layers['values'])
        self.width.grid_configure(columnspan=2)
        self.target.grid_configure(columnspan=2)
        self.keep={}
        self.keep_boxes={}
        for number,key in enumerate(('color','width','target'),start=7):
            self.keep[key]=tk.BooleanVar(master=self,value=not a.get(key))
            box=ttk.Checkbutton(master,text=tr('Bez zmian'),variable=self.keep[key],
                                command=lambda key=key:self.sync_override(key))
            box.grid(row=number,column=3,sticky='w',padx=(8,5),pady=5)
            self.keep_boxes[key]=box
            self.sync_override(key)
        ttk.Label(master,text=both(
            'Odznacz „Bez zmian”, aby ustawić wartość. Wpisanie nowej warstwy utworzy ją przy użyciu podpowiedzi.',
            'Clear “Unchanged” to set a value. A new layer name creates that layer when the suggestion is used.'),
            wraplength=530,justify='left',style='Small.TLabel').grid(row=10,columnspan=4,sticky='w',padx=5,pady=(5,0))
        self.kind.bind('<<ComboboxSelected>>',self.sync)
        self.sync()
        return self.name
    def sync_override(self,key):
        field=getattr(self,key)
        keep=self.keep[key].get()
        state='disabled' if keep else 'normal'
        field.configure(state=state)
        if key=='color':self.palette.configure(state=state)
        if key=='width' and not keep and not field.get().strip():
            value=profiles.line_width(self.parent.host.markings)
            field.insert(0,both(f'{value:g}'.replace('.',','),f'{value:g}'))

    def buttonbox(self):
        bar=ttk.Frame(self,padding=(14,4,14,12))
        bar.pack(fill='x')
        button(bar,tr('Anuluj'),self.cancel,'right')
        button(bar,tr('Zapisz'),self.ok,'right',True)
        self.bind('<Return>',self.ok)
        self.bind('<Escape>',self.cancel)
    def sync(self,event=None):
        group=self.GROUPS[self.kind.current()]
        for key,rows in self.params.items():
            for _,label,field in rows:
                for widget in (label,field):
                    if key==group:widget.grid()
                    else:widget.grid_remove()
        if group=='arrows':self.flip.grid()
        else:self.flip.grid_remove()
        if group:
            values=self.parent.host.markings[group]
            hints=[]
            for (_,label,_),value in zip(self.params[group],values):
                caption=label.cget('text').removesuffix(' (m)').lower()
                number=both(f'{value:g}'.replace('.',','),f'{value:g}')
                hints.append(f'{caption} {number} m')
            prefix=(both('Przy pustym polu — ','If left blank — ') if len(hints)==1
                    else both('Przy pustych polach — ','If left blank — '))
            self.defaults.configure(text=prefix+' · '.join(hints),wraplength=480)
            self.defaults.grid()
        else:self.defaults.grid_remove()
    def validate(self):
        try:
            from edytor_kmz import marking_values
            name=self.name.get().strip()
            if not name or (name!=self.initial and name in self.parent.names()):raise ValueError(tr('Podaj unikalną nazwę.'))
            kind=self.kind.current()
            group=self.GROUPS[kind]
            a=dict(kind=kind)
            for key in ('color','width','target'):
                if self.keep[key].get():continue
                value=getattr(self,key).get().strip()
                if not value:continue
                if key=='color' and not normalize(value):
                    raise ValueError(tr('Wpisz kolor w formacie #RRGGBB.'))
                if key=='width':value=marking_values('width',[value])[0]
                if key=='color' and not value.startswith('#'):value='#'+value
                a[key]=value
            if group:
                rows=self.params[group]
                defaults=self.parent.host.markings[group]
                values=marking_values(group,[field.get().strip() or v for (_,_,field),v in zip(rows,defaults)])
                for (key,_,field),value in zip(rows,values):
                    if field.get().strip():a[key]=value
                if group=='arrows':a['reverse']=self.reverse.get()
            profiles.validate(dict(layers={'a':dict(names={name:a})}))
            self.result=(name,a)
            return True
        except ValueError as exc:
            messagebox.showwarning(tr('Podpowiedź i akcja'),str(exc),parent=self)
            return False

class LayerImport(simpledialog.Dialog):
    def __init__(self,parent,sources):
        self.sources=sources
        super().__init__(parent,tr('Importuj warstwy z otwartego KMZ'))
    def body(self,master):
        ttk.Label(master,text=tr('Karta źródłowa')).pack(anchor='w')
        self.source=ttk.Combobox(master,state='readonly',width=52,values=[label for label,_ in self.sources])
        self.source.pack(fill='x',pady=5)
        self.source.current(0)
        self.summary=ttk.Label(master,wraplength=390)
        self.summary.pack(anchor='w',pady=4)
        self.source.bind('<<ComboboxSelected>>',self.describe)
        self.describe()
        self.replace=tk.BooleanVar(value=False)
        ttk.Checkbutton(master,text=tr('Aktualizuj kolory istniejących warstw profilu'),variable=self.replace).pack(anchor='w')
        return self.source
    def describe(self,event=None):
        n=len(self.sources[self.source.current()][1])
        self.summary.configure(text=both(f'Warstwy: {n}. Do profilu trafią nazwy i kolory warstw. Trasy i punkty pozostaną w pliku źródłowym.',
                                         f'Layers: {n}. Import layer names and colors. Tracks and points stay in the source map.'))
    def apply(self):
        self.result=self.sources[self.source.current()][1],self.replace.get()

class RestartDialog(simpledialog.Dialog):
    def __init__(self,parent):
        super().__init__(parent,both('Zmieniono język','Language changed'))
    def body(self,master):
        master.configure(bg=SURFACE)
        self.configure(bg=SURFACE)
        box=ttk.Frame(master,padding=(12,8))
        box.pack(fill='both',expand=True)
        ttk.Label(box,text=both('Uruchomić KMZ Studio w nowym języku?',
                                'Restart KMZ Studio in the new language?'),style='Section.TLabel').pack(anchor='w')
        ttk.Label(box,wraplength=390,justify='left',text=both(
            'Przed zamknięciem możesz zapisać zmiany w mapach. Po restarcie program ponownie otworzy pliki KMZ. Wybierz „Później”, aby kontynuować pracę w obecnym języku.',
            'You will be asked to save unsaved maps. Saved KMZ files will reopen. If you choose Later, the language will change at the next launch.')).pack(anchor='w',pady=(8,0))
    def buttonbox(self):
        bar=ttk.Frame(self,padding=(10,0,10,10))
        bar.pack(fill='x')
        self.now=button(bar,both('Uruchom ponownie teraz','Restart now'),self.ok,'right',True)
        self.later=button(bar,both('Później','Later'),self.cancel,'right')
        self.bind('<Escape>',self.cancel)
    def apply(self):
        self.result=True


class Settings(tk.Toplevel):
    def __init__(self,host):
        super().__init__(host)
        self.host=host
        self.title(tr('KMZ Studio v148  ·  Ustawienia'))
        self.transient(host)
        self.resizable(True,True)
        self.data=deepcopy(host.preferences)
        self.profiles=self.data['profiles']
        # Saved name -> current draft name, even across repeated edits.
        self.profile_keys={k:k for k in self.profiles}
        self.new_maps=set()
        self.recolors={}
        self.current=getattr(host.map,'profile_name',self.data['default'])
        self.last_profile=None
        self.layer=''
        book=ttk.Notebook(self)
        book.pack(fill='both',expand=True,padx=12,pady=10)
        def page(title):
            f=ttk.Frame(book,padding=12)
            book.add(f,text=title)
            return f
        win=page(tr('Okna i Street View'))
        self.boxes=[]
        for i,(label,options) in enumerate(WINDOWS):
            field=entry(win,i,label,'',options,True)
            field.current(self.data['windows'][i])
            field.bind('<<ComboboxSelected>>',self.preview)
            self.boxes.append(field)
        self.lang=entry(win,3,'Język / Language','','Polski English'.split(),True)
        self.lang.current(int(self.data['language']=='en'))
        self.restart_hint=ttk.Label(win,wraplength=520,style='Section.TLabel',
                text=both('Nowy język będzie widoczny po ponownym uruchomieniu programu.',
                          'Restart KMZ Studio to use the new language.'))
        self.restart_hint.grid(row=4,columnspan=2,sticky='w',padx=5,pady=(0,8))
        self.description=ttk.Label(win,wraplength=485,style='Section.TLabel')
        self.description.grid(row=5,columnspan=2,pady=15,sticky='w')
        self.preview()
        ttk.Button(win,text=tr('Przywróć automatyczne'),command=self.auto).grid(row=6,columnspan=2,pady=(0,12),sticky='w')
        tk.Frame(win,height=1,background=BORDER).grid(row=7,columnspan=2,sticky='ew',pady=6)
        addon=host.street_view_addon
        heading=both('Dodatek Street View do Chrome','Street View for Chrome')
        ttk.Label(win,style='Section.TLabel',text=heading+'   '+addon.version).grid(row=8,columnspan=2,sticky='w',pady=4)
        note=both('Przy pierwszej instalacji otwórz chrome://extensions, włącz tryb dewelopera i wybierz „Załaduj rozpakowane”. Wskaż stały folder poniżej. Program aktualizuje pliki przy starcie. Po aktualizacji kliknij „Odśwież” przy dodatku w Chrome.',
                  'First setup: open chrome://extensions, enable Developer mode, select Load unpacked and choose the folder below. KMZ Studio updates the files at startup. After an update click Reload in Chrome.')
        if addon.status=='error':
            note=both('Nie udało się przygotować dodatku. ','Could not prepare the extension. ')+addon.error[:240]
        ttk.Label(win,text=note,wraplength=580,justify='left').grid(row=9,columnspan=2,sticky='w',pady=4)
        path=ttk.Entry(win,width=53)
        path.insert(0,str(addon.folder))
        path.configure(state='readonly')
        path.grid(row=10,columnspan=2,sticky='ew',pady=3)
        bar=ttk.Frame(win)
        bar.grid(row=11,columnspan=2,sticky='w')
        def copy_folder():
            self.clipboard_clear()
            self.clipboard_append(str(addon.folder))
            self.feedback.configure(text=both('Skopiowano ścieżkę','Path copied'))
        def open_folder():
            try:os.startfile(str(addon.folder))
            except OSError as exc:messagebox.showerror(heading,str(exc),parent=self)
        button(bar,both('Kopiuj ścieżkę','Copy path'),copy_folder)
        button(bar,both('Otwórz folder dodatku','Open extension folder'),open_folder)
        profile=page(tr('Profile i warstwy'))
        self.book,self.profile_page=book,profile
        self.picker=ttk.Combobox(profile,state='readonly',width=46)
        self.picker.pack(fill='x')
        self.picker.bind('<<ComboboxSelected>>',self.change_profile)
        self.picker.bind('<F2>',lambda event:self.rename_profile())
        bar=row(profile)
        for label,cmd in [(tr('Nowy'),self.new),(tr('Duplikuj'),lambda:self.new(True)),(both('Zmień nazwę','Rename'),self.rename_profile),(both('Usuń profil','Delete profile'),self.remove),(tr('Importuj…'),self.load),(tr('Eksportuj…'),self.export)]:
            control=button(bar,label,cmd)
            if cmd==self.rename_profile:
                self.rename_profile_button=control
                control.studio_tip=both('Zmień nazwę wybranego profilu (F2), zachowując jego ustawienia i przypisania do map.',
                                        'Rename the selected profile (F2) while keeping its settings and map assignments.')
            if cmd==self.remove:
                self.delete_button=control
                control.studio_tip=both('Usuń wybrany profil od razu po potwierdzeniu. Warstwy i obiekty na mapach zostaną zachowane.',
                                        'Delete the selected profile after confirmation. All map layers and features are kept.')
        self.default=tk.BooleanVar(value=self.current==self.data['default'])
        bar=row(profile)
        default_box=ttk.Checkbutton(bar,text=tr('Domyślne reguły i podpowiedzi (globalnie)'),variable=self.default)
        default_box.pack(side='left')
        default_box.studio_tip=both('Nowe mapy i pliki bez własnego profilu korzystają z tych podpowiedzi nazw, kolorów i zasad trasowania. Profil przypisany do mapy ma pierwszeństwo. Przycisk + otwiera pustą kartę.',
                                    'Use these names, colors and routing rules for new maps and unassigned files. A map’s own profile takes precedence. The + button opens a blank tab.')
        self.import_button=button(bar,tr('Importuj warstwy z KMZ…'),self.import_layers,'right')
        tk.Frame(profile,height=1,background=BORDER).pack(fill='x',pady=(7,2))
        bar=row(profile)
        ttk.Label(bar,text=tr('Zastosuj profil do'),style='Section.TLabel').pack(side='left',padx=(0,8))
        targets=[tr('Nowa karta KMZ')]
        if host.map:targets.insert(0,tr('Bieżąca karta')+' — '+host.map.path.name)
        self.destination=ttk.Combobox(bar,state='readonly',values=targets,width=36)
        self.destination.pack(side='left',fill='x',expand=True)
        self.destination.bind('<<ComboboxSelected>>',self.target_changed)
        bar=row(profile)
        self.paint=tk.BooleanVar(value=False)
        self.paint_choices={}
        self.paint_box=ttk.Checkbutton(bar,text=tr('Przemaluj istniejące odcinki'),variable=self.paint,command=self.toggle_paint)
        self.paint_box.pack(side='left')
        self.paint_button=button(bar,both('Dopasuj kolory…','Match colors…'),self.choose_paint,'right')
        self.paint_button.studio_tip=both('Wybierz dla każdej warstwy kolor z profilu, własny kolor albo zachowaj obecne kolory.',
                                          'For each layer, select a profile color, a custom color or keep current colors.')
        self.notice=ttk.Label(profile,style='Small.TLabel',wraplength=505)
        self.notice.pack(anchor='w')
        tk.Frame(profile,height=1,background=BORDER).pack(fill='x',pady=(7,2))
        bar=row(profile)
        self.layers=ttk.Combobox(bar,state='readonly',width=27)
        self.layers.pack(side='left',fill='x',expand=True)
        self.layers.bind('<<ComboboxSelected>>',self.change_layer)
        self.rename_layer_button,self.remove_layer_button=self.layer_controls(bar,False)
        self.details=ttk.Frame(profile)
        self.details.pack(fill='x')
        self.details.columnconfigure(1,weight=1)
        self.meaning=entry(self.details,0,tr('Opis warstwy w legendzie'))
        self.color=entry(self.details,1,tr('Kolor (#RRGGBB)'))
        ttk.Button(self.details,text=tr('Wybierz kolor…'),command=lambda:choose(self.color,self)).grid(row=1,column=2,padx=4)
        tk.Frame(profile,height=1,background=BORDER).pack(fill='x',pady=(9,5))
        self.priority=tk.IntVar()
        bar=row(profile)
        ttk.Label(bar,text=tr('Priorytet warstwy podczas trasowania')).pack(side='left')
        self.scale=tk.Scale(bar,orient='horizontal',from_=0,to=100,variable=self.priority,highlightthickness=0,background='white')
        self.scale.pack(side='left',fill='x',expand=True)
        self.exclude=tk.BooleanVar()
        self.exclude_box=ttk.Checkbutton(bar,text=tr('Wyklucz'),variable=self.exclude)
        self.exclude_box.pack(side='right')
        ttk.Label(profile,text=tr('Dotyczy tras po KMZ i losowych pętli. 100 to najwyższy priorytet. Aby pominąć warstwę, zaznacz „Wyklucz”.'),wraplength=485,justify='left',style='Small.TLabel').pack(anchor='w')
        bar=row(profile)
        self.options={}
        for k,title in [('stairs',tr('Omijaj schody')),('downhill',tr('Omijaj strome zjazdy')),('gaps',tr('Dopuszczaj luki'))]:
            self.options[k]=tk.BooleanVar()
            ttk.Checkbutton(bar,text=title,variable=self.options[k]).pack(side='left',padx=4)
        section=page(tr('Podpowiedzi i akcje'))
        self.names_page=section
        self.caption=ttk.Label(section,style='Section.TLabel')
        self.caption.pack(anchor='w',pady=(0,4))
        bar=row(section)
        ttk.Label(bar,text=tr('Warstwa')).pack(side='left',padx=(0,8))
        self.name_layers=ttk.Combobox(bar,state='readonly',width=23)
        self.name_layers.pack(side='left',fill='x',expand=True)
        self.name_layers.bind('<<ComboboxSelected>>',self.refresh_names)
        self.rename_name_layer_button,self.remove_name_layer_button=self.layer_controls(bar,True)
        ttk.Label(section,text=tr('Wybór z listy stosuje akcję. Ręczny wpis zmienia tylko nazwę.'),wraplength=490).pack(anchor='w')
        self.list=tk.Listbox(section,height=9,exportselection=False)
        self.list.pack(fill='both',expand=True,pady=8)
        self.list.bind('<Double-Button-1>',lambda e:self.action('edit'))
        bar=row(section)
        self.name_buttons=[]
        for label,k in [(tr('Dodaj…'),'add'),(tr('Edytuj…'),'edit'),(tr('Usuń'),'delete')]:
            self.name_buttons.append(button(bar,label,lambda k=k:self.action(k)))
        services=page(tr('Usługi'))
        self.gh=ttk.Label(services,style='Section.TLabel')
        self.gh.pack(anchor='w',pady=8)
        self.balance()
        button(row(services),tr('Ustaw, zmień lub usuń klucz…'),self.key)
        button(row(services),tr('Konto GraphHopper ↗'),lambda:webbrowser.open('https://graphhopper.com/dashboard/'))
        ttk.Label(services,text=tr('Zmiana klucza jest zapisywana od razu na tym komputerze. Klucz nie jest częścią eksportowanego profilu. Auto korzysta z GraphHoppera, a przy braku klucza lub limitu z OSRM.'),wraplength=475).pack(anchor='w',pady=12)
        ttk.Label(services,text='KMZ Studio v148  ·  Windows',style='Muted.TLabel').pack(anchor='w')
        footer=ttk.Frame(self,padding=(10,0,10,8))
        footer.pack(fill='x')
        button(footer,tr('Zamknij'),self.close)
        self.apply_button=button(footer,both('Zastosuj profil','Apply profile'),self.apply,'right',True)
        self.save_button=button(footer,both('Zapisz profil','Save profile'),self.save_profile,'right')
        self.settings_button=button(footer,both('Zapisz ustawienia','Save settings'),self.save_settings,'right',True)
        self.save_button.studio_tip=both('Zapisz definicje profili i wybór domyślnego profilu. Warstwy map pozostaną bez zmian.',
                                         'Save profile definitions and the default profile. Map layers stay unchanged.')
        self.apply_button.studio_tip=both('Zsynchronizuj warstwy bieżącej karty lub utwórz nową kartę z wybranego profilu.',
                                          'Sync the current tab or create a new tab from the selected profile.')
        self.feedback=ttk.Label(footer,style='Small.TLabel')
        self.feedback.pack(side='left',padx=6)
        self.clear_feedback=None
        self.protocol('WM_DELETE_WINDOW',self.close)
        book.bind('<<NotebookTabChanged>>',self.update_footer)
        self.update_footer()
        self.sync()
        self.update_idletasks()
        self.geometry(f'+{host.winfo_rootx()+max(0,(host.winfo_width()-self.winfo_reqwidth())//2)}+{host.winfo_rooty()+max(0,(host.winfo_height()-self.winfo_reqheight())//2)}')
        self.grab_set()
    def auto(self):
        for f in self.boxes:f.current(0)
        self.preview()
    def preview(self,event=None):
        w,h,_,_,_,_,res=self.host.desktop
        keys=layout([f.current() for f in self.boxes],res,w,h)
        self.description.configure(text='  ·  '.join(WINDOWS[i][1][v] for i,v in enumerate(keys)))
    def key(self):
        self.host.route_planner.configure_key()
        self.balance()
        self.grab_set()
    def balance(self):
        rp=self.host.route_planner
        left,paused=rp.balance.read()
        self.gh.configure(text='GraphHopper   '+('••••••••' if rp.graphhopper_key else '—')+'    '+('—' if left is None else f'{left:g} kr.')+('   → OSRM' if paused else ''))
    @property
    def profile(self):return self.profiles[self.current]
    def update_footer(self,event=None):
        active=self.book.select()
        for widget in (self.apply_button,self.save_button,self.settings_button):widget.pack_forget()
        if active==str(self.profile_page):
            self.apply_button.pack(side='right',padx=3,pady=3)
        if active in (str(self.profile_page),str(self.names_page)):
            self.save_button.pack(side='right',padx=3,pady=3)
        else:self.settings_button.pack(side='right',padx=3,pady=3)
        self.feedback.configure(text='')
    def new_tab(self):
        return not self.host.map or self.destination.current()==1
    def target_changed(self,event=None):
        self.paint.set(False)
        self.paint_choices.clear()
        self.describe_target()
    def toggle_paint(self):
        if self.paint.get():self.choose_paint(toggled=True)
        else:self.describe_target()
    def choose_paint(self,toggled=False):
        from layer_sync import PaintDialog,SyncPlan
        if not self.flush():
            if toggled:self.paint.set(False)
            return
        automatic=SyncPlan(self.host.map,self.profile)
        if not automatic.line_counts:return self.describe_target()
        dialog=PaintDialog(self,automatic)
        self.grab_set()
        if dialog.result is not None:
            self.paint_choices=dialog.result
            self.paint.set(True)
        elif toggled:self.paint.set(False)
        self.describe_target()
    def sync_plan(self):
        from layer_sync import SyncPlan
        model=None if self.new_tab() else self.host.map
        return SyncPlan(model,self.profile,self.recolors.get(self.current,()),self.paint.get(),self.paint_choices)
    def describe_target(self):
        new_tab=self.new_tab()
        plan=self.sync_plan()
        additions,matches=plan.new,plan.matches
        current=plan.model
        can_paint=bool(current and plan.line_counts)
        if not can_paint:self.paint.set(False)
        for widget in (self.paint_box,self.paint_button):
            widget.configure(state='normal' if can_paint else 'disabled')
        if new_tab:
            note=both(f'Nowa mapa bez obiektów. Warstwy do utworzenia: {len(additions)}.',
                      f'New map without features. Layers to create: {len(additions)}.')
        elif current:
            n,m,k,r=len(matches),len(additions),len(plan.empty),len(plan.counts)
            note=both(f'Już na mapie: {n}   ·   Do utworzenia: {m}   ·   Puste do usunięcia: {k}   ·   Do decyzji: {r}',
                      f'Already on map: {n}   ·   Create: {m}   ·   Remove empty: {k}   ·   Review: {r}')
        self.notice.configure(text=note)
    def sync(self):
        self.picker.configure(values=list(self.profiles))
        self.picker.set(self.current)
        self.default.set(self.current==self.data['default'])
        for k,v in self.options.items():v.set(self.profile.get(k,False))
        labels=list(self.profile['layers'])
        self.paint_choices={n:(k,c) for n,(k,c) in self.paint_choices.items()
                            if k is None or self.profile['layers'].get(k,{}).get('color')}
        self.import_button.configure(state='normal' if self.host.documents else 'disabled')
        if self.last_profile!=self.current:
            self.last_profile=self.current
            self.destination.current(int(bool(self.host.map) and self.current in self.new_maps))
            self.target_changed()
        else:self.describe_target()
        self.layers.configure(values=labels,state='readonly' if labels else 'disabled')
        self.layers.set(self.layer if self.layer in labels else next(iter(labels),''))
        name_layer=self.name_layers.get()
        self.name_layers.configure(values=labels,state='readonly' if labels else 'disabled')
        for widget in (*self.name_buttons,self.remove_layer_button,self.remove_name_layer_button,
                       self.rename_layer_button,self.rename_name_layer_button):
            widget.configure(state='normal' if labels else 'disabled')
        self.name_layers.set(name_layer if name_layer in labels else self.layers.get())
        self.layer=''
        self.change_layer()
        self.refresh_names()
    def info(self,layer=None):
        layer=self.layer if layer is None else layer
        return self.profile['layers'].get(layer,{})
    def change_layer(self,event=None):
        if self.layer and not self.flush():
            self.layers.set(self.layer)
            return
        self.layer=self.layers.get()
        info=self.info()
        for field,value in [(self.meaning,info.get('meaning','')),(self.color,info.get('color',''))]:
            field.configure(state='normal')
            field.delete(0,'end')
            field.insert(0,value)
        self.exclude.set(info.get('exclude',False))
        self.priority.set(info.get('priority',50))
        self.original=self.fields()
        for widget in (*self.details.winfo_children(),self.scale,self.exclude_box):
            if not isinstance(widget,ttk.Label):widget.configure(state='normal' if self.layer else 'disabled')
    def fields(self):
        return dict(meaning=self.meaning.get().strip(),color=self.color.get().strip(),priority=self.priority.get(),exclude=self.exclude.get())
    def flush(self,skip_layer=False):
        if not skip_layer and self.layer and self.fields()!=self.original:
            try:profiles.validate(dict(layers={self.layer:self.fields()}))
            except ValueError:
                messagebox.showwarning(tr('Kolor'),tr('Wpisz kolor w formacie #RRGGBB.'),parent=self)
                return False
            if self.fields()['color']!=self.original['color']:
                self.recolors.setdefault(self.current,set()).add(self.layer)
            self.info().update(self.fields())
            self.original=self.fields()
        for k,v in self.options.items():
            if k in self.profile or v.get():self.profile[k]=v.get()
        if self.default.get():self.data['default']=self.current
        return True
    def names(self):return self.info(self.name_layers.get()).get('names',{})
    def refresh_names(self,event=None):
        self.caption.configure(text=self.current)
        self.list.delete(0,'end')
        for n,a in self.names().items():
            self.list.insert('end',n+'    ·    '+profiles.LABELS[a.get('kind',0)]+'  '+a.get('target','')+'  '+a.get('color',''))
    def action(self,k):
        layer=self.name_layers.get()
        if not layer:return self.add_layer(for_names=True)
        selection=self.list.curselection()
        if k!='add' and not selection:return
        n=list(self.names())[selection[0]] if k!='add' else ''
        if k!='delete':
            result=Action(self,n,self.names().get(n,{})).result
            if not result:return
        info=self.info(layer)
        names=info.setdefault('names',{})
        names.pop(n,None)
        if k!='delete':names[result[0]]=result[1]
        self.refresh_names()
    def change_profile(self,event):
        if not self.flush():self.picker.set(self.current);return
        self.current=self.picker.get()
        self.sync()
    def import_layers(self):
        if not self.flush():return
        labels=self.host.document_labels()
        keys=sorted(labels,key=lambda k:k!=self.host.active_document)
        sources=[]
        for key in keys:
            colors=profiles.map_layers(self.host.documents[key]['model'])
            if colors:sources.append((labels[key],colors))
        if not sources:
            return messagebox.showinfo(tr('Warstwy'),tr('Otwórz mapę KMZ zawierającą warstwy do importu.'),parent=self)
        answer=LayerImport(self,sources).result
        if not answer:return
        previous=self.profile['layers']
        try:added,updated=profiles.import_layers(self.profile,*answer)
        except ValueError as exc:
            return messagebox.showerror(tr('Warstwy'),str(exc),parent=self)
        for name,info in self.profile['layers'].items():
            if name in previous and previous[name].get('color')!=info.get('color'):
                self.recolors.setdefault(self.current,set()).add(name)
        self.sync()
    def layer_controls(self,bar,for_names):
        button(bar,tr('+ Warstwa profilu'),lambda:self.add_layer(for_names))
        rename=button(bar,both('Zmień nazwę','Rename'),lambda:self.rename_layer(for_names))
        rename.studio_tip=both('Zmień nazwę wybranej warstwy w profilu (F2). Zachowasz jej kolor, priorytet, podpowiedzi i akcje.',
                               'Rename this profile layer (F2), keeping its color, priority, suggestions and actions.')
        selector=self.name_layers if for_names else self.layers
        selector.bind('<F2>',lambda event:self.rename_layer(for_names))
        remove=button(bar,both('Usuń warstwę','Remove layer'),lambda:self.remove_layer(for_names))
        remove.studio_tip=both('Usuń wybraną warstwę z profilu. Zapis profilu pozostawi warstwy map bez zmian.',
                               'Remove the selected layer from the profile. Saving the profile leaves map layers unchanged.')
        return rename,remove
    def rename_layer(self,for_names=False):
        old=(self.name_layers if for_names else self.layers).get()
        if old not in self.profile['layers'] or not self.flush():return
        result=RenameProfileLayer(self,old).result
        self.grab_set()
        if result is None or result==old:return
        new=profiles.rename_profile_layer(self.profile,old,result)
        self.paint_choices={n:(new if k==old else k,c) for n,(k,c) in self.paint_choices.items()}
        edited=self.recolors.get(self.current,set())
        if old in edited:
            edited.remove(old)
            edited.add(new)
        if self.layer==old:self.layer=new
        if self.name_layers.get()==old:self.name_layers.set(new)
        self.sync()
        self.saved(both('Do zapisania','Unsaved'))
    def remove_layer(self,for_names=False):
        name=(self.name_layers if for_names else self.layers).get()
        layers=self.profile['layers']
        if name not in layers:return
        # The two pages may be looking at different layers.
        refs=profiles.layer_targets(self.profile,name)
        count=len(layers[name].get('names',{}))
        msg=both(f'Usunąć warstwę „{name}” z profilu „{self.current}”?',
                 f'Remove layer “{name}” from profile “{self.current}”?')
        if count:
            msg+='\n'+both(f'Usuniesz też przypisane do niej podpowiedzi i akcje ({count}).',
                            f'Its suggestions and actions will also be removed ({count}).')
        if refs:
            msg+='\n'+both(f'Akcje z innych warstw ({len(refs)}) przestaną przenosić obiekty do tej warstwy. Pozostałe ustawienia akcji zostaną zachowane.',
                            f'Actions in other layers ({len(refs)}) will stop moving features here. Their other settings will be kept.')
        msg+='\n\n'+both('Zatwierdź zmianę przyciskiem „Zapisz profil”. Warstwy i obiekty na mapach pozostaną bez zmian.',
                         'Click Save profile to keep this change. Map layers and features will stay unchanged.')
        if not messagebox.askyesno(both('Usuń warstwę z profilu','Remove profile layer'),msg,
                                    parent=self,default='no',icon='warning'):return
        if not self.flush(skip_layer=self.layer==name):return
        next_index=list(layers).index(name)
        del layers[name]
        self.paint_choices={n:(k,c) for n,(k,c) in self.paint_choices.items() if k!=name}
        for action in refs:action.pop('target',None)
        self.recolors.get(self.current,set()).discard(name)
        remaining=list(layers)
        neighbor=remaining[min(next_index,len(remaining)-1)] if remaining else ''
        if self.layer==name:self.layer=neighbor
        if self.name_layers.get()==name:self.name_layers.set(neighbor)
        self.sync()
        self.saved(both('Do zapisania','Unsaved'))
    def add_layer(self,for_names=False):
        if not self.flush():return
        result=ProfileLayer(self).result
        self.grab_set()
        if not result:return
        name,color=result
        layers=self.profile['layers']
        name=next((key for key in layers if key.casefold()==name.casefold()),name)
        info=layers.setdefault(name,dict(names={}))
        if color:info['color']=color
        if for_names:self.name_layers.set(name)
        else:self.layer=name
        self.sync()
    def new(self,duplicate=False,profile=None):
        if not self.flush():return
        name=(simpledialog.askstring(tr('Profil'),tr('Nazwa profilu'),parent=self) or '').strip()
        if not name:return
        try:name=profiles.checked_profile_name(self.profiles,name)
        except ValueError as exc:return messagebox.showwarning(tr('Profil'),str(exc),parent=self)
        if profile is None and not duplicate:self.new_maps.add(name)
        self.profiles[name]=profile if profile is not None else (deepcopy(self.profile) if duplicate else profiles.empty())
        self.current=name
        self.sync()
    def rename_profile(self):
        if not self.flush():return
        old=self.current
        name=RenameProfile(self,old).result
        self.grab_set()
        if name is None or name==old:return
        self.profiles={name if k==old else k:v for k,v in self.profiles.items()}
        self.data['profiles']=self.profiles
        self.profile_keys={src:(name if draft==old else draft)
                           for src,draft in self.profile_keys.items()}
        if self.data['default']==old:self.data['default']=name
        if old in self.new_maps:
            self.new_maps.remove(old)
            self.new_maps.add(name)
        if old in self.recolors:self.recolors[name]=self.recolors.pop(old)
        self.current=self.last_profile=name
        self.sync()
        self.saved(both('Do zapisania','Unsaved'))
    def remove(self):
        app=self.host
        name=self.current
        stored=next((key for key,draft in self.profile_keys.items() if draft==name),None)
        if stored is not None:
            replacement=profiles.without_profile(app.preferences,stored,self.profiles)
            fallback=replacement['default']
            msg=both(f'Usunąć profil „{name}” na stałe?',f'Permanently delete profile “{name}”?')
            if stored!=name:
                msg+='\n'+both(f'Zapisana nazwa tego profilu to „{stored}”.',f'The saved name of this profile is “{stored}”.')
            if len(app.preferences['profiles'])==1:
                msg+='\n'+both(f'To ostatni zapisany profil. Powstanie pusty profil „{fallback}”.',
                               f'This is the last saved profile. A blank profile “{fallback}” will be created.')
            if stored==app.preferences['default']:
                msg+='\n'+both(f'Nowy profil domyślny: „{fallback}”.',f'New default profile: “{fallback}”.')
            if any(getattr(doc['model'],'profile_name',None)==stored for doc in app.documents.values()) or stored in app.preferences['maps'].values():
                msg+='\n'+both(f'Mapy korzystające z tego profilu przejdą na „{fallback}”.',
                               f'Maps using this profile will switch to “{fallback}”.')
            msg+='\n\n'+both('Warstwy, odcinki i punkty pozostaną bez zmian.','Layers, lines and points will remain unchanged.')
        else:
            msg=both(f'Usunąć niezapisany profil „{name}”?',f'Discard unsaved profile “{name}”?')
        if not messagebox.askyesno(both('Usuń profil','Delete profile'),msg,parent=self,default='no',icon='warning'):return
        if stored is not None:
            if not self.persist(**replacement):return
            del self.profile_keys[stored]
            self.data['maps']=dict(replacement['maps'])
            if fallback not in self.profile_keys:
                self.profiles[fallback]=deepcopy(replacement['profiles'][fallback])
                self.profile_keys[fallback]=fallback
            self.refresh_profiles()
        self.new_maps.discard(name)
        self.recolors.pop(name,None)
        del self.profiles[name]
        if self.data['default']==name:self.data['default']=self.profile_keys[app.preferences['default']]
        self.current=self.data['default']
        self.sync()
        self.saved(both('Usunięto profil','Profile deleted'))
        app.status.configure(text=both(f'Usunięto profil „{name}”.',f'Deleted profile “{name}”.'))
    def load(self):
        path=filedialog.askopenfilename(parent=self,filetypes=[('JSON','*.json')])
        if not path:return
        try:
            data=json.loads(Path(path).read_text('utf-8-sig'))
            if data['version']!=1:raise ValueError(tr('Nieobsługiwana wersja profilu.'))
            self.new(profile=profiles.validate(data['profile']))
        except (ValueError,OSError,KeyError,TypeError) as exc:messagebox.showerror(tr('Profil'),str(exc),parent=self)
    def export(self):
        if not self.flush():return
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.json',filetypes=[('JSON','*.json')])
        if path:
            try:profiles.write_custom_names(Path(path),dict(version=1,profile=profiles.validate(self.profile)))
            except (ValueError,OSError) as exc:messagebox.showerror(tr('Profil'),str(exc),parent=self)
    def profiles_changed(self):
        prefs=self.host.preferences
        return (self.profiles!=prefs['profiles'] or self.data['default']!=prefs['default']
                or any(k!=v for k,v in self.profile_keys.items())
                or (self.default.get() and self.current!=self.data['default'])
                or (self.layer and self.fields()!=self.original)
                or any(v.get()!=self.profile.get(k,False) for k,v in self.options.items()))
    def window_settings(self):
        return dict(windows=[w.current() for w in self.boxes],language=['pl','en'][self.lang.current()])
    def windows_changed(self):
        return any(self.host.preferences[k]!=v for k,v in self.window_settings().items())
    def close(self):
        if self.profiles_changed() or self.windows_changed():
            if not messagebox.askyesno(tr('Ustawienia'),
                    both('Odrzucić niezapisane zmiany w ustawieniach?', 'Discard unsaved settings?'),
                    parent=self,default='no'):return
        self.destroy()
    def persist(self,**changes):
        # Merge only the requested section. A draft must never leak to a tab.
        prefs=self.host.preferences
        try:profiles.save({**prefs,**changes})
        except (OSError,ValueError) as exc:
            messagebox.showerror(tr('Ustawienia'),str(exc),parent=self)
            return False
        prefs.update(changes)
        return True
    def saved(self,text=None):
        self.feedback.configure(text=text or both('Zapisano ✓','Saved ✓'))
        if self.clear_feedback:self.after_cancel(self.clear_feedback)
        self.clear_feedback=self.after(2800,lambda:self.feedback.configure(text=''))
    def save_settings(self):
        settings=self.window_settings()
        resize=settings['windows']!=self.host.preferences['windows']
        language_changed=settings['language']!=self.host.preferences['language']
        if not self.persist(**settings):return
        if resize:apply_windows(self.host)
        if language_changed and settings['language']!=('en' if EN else 'pl'):
            restart=RestartDialog(self).result
            self.grab_set()
            if restart:
                if self.profiles_changed():
                    answer=messagebox.askyesnocancel(tr('Profil'),
                        both('Zapisać zmiany profilu przed ponownym uruchomieniem?',
                             'Save profile edits before restarting?'),parent=self,default='cancel')
                    if answer is None or (answer and not self.save_profile()):return
                app=self.host
                self.destroy()
                app.after_idle(lambda:app.close_app(restart=True))
                return
        if self.profiles_changed():self.saved()
        else:self.destroy()
    def refresh_profiles(self):
        app=self.host
        for doc in app.documents.values():profiles.attach(app,doc['model'])
        if app.map:
            profiles.attach(app,app.map)
            app.title('KMZ Studio v148  ·  '+tr('Profil')+' — '+app.map.profile_name)
            app.route_planner.sync_name_options(force=True)
            app.route_planner.kmz_network=None
    def save_profile(self):
        if not self.flush():return False
        app=self.host
        # The settings dialog remains open after saving. Isolate subsequent edits.
        changes={k:v for k,v in self.profile_keys.items() if k!=v}
        assignments={path:changes.get(name,name) for path,name in app.preferences['maps'].items()}
        if not self.persist(profiles=deepcopy(self.profiles),default=self.data['default'],maps=assignments):return False
        if changes:
            models={id(d['model']):d['model'] for d in app.documents.values()}
            if app.map:models[id(app.map)]=app.map
            for model in models.values():profiles.remap_profile_names(model,changes)
        self.data['maps']=dict(assignments)
        self.profile_keys={k:k for k in self.profiles}
        self.default.set(self.current==self.data['default'])
        self.refresh_profiles()
        self.saved()
        app.status.configure(text=both(f'Zapisano profil „{self.current}”. Warstwy map pozostały bez zmian.',
                                       f'Saved profile “{self.current}”. Map layers are unchanged.'))
        return True
    def apply(self):
        app=self.host
        if app.document_busy():
            return messagebox.showinfo(tr('Profil'),tr('Zakończ lub anuluj bieżącą edycję przed zmianą karty.'),parent=self)
        if not self.flush():return
        if self.profiles_changed():
            if not messagebox.askyesno(tr('Profil'),both(
                    'Masz niezapisane zmiany profilu. Zapisać je przed zastosowaniem? Zapis pozostanie także po anulowaniu synchronizacji.',
                    'Save your profile edits before applying? They will stay saved even if you cancel the sync.'),
                    parent=self,default='no'):return
            if not self.save_profile():return
        if self.new_tab():
            app.new_document(profile_name=self.current)
        else:
            from layer_sync import SyncDialog
            previous=app.map.profile_name
            plan=self.sync_plan()
            change=None
            if plan.new or plan.outside or plan.matches:
                review=SyncDialog(self,plan,self.current)
                self.grab_set()
                if review.result is None:return
                if app.map is not plan.model or app.document_busy():
                    return messagebox.showerror(tr('Profil'),both('Mapa zmieniła się. Otwórz ustawienia ponownie.', 'The map changed. Reopen settings.'),parent=self)
                try:change=plan.prepare(review.result)
                except ValueError as exc:
                    return messagebox.showerror(tr('Ustawienia'),str(exc),parent=self)
            if not getattr(app.map,'new_document',False):
                assignments={**app.preferences['maps'],str(app.map.path):self.current}
                if not self.persist(maps=assignments):return
            app.map.profile_name=self.current
            profiles.attach(app,app.map)
            app.route_planner.kmz_network=None
            if change or previous!=self.current:
                app.map.commit_sync(change,previous)
                app.checked.clear()
                app.selected_arrow=None
                app.refresh()
            app.route_planner.sync_name_options(force=True)
            app.title('KMZ Studio v148  ·  '+tr('Profil')+' — '+app.map.profile_name)
            app.status.configure(text=tr('Zaktualizowano warstwy mapy. Wyeksportuj KMZ, aby zapisać zmiany w pliku.')
                                 if change else both(f'Zastosowano profil „{self.current}”.',f'Applied profile “{self.current}”.'))
        if self.windows_changed():
            # A pending layout change belongs to the window settings, not the map.
            self.book.select(0)
            self.destination.configure(values=(tr('Bieżąca karta')+' — '+app.map.path.name,tr('Nowa karta KMZ')))
            self.destination.current(0)
            self.target_changed()
            self.import_button.configure(state='normal')
        else:self.destroy()
