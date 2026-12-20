"""Local, conservative GPX-to-KMZ matching and clipped route extraction."""
import bisect
import collections
import copy
import math
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from route_tools import K,R,checked_point,meters,make_line,is_arrow


class MatchCancelled(Exception):pass


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():raise MatchCancelled()


def points(line):
    return [checked_point(*token.split(',')) for token in line.findtext(K+'coordinates','').split()]


def interpolate(a,b,f):return tuple(x+(y-x)*f for x,y in zip(a,b))


class Projection:
    def __init__(self,origin):
        self.lon,self.lat=origin[:2];self.cos=math.cos(math.radians(self.lat))
        if abs(self.lat)>85:raise ValueError('Dopasowanie jest dostępne dla tras poza obszarami okołobiegunowymi.')
    def xy(self,p):return (math.radians(p[0]-self.lon)*R*self.cos,math.radians(p[1]-self.lat)*R)


class Path:
    def __init__(self,coords,projection,mark=None,visual=None,kind='solid'):
        self.points=[]
        for p in coords:
            if not self.points or meters(self.points[-1],p)>.001:self.points.append(p)
        self.xy=[projection.xy(p) for p in self.points]
        self.cum=[0.]
        for a,b in zip(self.xy,self.xy[1:]):self.cum.append(self.cum[-1]+math.dist(a,b))
        self.total=self.cum[-1];self.mark=mark;self.visual=visual;self.kind=kind
        self.visual_stations=None
    def at(self,s):
        s=max(0,min(self.total,s));i=min(len(self.points)-2,max(0,bisect.bisect_right(self.cum,s)-1))
        return interpolate(self.points[i],self.points[i+1],(s-self.cum[i])/(self.cum[i+1]-self.cum[i]))
    def at_xy(self,s):
        s=max(0,min(self.total,s));i=min(len(self.xy)-2,max(0,bisect.bisect_right(self.cum,s)-1))
        return interpolate(self.xy[i],self.xy[i+1],(s-self.cum[i])/(self.cum[i+1]-self.cum[i]))
    def clip(self,start,end):
        reverse=end<start;lo,hi=sorted((max(0,min(self.total,start)),max(0,min(self.total,end))))
        result=[self.at(lo)]+[p for p,s in zip(self.points,self.cum) if lo<s<hi]+[self.at(hi)]
        return list(reversed(result)) if reverse else result
    def project(self,xy,indices=None):
        best=None
        for i in (range(len(self.xy)-1) if indices is None else indices):
            a,b=self.xy[i:i+2];dx,dy=b[0]-a[0],b[1]-a[1];length=self.cum[i+1]-self.cum[i]
            f=max(0,min(1,((xy[0]-a[0])*dx+(xy[1]-a[1])*dy)/(length*length)))
            q=(a[0]+f*dx,a[1]+f*dy);distance=math.dist(q,xy)
            if best is None or distance<best[0]:best=(distance,self.cum[i]+f*length,q,i)
        return best
    def visual_clip(self,start,end,projection):
        if self.kind=='solid':return [self.clip(start,end)]
        if self.visual_stations is None:
            self.visual_stations=[[(p,self.project(projection.xy(p))[1]) for p in part] for part in self.visual]
        lo,hi=sorted((start,end));result=[]
        for part in self.visual_stations:
            run=[]
            for (a,sa),(b,sb) in zip(part,part[1:]):
                if abs(sb-sa)<1e-8:
                    if lo<=sa<=hi:
                        if not run:run.append(a)
                        run.append(b)
                    continue
                lower=max(lo,min(sa,sb));upper=min(hi,max(sa,sb))
                if upper-lower<1e-7:
                    if len(run)>1:result.append(run)
                    run=[];continue
                f0,f1=sorted(((lower-sa)/(sb-sa),(upper-sa)/(sb-sa)))
                p,q=interpolate(a,b,f0),interpolate(a,b,f1)
                if run and meters(run[-1],p)>.01:
                    if len(run)>1:result.append(run)
                    run=[]
                if not run:run.append(p)
                run.append(q)
            if len(run)>1:result.append(run)
        if end<start:result=[list(reversed(part)) for part in reversed(result)]
        return result


@dataclass
class Candidate:
    path:int
    s:float
    xy:tuple
    segment:int
    distance:float
    alignment:float
    direction:int


