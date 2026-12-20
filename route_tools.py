"""Local route import and double chevron geometry; standard library only."""
import bisect
import copy
import math
from pathlib import Path
import uuid
import xml.etree.ElementTree as ET

K = '{http://www.opengis.net/kml/2.2}'
GX = '{http://www.google.com/kml/ext/2.2}'
ARROW_PREFIX = 'kmz-editor-arrow-'
R = 6371008.8


def is_arrow(line):
    return line.get('id','').startswith(ARROW_PREFIX)


def local(element):
    return element.tag.rsplit('}',1)[-1] if isinstance(element.tag,str) else ''


def children(element,name):
    return [child for child in element if local(child)==name]


def child_text(element,name,default=''):
    matches = children(element,name)
    return (matches[0].text or '') if matches else default


def checked_point(lon,lat,ele=0):
    try:
        point = float(lon),float(lat),float(ele)
    except (ValueError,TypeError):
        raise ValueError('Brak lub nieprawidłowy zapis współrzędnych.') from None
    if not all(math.isfinite(x) for x in point) or not -180<=point[0]<=180 or not -90<=point[1]<=90:
        raise ValueError('Nieprawidłowe współrzędne w importowanym pliku.')
    return point


def make_line(points,template=None):
    line = ET.Element(K+'LineString')
    ET.SubElement(line,K+'tessellate').text = '1'
    mode = None if template is None else template.find(K+'altitudeMode')
    ET.SubElement(line,K+'altitudeMode').text = mode.text if mode is not None else 'clampToGround'
    ET.SubElement(line,K+'coordinates').text = '\n'+'\n'.join(','.join(format(x,'.12f').rstrip('0').rstrip('.') or '0' for x in p) for p in points)+'\n'
    return line


def route_record(name,description,parts,flags):
    mark = ET.Element(K+'Placemark')
    ET.SubElement(mark,K+'name').text = name
    if description:
        ET.SubElement(mark,K+'description').text = description
    if len(parts)==1:
        mark.append(parts[0])
    else:
        geometry = ET.SubElement(mark,K+'MultiGeometry')
        geometry.extend(parts)
    return mark,tuple(flags)


