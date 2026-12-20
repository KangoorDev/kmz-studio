from studio_text import tr, both
"""Native Tk map preview with local geometry and optional visible OSM tiles."""
import base64
import collections
import concurrent.futures
import datetime
import email.utils
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import time
import tkinter as tk
from tkinter import ttk
import urllib.request
import urllib.error
import webbrowser
from icons import read_icon
from place_search import PlaceSearch
from elevation import ElevationPanel,route_parts
from ui_theme import ACCENT_DARK, BORDER, INK, MAP_BACKGROUND, MUTED, SURFACE

K = '{http://www.opengis.net/kml/2.2}'
MAX_ZOOM = 22
TILE_MAX_ZOOM = 19
TILE_IMAGE_LIMIT = 256
SCALED_TILE_BYTES = 64 * 1024 * 1024


def project(lon, lat):
    lat = max(-85.05112878, min(85.05112878, lat))
    phi = math.radians(lat)
    return (lon+180)/360, (1-math.asinh(math.tan(phi))/math.pi)/2


def segment_intersects_box(a,b,box):
    start,end=0.,1.
    for origin,finish,low,high in zip(a,b,box[:2],box[2:]):
        delta=finish-origin
        if delta==0:
            if not low<=origin<=high:return False
            continue
        lo,hi=sorted(((low-origin)/delta,(high-origin)/delta))
        start,end=max(start,lo),min(end,hi)
        if start>end:return False
    return True


def line_style(model, mark):
    color, width = model.color(mark), 3.0
    ref, seen = mark.findtext(K+'styleUrl',''), set()
    style = None
    while ref.startswith('#') and ref not in seen:
        seen.add(ref)
        style = model.styles.get(ref[1:])
        if style is None:
            break
        if style.tag == K+'Style':
            break
        pair = next((p for p in style.findall(K+'Pair') if p.findtext(K+'key')=='normal'),None)
        ref = '' if pair is None else pair.findtext(K+'styleUrl','')
    if style is not None and style.tag == K+'Style':
        try:
            width = float(style.findtext(K+'LineStyle/'+K+'width','3'))
        except ValueError:
            pass
    try:
        width = float(mark.findtext(K+'Style/'+K+'LineStyle/'+K+'width',str(width)))
    except ValueError:
        pass
    if not math.isfinite(width) or width<=0:
        width = 3
    try:
        if color and len(color)==8:
            int(color,16)
            color = '#'+color[6:8]+color[4:6]+color[2:4]
        else:
            color = '#0288d1'
    except ValueError:
        color = '#0288d1'
    return color, min(100,max(.1,width))


class TileStore:
    """Only fetch currently displayed tiles. HTTP-aware cache, no prefetch."""
    def __init__(self, cache_directory=None, url=None,default_age=7*86400,max_age=None):
        self.url = url or os.environ.get('KMZ_TILE_URL','https://tile.openstreetmap.org/{z}/{x}/{y}.png')
        self.default_age,self.max_age=default_age,max_age
        base = os.environ.get('LOCALAPPDATA') or str(Path.home()/'.cache')
        self.cache = Path(cache_directory) if cache_directory else Path(base)/'KMZStudio'/'tiles'

    def fetch(self, key):
        z,x,y = key
        # Separate caches when changing the provider via environment variable.
        provider = hashlib.sha256(self.url.encode()).hexdigest()[:12]
        folder = self.cache/provider/str(z)/str(x)
        png, meta_path = folder/(str(y)+'.png'), folder/(str(y)+'.json')
        meta, old = {}, None
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            old = png.read_bytes()
            if meta.get('expires',0)>time.time() and old.startswith(b'\x89PNG'):
                return old
        except (OSError,ValueError,TypeError,AttributeError):
            meta,old = {},None
        headers = {'User-Agent':'KMZ-Studio/146 (native local KMZ desktop editor)'}
        if meta.get('etag'):
            headers['If-None-Match'] = meta['etag']
        if meta.get('modified'):
            headers['If-Modified-Since'] = meta['modified']
        request = urllib.request.Request(self.url.format(z=z,x=x,y=y),headers=headers)
        try:
            with urllib.request.urlopen(request,timeout=8) as response:
                data = response.read(2*1024*1024)
                response_headers = response.headers
        except urllib.error.HTTPError as error:
            if error.code != 304 or old is None:
                raise
            data,response_headers = old,error.headers
        if not data.startswith(b'\x89PNG'):
            raise ValueError('Dostawca map nie zwrócił obrazu PNG.')
        control = response_headers.get('Cache-Control','')
        match = re.search(r'max-age=(\d+)',control)
        expires = time.time()+int(match.group(1)) if match else time.time()+self.default_age
        if not match and response_headers.get('Expires'):
            try:
                expires = email.utils.parsedate_to_datetime(response_headers['Expires']).timestamp()
            except (ValueError,TypeError,OverflowError):
                pass
        if self.max_age is not None:
            expires=min(expires,time.time()+self.max_age)
        if 'no-cache' in control:
            expires=time.time()
        if 'no-store' not in control:
            try:
                folder.mkdir(parents=True,exist_ok=True)
                png.write_bytes(data)
                meta_path.write_text(json.dumps({'expires':expires,
                    'etag':response_headers.get('ETag',meta.get('etag','')),
                    'modified':response_headers.get('Last-Modified',meta.get('modified',''))}),encoding='utf-8')
            except OSError:
                pass  # Read-only cache does not prevent previewing the map.
        return data