def reference_paths(model,projection,cancel,include_review=False,*,excluded=None,join_legacy_dashes=True):
    result=[];dash_sources={value['parts'][0]:value for value in model.dash_sources.values() if value.get('parts')}
    for row in model.rows:
        check_cancel(cancel)
        if not row['groupable']:continue
        layer=model.layer_names[row['layer']].casefold()
        if ('strom' in layer and 'zjazd' in layer) or ('do sprawdzenia' in layer and not include_review):continue
        mark=model.marks[row['id']];parts=list(mark.iter(K+'LineString'));flags=model.modes[mark];i=0
        while i<len(parts):
            line=parts[i]
            if is_arrow(line) or excluded==(row['id'],i):i+=1;continue
            kind='solid';visual=[points(line)];base=line;take=1
            recovered=dash_sources.get(line.get('id'))
            if recovered and [p.get('id') for p in parts[i:i+len(recovered['parts'])]]==recovered['parts']:
                take=len(recovered['parts']);visual=[points(p) for p in parts[i:i+take]]
                base=ET.fromstring(recovered['xml']);kind='dashed'
            elif flags[i] is False and join_legacy_dashes:
                # Legacy dashes have no recoverable source: keep their visible
                # geometry and join only nearby consecutive dashes for matching.
                while i+take<len(parts) and flags[i+take] is False and not is_arrow(parts[i+take]):
                    more=points(parts[i+take])
                    if meters(visual[-1][-1],more[0])>200:break
                    visual.append(more);take+=1
                base=make_line([p for part in visual for p in part]);kind='dashed'
            if base.get('id') in model.zigzag_sources:
                base=ET.fromstring(model.zigzag_sources[base.get('id')])
                if kind=='solid':kind='stairs'
            coords=points(base)
            if len(coords)>1:
                path=Path(coords,projection,row['id'],visual,kind)
                if path.total>.05:result.append(path)
            i+=take
    return result


class ReferenceIndex:
    def __init__(self,paths,bounds,tolerance,cancel):
        self.paths=paths;self.grid=collections.defaultdict(list);self.long=[];self.cell=max(30,tolerance*2)
        x0,y0,x1,y1=bounds
        for index,path in enumerate(paths):
            check_cancel(cancel)
            for segment,(a,b) in enumerate(zip(path.xy,path.xy[1:])):
                if segment%1024==0:check_cancel(cancel)
                lo=(max(x0-tolerance,min(a[0],b[0])),max(y0-tolerance,min(a[1],b[1])))
                hi=(min(x1+tolerance,max(a[0],b[0])),min(y1+tolerance,max(a[1],b[1])))
                if lo[0]>hi[0] or lo[1]>hi[1]:continue
                gx0,gy0=math.floor(lo[0]/self.cell),math.floor(lo[1]/self.cell)
                gx1,gy1=math.floor(hi[0]/self.cell),math.floor(hi[1]/self.cell)
                if (gx1-gx0+1)*(gy1-gy0+1)>4096:self.long.append((index,segment));continue
                for gx in range(gx0,gx1+1):
                    for gy in range(gy0,gy1+1):self.grid[gx,gy].append((index,segment))
    def nearby_segments(self,xy,tolerance):
        x,y=xy
        items=set(self.long)
        for gx in range(math.floor((x-tolerance)/self.cell),math.floor((x+tolerance)/self.cell)+1):
            for gy in range(math.floor((y-tolerance)/self.cell),math.floor((y+tolerance)/self.cell)+1):
                items.update(self.grid.get((gx,gy),()))
        return items

    def candidates(self,xy,heading,tolerance):
        found=[]
        for path_id,segment in self.nearby_segments(xy,tolerance):
            path=self.paths[path_id];distance,s,q,_=path.project(xy,[segment])
            if distance>tolerance:continue
            a,b=path.xy[segment:segment+2];norm=math.dist(a,b)
            dot=((b[0]-a[0])*heading[0]+(b[1]-a[1])*heading[1])/norm
            if abs(dot)<.55:continue
            found.append(Candidate(path_id,s,q,segment,distance,abs(dot),1 if dot>=0 else -1))
        found.sort(key=lambda c:(c.distance/tolerance+1-c.alignment,c.path,c.s))
        kept=[]
        for c in found:
            if any(c.path==other.path and abs(c.s-other.s)<20 for other in kept):continue
            kept.append(c)
            if len(kept)==8:break
        return kept


