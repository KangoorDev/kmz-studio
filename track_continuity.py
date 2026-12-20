"""Fill short review fragments using connections in the original KMZ network."""
import collections
import copy
import heapq
import math
import uuid
import xml.etree.ElementTree as ET
from track_match import Path,Projection,ReferenceIndex,reference_paths,points,check_cancel
from route_tools import K,meters,make_line


def is_review(model,row):return 'do sprawdzenia' in model.layer_names[row['layer']].casefold()


def appearance(model,mark):
    element=model.marks[mark];parent=model.parents.get(element);names=[]
    while parent is not None and parent is not model.document:
        if parent.tag==K+'Folder':names.append(parent.findtext(K+'name',''))
        parent=model.parents.get(parent)
    return ((model.color(element) or '').lower(),model.normalized_label(' / '.join(reversed(names))))


def closest_anchors(endpoint,current_paths,reference_paths,index,reference,tolerance,join_tolerance):
    anchors=[];radius=max(5,min(75,tolerance*1.5),join_tolerance)
    for path in current_paths:
        projected=path.project(endpoint)[1]
        stations=[0,path.total]
        if .1<projected<path.total-.1:stations.append(projected)
        for station in stations:
            xy=path.at_xy(station);distance=math.dist(endpoint,xy)
            if distance>radius:continue
            probe_station=station+5 if station<path.total/2 else station-5
            probe=path.at_xy(max(0,min(path.total,probe_station)))
            norm=math.dist(xy,probe)
            if norm<.01:continue
            heading=((probe[0]-xy[0])/norm,(probe[1]-xy[1])/norm)
            for candidate in index.candidates(xy,heading,max(1,join_tolerance)):
                source=reference_paths[candidate.path]
                if candidate.distance>join_tolerance or appearance(reference,source.mark)!=path.appearance:continue
                probe_distance=source.project(probe)[0]
                if probe_distance>join_tolerance:continue
                candidate.current_point=path.at(station)
                candidate.current_interior=.1<station<path.total-.1
                anchors.append((distance+candidate.distance*2+probe_distance,candidate,path.mark))
    anchors.sort(key=lambda value:value[0])
    if not anchors:return []
    result=[]
    for distance,candidate,mark in anchors:
        if distance>anchors[0][0]+1:break
        if any(candidate.path==c.path and abs(candidate.s-c.s)<.1 for d,c,m in result):continue
        result.append((distance,candidate,mark))
        if len(result)==4:break
    return result


