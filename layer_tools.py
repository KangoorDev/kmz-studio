from studio_text import tr, both
"""Undoable layer creation, renaming and recursive deletion."""
import copy
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk,simpledialog,messagebox
from route_tools import K


def cloned(model):
    root=copy.deepcopy(model.root)
    modes={new:model.modes[old] for old,new in zip(model.marks,root.iter(K+'Placemark')) if old in model.modes}
    return root,modes


def paintable(model,row):
    return (row.get('kind')=='line' and row.get('selectable') and
            not model.marks[row['id']].get('id','').startswith(('kmz-editor-warning-arrows-','kmz-direction-')))


def profile_layer_edit(model, additions, updates, paint=False,paint_colors=None):
    """Prepare a single undoable map edit. Only recolor lines on request."""
    from studio_profiles import kml
    if not additions and not updates and not (paint and paint_colors):
        return None
    root,modes=cloned(model)
    doc=root.find(K+'Document')
    folders=[doc,*root.iter(K+'Folder')]
    exact=dict(zip(model.layer_names,folders))
    lookup={name.casefold():folder for name,folder in exact.items()}
    changed=False
    for name,color in {**updates,**additions}.items():
        key=name.casefold()
        folder=exact.get(name,lookup.get(key))
        if folder is None:
            if name not in additions:continue
            folder=ET.SubElement(doc,K+'Folder')
            ET.SubElement(folder,K+'name').text=name
            lookup[key]=folder
            changed=True
        # The anonymous folder style travels with the empty folder, including
        # through renames and undo. Leave any shared styles (with IDs) alone.
        style=next((x for x in folder.findall(K+'Style') if not x.get('id')),None)
        if not color:
            if name in updates and style is not None:
                line=style.find(K+'LineStyle')
                if line is not None and line.find(K+'color') is not None:
                    line.remove(line.find(K+'color'))
                    if not len(line):style.remove(line)
                    if not len(style):folder.remove(style)
                    changed=True
            continue
        if style is None:
            style=ET.Element(K+'Style')
            before=(K+'Region',K+'ExtendedData',K+'Folder',K+'Placemark',K+'NetworkLink')
            folder.insert(next((i for i,x in enumerate(folder) if x.tag in before),len(folder)),style)
        line=style.find(K+'LineStyle')
        if line is None:line=ET.SubElement(style,K+'LineStyle')
        node=line.find(K+'color')
        if node is None:
            node=ET.Element(K+'color')
            line.insert(0,node)
        if (node.text or '').lower()!=kml(color).lower():
            node.text=kml(color)
            changed=True
    if paint:
        marks=list(root.iter(K+'Placemark'))
        palette=updates if paint_colors is None else paint_colors
        for row in model.rows:
            if not paintable(model,row):continue
            color=palette.get(model.layer_names[row['layer']])
            if not color:continue
            mark=marks[row['id']]
            old=(row.get('color') or '').strip()
            value=kml(color)
            if len(old)==8:value=old[:2]+value[2:]
            if value.lower()==old.lower():continue
            style=mark.find(K+'Style')
            if style is None:
                style=ET.Element(K+'Style')
                pos=next((i for i,x in enumerate(mark) if x.tag in
                          (K+'Region',K+'ExtendedData',K+'LineString',K+'MultiGeometry')),len(mark))
                mark.insert(pos,style)
            line=style.find(K+'LineStyle')
            if line is None:line=ET.SubElement(style,K+'LineStyle')
            node=line.find(K+'color')
            if node is None:
                node=ET.Element(K+'color')
                line.insert(0,node)
            node.text=value
            changed=True
    return (root,modes) if changed else None


def add_layer(model,name):
    name=name.strip()
    if not name:raise ValueError(tr('Podaj nazwę warstwy.'))
    if any(model.normalized_label(name)==model.normalized_label(f.findtext(K+'name','')) for f in model.folders[1:]):
        raise ValueError(tr('Warstwa o tej nazwie już istnieje.'))
    root,modes=cloned(model);folder=ET.SubElement(root.find(K+'Document'),K+'Folder');ET.SubElement(folder,K+'name').text=name
    model.commit(root,modes)
    return model.folders.index(folder)


def rename_layer(model,index,name):
    if not 0<index<len(model.folders):raise ValueError(tr('Wybierz warstwę do zmiany nazwy.'))
    name=name.strip()
    if not name:raise ValueError(tr('Podaj nazwę warstwy.'))
    if any(i!=index and model.normalized_label(name)==model.normalized_label(f.findtext(K+'name','')) for i,f in enumerate(model.folders) if i>0):
        raise ValueError(tr('Warstwa o tej nazwie już istnieje.'))
    if model.folders[index].findtext(K+'name','')==name:return False
    root,modes=cloned(model);folder=([root.find(K+'Document')]+list(root.iter(K+'Folder')))[index]
    node=folder.find(K+'name')
    if node is None:node=ET.Element(K+'name');folder.insert(0,node)
    old=model.layer_names[index]
    node.text=name;model.commit(root,modes)
    from studio_profiles import rename_profile
    rename_profile(model,old,model.layer_names[index])
    return True