def junction(a,b,paths,tolerance):
    p,q=paths[a.path],paths[b.path]
    best=None
    for i in range(max(0,a.segment-1),min(len(p.xy)-1,a.segment+2)):
        x,y=p.xy[i:i+2];dx,dy=y[0]-x[0],y[1]-x[1]
        for j in range(max(0,b.segment-1),min(len(q.xy)-1,b.segment+2)):
            u,v=q.xy[j:j+2];ex,ey=v[0]-u[0],v[1]-u[1];denom=dx*ey-dy*ex
            if abs(denom)<1e-10:continue
            f=((u[0]-x[0])*ey-(u[1]-x[1])*ex)/denom
            g=((u[0]-x[0])*dy-(u[1]-x[1])*dx)/denom
            if not -1e-8<=f<=1+1e-8 or not -1e-8<=g<=1+1e-8:continue
            sa=p.cum[i]+max(0,min(1,f))*(p.cum[i+1]-p.cum[i])
            sb=q.cum[j]+max(0,min(1,g))*(q.cum[j+1]-q.cum[j])
            cost=abs(sa-a.s)+abs(sb-b.s)
            if cost<=tolerance and (best is None or cost<best[0]):best=(cost,sa,sb)
    # Collinear colour boundaries and small shared-endpoint coordinate roundoff.
    for sa in (0,p.total):
        xy=p.at_xy(sa);distance,sb,_,_=q.project(xy)
        if distance<=.25:
            cost=abs(sa-a.s)+abs(sb-b.s)
            if cost<=tolerance and (best is None or cost<best[0]):best=(cost,sa,sb)
    for sb in (0,q.total):
        xy=q.at_xy(sb);distance,sa,_,_=p.project(xy)
        if distance<=.25:
            cost=abs(sa-a.s)+abs(sb-b.s)
            if cost<=tolerance and (best is None or cost<best[0]):best=(cost,sa,sb)
    return None if best is None else best[1:]


def transition(a,b,step,paths):
    if a is None or b is None:return 0 if a is b else .9
    if a.path==b.path:
        span=b.s-a.s
        if abs(span)>step*3+20:return 1e6
        penalty=abs(abs(span)-step)/(step+5)
        if span*a.direction < -2:penalty+=4
        return penalty
    distance=math.dist(a.xy,b.xy)
    if distance>step*3+20:return 1e6
    return .7+abs(distance-step)/(step+5)


def choose_chain(candidates,stations,paths,tolerance,cancel):
    costs=[];back=[];previous=[]
    for n,options in enumerate(candidates):
        if n%128==0:check_cancel(cancel)
        current=options+[None];scores=[];parents=[]
        for c in current:
            emission=3.2 if c is None else c.distance/tolerance*2+(1-c.alignment)*1.5
            if not n:scores.append(emission);parents.append(-1);continue
            scores_and_indices=[(costs[j]+transition(a,c,stations[n]-stations[n-1],paths),j) for j,a in enumerate(previous)]
            value,index=min(scores_and_indices);scores.append(value+emission);parents.append(index)
        back.append(parents);costs=scores;previous=current
    index=min(range(len(costs)),key=costs.__getitem__);chosen=[]
    for n in range(len(candidates)-1,-1,-1):
        chosen.append((candidates[n]+[None])[index]);index=back[n][index]
    return list(reversed(chosen))


def ambiguous(c,others,paths,tolerance,appearances):
    if c is None:return False
    margin=max(2,min(5,tolerance*.2))
    for other in others:
        if other.path==c.path or abs(other.distance-c.distance)>margin or abs(other.alignment-c.alignment)>.15:continue
        separation=math.dist(other.xy,c.xy)
        same=appearances[other.path]==appearances[c.path]
        if separation<=.5 and same:continue
        p,q=paths[c.path],paths[other.path]
        # A shared endpoint is a colour change, not a competing parallel road.
        shared_end=any(abs(c.s-sa)+abs(other.s-sb)<=tolerance*2 and math.dist(p.at_xy(sa),q.at_xy(sb))<.25
                       for sa in (0,p.total) for sb in (0,q.total))
        if shared_end:continue
        return True
    return False


