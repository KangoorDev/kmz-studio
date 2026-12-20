from studio_text import tr, both
"""Direction and chainage markers in GPX traversal order; portable embedded PNGs."""
import bisect
import copy
import hashlib
import math
from pathlib import Path
import struct
import uuid
import zipfile
import zlib
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, simpledialog, filedialog, messagebox
from route_tools import K, parse_routes, meters, checked_point,make_line,route_record,is_arrow

PREFIX='kmz-direction-'
LAYER='Kierunek trasy'
GLYPHS={
 '0':('01110','10001','10011','10101','11001','10001','01110'),
 '1':('00100','01100','00100','00100','00100','00100','01110'),
 '2':('01110','10001','00001','00010','00100','01000','11111'),
 '3':('11110','00001','00001','01110','00001','00001','11110'),
 '4':('00010','00110','01010','10010','11111','00010','00010'),
 '5':('11111','10000','10000','11110','00001','00001','11110'),
 '6':('01110','10000','10000','11110','10001','10001','01110'),
 '7':('11111','00001','00010','00100','01000','01000','01000'),
 '8':('01110','10001','10001','01110','10001','10001','01110'),
 '9':('01110','10001','10001','01111','00001','00001','01110'),
 ',':('00000','00000','00000','00000','00100','00100','01000')}


def chainage(value):
    return f'{value/1000:.1f}'.rstrip('0').rstrip('.').replace('.',',') if value%1000 else str(round(value/1000))


def direction_stations(records,spacing=1000):
    """No sorting, joining, or snapping: repeat visits retain their GPX distance."""
    if not math.isfinite(spacing) or not 100<=spacing<=10000:
        raise ValueError('Odstęp musi wynosić od 100 do 10 000 metrów.')
    parts=[];total=0
    for mark,_ in records:
        for line in mark.iter(K+'LineString'):
            pts=[checked_point(*token.split(',')) for token in line.findtext(K+'coordinates','').split()]
            clean=[]
            for p in pts:
                if not clean or meters(clean[-1],p)>.001:clean.append(p)
            if len(clean)<2:continue
            cum=[0.]
            for a,b in zip(clean,clean[1:]):cum.append(cum[-1]+meters(a,b))
            parts.append((total,clean,cum));total+=cum[-1]
    if not parts:raise ValueError('GPX nie zawiera trasy z co najmniej dwoma różnymi punktami.')
    if total/spacing>5000:raise ValueError('Za dużo oznaczeń. Zwiększ odstęp między strzałkami.')
    markers=[];station=0.
    for offset,pts,cum in parts:
        def at(s):
            s=max(0,min(cum[-1],s));i=min(len(pts)-2,max(0,bisect.bisect_right(cum,s)-1))
            f=(s-cum[i])/(cum[i+1]-cum[i])
            return tuple(a+(b-a)*f for a,b in zip(pts[i],pts[i+1]))
        # Coordinate serialization can move an exact kilometre by a fraction
        # of a millimetre. Keep the terminal marker in that case.
        while station<=offset+cum[-1]+.001:
            local=station-offset
            if local>=-1e-7:
                p=at(local);a,b=at(local-8),at(local+8)
                if meters(a,b)<.1:a,b=at(local),at(local+1)
                if meters(a,b)<.1:a,b=at(local-1),at(local)
                dx=(b[0]-a[0])*math.cos(math.radians(p[1]));dy=b[1]-a[1]
                markers.append((station,p,math.atan2(dx,dy)))
            station+=spacing
    return markers,total