class MapView(ttk.Frame):
    def __init__(self, parent, on_toggle, basemap=True, tile_store=None):
        super().__init__(parent)
        self.on_toggle = on_toggle
        self.on_arrow_select = None
        self.on_arrow_delete = None
        self.selected_arrow = None
        self.on_rename = None
        self.on_check = None
        self.on_select_area = None
        self.area_start = None
        self.on_add_point = None
        self.on_edit_point = None
        self.on_move_point = None
        self.on_point_drop = None
        self.point_drag = None
        self.point_action = None
        self.elevation_cursor = None
        self.on_profile_open = None
        self.on_elevation_saved = None
        self.route_editor = None
        self.part_picker = None
        self.model = None
        self.features = {}
        self.selected = set()
        self.data_key = None
        self.projected_root = None
        self.projected_features = {}
        self.projected_lines = {}
        self.zoom = 12
        self.center = project(19.02,50.26)
        self.pending_draw = None
        self.closed = False
        self.drag = None
        self.pan_job = None
        self.pan_target = None
        self.pan_preview = False
        self.dragged = False
        self.tile_store = tile_store or TileStore()
        self.tile_stores={'OpenStreetMap':self.tile_store,
                          'CyclOSM':TileStore(cache_directory=getattr(self.tile_store,'cache',None),
                              url='https://a.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png',
                              default_age=3*3600,max_age=72*3600)}
        self.tile_generation=0
        self.tile_futures=set()
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=3,thread_name_prefix='KMZ-map')
        self.icon_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='KMZ-icons')
        self.results = queue.Queue()
        self.pending_tiles = set()
        self.tile_images = collections.OrderedDict()
        self.failed_tiles = {}
        self.icon_images={}
        self.icon_pending=set()
        self.icon_failed=set()
        self.icon_results=queue.Queue()
        self.visible_tiles = set()
        self.tile_items = {}
        self.tile_item_images = {}
        self.scaled_tiles = collections.OrderedDict()
        self.route_items = {}
        self.highlight_items = {}
        self.geometry_cache = {}
        self.render_blocks = {}
        self.render_clip = None
        self.geometry_zoom = None
        self.render_origin = None
        self.scene_needs_rebuild = True
        self.legend_items = None
        self.last_hover = None
        self.hover_time = 0
        bar = ttk.Frame(self,padding=(0,2,0,4))
        self.toolbar=bar
        bar.pack(fill='x')
        navigation=ttk.Frame(bar)
        self.navigation=navigation
        navigation.grid(row=0,column=0,sticky='w')
        buttons=ttk.Frame(navigation)
        self.navigation_buttons=buttons
        buttons.grid(row=0,column=0,sticky='w')
        background=ttk.Frame(navigation)
        self.basemap_controls=background
        background.grid(row=0,column=1,sticky='w')
        ttk.Button(buttons,text='+',width=2,style='Compact.TButton',command=lambda:self.change_zoom(1)).pack(side='left')
        ttk.Button(buttons,text='−',width=2,style='Compact.TButton',command=lambda:self.change_zoom(-1)).pack(side='left',padx=(4,8))
        ttk.Button(buttons,text=tr('Cała mapa'),style='Compact.TButton',command=self.fit_all).pack(side='left')
        ttk.Button(buttons,text=tr('Do zaznaczenia'),style='Compact.TButton',command=self.fit_selected).pack(side='left',padx=(4,8))
        self.area_mode=tk.BooleanVar(value=False)
        ttk.Checkbutton(buttons,text=tr('Zaznacz obszar'),variable=self.area_mode,
                        command=lambda:self.canvas.focus_set()).pack(side='left',padx=(0,8))
        self.basemap = tk.BooleanVar(value=basemap)
        ttk.Checkbutton(background,text=tr('Podkład'),variable=self.basemap,command=self.schedule).pack(side='left')
        self.basemap_choice=ttk.Combobox(background,state='readonly',width=13,values=list(self.tile_stores))
        self.basemap_choice.current(0)
        self.basemap_choice.pack(side='left',padx=(4,0))
        self.basemap_choice.bind('<<ComboboxSelected>>',self.change_basemap)
        self.canvas = tk.Canvas(self,background=MAP_BACKGROUND,highlightthickness=1,highlightbackground=BORDER,height=360)
        self.places = PlaceSearch(self,project)
        self.selection_distance=tk.Label(self.canvas,text='',background=SURFACE,foreground=ACCENT_DARK,
            font=('Segoe UI',10,'bold'),padx=10,pady=6,relief='solid',borderwidth=1,justify='right')
        self.context_menu = tk.Menu(self.canvas,tearoff=False)
        below = ttk.Frame(self,padding=(3,3,3,0))
        below.pack(side='bottom',fill='x')
        below.columnconfigure(0,weight=1)
        self.hint = ttk.Label(below,text=tr('Kliknij, aby wybrać • Przeciągnij mapę • Użyj kółka do przybliżenia'),wraplength=700,style='Small.TLabel')
        self.hint.grid(row=0,column=0,sticky='w')
        credit = ttk.Frame(below)
        credit.grid(row=0,column=1,sticky='e',padx=(6,2))
        osm_credit=ttk.Label(credit,text='© OpenStreetMap contributors',foreground=ACCENT_DARK,style='Small.TLabel',cursor='hand2')
        osm_credit.pack(side='left')
        osm_credit.bind('<Button-1>',lambda e:webbrowser.open('https://www.openstreetmap.org/copyright'))
        self.cycle_credit=ttk.Frame(credit)
        for title,url in [(' • © CyclOSM','https://www.cyclosm.org/'),(' / OSM France','https://www.openstreetmap.fr/')]:
            label=ttk.Label(self.cycle_credit,text=title,foreground=ACCENT_DARK,style='Small.TLabel',cursor='hand2')
            label.pack(side='left')
            label.bind('<Button-1>',lambda e,url=url:webbrowser.open(url))
        self.elevation_panel=ElevationPanel(self)
        self.canvas.pack(fill='both',expand=True)
        self.elevation_panel.pack(side='bottom',fill='x',before=self.canvas)
        below.bind('<Configure>',lambda e:self.hint.configure(wraplength=max(100,e.width-credit.winfo_reqwidth()-20)))
        self.canvas.bind('<Configure>',lambda e:self.schedule())
        self.canvas.bind('<ButtonPress-1>',self.press)
        self.canvas.bind('<Double-Button-1>',self.double_click)
        self.canvas.bind('<B1-Motion>',self.motion)
        self.canvas.bind('<ButtonRelease-1>',self.release)
        self.canvas.bind('<Button-3>',self.show_context_menu)
        self.canvas.bind('<Motion>',self.hover)
        self.canvas.bind('<MouseWheel>',self.wheel)
        self.canvas.bind('<Button-4>',lambda e:self.change_zoom(1,e.x,e.y))
        self.canvas.bind('<Button-5>',lambda e:self.change_zoom(-1,e.x,e.y))
        self.poll_id = self.after(120,self.poll)
        self.bind('<Destroy>',self.destroyed,add='+')

    def layout_navigation(self,width):
        requested=self.navigation_buttons.winfo_reqwidth()+self.basemap_controls.winfo_reqwidth()
        if width>=requested:
            self.basemap_controls.grid(row=0,column=1,pady=0)
        else:
            self.basemap_controls.grid(row=1,column=0,pady=(4,0))
        return requested

    def destroyed(self,event):
        if event.widget is self:
            self.closed = True
            for callback in (self.pending_draw,self.poll_id,self.pan_job):
                if callback:
                    try:self.after_cancel(callback)
                    except tk.TclError:pass
            self.pool.shutdown(wait=False,cancel_futures=True)
            self.icon_pool.shutdown(wait=False,cancel_futures=True)

    @property
    def tile_max_zoom(self):
        return 18 if self.basemap_choice.get()=='CyclOSM' else TILE_MAX_ZOOM

    def change_basemap(self,event=None):
        store=self.tile_stores[self.basemap_choice.get()]
        if store is self.tile_store:
            return
        self.tile_generation+=1
        for future in list(self.tile_futures):
            future.cancel()
        self.tile_futures.clear()
        self.tile_store=store
        self.pending_tiles.clear()
        self.failed_tiles.clear()
        self.visible_tiles.clear()
        self.canvas.delete('tile')
        self.tile_items.clear()
        self.tile_item_images.clear()
        self.tile_images.clear()
        self.scaled_tiles.clear()
        if self.basemap_choice.get()=='CyclOSM':
            self.cycle_credit.pack(side='left')
        else:
            self.cycle_credit.pack_forget()
        self.schedule()

    def set_data(self, model, rows, selection):
        if not selection:self.set_selection_distance(None,set())
        editing = (self.route_editor.edit_index,self.route_editor.part_index) if self.route_editor else None
        key = (model.root,tuple(row['id'] for row in rows),editing)
        first = self.model is not model
        if first and self.places.pin is not None:
            self.places.remove()
        self.model = model
        self.selected = set(selection)
        if key != self.data_key:
            previous = self.features
            changed_root = self.projected_root is not model.root
            if self.projected_root is not model.root:
                self.projected_root = model.root
                self.projected_features.clear()
                # Coordinates are immutable strings shared by successive KML copies.
                # Keep only parts still present in the current document.
                lengths = getattr(model, '_part_lengths', {})
                self.projected_lines = {k:v for k,v in self.projected_lines.items() if k in lengths}
            if first or self.data_key is None or self.data_key[2]!=editing:
                self.geometry_cache.clear()
                self.scene_needs_rebuild = True
            self.data_key = key
            self.features = {}
            self.last_hover = None
            for row in rows:
                index=row['id']
                if editing is not None and editing[0]==index:
                    feature=self.project_feature(model,row,editing[1],self.projected_lines)
                else:
                    if index not in self.projected_features:
                        self.projected_features[index]=self.project_feature(model,row,None,self.projected_lines)
                    feature=self.projected_features[index]
                if feature is not None:self.features[index]=feature
            if changed_root and not self.scene_needs_rebuild:
                # Keep existing canvas items on a rename. Repaint style-only edits
                # in place so overlapping routes retain their stacking order.
                self.geometry_cache = {i:g for i,g in self.geometry_cache.items()
                                       if i in previous and i in self.features
                                       and self.same_shape(previous[i],self.features[i])}
                for i,items in self.route_items.items():
                    old, new = previous.get(i), self.features.get(i)
                    if not new or not old or not self.same_shape(old,new):
                        self.scene_needs_rebuild = True
                        break
                    if old['color'] != new['color'] or old['width'] != new['width']:
                        for item in items:
                            self.canvas.itemconfigure(item,fill=new['color'],width=new['width'])
                        for item in self.highlight_items.pop(i,()):
                            self.canvas.delete(item)
            if first and not getattr(self,'preserve_document_view',False):
                self.after_idle(self.fit_all)
        self.schedule()

    @staticmethod
    def same_shape(a,b):
        if a.get('kind')=='point' or b.get('kind')=='point':
            return a.get('point')==b.get('point') and a.get('icon')==b.get('icon')
        return (a['part_indices']==b['part_indices'] and a['arrow_parts']==b['arrow_parts']
                and all(left is right for left,right in zip(a['parts'],b['parts'])))

    @staticmethod
    def project_feature(model,row,excluded_part=None,cache=None):
        name=row['name']
        layer=model.layer_names[row['layer']]
        if row.get('kind')=='point':
            x,y=project(*row['point'][:2])
            icon=row['icon_style']
            return {'kind':'point','parts':[],'point':(x,y),'icon':icon,'name':name,'layer':layer,
                    'color':icon['color'] if icon['color']!='#ffffff' else '#ff5252','width':3,'bbox':(x,y,x,y)}

        mark=model.marks[row['id']]
        parts=[]
        part_blocks=[]
        part_indices=[]
        arrow_parts=set()
        for part_index,line in enumerate(mark.iter(K+'LineString')):
            if part_index==excluded_part:continue
            try:
                raw=line.findtext(K+'coordinates','')
                cached=cache.get(raw) if cache is not None else None
                if cached is None:
                    points=[tuple(map(float,token.split(','))) for token in raw.split()]
                    if len(points)<2 or any(len(p)<2 or not math.isfinite(p[0]) or not math.isfinite(p[1]) for p in points):continue
                    projected=[project(p[0],p[1]) for p in points]
                    xs,ys=zip(*projected)
                    # Index long GPS traces once. Adjacent blocks share one vertex
                    # so no segment disappears when it crosses the viewport.
                    blocks=[]
                    if len(projected)>512:
                        for start in range(0,len(projected)-1,96):
                            xx,yy=xs[start:start+97],ys[start:start+97]
                            blocks.append((start,min(xx),min(yy),max(xx),max(yy)))
                    cached=(projected,(min(xs),min(ys),max(xs),max(ys)),blocks)
                    if cache is not None:cache[raw]=cached
                parts.append(cached[0])
                part_blocks.append(cached[2])
                if len(parts)==1:
                    bbox=cached[1]
                else:
                    a,b,c,d=cached[1]
                    bbox=(min(a,bbox[0]),min(b,bbox[1]),max(c,bbox[2]),max(d,bbox[3]))
                part_indices.append(part_index)
                if line.get('id','').startswith('kmz-editor-arrow-'):arrow_parts.add(part_index)
            except (ValueError,IndexError):
                continue
        if not parts:return None
        color,width=line_style(model,mark)
        return {'parts':parts,'blocks':part_blocks,'part_indices':part_indices,'arrow_parts':arrow_parts,'name':name,
                'layer':layer,'color':color,'width':width,'bbox':bbox}

    def set_selected(self, ids):
        if self.selected != set(ids):
            self.selected = set(ids)
            self.schedule()

    def set_selection_distance(self,model,ids):
        rows=[] if model is None else [model.rows_by_id[index] for index in model.groupable_ids & ids
            if model.rows_by_id[index]['length'] and math.isfinite(model.rows_by_id[index]['length'])]
        if not rows:
            self.selection_distance.place_forget()
            self.selection_distance.configure(text='')
            return
        total=math.fsum(row['length'] for row in rows)/1000
        distance=f'{total:.3f}'.replace('.',',')
        self.selection_distance.configure(text=both(f'Zaznaczone odcinki: {len(rows)}\nŁącznie: {distance} km',f'Selected lines: {len(rows)}\nTotal: {distance} km'))
        self.selection_distance.place(relx=1,rely=1,anchor='se',x=-12,y=-12)
        self.selection_distance.lift()

    def show_elevation(self,model,index=None,part_index=None):
        row=model.rows_by_id.get(index) if model is not None else None
        if row is None or row['kind']!='line':
            self.elevation_panel.hide();return
        color=row['color'] or 'ffd18802'
        color='#'+color[6:8]+color[4:6]+color[2:4] if len(color)==8 else '#0288d1'
        key=(id(model.root),index,part_index)
        if self.elevation_panel.key==key:return
        self.elevation_panel.show(route_parts(model,index,part_index),key,row['name'],color,model=model)

    def show_sketch_elevation(self,points,key,name,color):
        if points and len(points)>1:self.elevation_panel.show([points],('sketch',key,tuple(points),name),name,color)
        else:self.elevation_panel.hide()

    def set_elevation_cursor(self,point):
        self.elevation_cursor=point
        self.draw_elevation_cursor()

    def draw_elevation_cursor(self):
        self.canvas.delete('elevation-cursor')
        if self.elevation_cursor is None:return
        x,y=project(*self.elevation_cursor[:2]);scale=256*2**self.zoom
        x=(x-self.center[0])*scale+self.canvas.winfo_width()/2
        y=(y-self.center[1])*scale+self.canvas.winfo_height()/2
        self.canvas.create_oval(x-6,y-6,x+6,y+6,fill='#b124bf',outline='white',width=2,tags=('map-content','elevation-cursor'))

    def fit_all(self):
        self.fit(self.features)

    def fit_selected(self):
        self.fit(self.selected)

    def fit(self, ids):
        boxes = [self.features[i]['bbox'] for i in ids if i in self.features]
        if not boxes:
            self.hint.configure(text=tr('Brak widocznych tras do przybliżenia. Zaznacz trasę lub zmień filtr.'))
            return
        x0,y0 = min(b[0] for b in boxes),min(b[1] for b in boxes)
        x1,y1 = max(b[2] for b in boxes),max(b[3] for b in boxes)
        width,height = max(50,self.canvas.winfo_width()-70),max(50,self.canvas.winfo_height()-70)
        scale = min(width/max(x1-x0,1e-10),height/max(y1-y0,1e-10))
        self.zoom = max(1,min(18 if x0==x1 and y0==y1 else MAX_ZOOM,int(math.floor(math.log2(scale/256)))))
        self.center = ((x0+x1)/2,(y0+y1)/2)
        self.schedule()

    def schedule(self):
        if not self.closed:
            if self.pending_draw is None:
                self.pending_draw = self.after(16,self.draw)

    def change_zoom(self, delta, x=None, y=None):
        if self.area_start is not None or self.dragged:return
        new_zoom = max(1,min(MAX_ZOOM,self.zoom+delta))
        width,height = self.canvas.winfo_width(),self.canvas.winfo_height()
        x,y = (width/2 if x is None else x),(height/2 if y is None else y)
        old_scale,new_scale = 256*2**self.zoom,256*2**new_zoom
        self.center = (self.center[0]+(x-width/2)*(1/old_scale-1/new_scale),
                       self.center[1]+(y-height/2)*(1/old_scale-1/new_scale))
        self.zoom = new_zoom
        self.schedule()

    def wheel(self,event):
        if self.point_drag or self.area_start is not None:return 'break'
        if event.delta:
            self.change_zoom(1 if event.delta>0 else -1,event.x,event.y)
        return 'break'

    def double_click(self,event):
        if self.area_mode.get() and not (self.route_editor or self.part_picker or self.point_action):
            self.press(event)
            return 'break'
        if self.route_editor or self.part_picker or self.point_action or (getattr(event,'state',0) & 4):
            self.press(event)
            return 'break'
        self.drag=None
        self.dragged=False
        index=self.pick(event.x,event.y)
        self.cancel_point_drag()
        if index is not None and self.features[index].get('kind')=='point' and self.on_edit_point:
            self.on_edit_point(index)
        elif index is not None and self.on_rename is not None:
            self.on_rename(index)
        return 'break'

    def press(self,event):
        if hasattr(self,'cutter') and self.cutter.event(event,True):
            self.cut_clicked=True
            return
        self.canvas.focus_set()
        if self.area_mode.get() and self.model is not None and not (self.route_editor or self.part_picker or self.point_action):
            self.area_start=(event.x,event.y)
            self.canvas.delete('area-selection')
            self.canvas.create_rectangle(event.x,event.y,event.x,event.y,outline='#2673bc',width=2,
                                         fill='#73baff',stipple='gray25',tags=('area-selection',))
            return
        if self.route_editor and self.route_editor.press(event.x,event.y):
            self.drag = None
            self.dragged = False
            return
        if not self.route_editor and not self.part_picker and not self.point_action and not (getattr(event,'state',0)&4):
            index=self.pick(event.x,event.y)
            if index is not None and self.features[index].get('kind')=='point' and self.on_point_drop:
                scale=256*2**self.zoom;px,py=self.features[index]['point']
                anchor=((px-self.center[0])*scale+self.canvas.winfo_width()/2,
                        (py-self.center[1])*scale+self.canvas.winfo_height()/2)
                self.point_drag=dict(index=index,x=event.x,y=event.y,last=(event.x,event.y),moved=False,
                                     model=self.model,root=self.model.root,anchor=anchor)
                self.drag=None;self.dragged=False
                return
        self.drag = (event.x,event.y,self.center)
        self.dragged = False
        self.canvas.scan_mark(event.x,event.y)

    def motion(self,event):
        if self.area_start is not None:
            self.canvas.coords('area-selection',*self.area_start,event.x,event.y)
            self.canvas.tag_raise('area-selection')
            return
        if self.point_drag:
            drag=self.point_drag
            if abs(event.x-drag['x'])+abs(event.y-drag['y'])>5:drag['moved']=True
            if drag['moved']:
                dx,dy=event.x-drag['last'][0],event.y-drag['last'][1]
                for item in self.route_items.get(drag['index'],[])+self.highlight_items.get(drag['index'],[]):
                    self.canvas.move(item,dx,dy)
                drag['last']=(event.x,event.y)
            return
        if self.route_editor and self.route_editor.moving is not None:
            self.route_editor.motion(event.x,event.y)
            return
        if self.drag:
            x,y,_ = self.drag
            if abs(event.x-x)+abs(event.y-y)>5:
                self.dragged = True
            if self.dragged:
                self.pan_target=(event.x,event.y)
                if self.pan_job is None:self.pan_job=self.after(16,self.paint_pan)

    def paint_pan(self):
        self.pan_job=None
        if not self.drag or self.pan_target is None:return
        _,y,center=self.drag
        scale=256*2**self.zoom
        dx,dy=self.pan_target
        dy=max(math.ceil(y+(center[1]-1)*scale),min(math.floor(y+center[1]*scale),dy))
        if not self.pan_preview:self.make_pan_preview()
        # Tk scrolls the viewport without rewriting every route vertex.
        self.canvas.scan_dragto(dx,dy,1)

    def make_pan_preview(self):
        if self.render_origin is None:return
        if sum(map(len,self.route_items.values()))<=200 and sum(
            len(part) for index in self.route_items for part in self.geometry_cache.get(index,())
        )<=12000:return
        left,top=self.render_origin
        width,height=self.canvas.winfo_width(),self.canvas.winfo_height()
        strokes=[]
        for index in self.route_items:
            color='#ffe600' if index in self.selected else self.features[index]['color']
            for part in self.geometry_cache.get(index,()):
                xs,ys=part[0::2],part[1::2]
                x0,x1,y0,y1=min(xs),max(xs),min(ys),max(ys)
                if x1<left-200 or x0>left+width+200 or y1<top-200 or y0>top+height+200:continue
                size=min(x1-x0,width)+min(y1-y0,height)
                strokes.append((size,part,color))
        strokes.sort(key=lambda stroke:stroke[0],reverse=True)
        self.canvas.itemconfigure('route',state='hidden')
        self.canvas.itemconfigure('selected-arrow',state='hidden')
        for _,part,color in strokes[:160]:
            step=max(1,math.ceil(len(part)/160))*2
            coords=[]
            for i in range(0,len(part)-2,step):coords.extend((part[i]-left,part[i+1]-top))
            coords.extend((part[-2]-left,part[-1]-top))
            self.canvas.create_line(*coords,fill=color,width=1,tags=('pan-preview',))
        self.pan_preview=True

    def finish_pan(self,event):
        if self.pan_job is not None:
            self.after_cancel(self.pan_job)
            self.pan_job=None
        x,y,center=self.drag
        scale=256*2**self.zoom
        self.center=(center[0]-(event.x-x)/scale,max(0,min(1,center[1]-(event.y-y)/scale)))
        self.canvas.scan_dragto(x,y,1)
        if self.pan_preview:
            self.canvas.delete('pan-preview')
            self.canvas.itemconfigure('route',state='normal')
            self.canvas.itemconfigure('selected-arrow',state='normal')
            self.pan_preview=False
        self.drag=None
        self.dragged=False
        self.pan_target=None
        # Rebase in the same event to avoid a frame at the old origin.
        if self.pending_draw is not None:self.after_cancel(self.pending_draw)
        self.draw()

    def release(self,event):
        if getattr(self,'cut_clicked',False):
            self.cut_clicked=False
            return
        if self.area_start is not None:
            x,y=self.area_start
            self.cancel_area_drag()
            if self.on_select_area and abs(x-event.x)+abs(y-event.y)>5:
                self.on_select_area(self.objects_in_area(x,y,event.x,event.y),bool(event.state&4))
            return
        if self.point_drag:
            drag=self.point_drag;self.point_drag=None
            if drag['moved']:
                self.scene_needs_rebuild=True
                if self.model is drag['model'] and self.model.root is drag['root']:
                    x=drag['anchor'][0]+event.x-drag['x'];y=drag['anchor'][1]+event.y-drag['y']
                    self.on_point_drop(drag['index'],*self.lonlat(x,y))
                self.schedule()
            else:self.on_toggle(drag['index'])
            return
        if self.route_editor and self.route_editor.moving is not None:
            self.route_editor.release(event.x,event.y)
            return
        if self.drag and self.dragged:
            self.finish_pan(event)
            return
        if self.drag:
            if self.point_action:
                self.point_action(*self.lonlat(event.x,event.y))
            elif self.route_editor:
                self.route_editor.click(event.x,event.y,bool(event.state & 1))
            elif self.part_picker:
                self.part_picker.click(event.x,event.y)
            else:
                index=self.pick(event.x,event.y)
                if event.state & 4:
                    if index is not None and self.on_check is not None:
                        self.on_check(index)
                else:
                    arrow=self.pick_arrow(event.x,event.y)
                    if arrow is not None and self.on_arrow_select is not None:
                        self.on_arrow_select(*arrow)
                    else:self.on_toggle(index)
        self.drag = None
        self.dragged = False

    def cancel_point_drag(self):
        if self.point_drag is None:return False
        self.point_drag=None;self.scene_needs_rebuild=True;self.schedule()
        return True

    def cancel_area_drag(self):
        active=self.area_start is not None
        self.area_start=None
        self.canvas.delete('area-selection')
        return active

    def objects_in_area(self,x0,y0,x1,y1):
        scale=256*2**self.zoom
        def projected(x,y):
            return (self.center[0]+(x-self.canvas.winfo_width()/2)/scale,
                    self.center[1]+(y-self.canvas.winfo_height()/2)/scale)
        box=projected(min(x0,x1),min(y0,y1))+projected(max(x0,x1),max(y0,y1))
        left,top,right,bottom=box
        selected=set()
        for index,feature in self.features.items():
            a,b,c,d=feature['bbox']
            if c<left or a>right or d<top or b>bottom:continue
            if feature.get('kind')=='point':
                if feature['icon'].get('direction_marker') and hasattr(self,'show_directions') and not self.show_directions.get():continue
                selected.add(index)
            elif any(segment_intersects_box(a,b,box) for part in feature['parts'] for a,b in zip(part,part[1:])):
                selected.add(index)
        return selected

    def pick(self,x,y):
        best, best_distance = None, 12.0
        for item in self.canvas.find_overlapping(x-12,y-12,x+12,y+12):
            tags = self.canvas.gettags(item)
            route = next((t for t in tags if t.startswith('route:')),None)
            if route is None:
                continue
            index=int(route[6:])
            if self.features[index].get('kind')=='point':
                return index
            if self.canvas.type(item)!='line':continue
            values = self.canvas.coords(item)
            for i in range(0,len(values)-2,2):
                ax,ay,bx,by = values[i:i+4]
                dx,dy = bx-ax,by-ay
                t = max(0,min(1,((x-ax)*dx+(y-ay)*dy)/max(1e-12,dx*dx+dy*dy)))
                distance = math.hypot(x-ax-t*dx,y-ay-t*dy)
                if distance<=best_distance:
                    best,best_distance = int(route[6:]),distance
        return best

    def pick_arrow(self,x,y):
        best=None;distance=8.0
        for item in self.canvas.find_overlapping(x-8,y-8,x+8,y+8):
            tags=self.canvas.gettags(item)
            if 'arrow-head' not in tags:continue
            route=next(t for t in tags if t.startswith('route:'))
            part=next(t for t in tags if t.startswith('part:'))
            values=self.canvas.coords(item)
            for i in range(0,len(values)-2,2):
                ax,ay,bx,by=values[i:i+4];dx,dy=bx-ax,by-ay
                t=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/max(1e-12,dx*dx+dy*dy)))
                gap=math.hypot(x-ax-t*dx,y-ay-t*dy)
                if gap<=distance:best=(int(route[6:]),int(part[5:]));distance=gap
        return best

    def hover(self,event):
        if hasattr(self,'cutter') and self.cutter.event(event):return
        if self.point_action:
            self.canvas.configure(cursor='crosshair')
            return
        if self.route_editor:
            if not self.drag:self.route_editor.preview_sketch(event.x,event.y)
            self.canvas.configure(cursor='hand2' if self.route_editor.nearest(event.x,event.y) is not None else 'crosshair')
            return
        if self.dragged and self.drag:
            return
        now = time.monotonic()
        if now-self.hover_time<.04:
            return
        self.hover_time = now
        if self.part_picker:
            self.canvas.configure(cursor='hand2' if self.part_picker.pick(event.x,event.y) is not None else 'fleur')
            return
        index = self.pick(event.x,event.y)
        if index == self.last_hover:
            return
        self.last_hover = index
        self.canvas.configure(cursor='hand2' if index is not None else 'fleur')
        if index is not None:
            feature = self.features[index]
            self.hint.configure(text=feature['name']+' • '+feature['layer'])
        else:
            self.hint.configure(text=tr('Klik: wybór • puste miejsce: odznacz • przeciągnij: przesuwanie • kółko: zoom'))

    def screen_geometry(self,index,left,top):
        if index not in self.geometry_cache:
            scale = 256*2**self.zoom
            result = []
            feature=self.features[index]
            indices=[]
            def segments():
                for j,part in enumerate(feature['parts']):
                    blocks=feature['blocks'][j]
                    if not blocks or self.render_clip is None or feature['part_indices'][j] in feature['arrow_parts']:
                        yield j,part
                        continue
                    l,t,r,b=self.render_clip
                    for start,x0,y0,x1,y1 in blocks:
                        if x1*scale>=l and x0*scale<=r and y1*scale>=t and y0*scale<=b:
                            yield j,part[start:start+97]
            for j,part in segments():
                values = []
                for n,(x,y) in enumerate(part):
                    sx,sy = x*scale,y*scale
                    if not values or n==len(part)-1 or abs(sx-values[-2])+abs(sy-values[-1])>.5:
                        values.extend((sx,sy))
                if len(values)>=4:
                    result.append(tuple(values))
                    indices.append(j)
            self.render_blocks[index]=indices
            self.geometry_cache[index] = result
        return [tuple(value-(left if n%2==0 else top) for n,value in enumerate(part)) for part in self.geometry_cache[index]]

    def update_highlights(self,left,top):
        wanted = self.selected.intersection(self.route_items)
        if self.selected_arrow:wanted.discard(self.selected_arrow[0])
        for index in set(self.highlight_items)-wanted:
            for item in self.highlight_items.pop(index):
                self.canvas.delete(item)
        for index in wanted-set(self.highlight_items):
            feature = self.features[index]
            items = []
            if feature.get('kind')=='point':
                scale=256*2**self.zoom;x,y=feature['point'];x=x*scale-left;y=y*scale-top
                radius=max(19,int(14*feature['icon']['scale'])+6)
                items.append(self.canvas.create_oval(x-radius,y-radius,x+radius,y+radius,outline='#ffe600',width=5,
                    tags=('map-content','route','route:'+str(index),'highlight')))
            runs=self.screen_geometry(index,left,top)
            for color,width in [('#ffe600',feature['width']+7),(feature['color'],feature['width'])]:
                for points in runs:
                    items.append(self.canvas.create_line(*points,fill=color,width=width,capstyle='round',joinstyle='round',
                        tags=('map-content','route','route:'+str(index),'highlight')))
            self.highlight_items[index] = items
        self.canvas.tag_raise('highlight')
        self.canvas.delete('selected-arrow')
        if self.selected_arrow:
            index,part=self.selected_arrow
            feature=self.features.get(index,{})
            if part in feature.get('part_indices',[]):
                at=feature['part_indices'].index(part)
                runs=self.screen_geometry(index,left,top)
                points=runs[self.render_blocks[index].index(at)]
                for color,width in [('#ffe600',feature['width']+7),(feature['color'],feature['width'])]:
                    self.canvas.create_line(*points,fill=color,width=width,capstyle='round',joinstyle='round',
                        tags=('map-content','selected-arrow'))
        self.canvas.tag_raise('legend')

    def update_legend(self):
        width = self.canvas.winfo_width()
        message = both(f'Zoom {self.zoom}  •  obiektów: {len(self.features)}  •  wybrane: {len(self.selected)}',f'Zoom {self.zoom}  •  objects: {len(self.features)}  •  selected: {len(self.selected)}')
        if self.basemap.get():
            message+='  •  '+self.basemap_choice.get()
        if self.basemap.get() and self.zoom>self.tile_max_zoom:
            message += f' ×{2**(self.zoom-self.tile_max_zoom)}'
        if self.basemap.get() and any(k in self.failed_tiles for k in self.visible_tiles):
            message += both('  •  brak podkładu: sprawdź internet','  •  base map unavailable. Check your connection.')
        elif not self.basemap.get():
            message += both('  •  bez podkładu','  •  no base map')
        # The tool card covers this corner. A floating legend left its white
        # background visible above/beside the card, with the text hidden.
        self.canvas.delete('legend')
        self.legend_items=None
        self.hint.configure(text=message)

    def draw_tiles(self):
        width,height = self.canvas.winfo_width(),self.canvas.winfo_height()
        scale = 256*2**self.zoom
        left,top = self.center[0]*scale-width/2,self.center[1]*scale-height/2
        desired = {}
        tile_zoom = min(self.zoom,self.tile_max_zoom)
        factor = 2**(self.zoom-tile_zoom)
        tile_size = 256*factor
        self.visible_tiles = set()
        if self.basemap.get() and (self.features or self.route_editor or self.part_picker or self.places.pin is not None):
            limit = 2**tile_zoom
            for tx in range(math.floor(left/tile_size),math.floor((left+width)/tile_size)+1):
                for ty in range(math.floor(top/tile_size),math.floor((top+height)/tile_size)+1):
                    if not 0<=ty<limit:
                        continue
                    position = (self.zoom,tx,ty)
                    key = (tile_zoom,tx%limit,ty)
                    self.visible_tiles.add(key)
                    desired[position] = key
        for position in set(self.tile_items)-set(desired):
            self.canvas.delete(self.tile_items.pop(position))
            self.tile_item_images.pop(position,None)
        wanted_scaled=set()
        for position,key in desired.items():
            if key in self.tile_images:
                x,y = position[1]*tile_size-left,position[2]*tile_size-top
                tile_image = self.tile_images[key]
                if factor>1:
                    # Round the crop to screen blocks so small pans reuse it.
                    block=max(1,128//factor)
                    sx0=max(0,math.floor((-x-64)/(factor*block))*block)
                    sy0=max(0,math.floor((-y-64)/(factor*block))*block)
                    sx1=min(256,math.ceil((width-x+64)/(factor*block))*block)
                    sy1=min(256,math.ceil((height-y+64)/(factor*block))*block)
                    scaled_key = (key,factor,sx0,sy0,sx1,sy1)
                    wanted_scaled.add(scaled_key)
                    if scaled_key not in self.scaled_tiles:
                        scaled=tk.PhotoImage(master=self.canvas)
                        scaled.tk.call(str(scaled),'copy',str(tile_image),'-from',sx0,sy0,sx1,sy1,'-zoom',factor,factor)
                        size=(sx1-sx0)*(sy1-sy0)*factor*factor*4
                        self.scaled_tiles[scaled_key]=(scaled,size)
                    tile_image,_ = self.scaled_tiles[scaled_key]
                    self.scaled_tiles.move_to_end(scaled_key)
                    x+=sx0*factor;y+=sy0*factor
                image_name=str(tile_image)
                if position in self.tile_items:
                    self.canvas.coords(self.tile_items[position],x,y)
                    if self.tile_item_images[position]!=image_name:
                        self.canvas.itemconfigure(self.tile_items[position],image=tile_image)
                else:
                    self.tile_items[position] = self.canvas.create_image(x,y,image=tile_image,anchor='nw',tags=('map-content','tile'))
                self.tile_item_images[position]=image_name
                self.tile_images.move_to_end(key)
            else:
                self.request_tile(key)
        total_bytes=sum(size for _,size in self.scaled_tiles.values())
        for key in list(self.scaled_tiles):
            if total_bytes<=SCALED_TILE_BYTES:break
            if key not in wanted_scaled:
                _,size=self.scaled_tiles.pop(key)
                total_bytes-=size
        self.canvas.tag_lower('tile')

    def draw(self):
        self.pending_draw = None
        if self.closed:
            return
        if self.dragged or (self.point_drag and self.point_drag['moved']):return
        width,height = self.canvas.winfo_width(),self.canvas.winfo_height()
        if width<5 or height<5:
            return
        self.canvas.delete('empty-message')
        if not self.features and not self.route_editor and not self.part_picker and self.places.pin is None:
            self.canvas.delete('selected-arrow')
            self.canvas.delete('route')
            self.canvas.delete('tile')
            self.canvas.delete('legend')
            self.route_items.clear();self.highlight_items.clear();self.tile_items.clear();self.tile_item_images.clear()
            self.legend_items = None
            filtered=self.model and self.model.rows
            x=min(width-115,max(width*.58,380)) if width>500 else width/2
            title=tr('Brak wyników') if filtered else tr('Otwórz mapę KMZ')
            message=tr('Zmień warstwę lub nazwę w filtrze.') if filtered else tr('Otwórz plik lub utwórz nową kartę przyciskiem +.')
            self.canvas.create_text(x,height/2-13,text=title,font=('Segoe UI',16,'bold'),fill=INK,tags=('empty-message',))
            self.canvas.create_text(x,height/2+17,text=message,width=min(290,width-20),justify='center',fill=MUTED,tags=('empty-message',))
            return
        scale = 256*2**self.zoom
        left,top = self.center[0]*scale-width/2,self.center[1]*scale-height/2
        if self.geometry_zoom != self.zoom or self.scene_needs_rebuild:
            self.render_clip=None
            self.render_blocks.clear()
            self.canvas.delete('route')
            self.route_items.clear();self.highlight_items.clear();self.geometry_cache.clear()
            self.geometry_zoom = self.zoom
            self.scene_needs_rebuild = False
            self.render_origin = (left,top)
        elif self.render_origin is not None:
            dx,dy = self.render_origin[0]-left,self.render_origin[1]-top
            if abs(dx)>1e-8 or abs(dy)>1e-8:
                self.canvas.move('map-content',dx,dy)
        self.render_origin = (left,top)
        clip=self.render_clip
        if not clip or left<clip[0]+100 or top<clip[1]+100 or left+width>clip[2]-100 or top+height>clip[3]-100:
            self.render_clip=(left-480,top-480,left+width+480,top+height+480)
            for index in list(self.geometry_cache):
                if any(self.features.get(index,{}).get('blocks',())) or index not in self.features:
                    self.geometry_cache.pop(index,None)
                    self.render_blocks.pop(index,None)
                    for item in self.route_items.pop(index,[])+self.highlight_items.pop(index,[]):
                        self.canvas.delete(item)
        visible = set()
        for index,feature in self.features.items():
            if feature.get('icon',{}).get('direction_marker') and hasattr(self,'show_directions') and not self.show_directions.get():
                continue
            x0,y0,x1,y1 = feature['bbox']
            margin = max(20,feature['width'])
            if x1*scale>=left-margin and x0*scale<=left+width+margin and y1*scale>=top-margin and y0*scale<=top+height+margin:
                visible.add(index)
        for index in set(self.route_items)-visible:
            for item in self.route_items.pop(index):
                self.canvas.delete(item)
        for index in visible-set(self.route_items):
            feature = self.features[index]
            if feature.get('kind')=='point':
                x,y=feature['point'];x=x*scale-left;y=y*scale-top
                tags=('map-content','route','route:'+str(index),'point-icon')
                image=self.get_icon_image(feature['icon'])
                if image is not None:
                    items=[]
                    if feature['icon']['kml_color'].lower()!='ffffffff':
                        radius=max(image.width(),image.height())/2+3
                        items.append(self.canvas.create_oval(x-radius,y-radius,x+radius,y+radius,outline=feature['color'],width=3,tags=tags))
                    hx,hy=feature['icon'].get('hotspot',(.5,.5))
                    items.append(self.canvas.create_image(x+(.5-hx)*image.width(),y+(hy-.5)*image.height(),image=image,tags=tags))
                    self.route_items[index]=items
                else:
                    self.route_items[index]=[self.canvas.create_oval(x-9,y-9,x+9,y+9,fill=feature['color'],outline='white',width=2,tags=tags),
                        self.canvas.create_text(x,y,text='•',fill='white',font=('Segoe UI',12,'bold'),tags=tags)]
            else:
                runs=self.screen_geometry(index,left,top)
                self.route_items[index] = [self.canvas.create_line(*points,fill=feature['color'],width=feature['width'],capstyle='round',joinstyle='round',
                    tags=('map-content','route','route:'+str(index),'part:'+str(feature['part_indices'][n]))+
                         (('arrow-head',) if feature['part_indices'][n] in feature['arrow_parts'] else ()))
                    for n,points in zip(self.render_blocks[index],runs)]
        self.draw_tiles()
        self.update_highlights(left,top)
        self.draw_editor()
        if self.part_picker:
            self.part_picker.draw()
        self.update_legend()
        self.places.draw(left,top,scale)
        self.draw_elevation_cursor()
        self.canvas.tag_raise('area-selection')

    def build_context_menu(self,x,y):
        # Capture the clicked location now, independently of later map movement.
        lon,lat=self.lonlat(x,y)
        self.context_menu.delete(0,'end')
        if hasattr(self,'cutter'):self.cutter.offer(self.context_menu,x,y)
        arrow=self.pick_arrow(x,y)
        if arrow is not None and self.on_arrow_delete is not None and not self.route_editor and not self.part_picker:
            self.context_menu.add_command(label=tr('Usuń ten grot'),command=lambda:self.on_arrow_delete(*arrow))
            self.context_menu.add_separator()
        self.context_menu.add_command(label=tr('Skopiuj koordynaty'),command=lambda:self.copy_coordinates(lon,lat))
        if self.on_add_point is not None and not self.route_editor and not self.part_picker:
            self.context_menu.add_command(label=tr('Dodaj ikonę tutaj…'),command=lambda:self.on_add_point(lon,lat))
            point=self.pick(x,y)
            if point is not None and self.features[point].get('kind')=='point':
                if self.on_edit_point:self.context_menu.add_command(label=tr('Edytuj ikonę…'),command=lambda:self.on_edit_point(point))
                if self.on_move_point:self.context_menu.add_command(label=tr('Przenieś ikonę w inne miejsce…'),command=lambda:self.on_move_point(point))
        editor=self.route_editor
        index=editor.nearest(x,y) if editor else None
        if index is not None:
            self.context_menu.add_separator()
            self.context_menu.add_command(label=tr('Usuń punkt'),command=lambda:editor.delete_point(index))
        return self.context_menu

    def show_context_menu(self,event):
        menu=self.build_context_menu(event.x,event.y)
        try:
            menu.tk_popup(event.x_root,event.y_root)
        finally:
            menu.grab_release()
            if hasattr(self,'cutter') and not self.cutter.state:self.cutter.cancel()
        return 'break'

    def copy_coordinates(self,lon,lat):
        text=f'{lat:.7f}, {lon:.7f}'
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update_idletasks()
        self.hint.configure(text='Skopiowano koordynaty: '+text)

    def lonlat(self,x,y):
        scale=256*2**self.zoom
        px=self.center[0]+(x-self.canvas.winfo_width()/2)/scale
        py=self.center[1]+(y-self.canvas.winfo_height()/2)/scale
        return ((px*360-180+180)%360-180,
                math.degrees(math.atan(math.sinh(math.pi*(1-2*max(0,min(1,py)))))))

    def draw_editor(self):
        if self.route_editor:
            self.route_editor.draw()

    def request_tile(self,key):
        if self.closed or key in self.pending_tiles or len(self.pending_tiles)>=30:
            return
        if time.time()-self.failed_tiles.get(key,0)<60:
            return
        self.pending_tiles.add(key)
        generation=self.tile_generation
        future = self.pool.submit(self.tile_store.fetch,key)
        self.tile_futures.add(future)
        def done(result):
            try:self.results.put((generation,key,result.result(),None,result))
            except Exception as error:self.results.put((generation,key,None,str(error),result))
        future.add_done_callback(done)

    def poll(self):
        if self.closed:
            return
        if self.dragged:
            self.poll_id=self.after(120,self.poll)
            return
        icons_changed=False
        while True:
            try:key,data,error=self.icon_results.get_nowait()
            except queue.Empty:break
            self.icon_pending.discard(key)
            if error:
                self.icon_failed.add(key)
                continue
            try:
                original=tk.PhotoImage(data=base64.b64encode(data),master=self.canvas)
                desired=int((48 if key[3] else 28)*key[2])
                factor=max(1,math.ceil(max(original.width(),original.height())/desired))
                self.icon_images[key]=original.subsample(factor) if factor>1 else original
                icons_changed=True
            except tk.TclError:self.icon_failed.add(key)
        if icons_changed:
            self.scene_needs_rebuild=True
            if not (self.drag and self.dragged):self.schedule()
        changed = False
        while True:
            try:generation,key,data,error,future = self.results.get_nowait()
            except queue.Empty:break
            self.tile_futures.discard(future)
            if generation!=self.tile_generation:
                continue
            self.pending_tiles.discard(key)
            if error:
                self.failed_tiles[key] = time.time()
            else:
                try:
                    self.tile_images[key] = tk.PhotoImage(data=base64.b64encode(data),format='png',master=self.canvas)
                    for scaled_key in list(self.scaled_tiles):
                        if scaled_key[0]==key:del self.scaled_tiles[scaled_key]
                    self.failed_tiles.pop(key,None)
                    for old_key in list(self.tile_images):
                        if len(self.tile_images)<=TILE_IMAGE_LIMIT:
                            break
                        if old_key not in self.visible_tiles:
                            del self.tile_images[old_key]
                except tk.TclError:
                    self.failed_tiles[key] = time.time()
            changed = True
        if changed and not (self.drag and self.dragged):
            self.draw_tiles()
            self.update_legend()
        self.poll_id = self.after(40 if self.pending_tiles else 120,self.poll)

    def get_icon_image(self,style):
        href=style['href']
        if not href:return None
        key=(id(self.model),href,style['scale'],style.get('direction_marker',False))
        if key in self.icon_images:return self.icon_images[key]
        if key not in self.icon_pending and key not in self.icon_failed:
            self.icon_pending.add(key)
            future=self.icon_pool.submit(read_icon,self.model,href)
            def done(result):
                try:self.icon_results.put((key,result.result(),None))
                except Exception as error:self.icon_results.put((key,None,str(error)))
            future.add_done_callback(done)
        return None