def match_track(reference,records,tolerance=15,cancel=None,progress=None,include_review=False):
    if not math.isfinite(tolerance) or not 2<=tolerance<=50:raise ValueError('Tolerancja dopasowania musi wynosić od 2 do 50 m.')
    parts=[]
    for mark,_ in records:
        for line in mark.iter(K+'LineString'):
            coords=points(line)
            if len(coords)>1:parts.append(coords)
    if not parts:raise ValueError('GPX nie zawiera poprawnego śladu trasy.')
    projection=Projection(parts[0][0]);tracks=[Path(part,projection) for part in parts];tracks=[p for p in tracks if p.total>.05]
    if not tracks:raise ValueError('Ślad ma zerową długość.')
    if progress:progress('Przygotowywanie geometrii mapy…')
    paths=reference_paths(reference,projection,cancel,include_review)
    if not paths:raise ValueError('Mapa wzorcowa nie zawiera odcinków liniowych do dopasowania.')
    all_xy=[p for track in tracks for p in track.xy];xs,ys=zip(*all_xy)
    index=ReferenceIndex(paths,(min(xs),min(ys),max(xs),max(ys)),tolerance,cancel)
    rows_by_id={r['id']:r for r in reference.rows}
    appearances=[(rows_by_id[p.mark]['color'],reference.layer_names[rows_by_id[p.mark]['layer']]) for p in paths]
    total=sum(track.total for track in tracks);spacing=max(8,total/35000);runs=[];matched=0.;unknown=0.;ambiguous_length=0.
    def add(path_id,start,end,track_id,g0,g1,reason=''):
        nonlocal matched,unknown,ambiguous_length
        if g1-g0<1e-7:return
        if path_id is not None and (abs(end-start)<.05 or abs(end-start)<(g1-g0)*.8):
            # Briefly crossing a road must not colour a piece of that road.
            # Forward progress on the reference has to follow the GPX progress.
            path_id=None;reason='brak zgodnego przebiegu na mapie'
        if path_id is None:
            start,end=g0,g1;unknown+=g1-g0
            if reason=='niejednoznaczne':ambiguous_length+=g1-g0
        else:matched+=g1-g0
        direction=1 if end>=start else -1
        if runs and runs[-1]['path']==path_id and runs[-1]['track']==track_id and runs[-1]['direction']==direction and abs(runs[-1]['end']-start)<.1 and abs(runs[-1]['g1']-g0)<.01:
            runs[-1]['end']=end;runs[-1]['g1']=g1
        else:runs.append(dict(path=path_id,start=start,end=end,track=track_id,g0=g0,g1=g1,direction=direction))
    done=0
    for ti,track in enumerate(tracks):
        check_cancel(cancel)
        stations=[min(track.total,n*spacing) for n in range(int(track.total/spacing)+1)]
        if stations[-1]<track.total:stations.append(track.total)
        candidates=[]
        for n,s in enumerate(stations):
            if n%128==0:
                check_cancel(cancel)
                if progress:progress(f'Dopasowywanie śladu: {min(99,int((done+s)/total*100))}%')
            before,after=track.at_xy(max(0,s-12)),track.at_xy(min(track.total,s+12))
            norm=math.dist(before,after)
            heading=((after[0]-before[0])/norm,(after[1]-before[1])/norm) if norm>.01 else (1,0)
            candidates.append(index.candidates(track.at_xy(s),heading,tolerance))
        chosen=choose_chain(candidates,stations,paths,tolerance,cancel)
        uncertain=[ambiguous(c,others,paths,tolerance,appearances) for c,others in zip(chosen,candidates)]
        chosen=[None if bad else c for c,bad in zip(chosen,uncertain)]
        for n,(a,b) in enumerate(zip(chosen,chosen[1:])):
            if n%256==0:check_cancel(cancel)
            g0,g1=stations[n:n+2];mid=(g0+g1)/2;reason='niejednoznaczne' if uncertain[n] or uncertain[n+1] else ''
            if a is not None and b is not None and a.path==b.path:
                add(a.path,a.s,b.s,ti,g0,g1)
            elif a is not None and b is not None:
                join=junction(a,b,paths,(g1-g0)*2.5+2)
                if join is not None:
                    sa,sb=join;distance_a=abs(sa-a.s);distance_b=abs(b.s-sb)
                    boundary=g0+(g1-g0)*distance_a/max(.0001,distance_a+distance_b)
                    add(a.path,a.s,sa,ti,g0,boundary);add(b.path,sb,b.s,ti,boundary,g1)
                else:add(None,0,0,ti,g0,g1,reason)
            elif a is None and b is None:add(None,0,0,ti,g0,g1,reason)
            else:
                known=a if a is not None else b;path=paths[known.path]
                distance,s,_,_=path.project(track.at_xy(mid),range(max(0,known.segment-1),min(len(path.xy)-1,known.segment+2)))
                if distance>tolerance:add(None,0,0,ti,g0,g1,reason)
                elif a is not None:
                    add(a.path,a.s,s,ti,g0,mid);add(None,0,0,ti,mid,g1,reason)
                else:
                    add(None,0,0,ti,g0,mid,reason);add(b.path,s,b.s,ti,mid,g1)
        done+=track.total
    return dict(paths=paths,tracks=tracks,projection=projection,runs=runs,total_m=total,matched_m=matched,
                unknown_m=unknown,ambiguous_m=ambiguous_length,tolerance=tolerance)


