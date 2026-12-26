from studio_text import tr, both
"""Per-document UI state, file tabs and copying between open maps."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog
from transfer import copy_lines


class CopyMapDialog(simpledialog.Dialog):
    def __init__(self,parent,choices,count):
        self.choices=choices;self.count=count
        super().__init__(parent,'Kopiuj zaznaczenie do innej mapy')
    def body(self,master):
        ttk.Label(master,text=f'Liczba wybranych obiektów: {self.count}').pack(anchor='w',pady=(4,8))
        ttk.Label(master,text=tr('Mapa docelowa:')).pack(anchor='w')
        self.choice=ttk.Combobox(master,state='readonly',width=65,values=[label for _,label in self.choices])
        self.choice.current(0);self.choice.pack(fill='x',pady=5)
        ttk.Label(master,text=tr('Kopie zachowają nazwy, kolory, grubość i warstwy.\nŹródłowa mapa pozostanie bez zmian.'),justify='left').pack(anchor='w',pady=5)
        return self.choice
    def apply(self):self.result=self.choices[self.choice.current()][0]


class DocumentTabsMixin:
    def browser_tab_at(self,x,y):
        try:return self.file_tabs.tabs()[self.file_tabs.index(f'@{x},{y}')]
        except (tk.TclError,IndexError):return None

    def browser_tab_press(self,event):
        self._pressed_tab_close=None
        if 'close' in self.file_tabs.identify(event.x,event.y):
            self._pressed_tab_close=self.browser_tab_at(event.x,event.y)
            return 'break'
        key=self.browser_tab_at(event.x,event.y)
        if key:self.file_tabs.select(key)
        return 'break'

    def browser_tab_release(self,event):
        key=getattr(self,'_pressed_tab_close',None);self._pressed_tab_close=None
        if key:
            if 'close' in self.file_tabs.identify(event.x,event.y) and self.browser_tab_at(event.x,event.y)==key:
                self.close_browser_tab(key)
            return 'break'

    def browser_tab_middle(self,event):
        key=self.browser_tab_at(event.x,event.y)
        if key:self.close_browser_tab(key)
        return 'break'

    def close_browser_tab(self,key):
        if self.document_busy() or key not in self.documents:return
        original=self.active_document
        if not self.activate_document(key):return
        self.close_document()
        if original!=key and original in self.documents:self.activate_document(original)

    def document_busy(self):
        return (self.busy or self.route_planner.active or self.group_picker.active or
                bool(self.map_view.point_action) or bool(self.map_view.point_drag) or self.map_view.area_start is not None)

    def ensure_document_tab(self):
        if not self.map:return
        if self.active_document in self.documents:
            self.documents[self.active_document]['model']=self.map
        else:
            frame=ttk.Frame(self.file_tabs)
            self.file_tabs.add(frame,text=self.map.path.name)
            key=str(frame)
            self.documents[key]={'frame':frame,'model':self.map,'state':{}}
            self.active_document=key;self.file_tabs.select(key)

    def document_labels(self):
        counts={}
        for doc in self.documents.values():counts[doc['model'].path.name]=counts.get(doc['model'].path.name,0)+1
        return {key:doc['model'].path.name+(' — '+str(doc['model'].path.parent) if counts[doc['model'].path.name]>1 else '')
                for key,doc in self.documents.items()}

    def update_document_tabs(self):
        self.sync_document_tab_visibility()
        if self.active_document in self.documents:self.documents[self.active_document]['model']=self.map
        labels=self.document_labels()
        for key,doc in self.documents.items():
            dirty=doc['model'].dirty
            caption=labels[key] if len(labels[key])<=24 else labels[key][:23]+'…'
            self.file_tabs.tab(key,text=caption+(' *' if dirty else ''))
        self.update_document_controls()
        if self.busy:self.after(100,self.update_document_controls)

    def sync_document_tab_visibility(self):
        if self.documents:
            if not self.file_tabs.winfo_manager():self.file_tabs.pack(side='left',fill='x',expand=True)
            if not self.document_list_button.winfo_manager():
                self.document_list_button.pack(side='right',padx=(4,0),before=self.new_document_button)
        else:
            self.file_tabs.pack_forget()
            self.document_list_button.pack_forget()
        self.layout_map_toolbar()

    def update_document_controls(self):
        selected=set(self.checked) if self.checked else self.operation_ids()
        eligible=self.map.selectable_ids if self.map else set()
        can_copy=(len(self.documents)>1 and selected and selected<=eligible and not self.document_busy())
        self.copy_document_button.configure(state='normal' if can_copy else 'disabled')
        self.close_document_button.configure(state='normal' if self.documents and not self.document_busy() else 'disabled')

    def capture_document_state(self):
        if self.active_document not in self.documents or not self.map:return
        p=self.route_planner
        self.documents[self.active_document]['model']=self.map
        self.documents[self.active_document]['state']=dict(
            checked=set(self.checked),preview=getattr(self,'preview_row',None),active=set(getattr(self,'active_rows',())),
            arrow=getattr(self,'selected_arrow',None),layer=self.layer.get(),query=self.query.get(),target=self.target.get(),use_layer_color=self.use_layer_color.get(),
            custom_color=self.custom_color,color_text=self.color_label['text'],center=self.map_view.center,zoom=self.map_view.zoom,
            table_y=self.table.yview()[0],table_x=self.table.xview()[0],
            entries={name:getattr(self,name).get() for name in ('gap','width_entry','arrow_spacing','arrow_size','stair_spacing','stair_amplitude')},
            arrow_variant=self.arrow_variant.current(),arrow_reverse=self.arrow_reverse.get(),show_directions=self.map_view.show_directions.get(),
            planner_layer=p.layer.get(),profile=p.profile.get(),draw_mode=p.draw_mode.get(),
            name=p.name.get(),name_preset=p.selected_name_preset,snap=p.snap_enabled.get())

    def activate_document(self,key,capture=True):
        if key not in self.documents:return False
        if key==self.active_document:return True
        if self.document_busy():
            if self.active_document in self.documents:self.file_tabs.select(self.active_document)
            self.status.configure(text=tr('Zakończ lub anuluj bieżącą edycję przed zmianą karty.'))
            return False
        if capture:self.capture_document_state()
        self._switching_documents=True
        self.map_view.preserve_document_view=True
        try:
            doc=self.documents[key];state=doc['state']
            self.active_document=key;self.map=doc['model'];self.file_tabs.select(key)
            from studio_profiles import attach
            attach(self,self.map)
            self.title('KMZ Studio v148  ·  '+tr('Profil')+' — '+self.map.profile_name)
            self.map_view.show_directions.set(state.get('show_directions',True))
            self.checked=set(state.get('checked',()));self.selected_arrow=None
            self.preview_row=None;self.active_rows=set()
            self.reset_color();self.custom_color=state.get('custom_color')
            if 'color_text' in state:self.color_label.configure(text=state['color_text'])
            self.layer.configure(values=[tr('Wszystkie warstwy')]+self.map.layer_names)
            self.layer.set(state.get('layer',tr('Wszystkie warstwy')))
            if self.layer.current()<0:self.layer.current(0)
            self.target.configure(values=[tr('Wybierz warstwę…')]+self.map.layer_names)
            self.target.set(state.get('target',tr('Wybierz warstwę…')))
            self.use_layer_color.set(state.get('use_layer_color',True))
            if self.target.current()<0:self.target.current(0)
            self.query.set(state.get('query',''))
            self.refresh()
            for name,value in {**self.marking_entries(),**state.get('entries',{})}.items():
                entry=getattr(self,name);entry.delete(0,'end');entry.insert(0,value)
            self.arrow_variant.current(state.get('arrow_variant',0));self.arrow_reverse.set(state.get('arrow_reverse',False))
            p=self.route_planner
            if state.get('planner_layer') in p.layer['values']:p.layer.set(state['planner_layer'])
            else:p.layer.current(0)
            if 'profile' in state:p.profile.set(state['profile'])
            p.draw_mode.set(state.get('draw_mode',0))
            p.previous_draw_mode=p.draw_mode.get()
            p.set_route_name(state.get('name',tr('Nowa trasa')));p.selected_name_preset=state.get('name_preset')
            p.sync_name_options(force=True)
            p.snap_enabled.set(state.get('snap',True))
            self.preview_row=state.get('preview');self.active_rows=set(state.get('active',()))
            self.selected_arrow=state.get('arrow')
            self.update_count()
            if 'center' in state:
                self.map_view.center=state['center'];self.map_view.zoom=state['zoom'];self.map_view.schedule()
            else:self.map_view.fit_all()
            self.table.yview_moveto(state.get('table_y',0));self.table.xview_moveto(state.get('table_x',0))
            self.filename.configure(text=self.map.path.name+(' — niezapisane zmiany' if self.map.dirty else ''))
        finally:
            self._switching_documents=False
            self.map_view.preserve_document_view=False
        return True

    def document_tab_changed(self,event=None):
        if self._switching_documents:return
        selected=self.file_tabs.select()
        if selected and selected!=self.active_document:self.activate_document(selected)

    def build_document_menu(self):
        self.document_menu.delete(0,'end')
        for key,label in self.document_labels().items():
            self.document_menu.add_command(label=('✓ ' if key==self.active_document else '')+label,
                                           command=lambda k=key:self.activate_document(k))

    def add_document(self,model):
        self.capture_document_state()
        frame=ttk.Frame(self.file_tabs);self.file_tabs.add(frame,text=model.path.name)
        key=str(frame);self.documents[key]={'frame':frame,'model':model,'state':{}}
        self.activate_document(key,capture=False)
        return key

    def available_document_path(self,stem,number=1):
        open_paths={doc['model'].path for doc in self.documents.values()}
        while True:
            name=stem+('' if number==1 else f' {number}')+'.kmz'
            path=Path(name).resolve()
            if not path.exists() and path not in open_paths:
                return path,number
            number+=1

    def new_document(self,*,profile_name=None):
        if self.document_busy():return
        from studio_profiles import map_plan
        from layer_tools import profile_layer_edit
        name=profile_name if profile_name is not None else self.preferences['default']
        # Only an explicit Apply profile request supplies a template.
        layers={} if profile_name is None else map_plan(None,self.preferences['profiles'][name],all_layers=True)[0]
        path,number=self.available_document_path(both('Nowa mapa','New map'),getattr(self,'_new_document_counter',0)+1)
        model=self.map_class.empty(path)
        model.new_document=True
        model.profile_name=name
        if layers:
            # The template is the baseline. A fresh tab has no edit to undo.
            change=profile_layer_edit(model,layers,{})
            if change:
                model.root,model.modes=change
                model.reindex()
                model.saved_digest=model.digest()
        self._new_document_counter=number
        self.add_document(model)
        if profile_name is None:
            self.status.configure(text=both('Nowa, pusta mapa. Warstwy możesz dodać w menu Warstwy lub zastosować profil.',
                                            'New blank map. Add layers in Layers or apply a profile.'))
            return
        count=len(layers)
        self.status.configure(text=both(f'Nowa mapa z profilu „{name}”. Liczba warstw profilu: {count}.',
                                        f'New map from “{name}”. Profile layers: {count}.'))

    def open_documents(self):
        if self.document_busy():return
        paths=filedialog.askopenfilenames(title=tr('Otwórz plik KMZ'),filetypes=[('Mapy KMZ','*.kmz')])
        self.open_document_paths(paths)

    def open_document_paths(self,paths):
        if self.document_busy():return
        errors=[]
        for path in paths:
            if Path(path).suffix.lower()!='.kmz':
                errors.append(Path(path).name+': wybierz plik KMZ.');continue
            same=next((key for key,doc in self.documents.items() if doc['model'].path==Path(path).resolve()),None)
            if same:
                self.activate_document(same);continue
            try:self.add_document(self.map_class(path))
            except Exception as error:errors.append(Path(path).name+': '+str(error))
        if errors:messagebox.showerror(tr('Nie udało się otworzyć części plików'),'\n'.join(errors),parent=self)

    def open_startup_paths(self,paths,last_size=None):
        # Explorer launches the editor before its window and pane
        # layout have settled. Fitting against the initial 1px canvas zoomed
        # out to a continent. Wait for a mapped, stable viewport first.
        paths=tuple(paths)
        canvas=self.map_view.canvas
        size=(self.winfo_width(),self.winfo_height(),canvas.winfo_width(),canvas.winfo_height())
        ready=(not getattr(self,'resize_job',None) and canvas.winfo_ismapped() and size[2]>1 and size[3]>1
               and getattr(self,'_profile_space_initialized',False))
        if not ready or size!=last_size:
            self.after(60,lambda:self.open_startup_paths(paths,size if ready else None))
            return
        self.open_document_paths(paths)

    def close_document(self):
        if self.document_busy() or self.active_document not in self.documents:return
        key=self.active_document
        if not self.maybe_save():return
        keys=list(self.documents);at=keys.index(key)
        self._switching_documents=True
        doc=self.documents.pop(key);self.file_tabs.forget(key);doc['frame'].destroy()
        self.sync_document_tab_visibility()
        self.active_document=None;self._switching_documents=False
        if self.documents:
            self.activate_document(list(self.documents)[min(at,len(self.documents)-1)],capture=False)
        else:
            self.title('KMZ Studio v148')
            self.map=None;self.checked.clear();self.preview_row=None;self.active_rows=set();self.selected_arrow=None
            self.table.delete(*self.table.get_children());self.visible=[];self.visible_ids.clear()
            self.layer.configure(values=[tr('Wszystkie warstwy')]);self.layer.current(0)
            self.target.configure(values=[tr('Wybierz warstwę…')]);self.target.current(0)
            self.query.set('');self.reset_color();self.filename.configure(text=tr('Nie wybrano pliku'))
            self.map_view.set_data(self.map_class.empty(),[],set());self.map_view.elevation_panel.hide()
            self.route_planner.sync()
            for name in ('save_button','export_gpx_button','undo_button','redo_button','copy_document_button','close_document_button','select_color_button',
                         'dash_button','solid_button','style_button','layer_button','arrow_button','remove_arrow_button','width_button',
                         'group_button','join_button','stair_button','restore_stair_button','continuity_button','loop_button','street_button'):
                getattr(self,name).configure(state='disabled')
            self.count.configure(text=tr('Zaznaczono: 0'));self.status.configure(text=tr('Otwórz mapę KMZ.'))

    def copy_to_document(self,key=None):
        if self.document_busy() or self.map is None:return
        selected=set(self.checked) if self.checked else self.operation_ids()
        choices=[(k,label) for k,label in self.document_labels().items() if k!=self.active_document]
        if not choices or not selected:return
        if key is None:key=CopyMapDialog(self,choices,len(selected)).result
        if key is None:return
        if key==self.active_document or key not in self.documents:return
        try:
            target=self.documents[key]['model']
            copied=copy_lines(self.map,target,selected)
            self.checked.clear();self.preview_row=None;self.active_rows=set();self.selected_arrow=None
            self.update_count();self.capture_document_state()
            self.documents[key]['state'].update(layer=tr('Wszystkie warstwy'),query='',checked=set(),preview=None,active=copied,arrow=None)
            self.activate_document(key,capture=False)
            self.active_rows=copied;self.preview_row=None;self.update_count();self.map_view.fit(copied)
            if copied:self.table.see(str(min(copied)))
            self.status.configure(text=f'Skopiowano obiekty do „{target.path.name}” ({len(copied)}). Zmianę możesz cofnąć w tej karcie.')
        except Exception as error:messagebox.showerror(tr('Nie udało się skopiować zaznaczenia'),str(error),parent=self)

    def route_clipboard_text_field(self,event):
        widget=getattr(event,'widget',None) if event is not None else self.focus_get()
        return widget is not None and widget.winfo_class() in ('Entry','TEntry','Text','TCombobox','Spinbox','TSpinbox')

    def copy_routes_shortcut(self,event=None):
        if self.route_clipboard_text_field(event):
            self._route_clipboard=None
            return
        if self.document_busy() or self.map is None:return 'break'
        selected=set(self.checked) if self.checked else self.operation_ids()
        eligible={r['id'] for r in self.map.rows if r['selectable']}
        if not selected or not selected<=eligible:
            self.status.configure(text=tr('Zaznacz odcinki lub ikony, aby je skopiować.'))
            return 'break'
        try:
            # A sparse snapshot preserves what was copied even after editing,
            # undoing or closing the source document.
            snapshot=self.map_class.empty('Schowek.kmz')
            copied=copy_lines(self.map,snapshot,selected)
            snapshot.undo_stack.clear();snapshot.redo_stack.clear()
            self._route_clipboard=(snapshot,copied)
            self.status.configure(text=f'Skopiowano zaznaczenie ({len(copied)}). Przejdź do karty docelowej i naciśnij Ctrl+V.')
        except Exception as error:messagebox.showerror(tr('Nie udało się skopiować zaznaczenia'),str(error),parent=self)
        return 'break'

    def paste_routes_shortcut(self,event=None):
        if self.route_clipboard_text_field(event):return
        if self.document_busy():return 'break'
        if self.map is None:
            self.status.configure(text=tr('Otwórz lub utwórz kartę, do której chcesz wkleić obiekty.'))
            return 'break'
        clipboard=getattr(self,'_route_clipboard',None)
        if not clipboard:
            self.status.configure(text=tr('Najpierw skopiuj zaznaczenie skrótem Ctrl+C.'))
            return 'break'
        try:
            snapshot,selected=clipboard
            copied=copy_lines(snapshot,self.map,selected)
            self.checked.clear();self.selected_arrow=None
            self.layer.current(0);self.query.set('');self.refresh()
            self.active_rows=copied;self.preview_row=None;self.update_count();self.map_view.fit(copied)
            if copied:self.table.see(str(min(copied)))
            self.status.configure(text=f'Wklejono obiekty do „{self.map.path.name}” ({len(copied)}). Ctrl+Z cofa całą operację.')
        except Exception as error:messagebox.showerror(tr('Nie udało się wkleić zaznaczenia'),str(error),parent=self)
        return 'break'