class LocalNetwork:
    def __init__(self,paths,index,trace,anchors,tolerance,cancel,join_tolerance=10):
        self.paths=paths;self.edges=[];self.adjacency=collections.defaultdict(list);self.nodes=[];self.node_grid=collections.defaultdict(list)
        self.projection=None
        xs,ys=zip(*trace.xy);padding=tolerance+2
        bounds=(min(xs)-padding,min(ys)-padding,max(xs)+padding,max(ys)+padding)
        segments=set(index.long)
        for gx in range(math.floor(bounds[0]/index.cell),math.floor(bounds[2]/index.cell)+1):
            for gy in range(math.floor(bounds[1]/index.cell),math.floor(bounds[3]/index.cell)+1):segments.update(index.grid.get((gx,gy),()))
        selected=[]
        for pid,segment in segments:
            a,b=paths[pid].xy[segment:segment+2]
            if max(a[0],b[0])<bounds[0] or min(a[0],b[0])>bounds[2] or max(a[1],b[1])<bounds[1] or min(a[1],b[1])>bounds[3]:continue
            selected.append((pid,segment,a,b))
        splits={key[:2]:{0.,1.} for key in selected}
        for candidate in anchors:
            path=paths[candidate.path];i=candidate.segment
            if (candidate.path,i) in splits:splits[candidate.path,i].add((candidate.s-path.cum[i])/(path.cum[i+1]-path.cum[i]))
        near_interiors=[]
        for pid in sorted({record[0] for record in selected}):
            check_cancel(cancel);path=paths[pid]
            for station,probe_station in ((0,min(5,path.total)),(path.total,max(0,path.total-5))):
                xy=path.at_xy(station);probe=path.at_xy(probe_station);norm=math.dist(xy,probe)
                if norm<.01 or not bounds[0]<=xy[0]<=bounds[2] or not bounds[1]<=xy[1]<=bounds[3]:continue
                outward=((xy[0]-probe[0])/norm,(xy[1]-probe[1])/norm)
                for qid,j,c,d in selected:
                    if pid==qid:continue
                    other=paths[qid];distance,s,q,_=other.project(xy,[j])
                    if not .1<distance<=join_tolerance:continue
                    direction=((q[0]-xy[0])/distance,(q[1]-xy[1])/distance)
                    if sum(x*y for x,y in zip(direction,outward))<.45:continue
                    if s<.1 or s>other.total-.1:
                        endpoint=0 if s<.1 else other.total
                        inward=other.at_xy(min(5,other.total) if endpoint==0 else max(0,other.total-5));point=other.at_xy(endpoint)
                        length=math.dist(inward,point)
                        if length<.01 or -sum(x*y for x,y in zip(direction,((point[0]-inward[0])/length,(point[1]-inward[1])/length)))<.45:continue
                    splits[qid,j].add((s-other.cum[j])/(other.cum[j+1]-other.cum[j]))
                    near_interiors.append((pid,station,qid,s))
        # Use real segment intersections and shared vertices; never invent a
        # straight connector over a missing reference-map edge.
        for n,(pid,i,a,b) in enumerate(selected):
            if n%32==0:check_cancel(cancel)
            dx,dy=b[0]-a[0],b[1]-a[1]
            for qid,j,c,d in selected[n+1:]:
                if pid==qid and abs(i-j)<=1:continue
                if max(a[0],b[0])<min(c[0],d[0])-.01 or min(a[0],b[0])>max(c[0],d[0])+.01 or max(a[1],b[1])<min(c[1],d[1])-.01 or min(a[1],b[1])>max(c[1],d[1])+.01:continue
                ex,ey=d[0]-c[0],d[1]-c[1];denom=dx*ey-dy*ex
                if abs(denom)>1e-9:
                    f=((c[0]-a[0])*ey-(c[1]-a[1])*ex)/denom
                    g=((c[0]-a[0])*dy-(c[1]-a[1])*dx)/denom
                    if -1e-8<=f<=1+1e-8 and -1e-8<=g<=1+1e-8:
                        x,y=a[0]+f*dx,a[1]+f*dy
                        if bounds[0]<=x<=bounds[2] and bounds[1]<=y<=bounds[3]:
                            splits[pid,i].add(max(0,min(1,f)));splits[qid,j].add(max(0,min(1,g)))
                else:
                    # Split overlapping collinear edges so duplicated maps don't
                    # create a false disconnection at an internal endpoint.
                    for point,source_key,other_key,source_fraction in ((a,(pid,i),(qid,j),0),(b,(pid,i),(qid,j),1),(c,(qid,j),(pid,i),0),(d,(qid,j),(pid,i),1)):
                        path=paths[other_key[0]];distance,s,xy,_=path.project(point,[other_key[1]])
                        if distance<.05:
                            k=other_key[1];splits[other_key].add((s-path.cum[k])/(path.cum[k+1]-path.cum[k]));splits[source_key].add(source_fraction)
        seen=set()
        for pid,i,a,b in selected:
            path=paths[pid];span=path.cum[i+1]-path.cum[i]
            values=sorted(splits[pid,i])
            for f,g in zip(values,values[1:]):
                if (g-f)*span<.02:continue
                sa,sb=path.cum[i]+span*f,path.cum[i]+span*g
                p,q=path.at_xy(sa),path.at_xy(sb);mid=((p[0]+q[0])/2,(p[1]+q[1])/2)
                distance,_,_,seg=trace.project(mid)
                if distance>padding:continue
                u,v=self.node(p),self.node(q)
                if u==v:continue
                key=(min(u,v),max(u,v),path.appearance,path.kind)
                if key in seen:continue
                seen.add(key)
                x,y=trace.xy[seg:seg+2];length=math.dist(p,q)
                alignment=abs(((q[0]-p[0])*(y[0]-x[0])+(q[1]-p[1])*(y[1]-x[1]))/(length*math.dist(x,y)))
                cost=length*(1+2*(distance/max(1,tolerance))**2+(1-alignment))
                edge=dict(path=pid,start=sa,end=sb,length=length,cost=cost,u=u,v=v)
                eid=len(self.edges);self.edges.append(edge)
                self.adjacency[u].append((v,eid,1));self.adjacency[v].append((u,eid,-1))
        # Only bridge dangling reference endpoints in a forward continuation.
        # Increasing the tolerance must not cluster all nearby/parallel roads.
        original_degrees={node:len(edges) for node,edges in self.adjacency.items()}
        ends=[]
        for pid in sorted({record[0] for record in selected}):
            path=paths[pid]
            for station,probe_station in ((0,min(5,path.total)),(path.total,max(0,path.total-5))):
                xy=path.at_xy(station)
                if not bounds[0]<=xy[0]<=bounds[2] or not bounds[1]<=xy[1]<=bounds[3]:continue
                node=self.node(xy)
                if len(self.adjacency.get(node,()))!=1:continue
                probe=path.at_xy(probe_station);norm=math.dist(xy,probe)
                if norm>.01:ends.append((node,pid,station,((xy[0]-probe[0])/norm,(xy[1]-probe[1])/norm)))
        connected=set()
        for n,(u,pid,station,outward) in enumerate(ends):
            check_cancel(cancel)
            for v,qid,other_station,other_outward in ends[n+1:]:
                if u==v or pid==qid:continue
                a,b=self.nodes[u],self.nodes[v];length=math.dist(a,b)
                if not .1<length<=join_tolerance:continue
                direction=((b[0]-a[0])/length,(b[1]-a[1])/length)
                if sum(x*y for x,y in zip(outward,direction))<.45 or -sum(x*y for x,y in zip(other_outward,direction))<.45:continue
                key=(min(u,v),max(u,v))
                if key in connected:continue
                connected.add(key)
                mid=((a[0]+b[0])/2,(a[1]+b[1])/2)
                if trace.project(mid)[0]>padding:continue
                eid=len(self.edges)
                self.edges.append(dict(path=pid,start=station,end=station,length=length,cost=length*2.5,
                    u=u,v=v,connector=(pid,station,qid,other_station)))
                self.adjacency[u].append((v,eid,1));self.adjacency[v].append((u,eid,-1))
        for pid,station,qid,s in near_interiors:
            u=self.node(paths[pid].at_xy(station));v=self.node(paths[qid].at_xy(s))
            key=(min(u,v),max(u,v))
            if key in connected or u==v or original_degrees.get(u,0)!=1 or not self.adjacency.get(v):continue
            connected.add(key);length=math.dist(self.nodes[u],self.nodes[v]);eid=len(self.edges)
            self.edges.append(dict(path=pid,start=station,end=station,length=length,cost=length*2.5,u=u,v=v,
                                   connector=(pid,station,qid,s)))
            self.adjacency[u].append((v,eid,1));self.adjacency[v].append((u,eid,-1))
    def node(self,xy):
        cell=(math.floor(xy[0]/.25),math.floor(xy[1]/.25))
        for x in range(cell[0]-1,cell[0]+2):
            for y in range(cell[1]-1,cell[1]+2):
                for index in self.node_grid.get((x,y),()):
                    if math.dist(self.nodes[index],xy)<.1:return index
        index=len(self.nodes);self.nodes.append(xy);self.node_grid[cell].append(index);return index
    def search(self,start,end,max_length,blocked=None):
        if start==end:return None
        queue=[(0.,0.,start)];best={start:0.};previous={}
        while queue:
            cost,length,node=heapq.heappop(queue)
            if cost>best.get(node,math.inf)+1e-9:continue
            if node==end:
                route=[]
                while node!=start:
                    parent,eid,direction=previous[node];route.append((eid,direction));node=parent
                return cost,list(reversed(route))
            for other,eid,direction in self.adjacency.get(node,()):
                edge=self.edges[eid]
                if eid==blocked or length+edge['length']>max_length:continue
                new=cost+edge['cost']
                if new+1e-9<best.get(other,math.inf):
                    best[other]=new;previous[other]=(node,eid,direction)
                    heapq.heappush(queue,(new,length+edge['length'],other))
        return None
    def signature(self,route):
        result=[]
        for eid,direction in route:
            edge=self.edges[eid];p=self.nodes[edge['u'] if direction>0 else edge['v']];q=self.nodes[edge['v'] if direction>0 else edge['u']]
            result.append((tuple(round(v,1) for v in p),tuple(round(v,1) for v in q),self.paths[edge['path']].appearance))
        return tuple(result)

    def equivalent(self,a,b,tolerance):
        if self.signature(a)==self.signature(b):return True
        def ranges(route):
            items=[]
            for eid,direction in route:
                edge=self.edges[eid]
                if 'connector' in edge:return None
                lo,hi=sorted((edge['start'],edge['end']))
                if items and items[-1][0]==edge['path']:
                    pid,previous_lo,previous_hi=items[-1];items[-1]=(pid,min(previous_lo,lo),max(previous_hi,hi))
                else:items.append((edge['path'],lo,hi))
            return items
        first,second=ranges(a),ranges(b)
        if first is None or second is None:return False
        if not first or not second:
            nonempty=first or second
            return len(nonempty)==1 and nonempty[0][2]-nonempty[0][1]<=max(3,tolerance*.2)
        if len(first)!=len(second):return False
        for (pid,lo,hi),(other,a0,a1) in zip(first,second):
            if pid!=other:return False
            overlap=max(0,min(hi,a1)-max(lo,a0))
            if overlap<.7*min(hi-lo,a1-a0) and max(hi,a1)-min(lo,a0)>max(3,tolerance*.2):return False
        return True