def build_result(reference,records,filename,tolerance=15,cancel=None,progress=None,*,width=None):
    report=match_track(reference,records,tolerance,cancel,progress)
    from studio_profiles import line_width
    if width is None:width=line_width(getattr(reference,'defaults',{}))
    return assemble_result(reference,report,filename,cancel,progress,width=width)


def assemble_result(reference,report,filename,cancel=None,progress=None,*,width=None):
    from transfer import copy_lines
    from studio_profiles import line_width
    gap_width=width if width is not None else line_width(getattr(reference,'defaults',{}))
    check_cancel(cancel)
    if progress:progress('Przycinanie kopii odcinków i budowanie nowej mapy…')
    result=reference.__class__.empty(filename);result.new_document=True
    ids=sorted({report['paths'][run['path']].mark for run in report['runs'] if run['path'] is not None})
    copied=sorted(copy_lines(reference,result,ids)) if ids else []
    templates={old:result.marks[new] for old,new in zip(ids,copied)}
    parents={c:p for p in result.root.iter() for c in p};destinations={old:parents[mark] for old,mark in templates.items()}
    for mark in templates.values():parents[mark].remove(mark)
    modes={};result.dash_sources={};result.zigzag_sources={};unknown_folder=None
    for number,run in enumerate(report['runs']):
        check_cancel(cancel)
        if run['path'] is None:
            if unknown_folder is None:unknown_folder=result.ensure_folder(result.root,'DO SPRAWDZENIA — brak pewnego dopasowania')
            mark=ET.SubElement(unknown_folder,K+'Placemark',id='kmz-editor-unmatched-'+uuid.uuid4().hex)
            ET.SubElement(mark,K+'name').text='Fragment do sprawdzenia'
            style=ET.SubElement(mark,K+'Style');ls=ET.SubElement(style,K+'LineStyle')
            ET.SubElement(ls,K+'color').text='ff808080'
            ET.SubElement(ls,K+'width').text=format(gap_width,'.10g')
            geometry=make_line(report['tracks'][run['track']].clip(run['start'],run['end']));mark.append(geometry);modes[mark]=(True,)
            continue
        path=report['paths'][run['path']];mark=copy.deepcopy(templates[path.mark]);mark.set('id','kmz-editor-matched-'+uuid.uuid4().hex)
        for child in list(mark):
            if child.tag in (K+'LineString',K+'MultiGeometry'):mark.remove(child)
        # Set the width on the generated feature only. Continuity repairs
        # without an explicit width retain the source style.
        if width is not None:
            style=mark.find(K+'Style')
            if style is None:
                style=ET.Element(K+'Style')
                pos=next((i for i,x in enumerate(mark) if x.tag in (K+'Region',K+'ExtendedData')),len(mark))
                mark.insert(pos,style)
            line=style.find(K+'LineStyle')
            if line is None:line=ET.SubElement(style,K+'LineStyle')
            node=line.find(K+'width')
            if node is None:node=ET.SubElement(line,K+'width')
            node.text=format(width,'.10g')
        base=make_line(path.clip(run['start'],run['end']))
        visible=path.visual_clip(run['start'],run['end'],report['projection'])
        lines=[make_line(part) for part in visible if sum(meters(a,b) for a,b in zip(part,part[1:]))>.01]
        if not lines:lines=[base]
        source_id='kmz-editor-dash-'+uuid.uuid4().hex if path.kind=='dashed' else None
        for n,line in enumerate(lines):
            if source_id:line.set('id',source_id+'-'+str(n))
            elif path.kind=='stairs':
                identifier='kmz-editor-zigzag-'+uuid.uuid4().hex;line.set('id',identifier)
                result.zigzag_sources[identifier]=ET.tostring(base,encoding='unicode')
        if source_id:result.dash_sources[source_id]=dict(xml=ET.tostring(base,encoding='unicode'),parts=[line.get('id') for line in lines])
        geometry=lines[0] if len(lines)==1 else ET.Element(K+'MultiGeometry')
        if len(lines)>1:geometry.extend(lines)
        mark.append(geometry);destinations[path.mark].append(mark)
        modes[mark]=tuple(path.kind!='dashed' for _ in lines)
    result.modes=modes;result.reindex();result.undo_stack=[];result.redo_stack=[]
    # Its saved digest still describes the initial empty document, so generated
    # output is visibly unsaved and protected by the normal tab-close prompts.
    report['result_parts']=len(result.rows)
    return result,report