def parse_routes(filename):
    path = Path(filename)
    if path.stat().st_size>100*1024*1024:
        raise ValueError('Plik przekracza limit importu 100 MB.')
    root = ET.parse(path).getroot()
    records, skipped, points_total = [],0,0
    resources={}
    resource_names={}
    kind = local(root)
    if kind == 'gpx':
        for node in root:
            typ = local(node)
            if typ=='wpt':
                point=checked_point(node.get('lon'),node.get('lat'),child_text(node,'ele','0') or '0')
                pm=ET.Element(K+'Placemark')
                ET.SubElement(pm,K+'name').text=child_text(node,'name').strip() or f'{path.stem} — punkt {len(records)+1}'
                description=child_text(node,'desc')
                if description:ET.SubElement(pm,K+'description').text=description
                geometry=ET.SubElement(pm,K+'Point');ET.SubElement(geometry,K+'coordinates').text=','.join(str(v) for v in point)
                records.append((pm,()));points_total+=1
                continue
            if typ not in ('trk','rte'):continue
            segments = children(node,'trkseg') if typ=='trk' else [node]
            parts = []
            for segment in segments:
                points = []
                for p in children(segment,'trkpt' if typ=='trk' else 'rtept'):
                    points.append(checked_point(p.get('lon'),p.get('lat'),child_text(p,'ele','0') or '0'))
                if len(points)>=2 and any(meters(a,b)>0 for a,b in zip(points,points[1:])):
                    parts.append(make_line(points))
                    points_total += len(points)
                else:
                    skipped += 1
            if parts:
                name = child_text(node,'name').strip() or f'{path.stem} — trasa {len(records)+1}'
                records.append(route_record(name,child_text(node,'desc'),parts,[True]*len(parts)))
    elif kind == 'kml':
        from icons import point_style
        from types import SimpleNamespace
        from urllib.parse import urlparse,unquote
        style_model=SimpleNamespace(styles={e.get('id'):e for e in root.iter() if e.get('id')})
        for mark in root.iter():
            if local(mark)!='Placemark':
                continue
            parts = []
            for geometry in mark.iter():
                if local(geometry)=='LineString':
                    points = []
                    for token in child_text(geometry,'coordinates').split():
                        values = token.split(',')
                        if len(values) not in (2,3):
                            raise ValueError('Nieprawidłowy zapis współrzędnych KML.')
                        points.append(checked_point(values[0],values[1],values[2] if len(values)==3 else 0))
                    if len(points)>=2 and any(meters(a,b)>0 for a,b in zip(points,points[1:])):
                        line = make_line(points,geometry)
                        if is_arrow(geometry):
                            line.set('id',ARROW_PREFIX+uuid.uuid4().hex)
                        parts.append(line)
                        points_total += len(points)
                    else:
                        skipped += 1
                elif geometry.tag==GX+'Track':
                    points = []
                    for coord in geometry.findall(GX+'coord'):
                        values = (coord.text or '').split()
                        if len(values)!=3:
                            raise ValueError('Nieprawidłowy zapis gx:Track w KML.')
                        points.append(checked_point(*values))
                    if len(points)>=2 and any(meters(a,b)>0 for a,b in zip(points,points[1:])):
                        parts.append(make_line(points))
                        points_total += len(points)
            if parts:
                name = child_text(mark,'name').strip() or f'{path.stem} — trasa {len(records)+1}'
                base_count=sum(not is_arrow(part) for part in parts)
                flags = [False if is_arrow(part) else (True if base_count==1 else None) for part in parts]
                # gx:Track segments are continuous even when there are several.
                if any(e.tag==GX+'Track' for e in mark.iter()):
                    flags = [not is_arrow(part) for part in parts]
                records.append(route_record(name,child_text(mark,'description'),parts,flags))
            else:
                point_nodes=[p for p in mark.iter() if local(p)=='Point']
                if len(point_nodes)==1 and not any(local(p)=='Polygon' for p in mark.iter()):
                    tokens=child_text(point_nodes[0],'coordinates').split()
                    if len(tokens)!=1:raise ValueError('Nieprawidłowy punkt KML.')
                    point=checked_point(*map(float,tokens[0].split(',')))
                    pm=ET.Element(K+'Placemark')
                    ET.SubElement(pm,K+'name').text=child_text(mark,'name').strip() or f'{path.stem} — punkt {len(records)+1}'
                    description=child_text(mark,'description')
                    if description:ET.SubElement(pm,K+'description').text=description
                    geometry=ET.SubElement(pm,K+'Point');ET.SubElement(geometry,K+'coordinates').text=','.join(str(v) for v in point)
                    icon=point_style(style_model,mark)
                    href=icon['href']
                    if href and not urlparse(href).scheme:
                        image=(path.parent/unquote(href)).resolve()
                        if image.is_relative_to(path.parent.resolve()) and image.is_file() and image.stat().st_size<=2*1024*1024:
                            if image in resource_names:href=resource_names[image]
                            else:
                                data=image.read_bytes()
                                if data.startswith((b'\x89PNG',b'GIF87a',b'GIF89a')):
                                    href='images/kmz-import-icon-'+uuid.uuid4().hex+image.suffix.lower();resources[href]=data;resource_names[image]=href
                    inline=ET.Element(K+'Style');pm.insert(list(pm).index(geometry),inline);style=ET.SubElement(inline,K+'IconStyle')
                    ET.SubElement(style,K+'color').text=icon['kml_color']
                    ET.SubElement(style,K+'scale').text=str(icon['scale'])
                    if href:ET.SubElement(ET.SubElement(style,K+'Icon'),K+'href').text=href
                    records.append((pm,()));points_total+=1
                else:skipped += 1
    else:
        raise ValueError('Wybierz plik GPX lub KML zawierający trasy.')
    if not records:
        raise ValueError('Nie znaleziono poprawnych tras ani punktów. Obszary nie są importowane.')
    return records,{'objects':len(records),'parts':sum(len(list(p.iter(K+'LineString')))+len(list(p.iter(K+'Point'))) for p,_ in records),
                    'points':points_total,'skipped':skipped,'resources':resources}


def meters(a,b):
    x,y = math.radians(a[1]),math.radians(b[1])
    h = math.sin((y-x)/2)**2+math.cos(x)*math.cos(y)*math.sin(math.radians(b[0]-a[0])/2)**2
    return 2*R*math.asin(min(1,math.sqrt(h)))


