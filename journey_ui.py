from studio_text import tr, both
"""Preview, resolve, simulate and export one ordered ride."""
import math
import time
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from journey import Plan, paths_from, segments, set_pin, node, write_gpx
from line_edits import screen, nearest, length
from map_view import MapView, project
from route_tools import meters
from ui_theme import tooltip

HINT=tr('Sprawdź kolejność odcinków i znajdź przerwy przed zapisem jednej trasy GPX. Oryginalna mapa pozostanie bez zmian.')

def open_ride(host):
    if not host.map or host.document_busy():return
    ids=(host.checked or host.operation_ids()) & host.map.groupable_ids
    cached=getattr(host.map,'prepared',None)
    if cached and cached[0] is host.map.root and messagebox.askyesno('GPX',tr('Wczytać ostatnio przygotowany przebieg?'),parent=host):
        return Ride(host,cached[1],tr('Przygotowany przebieg'),cached[2])
    if ids:
        answer=messagebox.askyesnocancel('GPX',both(f'Wybrane odcinki: {len(ids)}. Użyć tylko ich?\nWybierz Nie, aby użyć całej mapy.',f'Selected lines: {len(ids)}. Use only these?\nChoose No for the whole map.'),parent=host)
        if answer is None:return
        if not answer:ids=set()
    scope=tr('Wybrane odcinki') if ids else tr('Cała mapa')
    paths=segments(list(paths_from(host.map,ids or host.map.groupable_ids)))
    if not paths:return messagebox.showinfo('GPX',tr('Brak odcinków do przejazdu.'),parent=host)
    return Ride(host,paths,scope)

def export_menu(host):
    menu=tk.Menu(host,tearoff=False)
    menu.add_command(label=tr('Eksportuj mapę GPX…'),command=host.save_gpx)
    menu.add_command(label=tr('Przygotuj ciągłą trasę GPX…'),command=lambda:open_ride(host))
    button=host.export_gpx_button
    try:menu.tk_popup(button.winfo_rootx(),button.winfo_rooty()+button.winfo_height())
    finally:menu.grab_release()

class Viewer(MapView):
    def __init__(self,owner):
        self.owner=owner
        super().__init__(owner,lambda i:None,owner.host.map_view.basemap.get(),owner.host.map_view.tile_stores['OpenStreetMap'])
        self.tile_stores.update(owner.host.map_view.tile_stores)
        self.basemap_choice.set(owner.host.map_view.basemap_choice.get())
        self.change_basemap()
        self.elevation_panel.pack_forget()
        for b in self.navigation_buttons.winfo_children()[3:]:b.pack_forget()
        self.canvas.bind('<Button-3>',owner.context)
        self.canvas.bind('<Double-Button-1>',self.press)
        self.canvas.bind('<ButtonRelease-1>',self.tap)
        self.canvas.bind('<Motion>',lambda e:None)
    def tap(self,e):
        if self.drag and not self.dragged:
            self.drag=None
            self.owner.tap(e)
        else:self.release(e)
    def fit_all(self):
        points=[project(*p[:2]) for path in self.owner.paths for p in path]
        if points:
            xs,ys=zip(*points)
            self.features={0:{'bbox':(min(xs),min(ys),max(xs),max(ys))}}
            self.fit([0])
    def draw(self):
        self.pending_draw=None
        if self.closed or self.dragged:return
        self.draw_tiles()
        self.owner.paint()

