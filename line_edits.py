from studio_text import tr, both
"""Non-routing geometry operations. Each successful edit commits exactly once."""
import copy
import math
from tkinter import ttk, simpledialog, messagebox
from elevation import route_parts
from gpx_export import track_parts
from route_tools import K, make_line, is_arrow, meters
from map_view import line_style, project

EPS = .01

def length(path):
    return sum(meters(a,b) for a,b in zip(path,path[1:]))

def interpolate(a,b,t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))

def nearest(path, cursor, screen):
    x,y=cursor
    best=(math.inf,0)
    ax,ay=screen(path[0])
    for i,p in enumerate(path[1:]):
        bx,by=screen(p)
        dx,dy=bx-ax,by-ay
        t=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/max(1e-24,dx*dx+dy*dy)))
        best=min(best,(math.hypot(x-ax-t*dx,y-ay-t*dy),i+t))
        ax,ay=bx,by
    return best

def cut(path,pos):
    i=min(int(pos),len(path)-2)
    a,b=path[i:i+2]
    p=interpolate(a,b,pos-i)
    if meters(a,p)<=EPS:return path[:i+1],path[i:]
    if meters(b,p)<=EPS:return path[:i+2],path[i+1:]
    return path[:i+1]+[p],[p]+path[i+1:]

def split(path,start,end=None):
    loop=meters(path[0],path[-1])<=EPS
    if end is None:
        if loop: raise ValueError(tr('Na pętli wybierz „Wydziel fragment” i wskaż dwie granice.'))
        a,b=cut(path,start)
        if min(length(a),length(b))<=EPS:raise ValueError(tr('Wskaż miejsce wewnątrz odcinka.'))
        return [a,b],None
    lo,hi=sorted((start,end))
    a,tail=cut(path,lo)
    head,b=cut(path,hi)
    # Slice the original vertices strictly between the two projections.
    mid=[tail[0]]+[path[i] for i in range(math.floor(lo)+1,math.ceil(hi))
                   if (i!=math.floor(lo)+1 or meters(path[i],tail[0])>EPS)
                   and (i!=math.ceil(hi)-1 or meters(path[i],head[-1])>EPS)]+[head[-1]]
    if length(mid)<=EPS or length(a)+length(b)<=EPS:
        raise ValueError(tr('Wskaż dwie różne granice fragmentu.'))
    if loop:
        return [mid,b+a[1:]],int(start>end)
    parts=[p for p in (a,mid,b) if length(p)>EPS]
    return parts,parts.index(mid)