def marker_png(angle,label):
    """Compact square: fill a map service's icon slot instead of shrinking a strip."""
    width=height=48;cx=24;cy=12
    # The geographic anchor is at the arrow, with upright chainage below it.
    def rotate(x,y):return cx+x*math.cos(angle)-y*math.sin(angle),cy+x*math.sin(angle)+y*math.cos(angle)
    triangle=[rotate(0,-11),rotate(-9,10),rotate(9,10)]
    black=set()
    for y in range(height):
        for x in range(int(cx-12),int(cx+13)):
            signs=[(x-a[0])*(b[1]-a[1])-(y-a[1])*(b[0]-a[0]) for a,b in zip(triangle,triangle[1:]+triangle[:1])]
            if min(signs)>=0 or max(signs)<=0:black.add((x,y))
    text_scale=max(1,min(3,46//max(1,len(label)*6-1)))
    text_x=(width-(len(label)*6-1)*text_scale)//2
    for i,char in enumerate(label):
        for row,bits in enumerate(GLYPHS[char]):
            for col,bit in enumerate(bits):
                if bit=='1':
                    for sy in range(text_scale):
                        for sx in range(text_scale):black.add((text_x+i*6*text_scale+col*text_scale+sx,25+row*text_scale+sy))
    halo={(x+dx,y+dy) for x,y in black for dx in (-1,0,1) for dy in (-1,0,1)}
    raw=bytearray()
    for y in range(height):
        raw.append(0)
        for x in range(width):raw.extend((0,0,0,255) if (x,y) in black else (255,255,255,255) if (x,y) in halo else (0,0,0,0))
    def chunk(kind,data):return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',width,height,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(bytes(raw)))+chunk(b'IEND',b'')


def source_parts(records):
    return [[checked_point(*token.split(',')) for token in line.findtext(K+'coordinates','').split()]
            for mark,_ in records for line in mark.iter(K+'LineString')]


def copy_source(source):
    result=dict(source)
    # GPX coordinates are immutable input here; share them between undo states.
    result['checkpoints']=copy.deepcopy(source.get('checkpoints',[]))
    result['guides']=list(source.get('guides',[]))
    return result


def add_directions(model,records,spacing=1000,replace=True,source=None,replace_group=None):
    markers,total=direction_stations(records,spacing)
    root=copy.deepcopy(model.root);marks=list(root.iter(K+'Placemark'))
    modes={new:model.modes[old] for old,new in zip(model.marks,marks) if old in model.modes}
    if replace or replace_group is not None:
        parents={c:p for p in root.iter() for c in p}
        for mark in marks:
            identifier=mark.get('id','')
            generated=identifier.startswith(PREFIX)
            old_group=identifier[len(PREFIX):].split('-')[0] if generated else ''
            if generated and (replace or old_group==replace_group or (replace_group=='legacy' and old_group not in model.direction_sources)):
                parents[mark].remove(mark);modes.pop(mark,None)
    folder=model.ensure_folder(root,LAYER);new=[];resources=[]
    group=uuid.uuid4().hex
    source_info=source or {}
    turnarounds=source_info.get('turnarounds',[])
    if source_info.get('turnaround') is not None:
        turnarounds=[source_info['turnaround']]
    base=str(Path(model.kml_name).parent).replace('\\','/')
    from collections import Counter
    locations=Counter(tuple(round(x,6) for x in pt[:2]) for _,pt,_ in markers)
    for distance,point,angle in markers:
        if source_info.get('closed_loop') and distance>0 and abs(distance-total)<.001 and meters(point,markers[0][1])<.01:
            continue  # The start marker also marks the finish of a closed loop.
        label=chainage(distance);png=marker_png(angle,label)
        name='kmz-direction-v2-'+hashlib.sha256(png).hexdigest()+'.png'
        href='files/'+name;path=href if base=='.' else base+'/'+href
        resources.append((zipfile.ZipInfo(path),png))
        mark=ET.SubElement(folder,K+'Placemark',{'id':PREFIX+group+'-'+uuid.uuid4().hex})
        at_turn=any(abs(distance-turn)<.01 for turn in turnarounds)
        ET.SubElement(mark,K+'name').text=label+' km'+(' · nawrót' if at_turn else '')
        style=ET.SubElement(mark,K+'Style');icon=ET.SubElement(style,K+'IconStyle')
        ET.SubElement(icon,K+'scale').text='1'
        ET.SubElement(icon,K+'color').text='ffffffff'
        ET.SubElement(ET.SubElement(icon,K+'Icon'),K+'href').text=href
        # In a return series, anchor each icon to the right of travel in
        # screen coordinates. Both passes keep their true map coordinates.
        x,y=.5,.75
        if (turnarounds or locations[tuple(round(x,6) for x in point[:2])]>1) and not at_turn:
            side=.48
            start_angle=markers[0][2]
            if distance>0 and abs(distance-total)<.01 and math.cos(angle-start_angle)>.5 and meters(point,markers[0][1])<.01:
                # An interior start can be reached again from the same heading.
                # Leave the zero marker accessible when the final km is exact.
                side=-side
            x=.5-side*math.cos(angle)
            y=.5+side*math.sin(angle)
        ET.SubElement(icon,K+'hotSpot',{'x':f'{x:.6g}','y':f'{y:.6g}','xunits':'fraction','yunits':'fraction'})
        # Digits are embedded in the PNG, so viewers cannot rotate/hide the label.
        ET.SubElement(ET.SubElement(style,K+'LabelStyle'),K+'scale').text='0'
        ET.SubElement(ET.SubElement(mark,K+'Point'),K+'coordinates').text=','.join(format(v,'.12g') for v in point)
        modes[mark]=();new.append(mark)
    model.commit(root,modes)
    source=copy_source(source) if source is not None else dict(parts=source_parts(records),corrected=False,tolerance=15,checkpoints=[],guides=[])
    source['spacing']=spacing
    model.direction_sources[group]=source
    roots=[model.root]+[state[0] for state in model.undo_stack+model.redo_stack]
    live={mark.get('id','')[len(PREFIX):].split('-')[0] for root_ in roots for mark in root_.iter(K+'Placemark') if mark.get('id','').startswith(PREFIX)}
    model.direction_sources={key:value for key,value in model.direction_sources.items() if key in live}
    existing={info.filename for info,data in model.members}
    for info,data in resources:
        if info.filename not in existing:model.members.append((info,data));existing.add(info.filename)
    return {model.marks.index(m) for m in new},total



START_HINT = tr('Na mapie przeciągnij strzałkę „0 km” w dowolne miejsce na trasie. Program przeliczy kilometraż od nowego startu.')


def direction_help(parent, explanation):
    box = ttk.Frame(parent, padding=(0, 6))
    for title, text in (
        (tr('Jak powstaje kilometraż?'), explanation),
        (tr('Gdzie zobaczysz strzałki?'), tr('W warstwie „Kierunek trasy” pojawią się czarne strzałki z odległością od startu. Domyślnie co 1 km. Kolory linii pozostaną bez zmian.')),
        (tr('Jak zmienić start?'), START_HINT + tr(' Na pętli zachowasz cały obwód. Przy przejeździe w jedną stronę odległość będzie liczona od nowego startu do końca linii.')),
    ):
        ttk.Label(box, text=title, style='Section.TLabel').pack(anchor='w', pady=(6, 2))
        ttk.Label(box, text=text, wraplength=480, justify='left').pack(anchor='w')
    return box


class DirectionSettings(simpledialog.Dialog):
    def __init__(self,parent,has_map=False):
        self.has_map=has_map
        super().__init__(parent,tr('Kierunek trasy i kilometraż z GPX'))
    def body(self,master):
        self.path=tk.StringVar();self.spacing=tk.StringVar(value='1000');self.replace=tk.BooleanVar(value=True)
        self.corrected=tk.BooleanVar(value=self.has_map);self.tolerance=tk.StringVar(value='15')
        ttk.Label(master,text=tr('Wybierz plik GPX z zapisem przejazdu.'),wraplength=490).grid(row=0,column=0,columnspan=2,sticky='w',pady=8)
        ttk.Entry(master,textvariable=self.path,width=58).grid(row=1,column=0,sticky='ew')
        ttk.Button(master,text=tr('Wybierz GPX…'),command=self.browse).grid(row=1,column=1,padx=6)
        ttk.Label(master,text=tr('Odstęp między strzałkami (m):')).grid(row=2,column=0,sticky='w',pady=(12,0))
        entry=ttk.Spinbox(master,from_=100,to=10000,increment=100,textvariable=self.spacing,width=12);entry.grid(row=3,column=0,sticky='w',pady=4)
        ttk.Checkbutton(master,text=tr('Zastąp wcześniejsze oznaczenia kierunku w tej mapie'),variable=self.replace).grid(row=4,column=0,columnspan=2,sticky='w',pady=8)
        ttk.Checkbutton(master,text=tr('Licz dystans po poprawionej trasie KMZ'),variable=self.corrected,state='normal' if self.has_map else 'disabled').grid(row=5,column=0,columnspan=2,sticky='w',pady=4)
        row=ttk.Frame(master);row.grid(row=6,column=0,columnspan=2,sticky='w')
        ttk.Label(row,text=tr('Tolerancja dopasowania GPX do mapy (m):')).pack(side='left')
        ttk.Spinbox(row,from_=2,to=50,textvariable=self.tolerance,width=6).pack(side='left',padx=8)
        direction_help(master, tr('GPX wyznacza kierunek i kolejność przejazdu. Jeśli wybierzesz liczenie po KMZ, program pominie objazdy usunięte z mapy. W przeciwnym razie zmierzy ślad GPX.')).grid(row=7,column=0,columnspan=2,sticky='w')
        return entry
    def browse(self):
        path=filedialog.askopenfilename(parent=self,title=tr('Wybierz oryginalny GPX'),filetypes=[('Ślad GPX','*.gpx')])
        if path:self.path.set(path)
    def validate(self):
        try:
            path=Path(self.path.get());spacing=float(self.spacing.get().replace(',','.'))
            if path.suffix.lower()!='.gpx' or not path.is_file():raise ValueError(tr('Wybierz istniejący plik GPX.'))
            if not math.isfinite(spacing) or not 100<=spacing<=10000:raise ValueError('Podaj odstęp od 100 do 10 000 metrów.')
            self.records,_=parse_routes(path);direction_stations(self.records,spacing)
            tolerance=float(self.tolerance.get().replace(',','.'))
            if not math.isfinite(tolerance) or not 2<=tolerance<=50:raise ValueError('Tolerancja musi wynosić od 2 do 50 m.')
        except Exception as error:messagebox.showerror(tr('Oznaczenia kierunku'),str(error),parent=self);return False
        return True
    def apply(self):self.result=self.records,float(self.spacing.get().replace(',','.')),self.replace.get(),self.corrected.get(),float(self.tolerance.get().replace(',','.'))


class LineDirectionSettings(simpledialog.Dialog):
    def __init__(self,parent,name,closed=False):
        self.line_name=name
        self.closed=closed
        super().__init__(parent,tr('Kilometraż linii lub pętli'))

    def body(self,master):
        self.reverse=tk.BooleanVar(master)
        self.out_and_back=tk.BooleanVar(master,value=not self.closed)
        ttk.Label(master,text=self.line_name,wraplength=420).pack(anchor='w',pady=(0,8))
        ttk.Label(master,text=tr('Odstęp między strzałkami (m):')).pack(anchor='w')
        self.spacing=ttk.Spinbox(master,from_=100,to=10000,increment=100,width=10)
        self.spacing.set('1000')
        self.spacing.pack(anchor='w',pady=(4,8))
        ttk.Checkbutton(master,text=tr('Przejazd tam i z powrotem'),variable=self.out_and_back).pack(anchor='w')
        ttk.Checkbutton(master,text=tr('Odwróć kierunek'),variable=self.reverse).pack(anchor='w')
        direction_help(master, tr('Program liczy dystans wzdłuż zaznaczonych linii bez pliku GPX. „Odwróć kierunek” zmienia kierunek jazdy. „Przejazd tam i z powrotem” dolicza powrót tą samą drogą.')).pack(anchor='w')
        return self.spacing

    def validate(self):
        try:
            spacing=float(self.spacing.get().replace(',','.'))
            if 100<=spacing<=10000:return True
        except ValueError:pass
        messagebox.showinfo(tr('Odstęp'),tr('Podaj odstęp od 100 do 10 000 m.'),parent=self)
        return False

    def apply(self):
        self.result=float(self.spacing.get().replace(',','.')),self.reverse.get(),self.out_and_back.get()


def join_route_parts(parts):
    """Follow uniquely paired endpoints, reversing the parts when necessary."""
    if len(parts)==1:return list(parts[0])
    endpoints=[endpoint for part in parts for endpoint in (part[0],part[-1])]
    exact=[[] for _ in endpoints]
    nearby=[[] for _ in endpoints]
    for i,point in enumerate(endpoints):
        for j in range(i+1,len(endpoints)):
            if i//2==j//2:continue
            distance=meters(point,endpoints[j])
            if distance<=2:
                matches=exact if distance<=.01 else nearby
                matches[i].append(j)
                matches[j].append(i)
    joins={}
    for i in range(len(endpoints)):
        candidates=exact[i] or nearby[i]
        if len(candidates)>1:
            raise ValueError('Przy jednym z końców odcinków jest kilka połączeń. Zaznacz tylko odcinki wybranego przebiegu.')
        if candidates:joins[i]=candidates[0]
    if any(joins.get(j)!=i for i,j in joins.items()):
        raise ValueError('Nie można jednoznacznie połączyć końców zaznaczonych odcinków.')
    ends=[i for i in range(len(endpoints)) if i not in joins]
    if len(ends) not in (0,2):
        raise ValueError('Zaznaczone odcinki mają przerwy. Ich końce muszą się stykać lub dzielić je maksymalnie 2 m.')

    current=ends[0] if ends else 0
    ordered=[]
    visited=set()
    while current is not None and current//2 not in visited:
        index=current//2
        part=parts[index] if current%2==0 else list(reversed(parts[index]))
        ordered.extend(part[1:] if ordered and ordered[-1]==part[0] else part)
        visited.add(index)
        current=joins.get(current^1)
    if len(visited)!=len(parts):
        raise ValueError('Zaznaczone odcinki tworzą więcej niż jedną trasę. Zaznacz tylko jedną pętlę lub linię.')
    if not ends and ordered[-1]!=ordered[0]:ordered.append(ordered[0])
    return ordered


def create_line_directions(host):
    if host.document_busy():return
    model=host.map
    selected=host.checked or host.operation_ids()
    rows=[row for row in model.rows if row['id'] in selected and row['groupable']] if model else []
    if not rows:
        messagebox.showinfo(tr('Kilometraż linii lub pętli'),tr('Podświetl jeden odcinek albo zaznacz ptaszkami lub prostokątem odcinki jednej trasy.'),parent=host)
        return
    try:
        from track_match import points
        parts=[]
        for row in rows:
            restored,legacy=model.solid_parts(model.marks[row['id']])
            lines=[line for line,_ in restored if not is_arrow(line)]
            if legacy and lines:
                raise ValueError('Zaznaczenie zawiera linię przerywaną bez zapisanego pełnego przebiegu.')
            parts.extend(points(line) for line in lines)
        if not parts:raise ValueError('W zaznaczeniu nie ma odcinków trasy.')
        coords=join_route_parts(parts)
        closed=meters(coords[0],coords[-1])<=.001
        name=rows[0]['name'] if len(rows)==1 else f'Zaznaczone odcinki: {len(rows)}'
        settings=LineDirectionSettings(host,name,closed).result
        if settings is None:return
        spacing,reverse,out_and_back=settings
        if reverse:coords.reverse()
        length=sum(meters(a,b) for a,b in zip(coords,coords[1:]))
        traveled=coords+coords[-2::-1] if out_and_back else coords
        records=[route_record(name,'',[make_line(traveled)],(True,))]
        source=dict(parts=[traveled],line_points=coords,direct_line=True,out_and_back=out_and_back,
                    closed_loop=closed and not out_and_back,turnarounds=[length] if out_and_back else [])
        ids,total=add_directions(model,records,spacing,replace=False,source=source)
        host.map_view.show_directions.set(True)
        host.checked.clear();host.layer.current(0);host.query.set('');host.refresh()
        direction_status(host,ids,total,{})
    except (ValueError,StopIteration) as error:
        messagebox.showerror(tr('Nie udało się dodać kilometrażu'),str(error),parent=host)


def create_directions(host):
    if host.document_busy():return
    has_map=host.map is not None and any(row['groupable'] for row in host.map.rows)
    settings=DirectionSettings(host,has_map).result
    if settings is None:return
    records,spacing,replace,corrected,tolerance=settings
    try:
        if host.map is None:host.new_document()
        source=dict(parts=source_parts(records),corrected=corrected,tolerance=tolerance,checkpoints=[],guides=[])
        prepared=prepare_directions(host,source)
        if prepared is None:return
        ordered,info=prepared;source['guides']=info.get('guides',[])
        ids,total=add_directions(host.map,ordered,spacing,replace,source=source)
        host.map_view.show_directions.set(True)
        host.checked.clear();host.layer.current(0);host.query.set('');host.refresh()
        direction_status(host,ids,total,info)
        if len(host.map.rows)==len(ids):host.map_view.fit_all()
    except Exception as error:messagebox.showerror(tr('Nie udało się dodać kierunku'),str(error),parent=host)


def prepare_directions(host,source):
    records=[route_record('Kierunek','',[make_line(part) for part in source['parts']],[True]*len(source['parts']))]
    if not source.get('corrected'):return records,{}
    from direction_match import corrected_direction_records
    from track_match_ui import MatchProgress
    model=host.map;root=model.root;host.busy=True
    try:
        host.update_count()
        progress=MatchProgress(host,model,None,None,None,
            job=lambda cancel,update:corrected_direction_records(model,records,source.get('tolerance',15),cancel,update,source.get('checkpoints',[])))
        progress.title('Kierunek i kilometraż poprawionej trasy');host.wait_window(progress)
    finally:host.busy=False;host.update_count()
    if progress.error:raise ValueError(progress.error)
    if progress.result is None:return None
    if host.map is not model or model.root is not root:raise ValueError('Mapa zmieniła się podczas obliczeń. Spróbuj ponownie.')
    return progress.result


def direction_status(host,ids,total,info):
    text=f'Oznaczenia: {len(ids)}. Kilometraż od początku trasy: {total/1000:.3f} km.'
    if info:
        text+=f" Oryginalny GPX: {info['gpx_m']/1000:.3f} km."
        if info.get('unconnected',0):text+=f" Rozłączne fragmenty mapy: {info['unconnected']} — odstępów między nimi nie doliczono."
    host.status.configure(text=text+' Zmiany są w pamięci; możesz je cofnąć.')


def line_start_at(source,point):
    from track_match import Path as TrackPath,Projection

    out_and_back=source.get('out_and_back',source.get('turnaround') is not None)
    coords=source.get('line_points')
    if coords is None:
        coords=source['parts'][0]
        if out_and_back:
            # Alpha 76 stored the outward and return legs as one palindrome.
            coords=coords[:(len(coords)+1)//2]
    projection=Projection(point)
    line=TrackPath(coords,projection)
    if line.total<=.001:raise ValueError(tr('Linia ma zerową długość.'))
    _,start,_,_=line.project((0,0))

    head=line.clip(0,start)
    tail=line.clip(start,line.total)
    closed=meters(coords[0],coords[-1])<.001
    if out_and_back:
        legs=[tail,list(reversed(line.points)),head]
    elif closed:
        legs=[tail,head]
    else:
        legs=[tail]
    parts=[]
    lengths=[]
    for leg in legs:
        length=sum(meters(a,b) for a,b in zip(leg,leg[1:]))
        if length>.001:
            parts.append(leg)
            lengths.append(length)
    if not parts:raise ValueError('Wybierz początek przed końcem linii.')

    updated=copy_source(source)
    updated.pop('turnaround',None)
    updated.update(line_points=coords,parts=parts,out_and_back=out_and_back,
                   turnarounds=[sum(lengths[:i]) for i in range(1,len(lengths))] if out_and_back else [])
    records=[route_record('Kilometraż linii','',[make_line(part) for part in parts],[True]*len(parts))]
    return records,updated


def gpx_start_at(records, source):
    """Shift the distance origin without editing the GPX or bridging track gaps."""
    from track_match import Path as TrackPath, Projection
    point = source['start_point']
    projection = Projection(point)
    paths = [TrackPath(part, projection) for part in source_parts(records) if len(part) >= 2]
    paths = [p for p in paths if p.total > .001]
    if not paths:
        raise ValueError('Brak trasy do ustawienia startu.')
    _, index, station = min((distance, i, s) for i, path in enumerate(paths)
                            for distance, s, _, _ in [path.project((0, 0))])
    path = paths[index]
    head = path.clip(0, station)
    tail = path.clip(station, path.total)
    parts = [p.points for p in paths]
    before = parts[:index] + [head]
    after = [tail] + parts[index+1:]
    def length(legs):
        return sum(meters(a,b) for leg in legs for a,b in zip(leg,leg[1:]))
    total = length(parts)
    closed = meters(parts[0][0], parts[-1][-1]) <= min(15, total*.02)
    source.update(start_offset=length(before), full_length=total, closed_loop=closed)
    legs = after + before if closed else after
    lines = [make_line(part) for part in legs if length([part]) > .001]
    if not lines:
        raise ValueError('Wybierz start przed końcem trasy.')
    return [route_record('Kilometraż GPX', '', lines, (True,)*len(lines))]


def recalculate_direction_drop(host,index,lon,lat):
    """A dragged marker is a route checkpoint, not a fixed old km label."""
    if host.document_busy() or host.map is None:return
    model=host.map;mark=model.marks[index];identifier=mark.get('id','')
    if not identifier.startswith(PREFIX):return
    group=identifier[len(PREFIX):].split('-')[0]
    stored=model.direction_sources.get(group)
    moving_start = mark.findtext(K+'name','') == '0 km'
    if stored and moving_start and not stored.get('direct_line'):
        try:
            source = copy_source(stored)
            source['start_point'] = checked_point(lon,lat)
            prepared = prepare_directions(host, source)
            if prepared is None:
                return
            ordered, info = prepared
            source['guides'] = info.get('guides', [])
            shifted = gpx_start_at(ordered, source)
            ids,total = add_directions(model,shifted,source['spacing'],False,source=source,replace_group=group)
            host.checked.clear()
            host.refresh()
            direction_status(host,ids,total,info)
        except ValueError as error:
            messagebox.showerror(tr('Nie udało się ustawić początku'),str(error),parent=host)
        return
    if not any(row['groupable'] for row in model.rows):
        messagebox.showinfo('Kierunek trasy','Do przeliczania po przeciągnięciu potrzebne są odcinki trasy w bieżącym KMZ.',parent=host);return
    if stored and stored.get('direct_line'):
        if mark.findtext(K+'name','')!='0 km':
            host.status.configure(text=tr('Aby zmienić początek kilometrażu tej linii, przeciągnij strzałkę 0 km.'))
            return
        try:
            records,updated=line_start_at(stored,checked_point(lon,lat))
            ids,total=add_directions(model,records,updated['spacing'],False,source=updated,replace_group=group)
            if updated.get('shared_ride'):model.prepared=(model.root,[[pt for part in updated['parts'] for pt in part]],int(not updated.get('closed_loop')))
            host.checked.clear()
            host.refresh()
            direction_status(host,ids,total,{})
        except ValueError as error:
            messagebox.showerror(tr('Nie udało się ustawić początku'),str(error),parent=host)
        return
    source=copy_source(stored) if stored else None
    try:
        if not source:
            path=filedialog.askopenfilename(parent=host,title=tr('Starsze oznaczenia — wybierz oryginalny GPX do przeliczenia'),filetypes=[('Ślad GPX','*.gpx')])
            if not path:return
            records,_=parse_routes(path);values=[]
            for candidate in model.marks:
                if candidate.get('id','').startswith(PREFIX):
                    try:values.append(float(candidate.findtext(K+'name','').split()[0].replace(',','.'))*1000)
                    except (ValueError,IndexError):pass
            distances=sorted(set(values));steps=[b-a for a,b in zip(distances,distances[1:]) if b-a>=99]
            source=dict(parts=source_parts(records),spacing=min(steps) if steps else 1000,tolerance=15,checkpoints=[],guides=[])
            group='legacy'
        row=next(row for row in model.rows if row['id']==index);old=row['point']
        label=mark.findtext(K+'name','').split()[0].replace(',','.')
        try:station=float(label)*1000
        except ValueError:raise ValueError('Strzałka nie ma poprawnego oznaczenia kilometrażu.')
        station += source.get('start_offset', 0)
        if source.get('closed_loop') and source.get('full_length'):
            station %= source['full_length']
        guides=source.get('guides',[])
        if guides:
            stations=[value[0] for value in guides];i=max(0,min(len(guides)-2,bisect.bisect_right(stations,station)-1))
            a,b=guides[i:i+2];f=max(0,min(1,(station-a[0])/max(.001,b[0]-a[0])))
            guide=a[1]+(b[1]-a[1])*f
        else:guide=station
        checkpoint=dict(guide=guide,point=(lon,lat),old=old)
        # Replacing a nearby control avoids building an ever-growing set of
        # conflicting constraints when the same marker is dragged repeatedly.
        source['checkpoints']=[p for p in source.get('checkpoints',[]) if abs(p['guide']-guide)>source['spacing']*.4]+[checkpoint]
        source['corrected']=True
        prepared=prepare_directions(host,source)
        if prepared is None:return
        ordered,info=prepared;source['guides']=info.get('guides',[])
        if source.get('start_point'):
            ordered = gpx_start_at(ordered, source)
        ids,total=add_directions(model,ordered,source['spacing'],False,source=source,replace_group=group)
        host.checked.clear();host.map_view.show_directions.set(True);host.refresh()
        direction_status(host,ids,total,info)
    except Exception as error:messagebox.showerror(tr('Nie udało się przeliczyć kilometrażu'),str(error),parent=host)