def bridge(trace,starts,ends,paths,index,tolerance,max_gap,cancel,join_tolerance=10):
    anchors=[c for d,c,m in starts+ends]
    network=LocalNetwork(paths,index,trace,anchors,max(tolerance,join_tolerance),cancel,join_tolerance)
    max_length=max(10,trace.total*2+join_tolerance*2);solutions=[]
    for da,a,ma in starts:
        for db,b,mb in ends:
            check_cancel(cancel)
            u,v=network.node(a.xy),network.node(b.xy)
            found=(0.,[]) if u==v and ma!=mb else network.search(u,v,max_length)
            if found:solutions.append((found[0]+da+db,found[1],ma,mb,u,v,a,b))
    if not solutions:return None
    solutions.sort(key=lambda value:value[0]);best=solutions[0];signature=network.signature(best[1])
    ceiling=best[0]+max(3,best[0]*.15)
    endpoint_cost=best[0]-sum(network.edges[eid]['cost'] for eid,direction in best[1])
    for other in solutions[1:]:
        if other[0]<=ceiling and not network.equivalent(best[1],other[1],join_tolerance):return None
    for eid,direction in best[1]:
        check_cancel(cancel)
        alternative=network.search(best[4],best[5],max_length,blocked=eid)
        if alternative and alternative[0]+endpoint_cost<=ceiling and not network.equivalent(best[1],alternative[1],join_tolerance):return None
    runs=[];adjustments=0
    def extend(original,coords):
        extension=Path(coords,trace.projection,original.mark,kind='solid')
        extension.appearance=original.appearance
        index_=len(paths);paths.append(extension)
        runs.append(dict(path=index_,start=0,end=extension.total,track=0,g0=0,g1=0,direction=1))
    start_anchor,end_anchor=best[6:8]
    start_point=paths[start_anchor.path].at(start_anchor.s)
    if meters(start_anchor.current_point,start_point)>.05:
        extend(paths[start_anchor.path],[start_anchor.current_point,start_point]);adjustments+=1
    for eid,direction in best[1]:
        edge=network.edges[eid];a,b=(edge['start'],edge['end']) if direction>0 else (edge['end'],edge['start'])
        if 'connector' in edge:
            pid,sa,qid,sb=edge['connector']
            if direction<0:pid,sa,qid,sb=qid,sb,pid,sa
            p,q=paths[pid],paths[qid];first,last=p.at(sa),q.at(sb)
            midpoint=tuple((x+y)/2 for x,y in zip(first,last))
            for original,coords in ((p,[first,midpoint]),(q,[midpoint,last])):
                extend(original,coords)
            continue
        if runs and runs[-1]['path']==edge['path'] and abs(runs[-1]['end']-a)<.1 and (runs[-1]['end']-runs[-1]['start'])*(b-a)>0:runs[-1]['end']=b
        else:runs.append(dict(path=edge['path'],start=a,end=b,track=0,g0=0,g1=0,direction=direction))
    end_point=paths[end_anchor.path].at(end_anchor.s)
    if meters(end_anchor.current_point,end_point)>.05:
        extend(paths[end_anchor.path],[end_point,end_anchor.current_point]);adjustments+=1
    return runs,{best[2],best[3]},adjustments+sum('connector' in network.edges[eid] for eid,direction in best[1]),sum(getattr(c,'current_interior',False) for c in (start_anchor,end_anchor))


