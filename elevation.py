from studio_text import tr, both
"""Elevation profiles, cached EU-DEM sampling and native chart."""
import bisect
import concurrent.futures
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk
import urllib.request
import urllib.parse
import urllib.error
import webbrowser
import xml.etree.ElementTree as ET
from route_tools import K,meters,is_arrow
from ui_theme import BORDER, MUTED, PANEL


def route_parts(model,index,part_index=None,*,complete_dashes=False):
    mark=model.marks[index]
    lines=list(mark.iter(K+'LineString'))
    line_ids={line.get('id') for line in lines} if complete_dashes else None
    recovery={part_id:(key,source) for key,source in model.dash_sources.items()
              if line_ids is None or line_ids.issuperset(source.get('parts',()))
              for part_id in source.get('parts',())}
    seen=set();parts=[]
    for i,line in enumerate(lines):
        if (part_index is not None and i!=part_index) or is_arrow(line):continue
        source=recovery.get(line.get('id'))
        if source:
            key,record=source
            if key in seen:continue
            seen.add(key)
            line=ET.fromstring(record['xml'])
        points=[]
        for token in line.findtext(K+'coordinates','').split():
            try:
                point=tuple(map(float,token.split(',')))
                if len(point) not in (2,3) or not all(math.isfinite(v) for v in point):continue
                if not -180<=point[0]<=180 or not -90<=point[1]<=90:continue
                points.append(point)
            except ValueError:continue
        if len(points)>1:parts.append(points)
    return parts


def build_profile(parts):
    result=[];distance=0;nonzero=False
    for points in parts:
        part=[]
        for i,p in enumerate(points):
            if i:distance+=meters(points[i-1],p)
            z=p[2] if len(p)>2 and math.isfinite(p[2]) and abs(p[2])>.01 else None
            if z is not None and abs(z)>.01:nonzero=True
            part.append({'d':distance,'p':tuple(p),'z':z})
        if len(part)>1:result.append(part)
    # These maps use zero as the placeholder for absent altitude data.
    if not nonzero:
        for part in result:
            for sample in part:sample['z']=None
    return {'parts':result,'total':distance}


