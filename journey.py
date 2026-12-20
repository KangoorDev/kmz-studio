from studio_text import tr, both
"""Traversal of selected paths without rewriting the source document."""
from collections import defaultdict, Counter
from bisect import bisect_right
from math import inf
from line_edits import cut, nearest, interpolate, length, EPS
from route_tools import K, make_line, meters, route_record
from elevation import route_parts
from gpx_export import track_parts
from track_match import Projection

def node(p):
    return round(p[0],8),round(p[1],8)

def paths_from(model,ids):
    import xml.etree.ElementTree as ET
    for i in sorted(ids & model.groupable_ids):
        mark=model.marks[i]
        if mark.get('id','').startswith(('kmz-editor-warning-arrows-','kmz-direction-')):continue
        parts=route_parts(model,i,complete_dashes=True)
        if not parts:continue
        for line in mark.iter(K+'LineString'):
            original=model.zigzag_sources.get(line.get('id'))
            if original and len(parts)==1:
                parts=[[tuple(map(float,s.split(','))) for s in ET.fromstring(original).findtext(K+'coordinates').split()]]
        for section in track_parts(model,parts):
            path=[(*p[:2],z if z is not None else (p[2] if len(p)>2 else 0.)) for p,z in section]
            if length(path)>EPS:yield path

def segments(paths):
    # A vertex shared by two line ends is a junction. Never infer one at a crossing.
    ends={node(q) for path in paths for q in (path[0],path[-1])}
    result=[]
    for path in paths:
        first=0
        for i,p in enumerate(path[1:],1):
            if node(p) in ends:
                if i>first and length(path[first:i+1])>EPS:result.append(path[first:i+1])
                first=i
    return result

def set_pin(paths,flags,index,t):
    left,right=cut(paths[index],t)
    if len(left)<2:return node(right[0])
    if len(right)<2:return node(left[-1])
    paths[index]=left
    if index in flags:flags[len(paths)]=flags[index]
    paths.append(right)
    return node(left[-1])

def scan(graph,start):
    # Iterative low-link search, including parallel edges.
    visited={start:0}
    low={start:0}
    bridges=set()
    stack=[(start,None,None,iter(graph[start]))]
    while stack:
        u,parent,via,it=stack[-1]
        item=next(it,None)
        if item is None:
            stack.pop()
            if parent is not None:
                low[parent]=min(low[parent],low[u])
                if low[u]>visited[parent]:bridges.add(via)
            continue
        i,v,_=item
        if i==via:continue
        if v in visited:low[u]=min(low[u],visited[v])
        else:
            visited[v]=low[v]=len(visited)
            stack.append((v,u,i,iter(graph[v])))
    return set(visited),bridges

