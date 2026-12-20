from studio_text import tr, both
"""Native map route planning, with cancellable background routing requests."""
import queue
import os
import graphhopper_key
import webbrowser
import threading
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from map_view import project,line_style
from route_tools import meters
from ui_theme import tooltip
from routing import GraphHopperBalance, PROFILES, anchor, leg_key, fetch_leg, seed_existing, combine
from snapping import SnapIndex,connect_snapped_end
from name_presets import ADD_ROUTE_NAME,layer_name_category,read_custom_names,write_custom_names
from kmz_routing import (KMZ_PROFILE, REVIEW_PREVIEW, KmzNetwork, GapEnd, KmzEnd,
                         edge_appearance, move_coordinate, split_by_appearance, split_route)


MODE_ROADS, MODE_MANUAL, MODE_KMZ = range(3)


class GraphHopperKey(simpledialog.Dialog):
    def __init__(self,parent,has_key):
        self.has_key=has_key
        super().__init__(parent,tr('GraphHopper — klucz API'))

    def body(self, master):
        ttk.Label(master,text=tr('Wklej klucz API. Edytor zapisze go w Menedżerze poświadczeń Windows na Twoim koncie. W trybie Auto program najpierw użyje kredytów GraphHopper, a potem przejdzie na OSRM.'),wraplength=365).pack(anchor='w',pady=6)
        self.key=ttk.Entry(master,show='•',width=42)
        self.key.pack(fill='x',pady=5)
        ttk.Button(master,text=tr('Otwórz panel GraphHopper'),command=lambda:webbrowser.open('https://graphhopper.com/dashboard/')).pack(anchor='w',pady=5)
        if self.has_key:
            ttk.Button(master,text=tr('Usuń zapisany klucz'),command=self.forget).pack(anchor='w',pady=4)
        return self.key

    def forget(self):
        if messagebox.askyesno('GraphHopper','Usunąć klucz edytora z Menedżera poświadczeń Windows?',parent=self):
            self.result=''
            self.cancel()

    def validate(self):
        value=self.key.get().strip()
        if value and not any(c.isspace() for c in value):
            return True
        messagebox.showwarning('GraphHopper','Wpisz klucz API bez spacji.',parent=self)
        return False

    def apply(self):
        self.result=self.key.get().strip()



def merge_without_anchor(left,right):
    # Keep the location of a color change or a review gap.
    if (edge_appearance(left[-1])!=edge_appearance(right[1]) or
        any(isinstance(point,GapEnd) for point in (left[-1],*right[:2]))):
        return left+(right[1:] if left[-1]==right[0] else right)
    return left[:-1]+right[1:]


class GroupPartPicker(ttk.Frame):
    """Choose a group member on the existing map without a blocking dialog."""
    def __init__(self,parent,host):
        super().__init__(parent)
        self.host,self.view=host,host.map_view
        self.active=False
        self.selected=None
        self.title=ttk.Label(self,text=tr('Wybór części grupy'),style='Section.TLabel',wraplength=270)
        self.title.pack(fill='x',pady=(0,4))
        self.info=ttk.Label(self,text=tr('Kliknij odcinek na mapie albo wybierz część z listy. Żółte podświetlenie pokazuje tylko tę część.'),wraplength=270,justify='left')
        self.info.pack(fill='x',pady=(0,5))
        self.choice=ttk.Combobox(self,state='readonly',width=26)
        self.choice.pack(fill='x',pady=(0,5))
        self.choice.bind('<<ComboboxSelected>>',self.from_list)
        self.choice.bind('<BackSpace>',lambda e:host.delete_shortcut(e))
        self.edit_button=ttk.Button(self,text=tr('Edytuj wybraną część'),command=self.confirm)
        self.edit_button.pack(fill='x')
        self.delete_button=ttk.Button(self,text=tr('Usuń wybraną część (Backspace)'),command=self.delete_part)
        self.delete_button.pack(fill='x',pady=(4,0))
        ttk.Button(self,text=tr('Anuluj wybór części'),command=self.cancel).pack(fill='x',pady=(4,8))

    def start(self,model,index,available,on_confirm):
        from edytor_kmz import K,coordinates
        self.model,self.index,self.available=model,index,list(available)
        self.source_root=model.root
        self.on_confirm=on_confirm
        self.active=True
        self.selection_before=set(self.host.checked)
        self.active_before=self.host.operation_ids()
        self.old_hint=self.view.hint['text']
        self.color,self.width=line_style(model,model.marks[index])
        self.paths={}
        values=[]
        parts=list(model.marks[index].iter(K+'LineString'))
        for part in available:
            points=coordinates(parts[part])
            distance=sum(meters(a,b) for a,b in zip(points,points[1:]))
            values.append(both(f'Część {part+1} — {distance:.0f} m',f'Part {part+1} — {distance:.0f} m'))
            self.paths[part]=[project(*p[:2]) for p in points]
        self.choice.configure(values=values)
        self.host.busy=True
        self.host.route_planner.new_button.configure(state='disabled')
        self.view.part_picker=self
        self.pack(fill='x',before=self.host.route_planner,pady=(0,8))
        self.host.route_planner.pack_forget()
        self.host.refresh()
        self.select(available[0])
        self.host.map_tools.reveal()
        self.host.status.configure(text=tr('Wybierz część grupy na mapie lub z listy. Możesz ją edytować albo usunąć przyciskiem / Backspace.'))

    def from_list(self,event=None):
        i=self.choice.current()
        if 0<=i<len(self.available):self.select(self.available[i])

    def select(self,part):
        self.selected=part
        self.view.show_elevation(self.model,self.index,part) if part is not None else self.view.show_elevation(self.model)
        if part is None:
            self.choice.set(both('Wybierz część…','Choose part…'))
            self.edit_button.configure(state='disabled')
            self.delete_button.configure(state='disabled')
            self.view.hint.configure(text=tr('Kliknij wybrany odcinek grupy na mapie. Przeciąganie tła przesuwa mapę, kółko zmienia zoom.'))
        else:
            self.choice.current(self.available.index(part))
            from route_tools import is_arrow
            from edytor_kmz import K
            editable=self.model.modes[self.model.marks[self.index]][part] is True and not any(is_arrow(p) for p in self.model.marks[self.index].iter(K+'LineString'))
            self.edit_button.configure(state='normal' if editable else 'disabled')
            self.delete_button.configure(state='normal')
            self.view.hint.configure(text=f'Wybrana część {part+1} grupy — tylko ten odcinek jest podświetlony. Zatwierdź wybór w panelu na mapie po lewej.')
        self.view.schedule()

    def screen_path(self,part):
        v=self.view;scale=256*2**v.zoom
        return [((x-v.center[0])*scale+v.canvas.winfo_width()/2,
                 (y-v.center[1])*scale+v.canvas.winfo_height()/2) for x,y in self.paths[part]]

    def pick(self,x,y):
        best=None;distance=12.
        for part in self.available:
            points=self.screen_path(part)
            for (ax,ay),(bx,by) in zip(points,points[1:]):
                dx,dy=bx-ax,by-ay
                f=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/max(1e-20,dx*dx+dy*dy)))
                d=((x-ax-f*dx)**2+(y-ay-f*dy)**2)**.5
                if d<distance:best,distance=part,d
        return best

    def click(self,x,y):
        self.select(self.pick(x,y))

    def draw(self):
        c=self.view.canvas;c.delete('part-preview')
        if self.selected is None:return
        values=[v for point in self.screen_path(self.selected) for v in point]
        for color,width in [('#ffe600',self.width+8),(self.color,self.width+1)]:
            c.create_line(*values,fill=color,width=width,capstyle='round',joinstyle='round',tags=('map-content','part-preview'))
        c.tag_raise('legend')

    def confirm(self):
        if not self.active or self.selected is None:return
        if str(self.edit_button['state'])=='disabled':return
        if self.host.map is not self.model or self.model.root is not self.source_root:
            messagebox.showerror('Mapa zmieniła się','Anuluj wybór i wybierz grupę ponownie.',parent=self.host)
            return
        part=self.selected;callback=self.on_confirm
        self.stop();callback(part)

    def delete_part(self):
        if not self.active or self.selected is None:return
        if self.host.map is not self.model or self.model.root is not self.source_root:
            messagebox.showerror('Mapa zmieniła się','Anuluj wybór i wybierz grupę ponownie.',parent=self.host)
            return
        try:
            self.model.delete_route_part(self.index,self.selected)
        except Exception as error:
            messagebox.showerror('Nie udało się usunąć części',str(error),parent=self.host)
            return
        self.stop()
        self.host.checked.clear()
        self.host.refresh()
        self.host.status.configure(text=tr('Usunięto wybraną część grupy. Pozostałe odcinki są bez zmian. Możesz cofnąć operację.'))

    def cancel(self):
        self.stop()
        self.host.status.configure(text=tr('Anulowano wybór części grupy. Mapa pozostała bez zmian.'))

    def stop(self):
        if not self.active:return
        self.active=False
        self.view.part_picker=None
        self.view.last_hover=None
        self.view.canvas.configure(cursor='fleur')
        self.view.canvas.delete('part-preview')
        self.host.checked=set(self.selection_before)
        self.host.busy=False
        self.host.route_planner.new_button.configure(state='normal')
        self.pack_forget()
        self.host.route_planner.pack(fill='x')
        self.host.refresh()
        self.host.active_rows=set(self.active_before)
        self.host.update_count()
        self.view.hint.configure(text=self.old_hint)


