"""One reversible change for the selected map. Profiles are edited separately."""
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
from copy import copy
from layer_tools import cloned, profile_layer_edit, paintable
from color_palette import ColorDialog, normalize
from route_tools import K
from studio_profiles import map_plan
from studio_text import both, tr
from ui_theme import SURFACE, BORDER

KEEP='keep'
MOVE='move'
DELETE='delete'
# Count features directly owned by a folder, independently of map/table filters.
# Unrecognized XML is protected rather than discarded with an "empty" folder.
FEATURES={K+t for t in ('Placemark','NetworkLink','GroundOverlay','PhotoOverlay','ScreenOverlay')}
FEATURES.add('{http://www.google.com/kml/ext/2.2}Tour')
SHARED={K+t for t in ('Style','StyleMap','Schema')}
ORDINARY=SHARED|{K+t for t in ('name','visibility','open','styleUrl','Folder')}


def contents(folder):
    return [child for child in folder if child.tag in FEATURES]


class SyncPlan:
    def __init__(self,model,profile,edited=(),paint=False,overrides=None):
        self.model=model
        self.original=model.root if model is not None else None
        self.paint=paint
        self.new,self.updates,self.matches=map_plan(model,profile,edited=edited,all_layers=True)
        self.paint_colors={}
        self.line_counts={}
        if model is not None:
            for row in model.rows:
                if paintable(model,row):
                    name=model.layer_names[row['layer']]
                    self.line_counts[name]=self.line_counts.get(name,0)+1
        if paint:
            for name in self.line_counts:
                color=self.updates.get(name)
                if name in (overrides or {}):
                    selected,custom=overrides[name]
                    if selected is not None:
                        if selected not in profile['layers']:raise ValueError(tr('Nieprawidłowy format profilu.'))
                        self.matches[name]=selected
                        self.new.pop(selected,None)
                        color=profile['layers'][selected].get('color')
                        if color:self.updates[name]=color
                        else:self.updates.pop(name,None)
                    elif custom:
                        color=normalize(custom)
                        if not color:raise ValueError(tr('Wpisz kolor w formacie #RRGGBB.'))
                        self.matches.setdefault(name,None)
                    else:
                        color=None
                if color:self.paint_colors[name]=color
        keys=[key.strip().casefold() for key in self.new]
        self.ambiguous=len(set(keys))!=len(keys)
        self.counts={}
        self.outside=[]
        self.protected=set()
        self.parents={}
        self.empty=[]
        self.targets=list(self.new)
        if model is None:return
        self.targets=list(dict.fromkeys([*self.matches,*self.new,model.layer_names[0]]))
        names=dict(zip(model.folders,model.layer_names))
        for folder,name in zip(model.folders[1:],model.layer_names[1:]):
            parent=model.parents[folder]
            if parent in names:self.parents[name]=names[parent]
            if name in self.matches:continue
            self.outside.append(name)
            n=len(contents(folder))
            if n:self.counts[name]=n
            if (parent not in names or (folder.text or '').strip() or
                any(child.tag not in ORDINARY|FEATURES for child in folder)):
                self.protected.add(name)
        self.empty=self.removals({})[0]

    def removals(self,decisions):
        # Work from the leaves upwards. A retained child always retains its path.
        keep=set(self.protected)|set(self.matches)
        for name in self.counts:
            if decisions.get(name,(KEEP,None))[0]==KEEP:keep.add(name)
        for name in reversed(self.model.layer_names[1:]):
            if name in keep and name in self.parents:keep.add(self.parents[name])
        return [name for name in self.outside if name not in keep],keep

    def validate(self,decisions):
        if self.ambiguous:
            raise ValueError(both('Profil zawiera powtarzające się nazwy warstw.', 'Duplicate layer names in the profile.'))
        if self.model.root is not self.original:
            raise ValueError(both('Mapa zmieniła się. Otwórz ustawienia ponownie.', 'The map changed. Reopen settings.'))
        if set(decisions)!=set(self.counts):
            raise ValueError(both('Sprawdź decyzje dla warstw poza profilem.', 'Review all layers outside the profile.'))
        for name,(action,target) in decisions.items():
            if action==MOVE:
                if target==name or (target not in self.targets and decisions.get(target,(None,None))[0]!=KEEP):
                    raise ValueError(both(f'Wybierz warstwę docelową dla „{name}”.',f'Choose a destination for “{name}”.'))
            elif action not in (KEEP,DELETE):
                raise ValueError(both('Wybierz działanie dla każdej warstwy.', 'Choose an action for each layer.'))

    def prepare(self,decisions):
        self.validate(decisions)
        m=self.model
        remove,_=self.removals(decisions)
        change=profile_layer_edit(m,self.new,self.updates,self.paint,self.paint_colors)
        if not remove and not any(op!=KEEP for op,_ in decisions.values()):return change
        root,modes=change or cloned(m)
        doc=root.find(K+'Document')
        ordered=[doc,*root.iter(K+'Folder')]
        folders=dict(zip(m.layer_names,ordered))
        for f in ordered[len(m.folders):]:
            folders[f.findtext(K+'name','')]=f
        # Snapshot membership first. A moved feature is never processed twice.
        groups={name:contents(folders[name]) for name in decisions}
        for name,(op,target) in decisions.items():
            if op==KEEP:continue
            folder=folders[name]
            for obj in groups[name]:
                folder.remove(obj)
                if op==MOVE:folders[target].append(obj)
                else:
                    for mark in obj.iter(K+'Placemark'):modes.pop(mark,None)
        for name in reversed(remove):
            folder=folders[name]
            if contents(folder) or folder.find(K+'Folder') is not None:
                raise ValueError(both('Warstwa nadal zawiera obiekty. Anulowano zmiany.', 'Layer still contains data. Changes cancelled.'))
            # A surviving Placemark can refer to a shared style from this folder.
            for child in list(folder):
                if child.tag in SHARED and child.get('id'):
                    folder.remove(child)
                    pos=next((i for i,x in enumerate(doc) if x.tag in FEATURES or x.tag==K+'Folder'),len(doc))
                    doc.insert(pos,child)
            folders[self.parents[name]].remove(folder)
        # Reindex a temporary document before changing settings or the active tab.
        tmp=copy(m)
        tmp.root,tmp.modes=root,modes
        tmp.reindex()
        removed=sum(self.counts[n] for n,(op,_) in decisions.items() if op==DELETE)
        before=sum(1 for x in m.root.iter() if x.tag in FEATURES)
        after=sum(1 for x in root.iter() if x.tag in FEATURES)
        if before-after!=removed:
            raise ValueError(both('Nie zgadza się liczba obiektów. Anulowano zmiany.', 'Unexpected feature count. Changes cancelled.'))
        return root,modes