class Plan:
    def __init__(self,paths,mode=0,start=None,end=None,flags=None,choices=(),reverse=False):
        self.paths=paths
        self.mode=mode
        self.flags=flags or {}
        self.problems=[]
        self.options=[]
        self.walk=[]
        self.counts={}
        self.track=[]
        self.cum=[]
        self.bad=set()
        self.graph=g=defaultdict(list)
        for i,path in enumerate(paths):
            if self.flags.get(i)==0:continue
            u,v=node(path[0]),node(path[-1])
            g[u].append((i,v,1))
            g[v].append((i,u,-1))
        if not g:raise ValueError(tr('Brak odcinków do przejazdu.'))
        leaves=[u for u in g if len(g[u])==1]
        self.start=start or (leaves or list(g))[0]
        self.end=self.start if mode==0 else end or next((x for x in leaves if x!=self.start),None)
        if self.start not in g or self.end not in g:
            self.problems.append((tr('Wskaż start i koniec na aktywnych odcinkach.'),self.start,None))
            return
        seen,bridges=scan(g,self.start)
        self.components=[seen]
        remaining=set(g)-seen
        while remaining:
            group,_=scan(g,next(iter(remaining)))
            self.components.append(group)
            remaining-=group
            # Propose a pair for review only. Never insert an edge automatically.
            subset=[x for x in group if len(g[x])==1] or group
            candidates=[x for x in seen if len(g[x])==1] or seen
            a,b=min(((a,b) for a in candidates for b in subset),key=lambda ab:meters(*ab))
            self.problems.append((both(f'Przerwa · {meters(a,b):.1f} m',f'Gap · {meters(a,b):.1f} m'),a,b))
            self.bad.update(i for x in (a,b) for i,_,_ in g[x])
            seen=seen|group
        if self.problems:return
        # Bridges that separate start from finish must be traversed only once.
        once=set()
        if mode and self.start!=self.end:
            prev={self.start:None}
            queue=[self.start]
            for u in queue:
                if u==self.end:break
                for i,v,_ in g[u]:
                    if v not in prev:
                        prev[v]=(u,i)
                        queue.append(v)
            u=self.end
            while u!=self.start:
                u,i=prev[u]
                once.add(i)
        repeated=bridges-once
        counts={i:self.flags.get(i,2 if i in repeated else 1)
                for i in range(len(paths)) if self.flags.get(i)!=0}
        if mode==2:
            for i,k in self.flags.items():
                if k==1:
                    self.bad.add(i)
                    self.problems.append((tr('Powrót wymaga dwóch przejazdów.'),node(paths[i][0]),None))
            counts=dict.fromkeys(counts,1)
        self.counts={i:n*(2 if mode==2 else 1) for i,n in counts.items()}
        for u,edges in g.items():
            odd=sum(counts[i] for i,_,_ in edges)%2
            if odd!=((u==self.start)^(u==self.end)):
                self.problems.append((tr('Sprawdź kierunek, liczbę przejazdów lub wyklucz odnogę.'),u,None))
                self.bad.update(i for i,_,_ in edges)
        if self.problems:return
        u=self.start
        used={}
        step=0
        for k in range(sum(counts.values())):
            available=[(i,v,s) for i,v,s in g[u] if counts[i] and used.get(i)!=s]
            if len(available)>1:
                # Reject exits which would isolate unfinished portions of the ride.
                options=[]
                for i,v,s in available:
                    if counts[i]>1 or v==u:
                        options.append((i,v,s))
                        continue
                    seen={v}
                    queue=[v]
                    for w in queue:
                        if u in seen:break
                        for j,z,_ in g[w]:
                            if i!=j and counts[j] and z not in seen:
                                seen.add(z)
                                queue.append(z)
                    if u in seen:options.append((i,v,s))
                available=options
            if not available:
                self.problems.append((tr('Nie można dokończyć trasy. Zmień wybór na rozwidleniu.'),u,None))
                return
            if len(available)>1 and (len(available)>2 or len(g[u])>2 and
                not (len(available)==2 and all(i not in bridges and counts[i]==1 for i,_,_ in available)
                     and not any(counts[i] and i in bridges and i not in used for i,_,_ in g[u]))):
                if step>=len(choices) or choices[step] not in available:
                    self.options=available
                    self.bad.update(i for i,_,_ in available)
                    self.problems.append((tr('Rozwidlenie. Wybierz dalszy odcinek.'),u,None))
                    return
                chosen=choices[step]
                step+=1
            else:chosen=available[-1 if reverse else 0]
            i,v,s=chosen
            self.walk.append((i,s))
            counts[i]-=1
            used[i]=s
            u=v
        if mode==2:self.walk+=[(i,-s) for i,s in reversed(self.walk)]
        self.cum=[0.]
        for i,s in self.walk:
            path=paths[i][::s]
            if self.track and meters(self.track[-1],path[0])>EPS:raise ValueError('Przerwa w trasie.')
            for p in path:
                if self.track:
                    dist=meters(self.track[-1],p)
                    if dist<.001:continue
                    self.cum.append(self.cum[-1]+dist)
                self.track.append(p)

    def at(self,distance):
        d=max(0,min(self.cum[-1],distance))
        j=min(len(self.track)-1,bisect_right(self.cum,d))
        return interpolate(self.track[j-1],self.track[j],(d-self.cum[j-1])/(self.cum[j]-self.cum[j-1])),j

    def records(self):
        if not self.track:raise ValueError('Najpierw rozwiąż problemy na trasie.')
        return [route_record('Trasa','',[make_line(self.track)],(True,))]

    def source(self):
        return dict(parts=[self.track],direct_line=True,line_points=self.track,closed_loop=self.mode!=1,
                    turnarounds=[self.cum[-1]/2] if self.mode==2 else [],shared_ride=True)

def write_gpx(plan,destination):
    from gpx_export import export_gpx
    from edytor_kmz import MapFile
    model=MapFile.empty()
    model.import_records(plan.records(),0)
    return export_gpx(model,destination)