class ArrowObstacles:
    """Geographic segment grid shared by all arrow placements in one operation."""
    step = .001

    def __init__(self, lines=()):
        self.grid = {}
        self.long_segments = []
        for line in lines:
            self.add(line)

    def cells(self, box):
        x0,y0,x1,y1 = (math.floor(v/self.step) for v in box)
        for x in range(x0,x1+1):
            for y in range(y0,y1+1):
                yield x,y

    def add(self, line):
        points = [tuple(map(float,t.split(',')[:2])) for t in line.findtext(K+'coordinates','').split()]
        for a,b in zip(points,points[1:]):
            item = (line,a,b)
            box = min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1])
            if (int((box[2]-box[0])/self.step)+2)*(int((box[3]-box[1])/self.step)+2)>4096:
                self.long_segments.append(item)
            else:
                for cell in self.cells(box):
                    self.grid.setdefault(cell,[]).append(item)

    def nearby(self, box, source,exclude=()):
        seen = set()
        for items in [self.long_segments]+[self.grid.get(cell,()) for cell in self.cells(box)]:
            for item in items:
                key = (id(item[0]),item[1],item[2])
                if item[0] is not source and item[0] not in exclude and key not in seen:
                    seen.add(key)
                    yield item[1:]


def segment_distance(a,b,c,d):
    def cross(p,q,r):
        return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
    def point_distance(p,q,r):
        dx,dy=r[0]-q[0],r[1]-q[1]
        t=max(0,min(1,((p[0]-q[0])*dx+(p[1]-q[1])*dy)/max(1e-20,dx*dx+dy*dy)))
        return math.hypot(p[0]-q[0]-t*dx,p[1]-q[1]-t*dy)
    if (max(a[0],b[0])>=min(c[0],d[0]) and max(c[0],d[0])>=min(a[0],b[0]) and
        max(a[1],b[1])>=min(c[1],d[1]) and max(c[1],d[1])>=min(a[1],b[1]) and
        cross(a,b,c)*cross(a,b,d)<=0 and cross(c,d,a)*cross(c,d,b)<=0):
        return 0
    return min(point_distance(a,c,d),point_distance(b,c,d),point_distance(c,a,b),point_distance(d,a,b))