def delete_layer(model,index):
    if not 0<index<len(model.folders):raise ValueError('Głównego dokumentu nie można usunąć.')
    root,modes=cloned(model);document=root.find(K+'Document');folders=[document]+list(root.iter(K+'Folder'))
    folder=folders[index];marks=set(folder.iter(K+'Placemark'));parents={c:p for p in root.iter() for c in p}
    def append(destination,node):
        if node.tag in (K+'Style',K+'StyleMap',K+'Schema'):
            position=next((i for i,child in enumerate(destination) if child.tag in (K+'Folder',K+'Placemark')),len(destination))
            destination.insert(position,node)
        else:destination.append(node)
    # Styles inside a removed folder may be referenced by surviving objects.
    for node in list(folder.iter()):
        if node.tag in (K+'Style',K+'StyleMap',K+'Schema') and node.get('id'):
            parents[node].remove(node);append(document,node)
    modes={mark:flags for mark,flags in modes.items() if mark not in marks}
    parents[folder].remove(folder);model.commit(root,modes)
    return len(marks)


class DeleteLayerDialog(simpledialog.Dialog):
    def __init__(self,parent,model,index):
        self.model=model;self.index=index;self.source=model.folders[index]
        super().__init__(parent,tr('Usuń warstwę'))
    def body(self,master):
        count=len(list(self.source.iter(K+'Placemark')))
        ttk.Label(master,text=f'Warstwa: {self.model.layer_names[self.index]}\nObiekty w warstwie i podwarstwach: {count}',wraplength=520).pack(anchor='w',pady=8)
        ttk.Label(master,text=tr('Usunąć warstwę razem z jej obiektami i podwarstwami?'),wraplength=520).pack(anchor='w',pady=8)
        ttk.Label(master,text=tr('Operację można cofnąć przyciskiem „Cofnij”.')).pack(anchor='w',pady=8)
    def apply(self):self.result=True


class LayersDialog(tk.Toplevel):
    def __init__(self,host):
        super().__init__(host);self.host=host;self.title(tr('Warstwy bieżącego pliku KMZ'));self.transient(host)
        self.geometry('600x430');self.minsize(440,300)
        body=ttk.Frame(self,padding=12);body.pack(fill='both',expand=True)
        ttk.Label(body,text=tr('Dodawaj, zmieniaj nazwy i usuwaj warstwy. Zmiany zapiszesz razem z mapą.')).pack(anchor='w',pady=(0,8))
        area=ttk.Frame(body);area.pack(fill='both',expand=True)
        self.list=tk.Listbox(area,exportselection=False);self.list.pack(side='left',fill='both',expand=True)
        scroll=ttk.Scrollbar(area,orient='vertical',command=self.list.yview);scroll.pack(side='right',fill='y');self.list.configure(yscrollcommand=scroll.set)
        buttons=ttk.Frame(body);buttons.pack(fill='x',pady=(12,0))
        ttk.Button(buttons,text=tr('Dodaj warstwę…'),command=self.add).pack(side='left')
        self.rename_button=ttk.Button(buttons,text=tr('Edytuj nazwę warstwy…'),command=self.rename)
        self.rename_button.pack(side='left',padx=(6,0))
        self.remove=ttk.Button(buttons,text=tr('Usuń warstwę…'),command=self.delete);self.remove.pack(side='left',padx=6)
        ttk.Button(buttons,text=tr('Zamknij'),command=self.destroy).pack(side='right')
        self.list.bind('<<ListboxSelect>>',lambda e:self.selection())
        self.list.bind('<Button-3>',self.popup)
        self.reload();self.grab_set()
    def popup(self,event):
        index=self.list.nearest(event.y);self.list.selection_clear(0,'end');self.list.selection_set(index);self.selection()
        menu=tk.Menu(self,tearoff=False)
        menu.add_command(label=tr('Dodaj warstwę…'),command=self.add)
        menu.add_command(label=tr('Edytuj nazwę warstwy…'),command=self.rename,state='normal' if index>0 else 'disabled')
        menu.add_command(label=tr('Usuń warstwę…'),command=self.delete,state='normal' if index>0 else 'disabled')
        self._menu=menu
        menu.bind('<Unmap>',lambda e:self.after_idle(self.restore_grab))
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()
        return 'break'
    def restore_grab(self):
        if self.winfo_exists() and self.grab_current() is None:self.grab_set()
    def selection(self):
        selected=self.list.curselection();state='normal' if selected and selected[0]>0 else 'disabled'
        self.remove.configure(state=state);self.rename_button.configure(state=state)
    def reload(self,selected=0):
        self.list.delete(0,'end')
        for name in self.host.map.layer_names:self.list.insert('end',name)
        self.list.selection_set(min(selected,self.list.size()-1));self.selection()
    def changed(self,text,selected=0):
        host=self.host;host.checked.clear();host.layer.current(0);host.query.set('');host.refresh();host.status.configure(text=text+' Zmiany są w pamięci; możesz je cofnąć.');self.reload(selected)
    def add(self):
        name=simpledialog.askstring(tr('Nowa warstwa'),tr('Nazwa nowej warstwy:'),parent=self)
        self.grab_set()
        if name is None:return
        try:index=add_layer(self.host.map,name)
        except ValueError as error:messagebox.showerror(tr('Nowa warstwa'),str(error),parent=self);return
        self.changed('Dodano warstwę „'+name.strip()+'”.',index)
    def delete(self):
        selected=self.list.curselection()
        if not selected or selected[0]==0:return
        index=selected[0];choice=DeleteLayerDialog(self,self.host.map,index).result
        self.grab_set()
        if choice is None:return
        name=self.host.map.layer_names[index]
        try:delete_layer(self.host.map,index)
        except ValueError as error:messagebox.showerror(tr('Usuń warstwę'),str(error),parent=self);return
        self.changed('Usunięto warstwę „'+name+'”.')
    def rename(self):
        selected=self.list.curselection()
        if not selected or selected[0]==0:return
        index=selected[0];old=self.host.map.folders[index].findtext(K+'name','')
        name=simpledialog.askstring(tr('Edytuj nazwę warstwy'),tr('Nowa nazwa warstwy:'),initialvalue=old,parent=self)
        self.grab_set()
        if name is None:return
        try:changed=rename_layer(self.host.map,index,name)
        except ValueError as error:messagebox.showerror(tr('Nazwa warstwy'),str(error),parent=self);return
        if changed:self.changed('Zmieniono nazwę warstwy na „'+name.strip()+'”.',index)