class Ride(tk.Toplevel):
    def __init__(self,host,paths,scope,mode=0):
        super().__init__(host)
        self.host=host
        self.model=host.map
        self.title('KMZ Studio v148  ·  '+scope+f'  ·  {len(paths)}')
        self.geometry(f'{min(1220,self.winfo_screenwidth()-40)}x{min(820,self.winfo_screenheight()-90)}')
        self.transient(host)
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.original=list(paths)
        self.paths=list(paths)
        self.start=self.end=self.manual=self.proposal=self.playing=None
        self.links=[]
        self.flags={}
        self.choices=[]
        self.problem=0
        self.version=0
        self.reverse=tk.BooleanVar(value=False)
        self.distance=tk.DoubleVar(value=0)
        self.speed=tk.StringVar(value='100×')
        self.tool='pick'
        self.plan=None
        top=ttk.Frame(self,padding=6)
        top.pack(fill='x')
        def btn(box,label,cmd,accent=False):
            b=ttk.Button(box,text=label,command=cmd,style='Accent.TButton' if accent else 'Compact.TButton')
            b.pack(side='left',padx=2)
            return b
        self.mode=ttk.Combobox(top,state='readonly',width=22,values=[tr('Pętla'),tr('Trasa z punktu A do B'),tr('Tam i z powrotem')])
        self.mode.current(mode)
        self.mode.pack(side='left')
        self.mode.bind('<<ComboboxSelected>>',lambda e:self.changed())
        btn(top,tr('Wskaż start'),lambda:self.pick('start'))
        self.finish=btn(top,tr('Wskaż metę'),lambda:self.pick('end'))
        self.rev=ttk.Checkbutton(top,text=tr('Odwróć kierunek'),variable=self.reverse,command=self.changed)
        self.rev.pack(side='left',padx=4)
        btn(top,tr('Następny problem'),self.next_issue)
        btn(top,tr('Resetuj wybór'),self.reset)
        self.info=ttk.Label(self,style='Section.TLabel',padding=(9,4),wraplength=900)
        self.info.pack(fill='x')
        self.options=ttk.Frame(self,padding=4)
        self.options.pack(fill='x')
        bottom=ttk.Frame(self,padding=6)
        bottom.pack(side='bottom',fill='x')
        self.play=btn(bottom,tr('▶ Symuluj przejazd'),self.toggle)
        ttk.Combobox(bottom,width=6,state='readonly',values=['1×','10×','50×','100×','500×'],textvariable=self.speed).pack(side='left')
        self.progress=ttk.Label(bottom,width=22,anchor='center')
        self.progress.pack(side='left')
        self.save=btn(bottom,tr('Zapisz GPX…'),self.export,True)
        self.km=btn(bottom,tr('Dodaj kilometraż…'),self.markers)
        btn(bottom,tr('Zamknij'),self.close)
        self.slider=ttk.Scale(self,from_=0,to=1,variable=self.distance,command=lambda _:self.marker())
        self.slider.pack(side='bottom',fill='x',padx=12)
        self.view=Viewer(self)
        self.bind('<Destroy>',self.cleanup,add='+')
        self.view.pack(fill='both',expand=True)
        self.view.hint.configure(text=tr('Zielony · 1×     Pomarańczowy · 2×     Czerwony · sprawdź     Prawy przycisk · opcje odcinka'))
        self.bind('<Escape>',lambda e:self.reset_tool())
        self.changed()
        self.grab_set()
        self.after(150,self.view.fit_all)
    def cleanup(self,event):
        if event.widget is self:self.host.route_planner.show_balance()
    def close(self):
        self.stop()
        self.destroy()
    def reset_tool(self):
        self.manual=self.proposal=None
        self.tool='pick'
        self.view.canvas.configure(cursor='')
        self.analyze()
    def reset(self):
        self.start=self.end=None
        self.paths=list(self.original)
        self.flags.clear()
        self.changed()
    def pick(self,tool):
        self.stop()
        self.tool=tool
        self.view.canvas.configure(cursor='crosshair')
        self.version+=1
        self.info.configure(text=tr('Kliknij miejsce na trasie. Esc anuluje.'))
    def locate(self,e):
        i,t=min(enumerate(nearest(path,(e.x,e.y),lambda p:screen(self.view,p)) for path in self.paths),key=lambda p:p[1][0])
        return (i,t[1]) if t[0]<16 else (None,None)
    def tap(self,e):
        if self.manual is not None:
            self.manual.append((*self.view.lonlat(e.x,e.y),0.))
            self.paint()
            return
        i,t=self.locate(e)
        if i is None:return
        if self.tool in ('start','end'):
            setattr(self,self.tool,set_pin(self.paths,self.flags,i,t))
            self.changed()
        elif self.plan and self.plan.options:
            matches=[x for x in self.plan.options if x[0]==i]
            if len(matches)==1:self.choose(matches[0])
        else:self.context(e)
    def context(self,e):
        i,_=self.locate(e)
        if i is None:return
        menu=tk.Menu(self,tearoff=False)
        for k,label in ((1,tr('Przejedź jednokrotnie')),(2,tr('Przejedź tam i z powrotem')),(0,tr('Wyklucz z przebiegu')),(None,tr('Automatycznie'))):
            menu.add_command(label=label,command=lambda k=k:self.assign(i,k))
        try:menu.tk_popup(e.x_root,e.y_root)
        finally:menu.grab_release();self.grab_set()
    def assign(self,i,k):
        if k is None:self.flags.pop(i,None)
        else:self.flags[i]=k
        self.changed()
    def choose(self,option):
        self.choices.append(option)
        self.problem=0
        self.analyze()
    def changed(self):
        self.choices.clear()
        self.problem=0
        self.reset_tool()
    def analyze(self):
        self.stop()
        self.version+=1
        self.distance.set(0)
        self.plan=None
        self.marker()
        self.model.prepared=None
        for w in self.options.winfo_children():w.destroy()
        mode=self.mode.current()
        self.finish.configure(state='normal' if mode else 'disabled',text=tr('Wskaż nawrót') if mode==2 else tr('Wskaż metę'))
        self.rev.configure(state='disabled' if mode==2 else 'normal')
        try:
            self.plan=p=Plan(self.paths,mode,self.start,self.end,self.flags,self.choices,self.reverse.get())
            if p.problems:self.issue()
            else:
                self.info.configure(text=f'{p.cum[-1]/1000:.3f} km   ·   '+both(f'Odcinki: {len(p.counts)}   ·   Przejazdy: {len(p.walk)}',f'Sections: {len(p.counts)}   ·   Passes: {len(p.walk)}'))
                self.slider.configure(to=p.cum[-1])
                self.model.prepared=(self.model.root,[p.track],int(p.mode==1))
        except ValueError as exc:self.info.configure(text=str(exc))
        for b in (self.play,self.km,self.slider,self.save):b.configure(state='normal' if self.plan and self.plan.track else 'disabled')
        self.view.schedule()
    def next_issue(self):
        if not self.plan or not self.plan.problems or self.manual is not None or self.proposal is not None:return
        self.version+=1
        self.issue(True)
        self.problem=(self.problem+1)%len(self.plan.problems)
    def action(self,text,cmd):
        ttk.Button(self.options,text=text,style='Compact.TButton',command=cmd).pack(side='left',padx=3)
    def issue(self,focus=False):
        for w in self.options.winfo_children():w.destroy()
        p=self.plan
        msg,a,b=p.problems[self.problem%len(p.problems)]
        self.gap=(a,b)
        self.info.configure(text=f'{self.problem+1}/{len(p.problems)} · '+msg)
        if focus:
            self.view.center=project(*a)
            if b:
                self.view.center=project((a[0]+b[0])/2,(a[1]+b[1])/2)
                self.view.zoom=max(2,min(19,int(math.log2(max(1,60000000/meters(a,b))))))
            else:self.view.zoom=16
            self.view.schedule()
        if p.options:
            values=[f'{i+1}  ·  {"→" if s==1 else "←"}  ·  {length(self.paths[i]):.0f} m' for i,v,s in p.options]
            box=ttk.Combobox(self.options,values=values,state='readonly')
            box.current(0)
            box.pack(side='left')
            self.action(tr('Wybierz odcinek'),lambda:self.choose(p.options[box.current()]))
        if b is not None:
            for k,label in enumerate((tr('Ręcznie'),tr('Po KMZ'),tr('Po drogach'))):
                self.action(label,lambda k=k:self.link(k))
            self.action(tr('Osobne pliki GPX…'),self.separate)
    def separate(self):
        from edytor_kmz import MapFile
        from gpx_export import export_gpx
        from tempfile import mkdtemp
        folder=filedialog.askdirectory(parent=self)
        if not folder:return
        out=Path(mkdtemp(prefix='GPX-',dir=folder))
        for n,component in enumerate(self.plan.components,1):
            paths=[path for i,path in enumerate(self.paths) if node(path[0]) in component and self.flags.get(i)!=0]
            m=MapFile.empty()
            m.import_records([route_record('GPX','',[make_line(path) for path in paths],[True]*len(paths))],0)
            export_gpx(m,out/f'{n}.gpx')
        messagebox.showinfo('GPX',str(out),parent=self)
    def link(self,k):
        a,b=self.gap
        a,b=(*a,0.),(*b,0.)
        if not k:
            self.manual=[a]
            self.info.configure(text=tr('Klikaj punkty łącznika na mapie. Esc anuluje.'))
            for w in self.options.winfo_children():w.destroy()
            self.action(tr('Pokaż łącznik'),lambda:self.confirm(self.manual+[b]))
            self.action(both('Cofnij punkt','Undo point'),lambda:self.undo_link())
            self.action(tr('Anuluj'),self.reset_tool)
            self.paint()
            return
        version=self.version
        from queue import Queue
        q=Queue()
        from route_planner import PROFILES
        rp=self.host.route_planner
        profile=PROFILES[rp.profile.get()]
        if rp.engine.get()!='Auto':profile=rp.engine.get()+':'+profile
        api_key=rp.graphhopper_key
        self.info.configure(text=tr('Wyznaczanie łącznika…'))
        for w in self.options.winfo_children():w.destroy()
        self.action(tr('Anuluj'),self.reset_tool)
        def work():
            try:
                if k==1:
                    from kmz_routing import KmzNetwork
                    cancel=threading.Event()
                    line=KmzNetwork(self.model,a,cancel).route(a,b,cancel,before=a,after=b)
                else:
                    from routing import fetch_leg
                    line=fetch_leg(a,b,profile,api_key=api_key,balance=rp.balance)
                link=[a]
                for pt in line:
                    if meters(link[-1],pt)>.001:link.append(tuple(pt))
                if meters(link[-1],b)>.001:link.append(b)
                else:link[-1]=b
                q.put(link)
            except Exception:q.put(None)
        def poll():
            if version!=self.version:return
            if q.empty():self.after(100,poll);return
            result=q.get()
            rp.show_balance()
            if result:self.confirm(result)
            else:
                self.reset_tool()
                messagebox.showwarning('GPX',tr('Nie znaleziono połączenia. Spróbuj ręcznie.'),parent=self)
        threading.Thread(target=work,daemon=True).start()
        poll()
    def undo_link(self):
        if self.manual and len(self.manual)>1:self.manual.pop();self.paint()
    def confirm(self,line):
        self.manual=None
        self.proposal=line
        self.paint()
        for w in self.options.winfo_children():w.destroy()
        preview=Plan(self.paths+[line],self.mode.current(),self.start,self.end,self.flags,self.choices,self.reverse.get())
        total=f'   ·   {preview.cum[-1]/1000:.3f} km' if preview.track else ''
        self.info.configure(text=both(f'Łącznik · +{length(line):.1f} m',f'Connection · +{length(line):.1f} m')+total)
        def accept():
            self.paths.append(line)
            self.changed()
        self.action(tr('Dodaj łącznik'),accept)
        self.action(tr('Anuluj'),self.reset_tool)
    def paint(self):
        v=self.view
        c=v.canvas
        c.delete('ride')
        p=self.plan
        if not p:return
        def xy(pt):return screen(v,pt)
        dirs=dict(reversed(p.walk))
        for i,path in enumerate(self.paths):
            pts=[xy(q) for q in path]
            count=p.counts.get(i,1)
            color='#a5adb0' if self.flags.get(i)==0 else '#dc2537' if i in p.bad else '#ef8100' if count>1 else '#008756'
            c.create_line(pts,width=4,fill=color,tags=('map-content','ride'))
            if not self.flags.get(i,1):continue
            if dirs.get(i,1)<0:pts.reverse()
            spans=[math.dist(a,b) for a,b in zip(pts,pts[1:])]
            span=sum(spans)
            # Sample by screen distance so even densely recorded tracks show direction.
            slots=max(1,min(16,round(span/160)))
            step=span/slots
            target=step/2
            done=0
            labelled=False
            for a,b,size in zip(pts,pts[1:],spans):
                while size and target<=done+size:
                    ux,uy=(b[0]-a[0])/size,(b[1]-a[1])/size
                    x,y=a[0]+ux*(target-done),a[1]+uy*(target-done)
                    target+=step
                    if not -20<x<c.winfo_width()+20 or not -20<y<c.winfo_height()+20:continue
                    tags=('map-content','ride')
                    if span>24:
                        dx,dy=ux*13,uy*13
                        for stroke,width,shape in (('white',6,(11,13,7)),(color,3,(9,10,5))):
                            c.create_line(x-dx,y-dy,x+dx,y+dy,width=width,fill=stroke,
                                          arrow='both' if count>1 else 'last',arrowshape=shape,tags=tags)
                    if not labelled and (i in p.bad or count>1 and span>24):
                        label=str(i+1) if i in p.bad else '2×'
                        tx,ty=x-uy*18,y+ux*18
                        c.create_text(tx,ty,text=label,fill=color,font=('Segoe UI',10,'bold'),tags=tags)
                        labelled=True
                done+=size
        for msg,a,b in p.problems:
            if b:c.create_line(xy(a),xy(b),fill='#e23843',dash=(4,4),width=3,tags=('map-content','ride'))
            x,y=xy(a)
            c.create_oval(x-6,y-6,x+6,y+6,outline='#df3140',width=3,tags=('map-content','ride'))
        link=self.proposal or self.manual
        if link and len(link)>1:c.create_line([xy(q) for q in link],width=5,fill='#6f40cb',tags=('map-content','ride'))
        for pt,s in [(p.start,'0 km'),(p.end,'↩' if p.mode==2 else both('Meta','Finish'))]:
            if pt and (pt!=p.start or s=='0 km'):
                x,y=xy(pt)
                c.create_text(x,y-18,text=s,font=('Segoe UI',12,'bold'),tags=('map-content','ride'))
        self.marker()
    def marker(self):
        p=self.plan
        c=self.view.canvas
        c.delete('rider')
        if not p or not p.track:
            self.progress.configure(text='—')
            return
        d=self.distance.get()
        q,j=p.at(d)
        x,y=screen(self.view,q)
        a,b=[screen(self.view,v) for v in p.track[j-1:j+1]]
        norm=max(1e-8,math.dist(a,b))
        c.create_oval(x-10,y-10,x+10,y+10,fill='#183d60',outline='white',width=2,tags=('map-content','rider'))
        c.create_line(x,y,x+19*(b[0]-a[0])/norm,y+19*(b[1]-a[1])/norm,fill='#1085df',arrow='last',width=4,tags=('map-content','rider'))
        self.progress.configure(text=f'{d/1000:.2f} / {p.cum[-1]/1000:.2f} km')
    def stop(self):
        if self.playing:self.after_cancel(self.playing)
        self.playing=None
        self.play.configure(text=tr('▶ Symuluj przejazd'))
    def toggle(self):
        if self.playing:return self.stop()
        if self.distance.get()>=self.plan.cum[-1]:self.distance.set(0)
        self.play.configure(text=tr('Ⅱ Pauza'))
        self.clock=time.monotonic()
        self.tick()
    def tick(self):
        now=time.monotonic()
        d=min(self.plan.cum[-1],self.distance.get()+(now-self.clock)*5*int(self.speed.get()[:-1]))
        self.clock=now
        self.distance.set(d)
        self.marker()
        if d>=self.plan.cum[-1]:self.stop()
        else:self.playing=self.after(33,self.tick)
    def export(self):
        name=filedialog.asksaveasfilename(parent=self,defaultextension='.gpx',filetypes=[('GPX','*.gpx')],initialfile=self.model.path.stem+'.gpx')
        if name:
            try:write_gpx(self.plan,name)
            except Exception as exc:messagebox.showerror('GPX',str(exc),parent=self)
    def markers(self):
        from track_directions import add_directions,direction_status
        spacing=simpledialog.askinteger(tr('Kilometraż'),tr('Odstęp (m)'),initialvalue=1000,minvalue=100,maxvalue=10000,parent=self)
        if spacing is None:return
        try:
            ids,total=add_directions(self.model,self.plan.records(),spacing,replace=False,source=self.plan.source())
            self.model.prepared=(self.model.root,[self.plan.track],int(self.plan.mode==1))
            self.host.map_view.show_directions.set(True)
            self.host.checked.clear()
            self.host.refresh()
            direction_status(self.host,ids,total,{})
            self.info.configure(text=both(f'Kilometraż · {total/1000:.3f} km',f'Markers · {total/1000:.3f} km'))
        except ValueError as exc:messagebox.showerror('GPX',str(exc),parent=self)