def route_arrows(line,spacing,size,reverse=False,variant=1,obstacles=None):
    """Fit complete, rigid arrow symbols to locally gentle stretches of a route.

    Sharp corners are avoided by moving the whole symbol within its spacing slot.
    Geometry of the source is never edited.
    """
    if variant not in (1,2):
        raise ValueError('Wybierz wariant strzałek 1 lub 2.')
    points = []
    for token in line.findtext(K+'coordinates','').split():
        values = token.split(',')
        if len(values) not in (2,3):
            raise ValueError('Nieprawidłowe współrzędne trasy.')
        point = checked_point(values[0],values[1],values[2] if len(values)==3 else 0)
        if not points or meters(points[-1],point)>.001:
            points.append(point)
    if reverse:
        points.reverse()
    if len(points)<2:
        raise ValueError('Trasa musi mieć przynajmniej dwa różne punkty.')
    cosine = math.cos(math.radians(sum(p[1] for p in points)/len(points)))
    if abs(cosine)<1e-6:
        raise ValueError('Strzałki przy biegunie nie są obsługiwane.')
    origin_lon,origin_lat = points[0][:2]
    xy = [(math.radians(p[0]-origin_lon)*R*cosine,math.radians(p[1]-origin_lat)*R) for p in points]
    cumulative = [0.0]
    for a,b in zip(points,points[1:]):
        cumulative.append(cumulative[-1]+meters(a,b))
    total = cumulative[-1]
    count = max(1,int(total/spacing)-1)
    if count>5000:
        raise ValueError('Za dużo strzałek na jednej części trasy. Zwiększ odstęp.')
    interval = total/(count+1)
    nominal_depth = size
    accepted_positions = []
    accepted_boxes = []
    own_heads=set()
    spatial = {}
    cell_size = max(10,size*4)

    def at(distance):
        distance = max(0,min(total,distance))
        j = min(len(points)-2,max(0,bisect.bisect_right(cumulative,distance)-1))
        fraction = (distance-cumulative[j])/(cumulative[j+1]-cumulative[j])
        x = xy[j][0]+(xy[j+1][0]-xy[j][0])*fraction
        y = xy[j][1]+(xy[j+1][1]-xy[j][1])*fraction
        altitude = points[j][2]+(points[j+1][2]-points[j][2])*fraction
        return x,y,altitude

    def cells(box):
        for gx in range(math.floor(box[0]/cell_size),math.floor(box[2]/cell_size)+1):
            for gy in range(math.floor(box[1]/cell_size),math.floor(box[3]/cell_size)+1):
                yield gx,gy

    def placement(distance,depth):
        start,end = distance-depth,distance+depth*.3
        if start < -1e-7 or end > total+1e-7:
            return None
        a,b = at(start),at(end)
        dx,dy = b[0]-a[0],b[1]-a[1]
        chord = math.hypot(dx,dy)
        if chord<.001 or (end-start)/chord>1.025:
            return None
        ux,uy = dx/chord,dy/chord
        # Use all original vertices, not just segment bearings. Tiny GPS zigzags
        # are tolerated, but a corner across the symbol's footprint is rejected.
        first,last = bisect.bisect_right(cumulative,start),bisect.bisect_left(cumulative,end)
        tolerance = max(.2,min(2,depth*.1))
        for px,py in xy[first:last]:
            if abs((px-a[0])*uy-(py-a[1])*ux)>tolerance:
                return None
        geometry = []
        # Compact chevrons need an open angle; narrow long wings resemble
        # parallel paths rather than a direction symbol.
        half_width = depth*{1:.5,2:.65}[variant]
        for position in [distance]:
            tip = at(position)
            before,after = at(position-depth*.25),at(position+depth*.25)
            hx,hy = after[0]-before[0],after[1]-before[1]
            norm = math.hypot(hx,hy)
            if norm<.001 or (hx*ux+hy*uy)/norm<math.cos(math.radians(20)):
                return None
            wings = [(tip[0]-depth*ux-side*half_width*uy,
                      tip[1]-depth*uy+side*half_width*ux,tip[2]) for side in (1,-1)]
            geometry.append((wings[0],tip,wings[1]))
        vertices = [v for part in geometry for v in part]
        pad = max(.5,depth*.06)
        box = (min(p[0] for p in vertices)-pad,min(p[1] for p in vertices)-pad,
               max(p[0] for p in vertices)+pad,max(p[1] for p in vertices)+pad)
        if obstacles is not None:
            clearance = max(1.5,depth*.12)
            def geo(x,y):
                return origin_lon+math.degrees(x/(R*cosine)),origin_lat+math.degrees(y/R)
            lo=geo(box[0]-clearance,box[1]-clearance)
            hi=geo(box[2]+clearance,box[3]+clearance)
            for c,d in obstacles.nearby((*lo,*hi),line,own_heads):
                c,d=[(math.radians(p[0]-origin_lon)*R*cosine,math.radians(p[1]-origin_lat)*R) for p in (c,d)]
                if any(segment_distance(a,b,c,d)<clearance for part in geometry for a,b in zip(part,part[1:])):
                    return None
        return geometry,box

    def overlaps_accepted(box):
        nearby = set()
        for cell in cells(box):
            nearby.update(spatial.get(cell,()))
        for index in nearby:
            other = accepted_boxes[index]
            if box[0]<=other[2] and box[2]>=other[0] and box[1]<=other[3] and box[3]>=other[1]:
                return True
        return False

    result = []
    shifts = [0,.08,-.08,.16,-.16,.24,-.24,.32,-.32]
    for n in range(count):
        ideal = interval*(n+1)
        chosen = None
        for factor in ((1,.8,.6,.4,.25,.15,.1) if obstacles is not None else (1,.8,.6,.4)):
            depth = nominal_depth*factor
            if depth<min(.5,nominal_depth):
                continue
            minimum=depth
            maximum=total-depth*.3
            if minimum>maximum:continue
            route_fits=False
            for shift in shifts:
                distance = max(minimum,min(maximum,ideal+shift*interval))
                candidate = placement(distance,depth)
                if candidate is not None:
                    route_fits=True
                    if overlaps_accepted(candidate[1]) or any(abs(distance-other)<interval*.5 for other in accepted_positions[-3:]):
                        continue
                    chosen = candidate,distance
                    break
            if chosen is not None:
                break
            if route_fits:
                # Density must not silently override the requested head size.
                # A later slot can fit a full-size symbol instead.
                break
        if chosen is None:
            continue  # A missing marker is preferable to a distorted one at a tight corner.
        (geometry,box),distance = chosen
        index = len(accepted_boxes)
        accepted_boxes.append(box)
        accepted_positions.append(distance)
        for cell in cells(box):
            spatial.setdefault(cell,set()).add(index)
        for vertices in geometry:
            geo = [(origin_lon+math.degrees(x/(R*cosine)),origin_lat+math.degrees(y/R),altitude)
                   for x,y,altitude in vertices]
            arrow = make_line(geo,line)
            arrow.set('id',ARROW_PREFIX+uuid.uuid4().hex)
            result.append(arrow)
            if obstacles is not None:
                obstacles.add(arrow)
                own_heads.add(arrow)
    return result