def manage_layers(host):
    if host.document_busy():return
    if host.map is None:host.new_document()
    LayersDialog(host)


class LayerContextPopup(tk.Toplevel):
    """A context menu that can coexist with a Windows combobox popdown."""
    def __init__(self,widget,title,x,y,add,delete,restore,rename=None):
        super().__init__(widget);self.withdraw();self.overrideredirect(True)
        self.transient(widget.winfo_toplevel());self.attributes('-topmost',True)
        self.restore=restore
        frame=ttk.Frame(self,padding=3,relief='solid',borderwidth=1);frame.pack(fill='both',expand=True)
        if title:
            ttk.Label(frame,text=title,padding=(8,4)).pack(fill='x')
            ttk.Separator(frame).pack(fill='x',pady=2)
        self.add_button=ttk.Button(frame,text=tr('Dodaj warstwę…'),command=lambda:self.run(add))
        self.add_button.pack(fill='x')
        self.rename_button=ttk.Button(frame,text=tr('Edytuj nazwę warstwy…'),command=lambda:self.run(rename),state='normal' if title and rename else 'disabled')
        self.rename_button.pack(fill='x')
        self.delete_button=ttk.Button(frame,text=tr('Usuń warstwę…'),command=lambda:self.run(delete),state='normal' if title else 'disabled')
        self.delete_button.pack(fill='x')
        self.bind('<Escape>',lambda e:self.close())
        self.bind('<Button-1>',self.outside,add='+')
        self.update_idletasks()
        x=max(0,min(int(x),self.winfo_screenwidth()-self.winfo_reqwidth()))
        y=max(0,min(int(y),self.winfo_screenheight()-self.winfo_reqheight()))
        self.geometry(f'+{x}+{y}');self.deiconify();self.lift();self.grab_set();self.add_button.focus_set()
    def outside(self,event):
        if not (self.winfo_rootx()<=event.x_root<self.winfo_rootx()+self.winfo_width() and
                self.winfo_rooty()<=event.y_root<self.winfo_rooty()+self.winfo_height()):self.close()
    def close(self):
        self.destroy();self.restore();return 'break'
    def run(self,callback):
        self.destroy();callback()