def uncovered_runs(runs,paths,current_paths):
    """Keep only missing portions; a matched gray duplicate must not add blue duplicates."""
    output=[]
    for run in runs:
        path=paths[run['path']];lo,hi=sorted((run['start'],run['end']));remaining=[(lo,hi)]
        for known in current_paths:
            if known.appearance!=path.appearance or known.kind!=path.kind:continue
            projected=[path.project(p) for p in known.xy]
            if any(value[0]>.25 for value in projected):continue
            a=max(lo,min(value[1] for value in projected));b=min(hi,max(value[1] for value in projected))
            if b-a<.01:continue
            n=max(1,math.ceil((b-a)/3))
            if any(known.project(path.at_xy(a+(b-a)*i/n))[0]>.25 for i in range(n+1)):continue
            pieces=[]
            for start,end in remaining:
                if b<=start or a>=end:pieces.append((start,end));continue
                if a>start+.01:pieces.append((start,a))
                if b<end-.01:pieces.append((b,end))
            remaining=pieces
            if not remaining:break
        for start,end in (remaining if run['end']>=run['start'] else reversed(remaining)):
            item=dict(run);item['start'],item['end']=(start,end) if run['end']>=run['start'] else (end,start)
            output.append(item)
    return output


def merge_touching(model,mark_ids,cancel):
    from map_view import line_style
    pool=[]
    for row in model.rows:
        mark=model.marks[row['id']]
        if mark.get('id') not in mark_ids or not row['simple']:continue
        line=next(mark.iter(K+'LineString'))
        if line.get('id','').startswith(('kmz-editor-zigzag-','kmz-editor-dash-')):continue
        key=(model.parents[mark],mark.findtext(K+'name',''),mark.findtext(K+'description',''),line_style(model,mark),ET.tostring(mark.find(K+'ExtendedData')) if mark.find(K+'ExtendedData') is not None else None)
        pool.append([mark,line,points(line),key])
    merged=0;blocked=[]
    while True:
        check_cancel(cancel);choice=None
        for i,a in enumerate(pool):
            if any(key==a[3] and meters(a[2][-1],endpoint)<.05 for key,endpoint in blocked):continue
            links=[]
            for j,b in enumerate(pool):
                if i==j or a[3]!=b[3]:continue
                if meters(a[2][-1],b[2][0])<.05:links.append((j,False))
                elif meters(a[2][-1],b[2][-1])<.05:links.append((j,True))
            if len(links)==1:choice=(i,*links[0]);break
        if choice is None:break
        i,j,reverse=choice;a,b=pool[i],pool[j]
        # Also require that the other end has no competing branch.
        endpoint=b[2][-1] if reverse else b[2][0]
        incidence=sum(1 for c in pool if c[3]==a[3] for p in (c[2][0],c[2][-1]) if meters(p,endpoint)<.05)
        if incidence>2:
            # This junction is intentionally kept as separate objects.
            blocked.append((a[3],endpoint));continue
        joined=a[2]+(list(reversed(b[2])) if reverse else b[2])[1:]
        a[1].find(K+'coordinates').text=make_line(joined).findtext(K+'coordinates');a[2]=joined
        model.parents[b[0]].remove(b[0]);model.modes.pop(b[0],None);pool.pop(j);merged+=1
    return merged


