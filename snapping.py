"""Screen-distance snapping to real KML geometry, including segment interiors."""
import collections
import math
from map_view import project
from route_tools import K,R,is_arrow


def exact(point):
    return tuple(round(v,12) for v in point)


def connect_snapped_end(points,pin,at_start):
    """Remove a small overshoot while keeping the exact shared junction."""
    inward=list(points if at_start else reversed(points))
    if len(inward)<2:return points
    north=math.pi*R/180
    east=north*math.cos(math.radians(pin[1]))

    def local(point):
        return (point[0]-pin[0])*east,(point[1]-pin[1])*north

    original_offset=math.hypot(*local(inward[0]))
    best=None
    if original_offset>.01:
        # The router can end a little beyond a junction. Cut at the nearby
        # part of its approach instead of adding a short trip back to the pin.
        walked=0.
        for i,(a,b) in enumerate(zip(inward,inward[1:])):
            ax,ay=local(a);bx,by=local(b)
            dx,dy=bx-ax,by-ay
            length=math.hypot(dx,dy)
            if length<.001:continue
            fraction=max(0.,min(1.,-(ax*dx+ay*dy)/(length*length)))
            distance=math.hypot(ax+fraction*dx,ay+fraction*dy)
            if walked+fraction*length<=15 and distance<=1.5 and distance<original_offset-.01:
                if i+1<len(inward)-1 or math.hypot(bx,by)>.01:
                    if best is None or distance<best[0]-1e-6:best=distance,i
            walked+=length
            if walked>15:break
    elif len(inward)>=3:
        # Moving an existing endpoint can leave a tiny fold at its next vertex.
        ax,ay=local(inward[1]);bx,by=local(inward[2])
        dx,dy=bx-ax,by-ay
        length=math.hypot(dx,dy)
        if .01<math.hypot(ax,ay)<=7 and length>.01:
            fraction=-(ax*dx+ay*dy)/(length*length)
            if 0<fraction<=1 and math.hypot(ax+fraction*dx,ay+fraction*dy)<=1.5 and math.hypot(bx,by)>.01:
                best=0.,1

    if best is not None:
        remainder=inward[best[1]+1:]
        while len(remainder)>1 and math.hypot(*local(remainder[0]))<.01:
            remainder.pop(0)
        result=[pin]+remainder
    elif original_offset<=1.5:
        result=[pin]+inward[1:]
    else:
        result=[pin]+inward
    return result if at_start else list(reversed(result))


class SnapIndex:
    def __init__(self,model,excluded=None):
        self.paths=[]
        self.grid={}
        self.camera=None
        for row in model.rows:
            for part_index,line in enumerate(model.marks[row['id']].iter(K+'LineString')):
                if is_arrow(line) or excluded==(row['id'],part_index):
                    continue
                try:
                    points=[tuple(map(float,t.split(','))) for t in line.findtext(K+'coordinates','').split()]
                    if len(points)<2 or any(len(p) not in (2,3) or not all(math.isfinite(v) for v in p) for p in points):
                        continue
                    self.paths.append((row['id'],part_index,points,[project(*p[:2]) for p in points]))
                except (ValueError,TypeError):
                    continue

    @classmethod
    def sketch(cls, legs):
        index=cls.__new__(cls)
        index.paths=[]
        index.camera=None
        for number,points in legs:
            index.paths.append((-1,number,points,[project(*p[:2]) for p in points]))
        return index

    def prepare(self,view):
        w,h=view.canvas.winfo_width(),view.canvas.winfo_height()
        camera=(view.zoom,view.center,w,h)
        if camera==self.camera:
            return
        self.camera=camera
        self.grid=collections.defaultdict(list)
        scale=256*2**view.zoom
        left,top=view.center[0]*scale-w/2,view.center[1]*scale-h/2
        for path_index,(_,_,points,xy) in enumerate(self.paths):
            for j,(p,q) in enumerate(zip(xy,xy[1:])):
                ax,ay=p[0]*scale-left,p[1]*scale-top
                bx,by=q[0]*scale-left,q[1]*scale-top
                x0,x1=max(-24,min(ax,bx)-16),min(w+24,max(ax,bx)+16)
                y0,y1=max(-24,min(ay,by)-16),min(h+24,max(ay,by)+16)
                if x0>x1 or y0>y1:
                    continue
                record=(path_index,j,ax,ay,bx,by)
                for gx in range(math.floor(x0/32),math.floor(x1/32)+1):
                    for gy in range(math.floor(y0/32),math.floor(y1/32)+1):
                        self.grid[gx,gy].append(record)

    def find(self,view,x,y,radius=14):
        self.prepare(view)
        best=None
        vertex=None
        for path_index,j,ax,ay,bx,by in self.grid.get((math.floor(x/32),math.floor(y/32)),()):
            dx,dy=bx-ax,by-ay
            f=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/max(1e-20,dx*dx+dy*dy)))
            d=(x-ax-f*dx)**2+(y-ay-f*dy)**2
            if d<=radius**2 and (best is None or d<best[0]):
                best=(d,path_index,j,f)
            for px,py,fraction in ((ax,ay,0),(bx,by,1)):
                distance=(x-px)**2+(y-py)**2
                if distance<=8**2 and (vertex is None or distance<vertex[0]):
                    vertex=(distance,path_index,j,fraction)
        choice=vertex or best
        if choice is None:
            return None
        _,path_index,j,f=choice
        mark,part,points,_=self.paths[path_index]
        p,q=points[j:j+2]
        point=exact(tuple(a+(b-a)*f for a,b in zip(p,q)))
        return mark,part,j,point


def insert_junctions(marks,connections):
    """Insert a shared vertex into target paths, preserving all other vertices."""
    targets=collections.defaultdict(dict)
    for mark_index,part_index,segment,point in connections:
        targets[mark_index,part_index][segment,point]=point
    for (mark_index,part_index),entries in targets.items():
        line=list(marks[mark_index].iter(K+'LineString'))[part_index]
        coords=line.find(K+'coordinates')
        tokens=coords.text.split()
        points=[tuple(map(float,t.split(','))) for t in tokens]
        additions=collections.defaultdict(list)
        for (segment,point) in entries:
            if not 0<=segment<len(points)-1:
                raise ValueError('Docelowa linia zmieniła się. Rozpocznij edycję ponownie.')
            p,q=points[segment:segment+2]
            dx,dy=q[0]-p[0],q[1]-p[1]
            denom=dx*dx+dy*dy
            f=0 if denom==0 else ((point[0]-p[0])*dx+(point[1]-p[1])*dy)/denom
            near_p=math.hypot(point[0]-p[0],point[1]-p[1])<1e-11
            near_q=math.hypot(point[0]-q[0],point[1]-q[1])<1e-11
            if not (near_p or near_q) and (not -1e-7<=f<=1+1e-7 or math.hypot(point[0]-p[0]-f*dx,point[1]-p[1]-f*dy)>1e-10):
                raise ValueError('Miejsce styku nie leży na docelowej linii. Rozpocznij edycję ponownie.')
            token=','.join(format(v,'.12f').rstrip('0').rstrip('.') or '0' for v in point[:len(p)])
            if near_p:
                tokens[segment]=token
            elif near_q:
                tokens[segment+1]=token
            else:
                additions[segment].append((f,token))
        result=[]
        for i,token in enumerate(tokens):
            result.append(token)
            result.extend(t for f,t in sorted(additions.get(i,())))
        coords.text=' '.join(result)
