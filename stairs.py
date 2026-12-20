"""A reversible visual zigzag along a route, for marking stairs in KML."""
import bisect
import copy
import math
from route_tools import K,meters

PREFIX='kmz-editor-zigzag-'


def validate_stairs(spacing,amplitude):
    if not math.isfinite(spacing) or not .5<=spacing<=1000:
        raise ValueError('Odstęp załamań musi wynosić od 0,5 do 1000 m.')
    if not math.isfinite(amplitude) or not .1<=amplitude<=50:
        raise ValueError('Wychylenie musi wynosić od 0,1 do 50 m.')


def zigzag(line,spacing=2,amplitude=2):
    validate_stairs(spacing,amplitude)
    tokens=line.findtext(K+'coordinates','').split()
    raw=[tuple(map(float,t.split(','))) for t in tokens]
    points=[]
    for p in raw:
        if not points or meters(points[-1],p)>1e-6:
            points.append(p)
    if len(points)<2:
        raise ValueError('Odcinek ma zerową długość.')
    cum=[0.]
    for p,q in zip(points,points[1:]):cum.append(cum[-1]+meters(p,q))
    total=cum[-1]
    step=min(spacing,total/4)
    height=min(amplitude,total/8)
    count=math.ceil(total/step)
    if count+len(points)>50000:
        raise ValueError('Zygzak byłby zbyt gęsty. Zwiększ odstęp załamań.')
    distances=sorted(set(cum+[i*step for i in range(1,count) if i*step<total]))
    latref=math.radians(sum(p[1] for p in points)/len(points))
    sx=111195.08*max(.001,math.cos(latref));sy=111195.08
    output=[]
    for d in distances:
        j=min(len(points)-2,max(0,bisect.bisect_right(cum,d)-1))
        f=(d-cum[j])/(cum[j+1]-cum[j])
        p=tuple(a+(b-a)*f for a,b in zip(points[j],points[j+1]))
        dx=(points[j+1][0]-points[j][0])*sx
        dy=(points[j+1][1]-points[j][1])*sy
        norm=math.hypot(dx,dy)
        dx,dy=dx/norm,dy/norm
        if j>0 and abs(d-cum[j])<1e-6:
            px=(points[j][0]-points[j-1][0])*sx
            py=(points[j][1]-points[j-1][1])*sy
            pn=math.hypot(px,py)
            tx,ty=dx+px/pn,dy+py/pn
            tn=math.hypot(tx,ty)
            if tn>1e-6:dx,dy=tx/tn,ty/tn
        u=d/step;n=math.floor(u);fraction=u-n
        a=0 if n==0 else (height if n%2 else -height)
        b=height if (n+1)%2 else -height
        shift=a+(b-a)*fraction
        if d==0 or d==total:shift=0
        output.append((p[0]-dy*shift/sx,p[1]+dx*shift/sy,*p[2:]))
    result=copy.deepcopy(line)
    result.attrib.pop('id',None)
    texts=[','.join(format(v,'.12f').rstrip('0').rstrip('.') or '0' for v in p) for p in output]
    texts[0],texts[-1]=tokens[0],tokens[-1]
    result.find(K+'coordinates').text=' '.join(texts)
    return result