def fill_gaps(current,reference,max_gap=20,tolerance=15,cancel=None,progress=None,join_tolerance=10):
    from track_match import assemble_result
    from transfer import copy_lines
    if not math.isfinite(max_gap) or not 1<=max_gap<=2000:raise ValueError('Limit długości skrawka: 1–2000 m.')
    if not math.isfinite(join_tolerance) or not .1<=join_tolerance<=50:raise ValueError('Tolerancja przesunięcia końców: 0,1–50 m.')
    if current is reference:raise ValueError('Wybierz pierwotną mapę KMZ jako wzorzec, a nie mapę wynikową.')
    unknown=[]
    for row in current.rows:
        if not row['groupable'] or not is_review(current,row):continue
        for part,line in enumerate(current.marks[row['id']].iter(K+'LineString')):
            coords=points(line)
            if len(coords)>1:unknown.append((row['id'],part,coords))
    if not unknown:raise ValueError('Brak odcinków w warstwie DO SPRAWDZENIA.')
    projection=Projection(unknown[0][2][0]);paths=reference_paths(reference,projection,cancel)
    if not paths:raise ValueError('Wybrany wzorzec nie zawiera dróg do połączenia.')
    for path in paths:path.appearance=appearance(reference,path.mark)
    current_paths=reference_paths(current,projection,cancel)
    for path in current_paths:path.appearance=appearance(current,path.mark)
    all_xy=[projection.xy(p) for _,_,coords in unknown for p in coords];xs,ys=zip(*all_xy)
    index=ReferenceIndex(paths,(min(xs),min(ys),max(xs),max(ys)),max(tolerance,join_tolerance)*2,cancel)
    fixes=[];bridge_runs=[];neighbors=set();too_long=0;unresolved=0;snapped_connections=0
    already_covered=0;interior_anchors=0;no_anchors=0
    for n,(mark,part,coords) in enumerate(unknown):
        check_cancel(cancel)
        if progress:progress(f'Uzupełnianie krótkich luk: {n+1}/{len(unknown)}')
        trace=Path(coords,projection)
        trace.projection=projection
        if trace.total>max_gap+.001:too_long+=1;continue
        starts=closest_anchors(trace.xy[0],current_paths,paths,index,reference,tolerance,join_tolerance)
        ends=closest_anchors(trace.xy[-1],current_paths,paths,index,reference,tolerance,join_tolerance)
        if not starts or not ends:no_anchors+=1
        found=bridge(trace,starts,ends,paths,index,tolerance,max_gap,cancel,join_tolerance) if starts and ends else None
        if found is None:unresolved+=1;continue
        runs,anchors,snapped,interior=found
        runs=uncovered_runs(runs,paths,current_paths)
        if not runs:already_covered+=1
        bridge_runs.extend(runs);neighbors.update(anchors);fixes.append((mark,part,trace.total));snapped_connections+=snapped;interior_anchors+=interior
    report=dict(total=len(unknown),filled=len(fixes),too_long=too_long,unresolved=unresolved,max_gap=max_gap,
                filled_m=sum(length for _,_,length in fixes),merged=0,join_tolerance=join_tolerance,snapped_connections=snapped_connections,
                already_covered=already_covered,interior_anchors=interior_anchors,no_anchors=no_anchors)
    if not fixes:return None,report
    generated=dict(paths=paths,tracks=[],projection=projection,runs=bridge_runs,total_m=0,matched_m=0,unknown_m=0,ambiguous_m=0)
    patches,_=assemble_result(reference,generated,'Uzupełnienia.kmz',cancel,progress) if bridge_runs else (None,None)
    working=copy.copy(current);working.root=copy.deepcopy(current.root)
    marks=list(working.root.iter(K+'Placemark'));working.modes={new:current.modes[old] for old,new in zip(current.marks,marks) if old in current.modes}
    working.dash_sources=dict(current.dash_sources);working.zigzag_sources=dict(current.zigzag_sources)
    working.members=list(current.members);working.undo_stack=[];working.redo_stack=[];working.reindex()
    affected={}
    for mark,part,length in fixes:
        element=working.marks[mark]
        if not element.get('id'):element.set('id','kmz-editor-review-'+uuid.uuid4().hex)
        affected.setdefault(element.get('id'),set()).add(part)
    neighbor_ids=set()
    for index_ in neighbors:
        element=working.marks[index_]
        if not element.get('id'):element.set('id','kmz-editor-route-'+uuid.uuid4().hex)
        neighbor_ids.add(element.get('id'))
    working.reindex()
    copied=copy_lines(patches,working,{r['id'] for r in patches.rows}) if patches is not None and patches.rows else set()
    new_ids={working.marks[i].get('id') for i in copied}
    for mark in list(working.marks):
        parts_to_remove=affected.get(mark.get('id'))
        if parts_to_remove is None:continue
        parts=list(mark.iter(K+'LineString'));parents={c:p for p in mark.iter() for c in p}
        for i in parts_to_remove:parents[parts[i]].remove(parts[i])
        working.modes[mark]=tuple(flag for i,flag in enumerate(working.modes[mark]) if i not in parts_to_remove)
        for geometry in reversed(list(mark.iter(K+'MultiGeometry'))):
            parent=parents[geometry]
            if not list(geometry):parent.remove(geometry)
            elif len(geometry)==1:
                at=list(parent).index(geometry);parent.remove(geometry);parent.insert(at,geometry[0])
        if not list(mark.iter(K+'LineString')):working.parents[mark].remove(mark);working.modes.pop(mark,None)
    working.reindex();report['merged']=merge_touching(working,neighbor_ids|new_ids,cancel)
    parents={c:p for p in working.root.iter() for c in p}
    for folder in reversed(list(working.root.iter(K+'Folder'))):
        if 'do sprawdzenia' in folder.findtext(K+'name','').casefold() and not list(folder.iter(K+'Placemark')) and all(c.tag in (K+'name',K+'visibility',K+'open') for c in folder):parents[folder].remove(folder)
    working.reindex();check_cancel(cancel)
    return working,report