def chain(paths):
    # Compare only selected ends. Treat tiny coordinate rounding errors as equal.
    pairs={}
    tips=[p for line in paths for p in (line[0],line[-1])]
    for i,a in enumerate(tips):
        for j in range(i):
            b=tips[j]
            if abs(a[1]-b[1])>1e-7 or meters(a,b)>EPS:continue
            if i in pairs or j in pairs:raise ValueError(tr('Rozgałęzienie. Wybierz jeden przebieg bez odnóg.'))
            pairs[i]=j
            pairs[j]=i
    free=[i for i in range(len(tips)) if i not in pairs]
    err=tr('Końce nie tworzą jednego ciągu. Użyj magnesu lub podziel linię w miejscu styku.')
    if len(free) not in (0,2):raise ValueError(err)
    tip=free[0] if free else 0
    used=set()
    out=[]
    while tip is not None and tip//2 not in used:
        used.add(tip//2)
        part=paths[tip//2][::-1 if tip%2 else 1]
        if out and len(part[0])>len(out[-1]):out[-1]=part[0]
        out.extend(part[1:] if out else part)
        tip=pairs.get(tip^1)
    if len(used)!=len(paths):raise ValueError(err)
    if not free:out[-1]=out[0]
    return out

def geometry(model,index):
    mark=model.marks[index]
    lines=list(mark.iter(K+'LineString'))
    if (index not in model.groupable_ids or any(is_arrow(l) for l in lines)
        or any(l.get('id') in model.zigzag_sources for l in lines)
        or not all(model.modes[mark]) or model.arrow_warning_id(mark) in model.styles):
        raise ValueError(tr('Wybierz ciągłą linię. Najpierw usuń powiązane groty, przywróć przebieg lub potwierdź rodzaj grupy.'))
    parts=route_parts(model,index)
    if len(parts)!=len(lines):raise ValueError('Niepełna geometria.')
    return [[(*p[:2],z) if z is not None else p for p,z in segment] for segment in track_parts(model,parts)]

def rewrite(model,ids,base,paths,part=0,active=None):
    root=copy.deepcopy(model.root)
    marks=list(root.iter(K+'Placemark'))
    modes={m:model.modes[old] for old,m in zip(model.marks,marks) if old in model.modes}
    parents={c:p for p in root.iter() for c in p}
    mark=marks[base]
    template=list(mark.iter(K+'LineString'))[part]
    parent=parents[mark]
    pos=list(parent).index(mark)
    if len(ids)==1 and len(modes[mark])>1:
        parents[template].remove(template)
        modes[mark]=modes[mark][:part]+modes[mark][part+1:]
        pos+=1
    else:
        for i in ids:
            parents[marks[i]].remove(marks[i])
            modes.pop(marks[i],None)
    items=[]
    for i,path in enumerate(paths):
        new=copy.deepcopy(mark)
        for child in list(new):
            if child.tag in (K+'LineString',K+'MultiGeometry'):new.remove(child)
        for el in new.iter():el.attrib.pop('id',None)
        new.append(make_line(path,template))
        parent.insert(pos+i,new)
        modes[new]=(True,)
        items.append(new)
    model.commit(root,modes)
    return model.marks.index(items[active]) if active is not None else None

class StyleChoice(simpledialog.Dialog):
    def __init__(self,parent,choices):
        self.choices=choices
        super().__init__(parent,tr('Właściwości połączonej linii'))
    def body(self,master):
        ttk.Label(master,text=tr('Wybierz nazwę, warstwę, kolor i grubość dla całej linii')).pack()
        self.box=ttk.Combobox(master,state='readonly',width=68,values=self.choices)
        self.box.pack(pady=8)
        self.box.current(0)
        return self.box
    def apply(self):self.result=self.box.current()

def refresh(app,index=None):
    app.checked.clear()
    app.selected_arrow=None
    app.refresh()
    if index in app.visible_ids:
        app.preview_row=index
        app.update_count()
        app.table.see(str(index))

def merge(app):
    model=app.map
    ids=sorted(app.checked)
    if not model or len(ids)<2:return
    try:
        paths=[]
        styles={}
        for i in ids:
            parts=geometry(model,i)
            if len(parts)!=1:raise ValueError(tr('Zaznacz pojedyncze linie ciągłe.'))
            paths.extend(parts)
            row=model.rows_by_id[i]
            key=(row['name'],model.layer_names[row['layer']],*line_style(model,model.marks[i]))
            styles.setdefault(key,i)
        path=chain(paths)
        choice=0
        if len(styles)>1:
            choice=StyleChoice(app,[f'{n}  ·  {l}  ·  {c}  ·  {w:g} px' for n,l,c,w in styles]).result
        if choice is None:return
        rewrite(model,ids,list(styles.values())[choice],[path])
        refresh(app)
    except ValueError as exc:messagebox.showwarning(tr('Połącz w jedną linię'),str(exc),parent=app)

def screen(view,p):
    x,y=project(*p[:2])
    s=256*2**view.zoom
    return ((x-view.center[0])*s+view.canvas.winfo_width()/2,
            (y-view.center[1])*s+view.canvas.winfo_height()/2)

class Cutter:
    def __init__(self,app):
        self.app=app
        self.view=app.map_view
        self.state=None
    def cancel(self):
        self.state=None
        self.view.canvas.delete('cut-preview')
    def offer(self,menu,x,y):
        self.cancel()
        v=self.view
        i=v.pick(x,y)
        model=self.app.map
        if not model or i not in model.groupable_ids or v.route_editor or v.part_picker or v.point_action:return
        try:parts=geometry(model,i)
        except ValueError as exc:
            menu.add_command(label=tr('Podziel tutaj…'),command=lambda msg=str(exc):messagebox.showinfo(tr('Podział'),msg))
            return
        (dist,t),j=min((nearest(p,(x,y),lambda q:screen(v,q)),j) for j,p in enumerate(parts))
        path=parts[j]
        if dist>15:return
        v.canvas.create_line([screen(v,p) for p in path],fill='#ffac12',width=4,tags='cut-preview')
        def begin(pair):
            if model is not self.app.map:return
            self.state=(model,model.root,i,j,path,t)
            if not pair:self.finish(None)
            else:self.app.status.configure(text=tr('Wskaż drugą granicę na tej linii. Esc anuluje.'))
        menu.add_command(label=tr('Podziel tutaj'),command=lambda:begin(False))
        menu.add_command(label=tr('Wydziel fragment'),command=lambda:begin(True))
        menu.add_separator()
    def event(self,event,click=False):
        if not self.state:return False
        model,root,i,j,path,t=self.state
        if model is not self.app.map or root is not model.root:
            self.cancel()
            return False
        v=self.view
        dist,end=nearest(path,(event.x,event.y),lambda p:screen(v,p))
        if dist>15:
            self.app.status.configure(text=tr('Wskaż tę samą linię. Esc anuluje.'))
            return True
        if click:self.finish(end)
        else:
            v.canvas.delete('cut-preview')
            try:parts,active=split(path,t,end)
            except ValueError:return True
            fragment=parts[active]
            v.canvas.create_line([screen(v,p) for p in fragment],fill='#ffab00',width=5,tags='cut-preview')
            self.app.status.configure(text=f'{length(fragment):.1f} m · Kliknij, aby wydzielić fragment. Esc anuluje.')
        return True
    def finish(self,end):
        model,root,i,j,path,t=self.state
        try:
            paths,active=split(path,t,end)
            index=rewrite(model,[i],i,paths,j,active)
            self.cancel()
            refresh(self.app,index)
        except ValueError as exc:
            self.cancel()
            messagebox.showwarning(tr('Podział'),str(exc),parent=self.app)