class SyncDialog(simpledialog.Dialog):
    def __init__(self,parent,plan,name):
        self.plan=plan
        self.name=name
        self.rows={}
        self.actions=(KEEP,MOVE,DELETE)
        super().__init__(parent,both('Synchronizacja warstw','Sync layers'))

    def body(self,master):
        p=self.plan
        master.configure(bg=SURFACE)
        self.configure(bg=SURFACE)
        self.resizable(True,True)
        box=ttk.Frame(master,padding=(12,8,12,0))
        box.pack(fill='both',expand=True)
        ttk.Label(box,text=f'{p.model.path.name}   ·   {self.name}',wraplength=620,
                  font=('Segoe UI',10,'bold')).pack(anchor='w')
        self.summary=ttk.Label(box)
        self.summary.pack(anchor='w',pady=(6,4))
        frame=ttk.Frame(box)
        frame.pack(fill='both',expand=True)
        self.table=table=ttk.Treeview(frame,columns=('kmz','profile','action'),show='headings',
                                      height=min(6,max(2,len(p.new)+len(p.matches)+len(p.outside))))
        for key,title,width in [('kmz',both('Warstwa KMZ','KMZ layer'),240),
                                ('profile',both('Warstwa w profilu','Profile layer'),190),
                                ('action',both('Działanie','Action'),193)]:
            table.column(key,width=width,minwidth=90)
            table.heading(key,text=title,anchor='w')
        scroll=ttk.Scrollbar(frame,command=table.yview)
        table.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        table.pack(fill='both',expand=True)
        count=sum(p.line_counts[name] for name in p.paint_colors)
        note=(both(f'Odcinki objęte zmianą koloru: {count}. Punkty zachowają wygląd.',
                   f'Lines selected for recoloring: {count}. Points keep their style.') if p.paint else
              both('Istniejące odcinki zachowają swoje kolory.','Existing lines keep their colors.'))
        ttk.Label(box,text=note,style='Small.TLabel').pack(anchor='w',pady=(4,0))
        if p.counts:
            tk.Frame(box,height=1,bg=BORDER).pack(fill='x',pady=8)
            n,total=len(p.counts),sum(p.counts.values())
            ttk.Label(box,text=both(f'Warstwy z obiektami poza profilem ({n})  ·  Obiekty łącznie ({total})',
                                    f'Populated layers outside the profile ({n})  ·  Total features ({total})'),
                      font=('Segoe UI',10,'bold')).pack(anchor='w',pady=(0,5))
            area=ttk.Frame(box)
            area.pack(fill='x')
            canvas=tk.Canvas(area,bg=SURFACE,highlightthickness=0,width=610)
            bar=ttk.Scrollbar(area,command=canvas.yview)
            canvas.configure(yscrollcommand=bar.set)
            body=ttk.Frame(canvas)
            item=canvas.create_window(0,0,anchor='nw',window=body)
            canvas.bind('<Configure>',lambda e:canvas.itemconfigure(item,width=e.width))
            body.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
            body.columnconfigure(0,weight=1)
            body.columnconfigure(2,weight=1)
            options=(both('Zachowaj','Keep'),both('Przenieś do…','Move to…'),both('Usuń zawartość','Delete contents'))
            for i,(name,count) in enumerate(p.counts.items()):
                label=ttk.Entry(body,width=24)
                label.grid(row=i,column=0,sticky='ew',pady=3)
                label.insert(0,f'{name} ({count})')
                label.configure(state='readonly')
                action=ttk.Combobox(body,width=17,state='readonly',values=options)
                action.current(0)
                action.grid(row=i,column=1,padx=6)
                target=ttk.Combobox(body,width=22,state='disabled')
                target.grid(row=i,column=2,sticky='ew')
                self.rows[name]=(action,target)
                for widget in (action,target):
                    widget.bind('<<ComboboxSelected>>',self.update_preview)
                for widget in (label,action,target):
                    widget.bind('<MouseWheel>',lambda e: self.scroll_rows(canvas,e))
                    widget.bind('<FocusIn>',lambda e,j=i: self.show_row(canvas,j))
            body.update_idletasks()
            limit=max(2,min(6,(self.winfo_screenheight()-565)//40))
            self.row_height=body.winfo_reqheight()/n
            canvas.configure(height=int(self.row_height*min(limit,n)))
            if n>limit:bar.pack(side='right',fill='y')
            canvas.pack(fill='x',expand=True)
        self.balance=ttk.Label(box,style='Small.TLabel',wraplength=620)
        self.balance.pack(anchor='w',pady=(6,0))
        self.update_preview()
        return table

    def scroll_rows(self,canvas,event):
        if canvas.yview()!=(0.0,1.0):canvas.yview_scroll(-3 if event.delta>0 else 3,'units')
        return 'break'

    def show_row(self,canvas,i):
        first,last=canvas.yview()
        n=len(self.rows)
        if i/n<first:canvas.yview_moveto(i/n)
        elif (i+1)/n>last:canvas.yview_moveto((i+1)/n-last+first)

    def choices(self):
        return {name:(self.actions[a.current()],t.get() if a.current()==1 else None)
                for name,(a,t) in self.rows.items()}

    def update_preview(self,event=None):
        p=self.plan
        decisions=self.choices()
        retained=[key for key,(op,_) in decisions.items() if op==KEEP]
        for name,(a,t) in self.rows.items():
            targets=[x for x in (*p.targets,*retained) if x!=name]
            if a.current()!=1 or t.get() not in targets:t.set('')
            t.configure(values=targets,state='readonly' if a.current()==1 else 'disabled')
        decisions=self.choices()
        remove,keep=p.removals(decisions)
        n,m,k=len(p.new),len(p.matches),sum(name not in p.counts for name in remove)
        self.summary.configure(text=both(f'Do utworzenia: {n}   ·   Już na mapie: {m}   ·   Puste do usunięcia: {k}',
                                         f'Create: {n}   ·   Already on map: {m}   ·   Remove empty: {k}'))
        table=self.table
        pos=table.yview()[0]
        table.delete(*table.get_children())
        for name,key in p.matches.items():
            action=both('Powiąż z profilem','Link to profile')
            if p.paint and name in p.line_counts:
                color=p.paint_colors.get(name)
                action=both('Przemaluj','Recolor')+' '+color if color else both('Zachowaj kolory','Keep colors')
            table.insert('','end',values=(name,key or both('Własny kolor','Custom color'),action))
        for name in p.new:table.insert('','end',values=('—',name,both('Utwórz','Create')))
        for name in p.outside:
            op,target=decisions.get(name,(KEEP,None))
            if op==MOVE:desc=both('Przenieś','Move')+' → '+(target or '…')
            elif op==DELETE:desc=both('Usuń zawartość','Delete contents')
            elif name in remove:desc=both('Usuń pustą','Remove empty')
            elif name in p.counts:desc=both('Zachowaj','Keep')
            else:desc=both('Zachowaj strukturę','Keep structure')
            table.insert('','end',values=(name,'—',desc))
        table.yview_moveto(pos)
        moved,deleted=(sum(p.counts[k] for k,(action,_) in decisions.items() if action==op) for op in (MOVE,DELETE))
        self.balance.configure(text=both(
            f'Warstwy do usunięcia: {len(remove)}  ·  Obiekty do przeniesienia: {moved}  ·  Do usunięcia: {deleted}',
            f'Layers to remove: {len(remove)}  ·  Features to move: {moved}  ·  To delete: {deleted}'))

    def buttonbox(self):
        bar=ttk.Frame(self,padding=(16,8,16,14))
        bar.pack(fill='x')
        ttk.Button(bar,text=tr('Zastosuj'),style='Accent.TButton',command=self.ok).pack(side='right')
        ttk.Button(bar,text=tr('Anuluj'),command=self.cancel).pack(side='right',padx=6)
        self.bind('<Escape>',self.cancel)

    def validate(self):
        choices=self.choices()
        try:self.plan.validate(choices)
        except ValueError as exc:
            messagebox.showwarning(self.title(),str(exc),parent=self)
            return False
        deleted={n:self.plan.counts[n] for n,(op,_) in choices.items() if op==DELETE}
        if deleted:
            count=sum(deleted.values())
            msg=both(f'Usunąć z mapy obiekty ({count}) z poniższych warstw?',
                     f'Delete features ({count}) from the following layers?')
            if not messagebox.askyesno(self.title(),msg+'\n\n'+'\n'.join(f'{k} ({v})' for k,v in deleted.items()),
                                       parent=self,default='no',icon='warning'):return False
        return True

    def apply(self):
        self.result=self.choices()

class PaintDialog(simpledialog.Dialog):
    """Choose line colors for this application of the profile only."""
    def __init__(self,parent,plan):
        self.plan=plan
        self.settings=parent
        self.layers=parent.profile['layers']
        self.keys=[k for k,v in self.layers.items() if v.get('color')]
        self.names=[n for n in plan.model.layer_names if n in plan.line_counts]
        self.rows={}
        self.custom={}
        super().__init__(parent,both('Dopasuj kolory odcinków','Match line colors'))

    def body(self,master):
        master.configure(bg=SURFACE)
        self.configure(bg=SURFACE)
        frame=ttk.Frame(master,padding=(12,8,12,0))
        frame.pack(fill='both',expand=True)
        ttk.Label(frame,text=both('Warstwy KMZ i kolory profilu','KMZ layers and profile colors'),
                  style='Section.TLabel').pack(anchor='w')
        ttk.Label(frame,text=both(
            'Sprawdź propozycje na podstawie nazw. Z listy wybierz warstwę profilu lub zachowaj obecne kolory. Kliknij próbkę po prawej, aby wybrać własny kolor.',
            'Review name-based suggestions. Pick a profile layer or keep existing colors. Click a swatch on the right to choose a custom color.'),
            wraplength=620,justify='left').pack(anchor='w',pady=(4,8))
        area=ttk.Frame(frame)
        area.pack(fill='both',expand=True)
        canvas=tk.Canvas(area,bg=SURFACE,highlightthickness=0)
        bar=ttk.Scrollbar(area,command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        rows=ttk.Frame(canvas)
        item=canvas.create_window(0,0,anchor='nw',window=rows)
        canvas.bind('<Configure>',lambda e:canvas.itemconfigure(item,width=e.width))
        rows.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
        for col,title in enumerate((both('Warstwa KMZ','KMZ layer'),both('Odcinki','Lines'),
                                    both('Kolor z profilu','Profile color'),both('Wynik','Result'))):
            ttk.Label(rows,text=title,style='Small.TLabel').grid(row=0,column=col,sticky='w',padx=4,pady=(0,4))
        for col in (0,2):rows.columnconfigure(col,weight=1)
        self.options=[both('Zachowaj obecne kolory','Keep existing colors'),*self.keys]
        for i,name in enumerate(self.names,1):
            label=ttk.Entry(rows,width=26)
            label.insert(0,name)
            label.configure(state='readonly')
            label.grid(row=i,column=0,sticky='ew',padx=4,pady=3)
            ttk.Label(rows,text=str(self.plan.line_counts[name])).grid(row=i,column=1,padx=6)
            combo=ttk.Combobox(rows,state='readonly',width=28,values=self.options)
            combo.grid(row=i,column=2,sticky='ew',padx=4)
            swatch=tk.Button(rows,width=11,relief='solid',bd=1,cursor='hand2',command=lambda k=name:self.pick(k))
            swatch.grid(row=i,column=3,padx=4,sticky='ew')
            self.rows[name]=(combo,swatch)
            combo.bind('<<ComboboxSelected>>',lambda event,k=name:self.update_row(k))
            for w in (label,combo,swatch):
                w.bind('<MouseWheel>',lambda e:self.wheel(canvas,e))
                w.bind('<FocusIn>',lambda e,widget=w:self.reveal(canvas,widget))
        rows.update_idletasks()
        height=min(rows.winfo_reqheight(),max(145,min(425,self.winfo_screenheight()-310)))
        canvas.configure(width=max(620,rows.winfo_reqwidth()),height=height)
        if rows.winfo_reqheight()>height:bar.pack(side='right',fill='y')
        canvas.pack(fill='both',expand=True)
        ttk.Label(frame,style='Small.TLabel',wraplength=620,text=both(
            'Wybór dotyczy tej synchronizacji. Sprawdź podsumowanie po kliknięciu „Zastosuj profil”.',
            'Choices apply to this sync only. Review the summary after clicking Apply profile.')).pack(anchor='w',pady=(9,0))
        self.fill(self.settings.paint_choices)

    def wheel(self,canvas,event):
        if canvas.yview()!=(0.0,1.0):canvas.yview_scroll(-2 if event.delta>0 else 2,'units')
        return 'break'

    def reveal(self,canvas,widget):
        y=widget.winfo_y()
        height=widget.master.winfo_height()
        if y<canvas.canvasy(0):canvas.yview_moveto(max(0,y-18)/height)
        elif y+widget.winfo_height()>canvas.canvasy(canvas.winfo_height()):
            canvas.yview_moveto((y+widget.winfo_height()+3-canvas.winfo_height())/height)

    def fill(self,overrides):
        self.custom.clear()
        for name,(combo,swatch) in self.rows.items():
            key,color=overrides.get(name,(self.plan.matches.get(name),None))
            combo.configure(values=self.options)
            combo.current(1+self.keys.index(key) if key in self.keys else 0)
            if color:self.set_custom(name,color)
            else:self.update_row(name)

    def choice(self,name):
        index=self.rows[name][0].current()
        if index==0:return None,None
        if index==len(self.options):return None,self.custom[name]
        return self.keys[index-1],None

    def color(self,name):
        key,custom=self.choice(name)
        return custom or self.layers.get(key,{}).get('color')

    def update_row(self,name):
        combo,swatch=self.rows[name]
        color=self.color(name)
        bg=color or '#f3f6f7'
        r,g,b=(int(bg[i:i+2],16) for i in (1,3,5))
        fg='#142c38' if r*299+g*587+b*114>150000 else '#ffffff'
        swatch.configure(text=color or both('Bez zmian','Unchanged'),background=bg,foreground=fg,
                         activebackground=bg,activeforeground=fg)

    def set_custom(self,name,color):
        self.custom[name]=color
        combo=self.rows[name][0]
        combo.configure(values=[*self.options,both('Własny kolor','Custom color')])
        combo.current(len(self.options))
        self.update_row(name)

    def pick(self,name):
        app=self.settings.host
        color=ColorDialog(self,app.markings_path.with_name('palette.json'),self.color(name) or '#00897B',
                          source=app,title=tr('Wybierz kolor…')).result
        self.grab_set()
        if color:self.set_custom(name,color)

    def buttonbox(self):
        bar=ttk.Frame(self,padding=(14,8,14,12))
        bar.pack(fill='x')
        ttk.Button(bar,text=both('Przywróć propozycje','Reset suggestions'),command=lambda:self.fill({})).pack(side='left')
        ttk.Button(bar,text=both('Gotowe','Done'),command=self.ok,style='Accent.TButton').pack(side='right')
        ttk.Button(bar,text=tr('Anuluj'),command=self.cancel).pack(side='right',padx=6)
        self.bind('<Escape>',self.cancel)

    def apply(self):
        self.result={}
        for name in self.names:
            key=self.plan.matches.get(name)
            default=key if key in self.keys else None
            choice=self.choice(name)
            if choice!=(default,None):self.result[name]=choice