def terrain_samples(profile,limit=100):
    candidates=[(i,p) for i,p in enumerate(profile['parts']) if p[-1]['d']>p[0]['d']]
    if len(candidates)>limit//2:
        candidates=sorted(sorted(candidates,key=lambda v:v[1][-1]['d']-v[1][0]['d'],reverse=True)[:limit//2])
    if not candidates:return []
    lengths=[part[-1]['d']-part[0]['d'] for _,part in candidates]
    extra=limit-2*len(candidates);total=sum(lengths)
    counts=[2+int(extra*length/total) for length in lengths]
    for i in range(limit-sum(counts)):counts[i%len(counts)]+=1
    samples=[]
    for (part_id,part),count in zip(candidates,counts):
        distances=[s['d'] for s in part]
        for j in range(count):
            distance=part[0]['d']+(part[-1]['d']-part[0]['d'])*j/(count-1)
            at=min(len(part)-2,max(0,bisect.bisect_right(distances,distance)-1))
            a,b=part[at],part[at+1]
            t=(distance-a['d'])/max(1e-12,b['d']-a['d'])
            p=tuple(a['p'][k]+(b['p'][k]-a['p'][k])*t for k in (0,1))
            samples.append((part_id,distance,p))
    return samples


def profile_key(parts):
    horizontal=[[[0. if value==0 else float(value) for value in point[:2]] for point in part] for part in parts]
    return hashlib.sha256(json.dumps(horizontal,separators=(',',':')).encode('ascii')).hexdigest()


def load_elevation_profiles(data):
    if not isinstance(data,dict):return {}
    return {key:heights for key,heights in data.items()
            if len(key)==64 and all(c in '0123456789abcdef' for c in key)
            and isinstance(heights,list) and 1<=len(heights)<=100
            and any(height is not None for height in heights)
            and all(height is None or type(height) in (int,float) and -12000<=height<=10000 for height in heights)}


def terrain_display(data,heights):
    samples=terrain_samples(data)
    if len(samples)!=len(heights):return None
    parts={}
    for (part_id,distance,point),height in zip(samples,heights):
        parts.setdefault(part_id,[]).append({'d':distance,'p':(*point,height if height is not None else 0),'z':height})
    return {'parts':list(parts.values()),'total':data['total']}


class TerrainClient:
    lock=threading.Lock()
    last_request=0.0

    def __init__(self,cache=None,opener=None):
        base=os.environ.get('LOCALAPPDATA') or str(Path.home()/'.cache')
        self.cache=Path(cache) if cache else Path(base)/'KMZStudio'/'elevation'
        self.endpoint=os.environ.get('KMZ_ELEVATION_URL','https://api.opentopodata.org/v1/eudem25m')
        self.opener=opener or urllib.request.urlopen
        self.session_calls={}

    def fetch(self,samples):
        points=[(round(p[0],7),round(p[1],7)) for _,_,p in samples]
        if not 1<=len(points)<=100:raise ValueError('Profil terenu wymaga od 1 do 100 próbek.')
        key=hashlib.sha256(json.dumps((self.endpoint,points)).encode()).hexdigest()
        file=self.cache/(key+'.json')
        try:
            cached=json.loads(file.read_text(encoding='utf-8'))
            if len(cached)==len(points) and all(z is None or type(z) in (int,float) and math.isfinite(z) and -12000<=z<=10000 for z in cached):return cached
        except (OSError,ValueError,TypeError):pass
        parsed=urllib.parse.urlparse(self.endpoint)
        if parsed.scheme not in ('https','http') or not parsed.netloc:raise ValueError('Nieprawidłowy adres źródła wysokości.')
        # Public server: at most 100 locations, one request/second, 1000/day.
        with self.lock:
            delay=max(0,TerrainClient.last_request+1.05-time.monotonic())
            if delay:time.sleep(delay)
            day=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
            quota_file=self.cache/'quota.json'
            quota={}
            try:quota=json.loads(quota_file.read_text(encoding='utf-8'))
            except (OSError,ValueError):pass
            if not isinstance(quota,dict):quota={}
            stored=quota.get('count',0) if quota.get('day')==day else 0
            count=max(stored if type(stored) is int and stored>=0 else 0,self.session_calls.get(day,0))
            if count>=950:raise ValueError('Osiągnięto dzienny limit pobierania profili. Wysokości z pliku nadal są dostępne.')
            self.session_calls[day]=count+1
            try:
                self.cache.mkdir(parents=True,exist_ok=True)
                quota_file.write_text(json.dumps({'day':day,'count':count+1}),encoding='utf-8')
            except OSError:pass
            TerrainClient.last_request=time.monotonic()
            query=urllib.parse.urlencode({'locations':'|'.join(f'{lat},{lon}' for lon,lat in points),'interpolation':'bilinear'})
            request=urllib.request.Request(self.endpoint+('&' if '?' in self.endpoint else '?')+query,headers={'User-Agent':'KMZ-Studio/146','Accept':'application/json'})
            try:
                with self.opener(request,timeout=12) as response:raw=response.read(2*1024*1024+1)
                if len(raw)>2*1024*1024:raise ValueError('Odpowiedź źródła wysokości jest zbyt duża.')
                data=json.loads(raw)
                if data.get('status')!='OK':raise ValueError('Źródło wysokości nie zwróciło profilu. Spróbuj później.')
                results=data.get('results',[])
                if len(results)!=len(points):raise ValueError('Niepełna odpowiedź źródła wysokości.')
                heights=[]
                for result in results:
                    value=result.get('elevation')
                    if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or not -12000<=value<=10000):raise ValueError('Nieprawidłowe dane wysokości.')
                    heights.append(value)
            except urllib.error.HTTPError as error:
                raise ValueError('Źródło wysokości jest zajęte. Spróbuj później.' if error.code==429 else 'Nie udało się pobrać wysokości terenu.') from None
            except (urllib.error.URLError,TimeoutError,OSError):raise ValueError('Brak połączenia ze źródłem wysokości. Sprawdź internet i spróbuj ponownie.') from None
            except (json.JSONDecodeError,KeyError,TypeError):raise ValueError('Nieprawidłowa odpowiedź źródła wysokości.') from None
        if any(z is not None for z in heights):
            try:file.write_text(json.dumps(heights),encoding='utf-8')
            except OSError:pass
        return heights


class ElevationPanel(ttk.Frame):
    def __init__(self,owner):
        super().__init__(owner,padding=(4,3,4,0))
        self.owner=owner;self.key=None;self.version=0;self.closed=False;self.collapsed=False
        self.data=None;self.display=None;self.color='#0288d1';self.fetching=False
        self.model=None;self.geometry_key=None;self.batch_ids=()
        self.flat=[];self.flat_distances=[]
        self.client=TerrainClient();self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix='KMZ-elevation')
        self.results=queue.Queue()
        header=ttk.Frame(self,height=29);header.pack(fill='x');header.pack_propagate(False)
        self.title=ttk.Label(header,text=tr('Profil wysokości'),style='Section.TLabel')
        self.title.pack(side='left')
        self.toggle_button=ttk.Button(header,text=tr('Zwiń'),width=7,style='Compact.TButton',command=self.toggle);self.toggle_button.pack(side='right')
        self.fetch_button=ttk.Button(header,text=tr('Pobierz teren online'),style='Compact.TButton',command=self.fetch_terrain);self.fetch_button.pack(side='right',padx=5)
        self.body=ttk.Frame(self);self.body.pack(fill='x')
        self.canvas=tk.Canvas(self.body,height=74,background=PANEL,highlightthickness=1,highlightbackground=BORDER)
        self.canvas.pack(fill='x')
        footer=ttk.Frame(self.body,height=26);footer.pack(fill='x');footer.pack_propagate(False)
        self.footer=ttk.Label(footer,text='',wraplength=800,justify='left',style='Small.TLabel');self.footer.pack(fill='x')
        footer.bind('<Configure>',lambda e:self.footer.configure(wraplength=max(100,e.width)))
        self.fetch_button.configure(state='disabled')
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<Motion>',self.hover)
        self.canvas.bind('<Leave>',lambda e:self.clear_hover())
        self.bind('<Destroy>',self.destroyed,add='+')
        self.poll_id=self.after(120,self.poll)

    def show(self,parts,key,name,color='#0288d1',model=None):
        if key==self.key:return
        if not parts:self.hide();return
        self.key=key;self.version+=1
        self.model=model;self.geometry_key=profile_key(parts) if model is not None else None;self.batch_ids=()
        self.owner.set_elevation_cursor(None)
        self.data=build_profile(parts);self.display=self.data;self.color=color
        self.title.configure(text=both('Profil wysokości — ','Elevation profile — ')+name)
        self.update_fetch_button()
        has=any(s['z'] is not None for part in self.data['parts'] for s in part)
        source=both('Wysokości szkicu','Sketch elevations') if key[0]=='sketch' else both('Wysokości zapisane w pliku','Stored elevations')
        self.footer.configure(text=source+both(' · metry; bez łączenia przerw. Online przesyła tylko próbki współrzędnych.',' · metres. Only location samples are sent online.') if has else both('Brak wysokości w pliku. Przycisk online wysyła do Open Topo Data tylko próbki współrzędnych, bez nazwy trasy.','No elevation data. Download sends location samples without the route name to Open Topo Data.'))
        if model is not None and self.geometry_key in model.elevation_profiles:
            self.show_terrain(model.elevation_profiles[self.geometry_key],'Teren zapisany w KMZ')
        self.draw()

    def hide(self):
        if self.key is None:return
        self.key=None;self.version+=1;self.data=None;self.display=None
        self.model=None;self.geometry_key=None;self.batch_ids=()
        self.title.configure(text=tr('Profil wysokości'))
        self.footer.configure(text='')
        self.fetch_button.configure(state='disabled')
        self.owner.set_elevation_cursor(None)
        self.draw()

    def show_many(self,model,indices):
        key=(id(model.root),tuple(sorted(indices)))
        if self.key==key:return
        self.hide()
        self.key=key;self.model=model;self.batch_ids=key[1]
        self.title.configure(text=both(f'Profil wysokości · odcinki: {len(indices)}',f'Elevation profile · {len(indices)} lines'))
        self.footer.configure(text=tr('Pobierz teren dla zaznaczenia. Wybierz jeden odcinek, aby zobaczyć jego wykres.'))
        self.update_fetch_button()

    def update_fetch_button(self):
        self.fetch_button.configure(state='normal' if not self.fetching and (self.data or self.batch_ids) else 'disabled')

    def toggle(self):
        self.collapsed=not self.collapsed
        self.toggle_button.configure(text=tr('Rozwiń') if self.collapsed else tr('Zwiń'))
        if self.collapsed:self.body.pack_forget()
        else:self.body.pack(fill='x')
        self.owner.update_idletasks();self.draw()

    def fetch_terrain(self):
        if self.fetching:return
        jobs={}
        if self.batch_ids:
            for index in self.batch_ids:
                parts=route_parts(self.model,index)
                samples=terrain_samples(build_profile(parts))
                if samples:jobs[profile_key(parts)]=samples
        elif self.data is not None:
            samples=terrain_samples(self.data)
            if samples:jobs[self.geometry_key]=samples
        if not jobs:return
        token=self.version;model=self.model
        self.fetching=True;self.update_fetch_button()
        self.footer.configure(text=tr('Pobieranie profilu terenu… Do Open Topo Data trafiają tylko próbki współrzędnych.'))
        self.pool.submit(self.fetch_profiles,token,model,jobs)

    def fetch_profiles(self,token,model,jobs):
        downloaded={};missing=0;error=None
        for key,samples in jobs.items():
            if self.closed:return
            try:heights=self.client.fetch(samples)
            except Exception as exc:
                error=str(exc)
                break
            if any(height is not None for height in heights):downloaded[key]=heights
            else:missing+=1
        self.results.put((token,model,downloaded,missing,error))

    def show_terrain(self,heights,source):
        display=terrain_display(self.data,heights)
        if display is None:return
        self.display=display
        self.footer.configure(text=source+' · EU-DEM / Copernicus (dane sfinansowane przez UE) przez Open Topo Data · model 25 m, do 100 próbek.')
        self.draw()

    def poll(self):
        if self.closed:return
        while True:
            try:token,model,downloaded,missing,error=self.results.get_nowait()
            except queue.Empty:break
            self.fetching=False;self.update_fetch_button()
            if model is not None and downloaded:
                model.elevation_profiles={**model.elevation_profiles,**downloaded}
                if self.owner.on_elevation_saved:self.owner.on_elevation_saved(model)
            if self.model is not model or self.key is None or (model is None and token!=self.version):continue
            if self.data is not None and self.geometry_key in downloaded:
                source='Pobrano teren. Eksportuj KMZ, aby zachować profil' if model is not None else 'Teren dla szkicu'
                self.show_terrain(downloaded[self.geometry_key],source)
            elif self.batch_ids and downloaded:
                text=f'Pobrane profile: {len(downloaded)}. Eksportuj KMZ, aby je zachować.'
                if missing:text+=f' Bez danych: {missing}.'
                if error:text+=' '+error
                self.footer.configure(text=text)
            elif token==self.version and (error or missing):
                self.footer.configure(text=error or 'Brak danych terenu dla wskazanych miejsc.')
        self.poll_id=self.after(120,self.poll)

    def draw(self):
        c=self.canvas;c.delete('all')
        self.flat=[]
        self.flat_distances=[]
        if self.display is None:return
        values=[s['z'] for part in self.display['parts'] for s in part if s['z'] is not None]
        w,h=c.winfo_width(),c.winfo_height()
        if not values:
            c.create_text(w/2,h/2,text=tr('Brak danych wysokości w tej trasie.\nMożesz pobrać profil terenu przyciskiem powyżej.'),fill='#536679',justify='center')
            return
        low,high=min(values),max(values);margin=max(2,(high-low)*.08)
        self.plot=(55,12,max(56,w-18),max(13,h-28),low-margin,high+margin)
        x0,y0,x1,y1,z0,z1=self.plot;total=max(1,self.display['total'])
        for fraction in (0,.5,1):
            y=y1-fraction*(y1-y0);z=z0+fraction*(z1-z0)
            c.create_line(x0,y,x1,y,fill=BORDER);c.create_text(x0-6,y,text=f'{z:.0f} m',anchor='e',fill=MUTED,font=('Segoe UI',8))
        run_id=0
        for part in self.display['parts']:
            run=[]
            def flush():
                if len(run)>1:
                    step=max(1,len(run)//350)
                    indices={0,len(run)-1}
                    for start in range(0,len(run),step):
                        stop=min(len(run),start+step)
                        indices.add(min(range(start,stop),key=lambda i:run[i][1]))
                        indices.add(max(range(start,stop),key=lambda i:run[i][1]))
                    chosen=[run[i] for i in sorted(indices)]
                    c.create_line(*[v for p in chosen for v in p],fill=self.color,width=2)
                elif run:c.create_oval(run[0][0]-2,run[0][1]-2,run[0][0]+2,run[0][1]+2,fill=self.color,outline='')
                run.clear()
            for sample in part:
                if sample['z'] is None:
                    flush();run_id+=1;continue
                x=x0+sample['d']/total*(x1-x0);y=y1-(sample['z']-z0)/(z1-z0)*(y1-y0)
                run.append((x,y));self.flat.append(dict(sample,run=run_id))
            flush()
            run_id+=1
        self.flat_distances=[s['d'] for s in self.flat]
        c.create_text(x0,y1+15,text='0 m',anchor='w',fill=MUTED,font=('Segoe UI',8))
        c.create_text(x1,y1+15,text=f"{self.display['total']/1000:.2f} km" if total>=1000 else f'{total:.0f} m',anchor='e',fill=MUTED,font=('Segoe UI',8))
        c.create_text((x0+x1)/2,y1+15,text=f'Min {low:.0f} m · max {high:.0f} m',fill=MUTED,font=('Segoe UI',8))

    def hover(self,event):
        if not self.flat or not self.display:return
        x0,y0,x1,y1,z0,z1=self.plot
        if not x0<=event.x<=x1:return self.clear_hover()
        distance=(event.x-x0)/(x1-x0)*self.display['total']
        at=bisect.bisect_left(self.flat_distances,distance)
        sample=min(self.flat[max(0,at-1):min(len(self.flat),at+1)],key=lambda s:abs(s['d']-distance))
        if 0<at<len(self.flat):
            a,b=self.flat[at-1],self.flat[at]
            if a['run']==b['run'] and b['d']>a['d']:
                t=(distance-a['d'])/(b['d']-a['d'])
                z=a['z']+(b['z']-a['z'])*t
                sample={'d':distance,'z':z,'p':(a['p'][0]+(b['p'][0]-a['p'][0])*t,a['p'][1]+(b['p'][1]-a['p'][1])*t,z)}
        self.canvas.delete('hover')
        x=x0+sample['d']/max(1,self.display['total'])*(x1-x0)
        self.canvas.create_line(x,y0,x,y1,fill='#ad3fbc',dash=(3,2),tags='hover')
        self.canvas.create_text(min(x1-80,max(x0+80,x)),y0+9,text=f"{sample['d']:.0f} m · wysokość {sample['z']:.1f} m",fill='#6c2876',tags='hover')
        self.owner.set_elevation_cursor(sample['p'])

    def clear_hover(self):
        self.canvas.delete('hover');self.owner.set_elevation_cursor(None)

    def destroyed(self,event):
        if event.widget is self:
            self.closed=True
            try:self.after_cancel(self.poll_id)
            except tk.TclError:pass
            self.pool.shutdown(wait=False,cancel_futures=True)