class RoutePlanner(ttk.Frame):
    def __init__(self,parent,host):
        super().__init__(parent)
        self.host=host
        self.view=host.map_view
        self.active=False
        self.session=0
        self.version=0
        self.anchors=[]
        self.cache={}
        self.fixed_legs=[]
        self.leg_profiles=[]
        self.manual_recalc_profile=None
        self.routing_requested=False
        self.moving=None
        self.selected=None
        self.snap_preview=None
        self.snaps={}
        self.undo=[]
        self.redo=[]
        self.results=queue.Queue()
        self.providers=queue.Queue()
        self.worker_running=False
        self.cancel_event=threading.Event()
        self.needs_work=False
        self.debounce=None
        self.closed=False
        ttk.Label(self,text=tr('Warstwa nowej trasy'),style='Muted.TLabel').pack(anchor='w')
        self.layer_value=tk.StringVar(master=self)
        self.layer=ttk.Combobox(self,state='readonly',textvariable=self.layer_value,values=[tr('Wybierz warstwę…'),tr('+ Nowa warstwa')],width=24)
        self.layer.current(0)
        self.layer.pack(fill='x',pady=(2,5))
        self.layer.bind('<<ComboboxSelected>>',self.route_layer_changed)
        ttk.Label(self,text=tr('Ustaw nazwę'),style='Muted.TLabel').pack(anchor='w')
        self.name_category=tk.StringVar(master=self,value='')
        self.selected_name_preset=None
        self._name_context=None
        self.custom_names_path=host.search_history_path.with_name('route-names.json')
        self.custom_names=read_custom_names(self.custom_names_path)
        self.name_before_list=(tr('Nowa trasa'),None)
        self.name_value=tk.StringVar(master=self,value=tr('Nowa trasa'))
        self.name_value.trace_add('write',self.name_edited)
        self.name=ttk.Combobox(self,textvariable=self.name_value,postcommand=self.prepare_name_list)
        self.name.bind('<Button-1>',self.name_field_clicked)
        self.name.bind('<<ComboboxSelected>>',self.name_preset_selected)
        self.name.pack(fill='x',pady=(0,5))
        self.profile=tk.StringVar(master=self,value=next(iter(PROFILES)))
        self.draw_mode=tk.IntVar(master=self,value=MODE_ROADS)
        self.previous_draw_mode=self.draw_mode.get()
        self.engine=tk.StringVar(master=self,value='Auto')
        try:
            self.graphhopper_key=graphhopper_key.load()
        except (OSError,UnicodeError):
            self.graphhopper_key=''
        if not self.graphhopper_key:
            self.graphhopper_key=os.environ.get('GRAPHHOPPER_API_KEY','').strip()
        self.previous_engine=self.engine.get()
        self.balance=GraphHopperBalance()
        self.balance_display=None
        choices=(
            (self.profile,[(name,name) for name in PROFILES],self.profile_changed),
            (self.draw_mode,((tr('Po drogach'),MODE_ROADS),(tr('Ręcznie'),MODE_MANUAL),(tr('Po KMZ'),MODE_KMZ)),self.draw_mode_changed),
            (self.engine,[(name,name) for name in ('Auto','GraphHopper','OSRM')],self.select_engine),
        )
        for variable,options,command in choices:
            row=ttk.Frame(self)
            row.pack(fill='x',pady=(0,5))
            row.columnconfigure(tuple(range(len(options))),weight=1,uniform='' if variable is self.engine else 'route-choice')
            for column,(label,value) in enumerate(options):
                button=ttk.Radiobutton(row,text=label,variable=variable,value=value,style='Engine.TRadiobutton' if variable is self.engine else 'Choice.TRadiobutton',
                                command=command)
                button.grid(row=0,column=column,sticky='ew',padx=(0,3))
                if value=='Auto':
                    tooltip(button,tr('Najpierw GraphHopper. Bez klucza, po wyczerpaniu kredytów lub przy błędzie trasę wyznaczy OSRM.'))
                if value=='GraphHopper':
                    self.gh_button=button
                    button.bind('<Button-3>',lambda event:self.configure_key())
                    tooltip(button,tr('Liczba pokazuje pozostałe kredyty po ostatnim zapytaniu. Prawym przyciskiem myszy możesz zapisać, zmienić lub usunąć klucz API.'))
        self.show_balance()
        self.snap_enabled=tk.BooleanVar(value=True)
        ttk.Checkbutton(self,text=tr('Magnes — do tej i innych linii'),variable=self.snap_enabled,
                        command=self.snap_toggled).pack(anchor='w',pady=(0,5))
        self.launch_actions=ttk.Frame(self)
        self.launch_actions.pack(fill='x')
        self.new_button=ttk.Button(self.launch_actions,text=tr('Rysuj nową trasę'),style='Accent.TButton',command=lambda:host.begin_route_plan(False))
        self.new_button.pack(fill='x')
        editing=ttk.Frame(self.launch_actions)
        editing.pack(fill='x',pady=(4,0))
        self.edit_button=ttk.Button(editing,text=tr('Edytuj punkty'),style='Compact.TButton',command=lambda:host.begin_route_plan(True),state='disabled')
        self.edit_button.pack(side='left',fill='x',expand=True,padx=(0,4))
        self.group_parts_button=ttk.Button(editing,text=tr('Części grupy…'),style='Compact.TButton',command=host.begin_group_parts,state='disabled')
        self.group_parts_button.pack(side='left',fill='x',expand=True)
        self.edit_controls=ttk.Frame(self)
        row=ttk.Frame(self.edit_controls)
        row.pack(fill='x')
        self.undo_button=ttk.Button(row,text=tr('Cofnij punkt'),command=lambda:self.history(False))
        self.undo_button.pack(side='left',fill='x',expand=True)
        self.redo_button=ttk.Button(row,text=tr('Ponów'),command=lambda:self.history(True))
        self.redo_button.pack(side='left',fill='x',expand=True,padx=(4,0))
        points_actions=ttk.Frame(self.edit_controls)
        points_actions.pack(fill='x',pady=(4,0))
        self.delete_button=ttk.Button(points_actions,text=tr('Usuń punkt'),command=self.delete_point)
        self.delete_button.pack(side='left',fill='x',expand=True,padx=(0,4))
        self.recalculate_button=ttk.Button(points_actions,text=tr('Przelicz'),command=self.recalculate)
        self.recalculate_button.pack(side='left',fill='x',expand=True)
        finish=ttk.Frame(self.edit_controls)
        finish.pack(fill='x',pady=(4,0))
        self.commit_button=ttk.Button(finish,text=tr('Zatwierdź trasę'),style='Accent.TButton',command=host.finish_route_plan,state='disabled')
        self.commit_button.pack(side='left',fill='x',expand=True,padx=(0,4))
        ttk.Button(finish,text=tr('Anuluj szkic'),command=self.cancel).pack(side='left',fill='x',expand=True)
        self.info=ttk.Label(self,text='',wraplength=284,justify='left',style='Muted.TLabel')
        self.help=ttk.Label(self,text=tr('Shift+klik w trasę wstawia punkt. Backspace usuwa punkt.'),wraplength=284,justify='left',style='Small.TLabel')
        self.credit=ttk.Frame(self)
        self.provider_label=ttk.Label(self.credit,text='',style='Small.TLabel')
        self.provider_label.pack(anchor='w')
        attribution=ttk.Label(self.credit,text=tr('© OpenStreetMap contributors · Popraw mapę'),
                              cursor='hand2',style='Small.TLabel')
        attribution.pack(anchor='w')
        attribution.bind('<Button-1>',lambda event:webbrowser.open('https://www.openstreetmap.org/fixthemap'))
        self.engine_changed()
        self.poll_id=self.after(100,self.poll)
        self.bind('<Destroy>',self.destroyed,add='+')
        self.layer_value.trace_add('write',self.route_layer_changed)
        self.sync_name_options(force=True)

    def route_layer_changed(self,*args):
        if not self.active:self.sync_name_options(force=True)

    def name_edited(self,*args):
        self.selected_name_preset=None

    def name_field_clicked(self,event):
        if self.name.instate(['disabled']) or not self.name.identify(event.x,event.y).endswith('textarea'):
            return
        if self.name.get():
            left,top,_,height=self.name.bbox(0)
            right,_,width,_=self.name.bbox('end')
            if left<=event.x<right+width and top<=event.y<top+height:
                return
        self.name.focus_set()
        self.name.tk.call('ttk::combobox::Post',str(self.name))
        return 'break'

    def prepare_name_list(self):
        self.name_before_list=(self.name.get(),self.selected_name_preset)

    def name_preset_selected(self,event=None):
        name=self.name.get()
        if name==ADD_ROUTE_NAME:
            self.add_route_name()
            return
        self.selected_name_preset=name if name in self.name_actions else None

    def add_route_name(self):
        previous,preset=self.name_before_list
        self.set_route_name(previous)
        self.selected_name_preset=preset
        requested=simpledialog.askstring(tr('Dodaj nową nazwę'),tr('Nazwa trasy'),parent=self.host)
        name=(requested or '').strip()
        if not name or name==ADD_ROUTE_NAME:
            return
        if any(value.casefold()==name.casefold() for value in self.name['values'][:-1]):
            self.set_route_name(name)
            return
        import studio_profiles as profiles
        model=self.host.map
        layer=self._name_context[2]
        if not model or not layer:return
        group=model.profile['layers'].setdefault(layer,dict(names=dict(self.name_actions)))
        group.setdefault('names',{})[name]={}
        try:profiles.save(self.host.preferences)
        except OSError:self.host.status.configure(text=tr('Zapis ustawień jest niedostępny.'))
        self.sync_name_options(force=True)
        self.set_route_name(name)

    @property
    def applies_name_preset(self):
        return self.selected_name_preset is not None and self.name.get()==self.selected_name_preset

    def set_route_name(self,name,preserve_preset=False):
        selected=self.selected_name_preset
        self.name_value.set(name)
        if preserve_preset and selected==name:self.selected_name_preset=selected

    def sync_name_options(self,force=False):
        model=self.model if self.active else self.host.map
        if self.active:choice=self.target
        else:
            label=self.layer_value.get()
            choice=model.layer_names.index(label) if model is not None and label in model.layer_names else -1
        layer=(self.new_layer if self.active and choice is None else
               model.layer_names[choice] if model is not None and choice is not None and 0<=choice<len(model.layer_names) else '')
        dominant=model.layer_colors.get(choice,{}) if model is not None and choice is not None else {}
        color=dominant.most_common(1)[0][0] if dominant else ''
        if self.active and self.edit_index is not None:
            color=model.color(model.marks[self.edit_index]) or color
        context=(id(model),choice,layer,color)
        if not force and context==self._name_context:return
        self._name_context=context
        from studio_profiles import choices
        category,self.name_actions=choices(model,layer,color) if model and layer else ('',{})
        presets=tuple(self.name_actions)
        values=(*presets,ADD_ROUTE_NAME)
        old_values=tuple(self.name['values'])
        if not self.active and self.name.get() in old_values and self.name.get() not in values:
            self.set_route_name(tr('Nowa trasa'))
        self.name_category.set(category or '')
        self.name.configure(values=values)
        if self.selected_name_preset not in presets:self.selected_name_preset=None

    def sync(self):
        if self.active:
            self.group_parts_button.configure(state='disabled')
            return
        layers=[] if self.host.map is None else self.host.map.layer_names
        values=[tr('Wybierz warstwę…')]+layers+[tr('+ Nowa warstwa')]
        current=self.layer.get()
        if tuple(self.layer['values'])!=tuple(values):self.layer.configure(values=values)
        filtered=self.host.layer.current()-1
        filter_context=(id(self.host.map),filtered)
        filter_changed=filter_context!=getattr(self,'_last_layer_filter',None)
        self._last_layer_filter=filter_context
        next_choice=filtered+1 if filter_changed and filtered>=0 else values.index(current) if current in values else 0
        if self.layer.current()!=next_choice:self.layer.current(next_choice)
        self.sync_name_options()
        active_ids=self.host.operation_ids()
        row=self.host.map.rows_by_id.get(next(iter(active_ids))) if self.host.map and len(active_ids)==1 else None
        editable=row is not None and row['kind']=='line' and not self.host.busy
        self.edit_button.configure(state='normal' if editable else 'disabled')
        self.group_parts_button.configure(state='normal' if editable and row['groupable'] and row['multipart'] else 'disabled')

    def start(self,model,target,new_layer='',edit_index=None,part_index=0,color='#0288d1',width=3):
        self.session+=1
        self.active=True
        self.model=model
        self.source_root=model.root
        self.target,self.new_layer=target,new_layer
        self.edit_index,self.part_index=edit_index,part_index
        self.color,self.width=color,width
        self.sync_name_options(force=True)
        self.anchors=[]
        self.cache={}
        self.kmz_network=None
        self.fixed_legs=[]
        self.leg_profiles=[]
        self.routing_requested=False
        self.undo=[]
        self.redo=[]
        self.selected=None
        self.moving=None
        self.snaps={}
        self.self_index_key=None
        self.snap_preview=None
        self.snap_index=SnapIndex(model,None if edit_index is None else (edit_index,part_index))
        self.new_route_mode_before_edit=self.draw_mode.get()
        if edit_index is not None and self.uses_manual_geometry:
            self.draw_mode.set(MODE_ROADS)
        if edit_index is not None:
            from edytor_kmz import K, coordinates
            parts=list(model.marks[edit_index].iter(K+'LineString'))
            self.anchors,self.cache=seed_existing(coordinates(parts[part_index]),self.routing_profile)
            leg_count=len(self.anchors)-1
            self.fixed_legs=[None]*leg_count
            self.leg_profiles=[self.routing_profile]*leg_count
            self.layer.current(target+1)
        self.layer.configure(state='disabled')
        self.previous_draw_mode=self.draw_mode.get()
        self.new_button.configure(state='disabled')
        self.edit_button.configure(state='disabled')
        self.launch_actions.pack_forget()
        self.edit_controls.pack(fill='x',pady=(6,0))
        self.info.pack(fill='x',pady=(6,0))
        self.help.pack(fill='x',pady=(4,0))
        self.engine_changed()
        self.credit.pack(fill='x',pady=(4,0))
        self.host.busy=True
        self.host.checked.clear()
        self.view.route_editor=self
        self.host.street_button.configure(state="normal")
        if self.host.map is not None:
            self.host.refresh()
            if edit_index is not None and self.host.table.exists(str(edit_index)):
                self.host.table.see(str(edit_index))
        self.view.canvas.configure(cursor='crosshair')
        self.view.hint.configure(text=(tr('TRASOWANIE PO KMZ: klikaj lub przesuwaj punkty przy liniach otwartej mapy.')
                                      if self.uses_kmz else
                                      tr('EDYCJA PO DROGACH: przeciągnij punkt, aby przeliczyć przebieg. Możesz przełączyć na tryb ręczny.')
                                      if edit_index is not None else
                                      tr('RYSOWANIE RĘCZNE: klikaj punkty — połączą się prostymi, bez automatycznego trasowania.')
                                      if self.uses_manual_geometry else
                                      tr('TRASOWANIE: klikaj punkty na mapie; przeciągnij ponumerowany punkt, aby zmienić przebieg.')))
        self.host.map_tools.reveal()
        self.initial_snapshot=self.snapshot()
        self.initial_points=self.points
        self.initial_name=self.name.get().strip()
        self.request()

    @property
    def routing_profile(self):
        if self.uses_kmz:
            return KMZ_PROFILE
        profile=PROFILES[self.profile.get()]
        return profile if self.engine.get()=='Auto' else self.engine.get()+':'+profile

    def show_balance(self):
        remaining, paused = self.balance.read()
        if self.balance_display != (remaining,paused):
            self.balance_display = remaining,paused
            count = '—' if remaining is None else f'{remaining:g}'.replace('.',',')
            self.gh_button.configure(text='GraphHopper · '+count)
            if paused and remaining != 0 and self.engine.get()!='OSRM':
                self.view.hint.configure(text=tr('Chwilowy limit GraphHopper. Trasowanie tymczasowo przejmuje OSRM.'))
        if remaining == 0 and self.engine.get()=='GraphHopper':
            self.engine.set('OSRM')
            self.previous_engine='OSRM'
            self.engine_changed()
            self.view.hint.configure(text=tr('Brak kredytów GraphHopper. Kolejne odcinki wyznaczy OSRM.'))

    def configure_key(self):
        key=GraphHopperKey(self.host,bool(self.graphhopper_key)).result
        if key is None:
            return False
        try:
            if key:
                graphhopper_key.save(key)
            else:
                graphhopper_key.forget()
        except OSError:
            if not key:
                messagebox.showwarning('GraphHopper','Windows nie pozwolił usunąć klucza.',parent=self.host)
                return False
            messagebox.showwarning('GraphHopper','Windows nie pozwolił zapisać klucza. Będzie dostępny tylko do zamknięcia programu.',parent=self.host)
        if key!=self.graphhopper_key:
            self.balance=GraphHopperBalance()
            self.balance_display=None
        self.graphhopper_key=key
        if not key:
            if self.engine.get()=='GraphHopper':
                self.engine.set('Auto')
                self.previous_engine='Auto'
            if os.environ.get('GRAPHHOPPER_API_KEY'):
                messagebox.showinfo('GraphHopper','Po ponownym uruchomieniu program odczyta klucz ze zmiennej GRAPHHOPPER_API_KEY, jeśli pozostanie ustawiona.',parent=self.host)
        self.show_balance()
        self.engine_changed()
        return True

    def select_engine(self):
        if self.engine.get()=='GraphHopper' and (not self.graphhopper_key or self.previous_engine=='GraphHopper'):
            if not self.configure_key():
                self.engine.set(self.previous_engine)
                return
        if self.engine.get()=='GraphHopper' and self.balance.read()[0]==0:
            self.engine.set('OSRM')
            self.view.hint.configure(text=tr('Brak kredytów GraphHopper. Po odnowieniu limitu możesz ponownie wybrać ten silnik.'))
            self.previous_engine='OSRM'
            return
        self.show_balance()
        self.previous_engine=self.engine.get()
        self.engine_changed()

    def engine_changed(self):
        choice=self.engine.get()
        auto='Auto · GraphHopper → OSRM' if self.graphhopper_key else 'Auto · OSRM'
        self.provider_label.configure(text=auto if choice=='Auto' else 'Po drogach · '+choice)
        if self.active:
            self.view.hint.configure(text=both(f'Od następnego odcinka po drogach użyję trybu „{choice}”.',f'{choice} applies to the next routed leg.'))

    @property
    def uses_manual_geometry(self):
        return self.draw_mode.get()==MODE_MANUAL

    @property
    def uses_kmz(self):
        return self.draw_mode.get()==MODE_KMZ

    def draw_mode_changed(self):
        selected=self.draw_mode.get()
        if not self.active:
            self.previous_draw_mode=selected
            return
        if selected==self.previous_draw_mode:
            return
        # Keep finished geometry when switching routers. Pending legs retain
        # their original profile and can finish without restarting.
        self.fixed_legs=[self.leg_points(a,b,i,apply_snaps=False)
                         for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:]))]
        self.previous_draw_mode=selected
        self.show_state('Obliczanie trasy…' if self.routing_requested else '')
        hints={
            MODE_ROADS: tr('TRASOWANIE: kolejne punkty po drogach. Gotowy przebieg zostaje zachowany.'),
            MODE_MANUAL: tr('RYSOWANIE RĘCZNE: kolejne punkty łączą się prostymi.'),
            MODE_KMZ: tr('TRASOWANIE PO KMZ: klikaj przy liniach otwartej mapy. Pomarańczowe przerwy wymagają weryfikacji.'),
        }
        self.view.hint.configure(text=hints[selected])

    @property
    def points(self):
        if not self.snaps and not any(self.fixed_legs):
            return combine(self.anchors,self.leg_profiles,self.cache)
        if len(self.anchors)<2:
            return None
        result=[]
        for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:])):
            leg=self.leg_points(a,b,i)
            if not leg:
                return None
            result.extend(leg[1:] if result and result[-1]==leg[0] else leg)
        return result

    def leg_points(self,a,b,index=None,*,apply_snaps=True):
        if index is None:
            index=next((i for i,pair in enumerate(zip(self.anchors,self.anchors[1:])) if pair==(a,b)),None)
        fixed=self.fixed_legs[index] if index is not None else None
        profile=self.leg_profiles[index] if index is not None else self.routing_profile
        points=fixed if fixed is not None else self.cache.get(leg_key(profile,a,b))
        if not points:
            return None
        points=list(points)
        if not apply_snaps:
            return points
        for coord,at_start in ((a,True),(b,False)):
            connection=self.snaps.get(coord)
            if connection is None:
                continue
            p=connection[3]
            pin=tuple(p) if len(p)==3 else (*p,0.0)
            if isinstance(points[-1], (GapEnd,KmzEnd)) or profile==KMZ_PROFILE:
                if connection[0]==-1:
                    if at_start:
                        points[0]=pin
                    else:
                        points[-1]=move_coordinate(points[-1],pin)
                continue
            points=connect_snapped_end(points,pin,at_start)
        return points

    def connections(self):
        return list(dict.fromkeys(self.snaps[a] for a in self.anchors if a in self.snaps and self.snaps[a][0]!=-1))

    def insert_self_junctions(self,points):
        pins={self.snaps[a][3] for a in self.anchors if a in self.snaps and self.snaps[a][0]==-1}
        if not pins:
            return points
        result=[points[0]]
        for a,b in zip(points,points[1:]):
            dx,dy=b[0]-a[0],b[1]-a[1]
            norm=dx*dx+dy*dy
            cuts=[]
            if norm and not isinstance(b,GapEnd):
                for pin in pins:
                    f=((pin[0]-a[0])*dx+(pin[1]-a[1])*dy)/norm
                    if 0<f<1 and max(abs(a[0]+f*dx-pin[0]),abs(a[1]+f*dy-pin[1]))<1e-10:
                        if min(meters(pin,a),meters(pin,b))>.001:
                            cuts.append((f,move_coordinate(b,pin)))
            result.extend(point for _,point in sorted(cuts))
            result.append(b)
        return result

    def snapshot(self):
        return (tuple(self.anchors),
                tuple((a,self.snaps[a]) for a in dict.fromkeys(self.anchors) if a in self.snaps),
                tuple(None if leg is None else tuple(leg) for leg in self.fixed_legs),
                tuple(self.leg_profiles))

    def remember(self):
        self.undo.append(self.snapshot())
        self.undo=self.undo[-50:]
        self.redo.clear()

    def history(self,redo=False):
        source,destination=(self.redo,self.undo) if redo else (self.undo,self.redo)
        if not self.active or not source:
            return
        destination.append(self.snapshot())
        anchors,snaps,fixed,leg_profiles=source.pop()
        self.anchors=list(anchors)
        self.snaps=dict(snaps)
        self.fixed_legs=[None if leg is None else list(leg) for leg in fixed]
        self.leg_profiles=list(leg_profiles)
        self.snap_preview=None
        self.selected=None
        self.request()

    def profile_changed(self):
        if self.active and not self.uses_kmz:
            self.view.hint.configure(text=both(f'Profil „{self.profile.get()}” będzie używany od kolejnego odcinka po drogach.',f'{self.profile.get()} applies to the next routed leg.'))

    def recalculate(self):
        if not self.active or len(self.anchors)<2:
            return
        self.request(recalculate=True)

    def request(self,recalculate=False,append=False):
        if not self.active:
            return
        self.version+=1
        if not append:
            self.cancel_event.set()
        self.manual_recalc_profile=self.routing_profile if recalculate and self.uses_manual_geometry else None
        self.needs_work=bool(self.missing_legs())
        self.routing_requested=self.needs_work
        if self.debounce is not None:
            self.after_cancel(self.debounce)
        self.debounce=self.after(250,self.kick) if self.needs_work else None
        self.show_state('Obliczanie trasy…' if self.routing_requested else '')
        self.view.schedule()

    def missing_legs(self):
        missing={}
        for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:])):
            profile=self.manual_recalc_profile or self.leg_profiles[i]
            key=leg_key(profile,a,b)
            if self.manual_recalc_profile is None and (self.fixed_legs[i] is not None or key in self.cache):
                continue
            before=self.fixed_legs[i-1] if profile==KMZ_PROFILE and i>0 else None
            after=self.fixed_legs[i+1] if profile==KMZ_PROFILE and i+1<len(self.fixed_legs) else None
            missing[key]=(tuple(before[-1]) if before else None,tuple(after[0]) if after else None)
        return missing

    def kick(self):
        self.debounce=None
        if not self.active or self.worker_running or not self.needs_work:
            return
        self.needs_work=False
        missing=self.missing_legs()
        if not missing:
            self.routing_requested=False
            self.show_state()
            return
        session,version=self.session,self.version
        manual_profile=self.manual_recalc_profile
        model=self.model
        excluded=(self.edit_index,self.part_index) if self.edit_index is not None else None
        network=self.kmz_network
        api_key=self.graphhopper_key
        balance=self.balance
        self.cancel_event=threading.Event()
        cancel=self.cancel_event
        self.worker_running=True
        self.show_state('Obliczanie trasy…')
        def work():
            found={}
            error=''
            failed_key=None
            kmz=network
            try:
                for key,(before,after) in missing.items():
                    if cancel.is_set():
                        break
                    profile=key[0]
                    if profile==KMZ_PROFILE:
                        if kmz is None:
                            kmz=KmzNetwork(model,key[1],cancel,excluded)
                        found[key]=kmz.route(key[1],key[2],cancel,before=before,after=after)
                    else:
                        found[key]=fetch_leg(key[1],key[2],profile,cancel=cancel,api_key=api_key,balance=balance,
                                             report=lambda name:self.providers.put((session,name)))
            except InterruptedError:
                pass
            except Exception as problem:
                failed_key=key
                error=str(problem)
            self.results.put((session,version,found,failed_key,error,kmz,manual_profile))
        threading.Thread(target=work,name='KMZ-routing',daemon=True).start()

    def poll(self):
        if self.closed:
            return
        self.show_balance()
        try:
            while True:
                session,provider=self.providers.get_nowait()
                if self.active and session==self.session:
                    self.provider_label.configure(text='Trasowanie po drogach · '+provider)
        except queue.Empty:
            pass
        try:
            while True:
                session,version,found,failed_key,error,network,manual_profile=self.results.get_nowait()
                self.worker_running=False
                if self.active and session==self.session:
                    if network is not None:
                        self.kmz_network=network
                    if version==self.version and manual_profile is None:
                        self.cache.update(found)
                    else:
                        # An online result depends only on the two points and profile.
                        # Appending a point invalidates the batch, not its completed legs.
                        for key,points in found.items():
                            if key[0]!=KMZ_PROFILE:
                                self.cache.setdefault(key,points)
                    if version==self.version:
                        if manual_profile is not None and not error:
                            keys=[leg_key(manual_profile,a,b) for a,b in zip(self.anchors,self.anchors[1:])]
                            if all(key in found for key in keys):
                                legs=[list(found[key]) for key in keys]
                                previous=[self.leg_points(a,b,i,apply_snaps=False)
                                          for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:]))]
                                if legs!=previous:
                                    self.remember()
                                    self.fixed_legs=legs
                        self.manual_recalc_profile=None
                        self.routing_requested=False
                        if error and manual_profile is not None:
                            error+=' Zachowano ręczny przebieg trasy.'
                        self.show_state(error)
                    elif (failed_key is not None and failed_key[0]!=KMZ_PROFILE and
                          self.needs_work and self.manual_recalc_profile is None and failed_key in self.missing_legs()):
                        # A request already in flight can fail after a new point is added.
                        # Keep the error visible until the user retries or edits the route.
                        self.needs_work=False
                        self.routing_requested=False
                        self.show_state(error)
                    self.view.schedule()
                if self.needs_work and self.debounce is None:
                    self.kick()
        except queue.Empty:
            pass
        self.poll_id=self.after(100,self.poll)

    def show_state(self,message=''):
        points=self.points
        self.commit_button.configure(state='normal' if points and self.moving is None and not self.routing_requested else 'disabled')
        self.undo_button.configure(state='normal' if self.undo else 'disabled')
        self.redo_button.configure(state='normal' if self.redo else 'disabled')
        self.host.update_history_buttons()
        self.delete_button.configure(state='normal' if self.anchors else 'disabled')
        self.recalculate_button.configure(state='normal' if len(self.anchors)>1 and not self.routing_requested else 'disabled')
        layer=self.new_layer if self.target is None else self.model.layer_names[self.target]
        text=both(f'Warstwa: {layer}\nPunktów sterujących: {len(self.anchors)}',f'Layer: {layer}\nControl points: {len(self.anchors)}')
        if points:
            length=sum(meters(a,b) for a,b in zip(points,points[1:]))
            text+=f' • {length/1000:.2f} km'
            gaps=sum(isinstance(point,GapEnd) for point in points[1:])
            if gaps:
                text+=both(f'\nPołączenia do weryfikacji: {gaps}',f'\nLinks to review: {gaps}')
        if message:
            text+='\n'+message
        elif not self.anchors:
            text+=tr('\nKliknij na mapie początek trasy.')
        elif len(self.anchors)==1:
            text+=tr('\nKliknij kolejny punkt.')
        else:
            text+=(both('\nTryb ręczny. Bez automatycznego trasowania. Silnik uruchamia tylko „Przelicz”.','\nManual. Use Recalculate to route automatically.')
                   if self.uses_manual_geometry else tr('\nPodgląd gotowy. Popraw punkty lub zatwierdź.'))
        self.info.configure(text=text)
        self.view.show_sketch_elevation(points,(self.session,self.version),self.name.get(),self.color)
        if not self.uses_manual_geometry and any(self.fixed_legs):
            self.info.configure(text=text+tr('\nGotowy przebieg jest zachowany. Automat wyznacza dalsze odcinki.'))

    def screen(self,point):
        x,y=project(*point[:2])
        scale=256*2**self.view.zoom
        return ((x-self.view.center[0])*scale+self.view.canvas.winfo_width()/2,
                (y-self.view.center[1])*scale+self.view.canvas.winfo_height()/2)

    def nearest(self,x,y):
        candidates=[(i,(sx-x)**2+(sy-y)**2) for i,p in enumerate(self.anchors) for sx,sy in [self.screen(p)]]
        return min(candidates,key=lambda v:v[1])[0] if candidates and min(v[1] for v in candidates)<=14**2 else None

    def press(self,x,y):
        self.moving=self.nearest(x,y)
        if self.moving is None:
            return False
        self.press_xy=(x,y)
        self.selected=self.moving
        self.version+=1
        self.cancel_event.set()
        self.needs_work=False
        self.routing_requested=False
        if self.debounce is not None:
            self.after_cancel(self.debounce)
            self.debounce=None
        self.before_move=self.snapshot()
        self.view.canvas.focus_set()
        return True

    def motion(self,x,y):
        if self.moving is not None:
            if self.press_xy and abs(x-self.press_xy[0])+abs(y-self.press_xy[1])<4:
                return
            self.press_xy=None
            point,connection=self.snap_at(x,y)
            if point!=self.anchors[self.moving]:
                for leg_index,endpoint in ((self.moving-1,-1),(self.moving,0)):
                    if not 0<=leg_index<len(self.fixed_legs):
                        continue
                    leg=self.fixed_legs[leg_index]
                    if leg is None and self.uses_manual_geometry:
                        a,b=self.anchors[leg_index:leg_index+2]
                        leg=self.leg_points(a,b,leg_index,apply_snaps=False) or [(*a,0),(*b,0)]
                        self.fixed_legs[leg_index]=leg
                    if leg is not None:
                        old=leg[endpoint]
                        updated=(*point,old[2]) if len(old)==3 else point
                        leg[endpoint]=move_coordinate(old,updated)
                self.anchors[self.moving]=point
            if connection is not None:
                self.snaps[point]=connection
            self.commit_button.configure(state='disabled')
            self.view.draw_editor()

    def release(self,x,y):
        if self.moving is None:
            return
        if (self.press_xy and self.edit_index is None and self.snap_enabled.get()
                and self.moving<len(self.anchors)-1 and len(self.anchors)>=3):
            sx,sy=self.screen(self.anchors[self.moving])
            self.moving=None
            self.click(sx,sy)
            return
        if self.snapshot()!=self.before_move:
            self.undo.append(self.before_move)
            self.redo.clear()
        self.moving=None
        self.request()

    def click(self,x,y,insert=False):
        if len(self.anchors)>=200:
            self.show_state('Limit 200 punktów sterujących. Zatwierdź ten odcinek i rozpocznij kolejny.')
            return
        if insert:
            self.insert_point(x,y)
            return
        point,connection=self.snap_at(x,y)
        if self.anchors and meters(point,self.anchors[-1])<1:
            return
        self.remember()
        if self.anchors:
            leg=None
            if self.uses_manual_geometry:
                previous=None
                if len(self.anchors)>1:
                    a,b=self.anchors[-2:]
                    previous=self.leg_points(a,b,len(self.anchors)-2)
                start=tuple(previous[-1]) if previous else (*self.anchors[-1],0)
                leg=[start,(*point,0)]
            self.fixed_legs.append(leg)
            self.leg_profiles.append(self.routing_profile)
        if connection is not None:
            self.snaps[point]=connection
        self.anchors.append(point)
        self.selected=len(self.anchors)-1
        self.request(append=True)

    def snap_toggled(self):
        self.snap_preview=None
        self.view.draw_editor()

    def sketch_hit(self,x,y):
        if not self.snap_enabled.get() or len(self.anchors)<3:
            return None
        key=(self.session,self.version,self.moving,len(self.cache),self.routing_requested)
        if key!=self.self_index_key:
            legs=[]
            for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:])):
                if self.moving in (i,i+1):
                    continue
                points=self.leg_points(a,b,i)
                if points:
                    for part in split_route(points)[0]:
                        legs.append((i,part))
            self.self_index=SnapIndex.sketch(legs)
            self.self_index_key=key
        hit=self.self_index.find(self.view,x,y)
        if hit is None:
            return None
        if self.moving is None:
            neighbors=[self.anchors[-1]]
        else:
            neighbors=[self.anchors[i] for i in (self.moving-1,self.moving+1) if 0<=i<len(self.anchors)]
        if any(meters(hit[3],neighbor)<1 for neighbor in neighbors):
            return None
        return hit

    def preview_sketch(self,x,y):
        canvas=self.view.canvas
        canvas.delete('sketch-target')
        if self.moving is not None or self.edit_index is not None:
            return
        hit=self.sketch_hit(x,y)
        if hit:
            sx,sy=self.screen(hit[3])
            canvas.create_oval(sx-13,sy-13,sx+13,sy+13,outline='#e000b6',width=3,
                               tags=('sketch-target','route-sketch','map-content'))

    def snap_at(self,x,y):
        own=self.sketch_hit(x,y)
        hit=self.snap_index.find(self.view,x,y) if self.snap_enabled.get() and not self.uses_kmz else None
        if own:
            def distance(match):
                sx,sy=self.screen(match[3])
                return (sx-x)**2+(sy-y)**2
            if hit is None or distance(own)<=distance(hit)+1:
                existing=self.snaps.get(anchor(own[3]))
                if existing and existing[0]!=-1:
                    self.snap_preview=existing
                    return anchor(existing[3]),existing
                self.snap_preview=own
                self.view.hint.configure(text=tr('Magnes · połączenie z wcześniejszym fragmentem tej samej linii.'))
                return anchor(own[3]),own
        if self.uses_kmz:
            self.snap_preview=None
            return anchor(self.view.lonlat(x,y)),None
        self.snap_preview=hit
        if hit is not None:
            name=self.model.marks[hit[0]].findtext('{http://www.opengis.net/kml/2.2}name','Trasa')
            self.view.hint.configure(text=tr('MAGNES: wspólny punkt z linią „')+name+tr('”. Zatwierdź trasę, aby zapisać połączenie.'))
            return anchor(hit[3]),hit
        self.view.hint.configure(text=tr('Przeciągnij punkt w pobliże innej linii, aby połączyć je magnesem. Shift+klik w trasę wstawia punkt.'))
        return anchor(self.view.lonlat(x,y)),None

    def insert_point(self,x,y):
        best=None
        for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:])):
            points=self.leg_points(a,b,i)
            if not points:
                continue
            for j,(p,q) in enumerate(zip(points,points[1:])):
                if isinstance(q,GapEnd):
                    continue
                ax,ay=self.screen(p); bx,by=self.screen(q)
                dx,dy=bx-ax,by-ay
                f=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/max(1e-12,dx*dx+dy*dy)))
                distance=(x-ax-f*dx)**2+(y-ay-f*dy)**2
                if best is None or distance<best[0]:
                    best=(distance,i,j,f,points)
        if best is None or best[0]>20**2:
            self.show_state('Aby wstawić punkt, użyj Shift+klik blisko gotowej trasy.')
            return
        _,i,j,f,points=best
        p,q=points[j:j+2]
        point=(p if f<=1e-12 else q if f>=1-1e-12 else
               move_coordinate(q,tuple(a+(b-a)*f for a,b in zip(p,q))))
        new_anchor=anchor(point)
        a,b=self.anchors[i:i+2]
        if min(meters(new_anchor,a),meters(new_anchor,b))<1:
            return
        self.remember()
        profile=self.leg_profiles[i]
        left=points[:j+1] if points[j]==point else points[:j+1]+[point]
        right=points[j+1:] if points[j+1]==point else [point]+points[j+1:]
        if self.uses_manual_geometry or self.fixed_legs[i] is not None:
            self.fixed_legs[i:i+1]=[left,right]
        else:
            self.cache[leg_key(profile,a,new_anchor)]=left
            self.cache[leg_key(profile,new_anchor,b)]=right
            self.fixed_legs[i:i+1]=[None,None]
        self.leg_profiles[i:i+1]=[profile,profile]
        self.anchors.insert(i+1,new_anchor)
        self.selected=i+1
        self.request()

    def backspace(self,event=None):
        if not self.active:return
        widget=getattr(event,'widget',None)
        if widget is not None:
            kind=widget.winfo_class()
            if kind in ('Entry','TEntry','Text','Spinbox','TSpinbox'):return
            if kind in ('Combobox','TCombobox') and str(widget.cget('state'))!='readonly':return
        if self.moving is None:self.delete_point()
        return 'break'

    def delete_point(self,index=None):
        if not self.active or not self.anchors:
            return
        index=self.selected if index is None else index
        if index is None or not 0<=index<len(self.anchors):
            index=len(self.anchors)-1
        self.remember()
        if 0<index<len(self.anchors)-1:
            merged=None
            left_profile,right_profile=self.leg_profiles[index-1:index+1]
            keep_geometry=self.uses_manual_geometry or any(self.fixed_legs[index-1:index+1])
            if keep_geometry or left_profile!=right_profile:
                a,b,c=self.anchors[index-1:index+2]
                left=self.leg_points(a,b,index-1)
                right=self.leg_points(b,c,index)
                if left_profile!=right_profile and left and right:
                    merged=left+(right[1:] if left[-1]==right[0] else right)
                elif keep_geometry:
                    merged=merge_without_anchor(left or [(*a,0),(*b,0)],right or [(*b,0),(*c,0)])
            self.fixed_legs[index-1:index+1]=[merged]
            self.leg_profiles[index-1:index+1]=[left_profile]
        elif self.fixed_legs:
            edge=0 if index==0 else -1
            self.fixed_legs.pop(edge)
            self.leg_profiles.pop(edge)
        self.anchors.pop(index)
        self.selected=None
        self.request()

    def delete_at(self,x,y):
        index=self.nearest(x,y)
        if index is not None:
            self.delete_point(index)

    def draw(self):
        canvas=self.view.canvas
        canvas.delete('route-sketch')
        scale=256*2**self.view.zoom
        width,height=canvas.winfo_width(),canvas.winfo_height()
        left=self.view.center[0]*scale-width/2
        top=self.view.center[1]*scale-height/2
        old=getattr(self,'_sketch_lines',{})
        self._sketch_lines={}
        for i,(a,b) in enumerate(zip(self.anchors,self.anchors[1:])):
            points=self.leg_points(a,b,i)
            ready=bool(points)
            points=points or (a,b)
            sections,gaps=split_route(points)
            styled=split_by_appearance(sections) if self.edit_index is None else ((None,section) for section in sections)
            runs=[]
            for appearance,section in styled:
                color=self.color if ready else '#7a7a7a'
                if appearance:
                    kml=appearance[1]
                    color='#'+kml[6:8]+kml[4:6]+kml[2:4]
                runs.append((section,color,() if ready else (5,5)))
            runs.extend((gap,REVIEW_PREVIEW,(5,5)) for gap in gaps)
            for section,color,dash in runs:
                if len(section)<2:continue
                key=tuple(section) if len(section)>32 else None
                cached=old.get(key) if key else None
                if cached is None:
                    projected=[project(*p[:2]) for p in section]
                    if key:
                        xs,ys=zip(*projected)
                        cached=(projected,min(xs),min(ys),max(xs),max(ys))
                if key:
                    self._sketch_lines[key]=cached
                    projected,x0,y0,x1,y1=cached
                    if x1*scale<left-128 or y1*scale<top-128 or x0*scale>left+width+128 or y0*scale>top+height+128:
                        continue
                values=[]
                for n,(px,py) in enumerate(projected):
                    x,y=px*scale-left,py*scale-top
                    if not values or n==len(section)-1 or abs(x-values[-2])+abs(y-values[-1])>.7:
                        values.extend((x,y))
                tags=('map-content','route-sketch')
                canvas.create_line(*values,fill='#ffe600' if self.edit_index is not None else 'white',width=max(6,self.width+4),tags=tags)
                canvas.create_line(*values,fill=color,width=max(3,self.width),dash=dash,tags=tags)
        for i,p in enumerate(self.anchors):
            x,y=self.screen(p)
            fill='#ffe600' if i==self.selected else ('#c9efbe' if i==0 else 'white')
            canvas.create_oval(x-9,y-9,x+9,y+9,fill=fill,outline='#243c54',width=2,tags=('map-content','route-sketch'))
            canvas.create_text(x,y,text=str(i+1),font=('Segoe UI',8,'bold'),tags=('map-content','route-sketch'))
        if self.snap_preview is not None:
            x,y=self.screen(self.snap_preview[3])
            canvas.create_oval(x-15,y-15,x+15,y+15,outline='#e000b6',width=3,tags=('map-content','route-sketch'))
            canvas.create_line(x-21,y,x+21,y,fill='#e000b6',width=1,tags=('map-content','route-sketch'))
            canvas.create_line(x,y-21,x,y+21,fill='#e000b6',width=1,tags=('map-content','route-sketch'))
        canvas.tag_raise('legend')

    def cancel(self,confirm=True):
        if not self.active:
            return True
        if confirm and (self.undo or (self.edit_index is None and self.anchors)):
            if not messagebox.askyesno(both('Anulować szkic?','Cancel sketch?'),both('Odrzucić niezapisany szkic trasy?','Discard the unsaved route sketch?'),parent=self.host):
                return False
        self.stop()
        self.host.status.configure(text=tr('Anulowano szkic. Mapa pozostaje bez zmian.'))
        return True

    def stop(self):
        self.active=False
        self._sketch_lines={}
        self.session+=1
        self.kmz_network=None
        self.needs_work=False
        self.routing_requested=False
        self.cancel_event.set()
        if self.debounce is not None:
            self.after_cancel(self.debounce)
            self.debounce=None
        self.moving=None
        self.snap_preview=None
        self.view.route_editor=None
        if self.host.map is None:self.host.street_button.configure(state="disabled")
        self.view.canvas.delete('route-sketch')
        self.view.canvas.configure(cursor='fleur')
        self.view.last_hover=None
        self.view.hint.configure(text=tr('Klik: wybór • puste miejsce: odznacz • przeciągnij: przesuwanie • kółko: zoom'))
        self.host.busy=False
        self.edit_controls.pack_forget()
        self.launch_actions.pack(fill='x')
        self.info.pack_forget()
        self.help.pack_forget()
        self.credit.pack_forget()
        self.layer.configure(state='readonly')
        self.new_button.configure(state='normal')
        self.info.configure(text='')
        if self.edit_index is not None:
            self.draw_mode.set(self.new_route_mode_before_edit)
            self.previous_draw_mode=self.draw_mode.get()
            self.set_route_name(tr('Nowa trasa'))
        self.selected_name_preset=None
        self.sync()
        if self.host.map is not None:
            self.host.refresh()
        else:
            self.host.update_history_buttons()
        self.view.schedule()

    def destroyed(self,event):
        if event.widget is self:
            self.closed=True
            self.cancel_event.set()
            self.after_cancel(self.poll_id)
            if self.debounce is not None:
                self.after_cancel(self.debounce)