def layer_context(host,widget,selected,x,y):
    """selected is the hovered native popdown row, not the current filter."""
    if host.document_busy():return 'break'
    popdown=str(widget.tk.call('ttk::combobox::PopdownWindow',str(widget)))
    keep_open=bool(int(widget.tk.call('winfo','ismapped',popdown)))
    widget._layer_context_active=keep_open
    index=selected-1
    if host.map is None or not 0<index<len(host.map.folders):index=None
    running=[False]
    def restore():
        if running[0] or not widget.winfo_exists() or not getattr(widget,'_layer_context_active',False):return
        try:
            # Post refreshes the values after adding/removing a layer, without
            # withdrawing the already-visible dropdown. Restore its native grab.
            widget.tk.call('ttk::combobox::Post',str(widget))
            widget.tk.call('grab','set',popdown)
            widget.tk.call('focus',popdown+'.f.l')
        finally:widget._layer_context_active=False
    def action(callback):
        running[0]=True
        try:callback()
        finally:running[0]=False;restore()
    if keep_open:
        title=host.map.layer_names[index] if index is not None else ''
        widget._layer_menu=LayerContextPopup(widget,title,x,y,
            lambda:action(lambda:add_layer_from_menu(host)),
            lambda:action(lambda:delete_layer_from_menu(host,index)),restore,
            rename=lambda:action(lambda:rename_layer_from_menu(host,index)))
        return 'break'
    menu=tk.Menu(widget,tearoff=False)
    if index is not None:
        menu.add_command(label=host.map.layer_names[index],state='disabled');menu.add_separator()
    menu.add_command(label=tr('Dodaj warstwę…'),command=lambda:action(lambda:add_layer_from_menu(host)))
    menu.add_command(label=tr('Edytuj nazwę warstwy…'),state='normal' if index is not None else 'disabled',command=lambda:action(lambda:rename_layer_from_menu(host,index)))
    menu.add_command(label=tr('Usuń warstwę…'),state='normal' if index is not None else 'disabled',command=lambda:action(lambda:delete_layer_from_menu(host,index)))
    widget._layer_menu=menu
    try:menu.tk_popup(int(x),int(y))
    finally:menu.grab_release()
    return 'break'


def layer_changed(host,text):
    host.checked.clear();host.layer.current(0);host.query.set('');host.refresh()
    host.status.configure(text=text+' Zmiana jest w pamięci i można ją cofnąć.')


def add_layer_from_menu(host):
    if host.document_busy():return
    name=simpledialog.askstring(tr('Nowa warstwa'),tr('Nazwa nowej warstwy:'),parent=host)
    if name is None:return
    try:
        if host.map is None:host.new_document()
        add_layer(host.map,name);layer_changed(host,'Dodano warstwę „'+name.strip()+'”.')
    except ValueError as error:messagebox.showerror(tr('Nowa warstwa'),str(error),parent=host)


def delete_layer_from_menu(host,index):
    if host.document_busy() or host.map is None:return
    model=host.map;root=model.root
    choice=DeleteLayerDialog(host,model,index).result
    if choice is None:return
    if host.map is not model or model.root is not root:return
    try:
        name=model.layer_names[index];delete_layer(model,index);layer_changed(host,'Usunięto warstwę „'+name+'”.')
    except ValueError as error:messagebox.showerror(tr('Usuń warstwę'),str(error),parent=host)


def rename_layer_from_menu(host,index):
    if host.document_busy() or host.map is None:return
    model=host.map;root=model.root
    if not 0<index<len(model.folders):return
    old=model.folders[index].findtext(K+'name','')
    name=simpledialog.askstring(tr('Edytuj nazwę warstwy'),tr('Nowa nazwa warstwy:'),initialvalue=old,parent=host)
    if name is None or host.map is not model or model.root is not root:return
    try:
        if rename_layer(model,index,name):layer_changed(host,'Zmieniono nazwę warstwy na „'+name.strip()+'”.')
    except ValueError as error:messagebox.showerror(tr('Nazwa warstwy'),str(error),parent=host)


def bind_layer_context(host,widget):
    widget.bind('<Button-3>',lambda event:layer_context(host,widget,widget.current(),event.x_root,event.y_root),add='+')
    # ttk's dropdown is a separate Tcl listbox. Bind there to identify the row
    # under the pointer even if a different layer is currently selected.
    popdown=str(widget.tk.call('ttk::combobox::PopdownWindow',str(widget)));listbox=popdown+'.f.l'
    def popup(y,x_root,y_root):
        selected=int(widget.tk.call(listbox,'nearest',int(y)))
        widget.tk.call(listbox,'selection','clear',0,'end');widget.tk.call(listbox,'selection','set',selected)
        layer_context(host,widget,selected,x_root,y_root)
        return 'break'
    command=widget.register(popup)
    widget.tk.call('bind',listbox,'<Button-3>',command+' %y %X %Y; break')
    # A menu (or its action dialog) temporarily takes focus. The default ttk
    # FocusOut handler would close the dropdown; suppress it for this session.
    focus_command=widget.register(lambda:int(getattr(widget,'_layer_context_active',False)))
    widget.tk.call('bind',listbox,'<FocusOut>','if {['+focus_command+']} {break}')
    widget.tk.call('bind',popdown,'<Button>','if {['+focus_command+']} {break}')
    widget._layer_popdown=listbox
