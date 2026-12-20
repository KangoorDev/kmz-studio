"""Order the edited KMZ geometry using GPX, without retaining deleted detours."""
import bisect
import math
from track_match import match_track,ReferenceIndex,Path,Candidate,check_cancel
from track_continuity import LocalNetwork,appearance
from route_tools import meters,make_line,route_record


def _connect(paths,index,projection,previous,current,gap,cancel):
    """Only return geometry from existing map edges, never draw a shortcut."""
    p,q=paths[previous['path']],paths[current['path']]
    a,b=previous['end'],current['start'];first,last=p.at(a),q.at(b)
    distance=meters(first,last)
    if distance<.1:return []
    trace=Path([first,last],projection)
    tolerance=min(300,max(80,distance*.75))
    def anchor(pid,s):
        path=paths[pid];segment=min(len(path.xy)-2,max(0,bisect.bisect_right(path.cum,s)-1))
        return Candidate(pid,s,path.at_xy(s),segment,0.,1.,1)
    anchors=[anchor(previous['path'],a),anchor(current['path'],b)]
    network=LocalNetwork(paths,index,trace,anchors,tolerance,cancel,join_tolerance=25)
    u,v=network.node(anchors[0].xy),network.node(anchors[1].xy)
    if u==v:return []
    maximum=max(500,distance*6,min(5000,gap*3))
    found=network.search(u,v,maximum)
    if found is None:return None
    cost,route=found
    # At a fork with two comparable continuations, leave the pieces separate.
    for eid,_ in route:
        check_cancel(cancel);alternative=network.search(u,v,maximum,blocked=eid)
        if alternative and alternative[0]<=cost*1.1+2 and not network.equivalent(route,alternative[1],.1):return None
    result=[]
    for eid,direction in route:
        edge=network.edges[eid]
        # Small source-map joins are topological only: never place a marker
        # on an invented connector, and never add its length to chainage.
        if 'connector' in edge:continue
        start,end=(edge['start'],edge['end']) if direction>0 else (edge['end'],edge['start'])
        result.append(dict(path=edge['path'],start=start,end=end,direction=direction,track=current['track']))
    return result


def corrected_direction_records(model,records,tolerance=15,cancel=None,progress=None,checkpoints=()):
    report=match_track(model,records,tolerance,cancel,progress,include_review=True)
    paths=report['paths'];known=[dict(run) for run in report['runs'] if run['path'] is not None]
    if not known:raise ValueError('Nie znaleziono wspólnego przebiegu GPX i bieżącej mapy. Wybierz GPX tej trasy lub wyłącz dopasowanie do KMZ.')
    for path in paths:path.appearance=appearance(model,path.mark)
    offsets=[];offset=0.
    for track in report['tracks']:offsets.append(offset);offset+=track.total
    for checkpoint in checkpoints:
        check_cancel(cancel)
        guide=float(checkpoint['guide']);point=checkpoint['point']
        track_id=min(range(len(offsets)),key=lambda i:0 if offsets[i]<=guide<=offsets[i]+report['tracks'][i].total else min(abs(guide-offsets[i]),abs(guide-offsets[i]-report['tracks'][i].total)))
        local=max(0,min(report['tracks'][track_id].total,guide-offsets[track_id]))
        xy=report['projection'].xy(point)
        distance,pid,station=min((path.project(xy)[0],pid,path.project(xy)[1]) for pid,path in enumerate(paths))
        if distance>50:raise ValueError('Przesuń strzałkę na odcinek poprawionej trasy (maksymalnie 50 m od linii).')
        old=checkpoint.get('old',report['tracks'][track_id].at(local))
        radius=min(2500,max(80,meters(old,point)*2));lo=max(0,local-radius);hi=min(report['tracks'][track_id].total,local+radius)
        filtered=[]
        for run in known:
            if run['track']!=track_id or run.get('forced') or run['g1']<=lo or run['g0']>=hi:
                filtered.append(run);continue
            def trimmed(a,b):
                result=dict(run);span=run['g1']-run['g0']
                result['start']=run['start']+(run['end']-run['start'])*(a-run['g0'])/span
                result['end']=run['start']+(run['end']-run['start'])*(b-run['g0'])/span
                result['g0'],result['g1']=a,b
                return result
            if run['g0']<lo:filtered.append(trimmed(run['g0'],lo))
            if run['g1']>hi:filtered.append(trimmed(hi,run['g1']))
        filtered.append(dict(path=pid,start=station,end=station,track=track_id,g0=local,g1=local,direction=1,forced=True))
        known=sorted(filtered,key=lambda run:(run['track'],run['g0']))
    all_xy=[xy for track in report['tracks'] for xy in track.xy];xs,ys=zip(*all_xy)
    index=ReferenceIndex(paths,(min(xs),min(ys),max(xs),max(ys)),max(50,tolerance),cancel)
    fragments=[];unconnected=0;unconnected_m=0.
    def append(run):
        if abs(run['end']-run['start'])<.02 and not run.get('forced'):return
        fragments.append(dict(run))
    # Restore tiny endpoint portions dropped by GPS matching, only when the
    # corresponding endpoint actually lies close to the GPX's start/end.
    def extend_endpoint(run,start):
        path=paths[run['path']];key='start' if start else 'end';s=run[key]
        endpoint=(0 if run['direction']>0 else path.total) if start else (path.total if run['direction']>0 else 0)
        track=report['tracks'][run['track']];gpx=track.at(0 if start else track.total)
        if abs(s-endpoint)<=tolerance*2 and meters(path.at(endpoint),gpx)<=tolerance*2:run[key]=endpoint
    for n,current in enumerate(known):
        check_cancel(cancel)
        if progress and n%10==0:progress(f'Kierunek według poprawionej mapy: {int(n/len(known)*100)}%')
        if not fragments or fragments[-1]['track']!=current['track']:
            extend_endpoint(current,True);append(current);continue
        previous=fragments[-1];gap=max(0,current['g0']-known[n-1]['g1'])
        if previous['path']==current['path'] and previous['direction']!=current['direction']:
            path=paths[current['path']];turn=path.total if previous['direction']>0 else 0
            if abs(turn-previous['end'])<=tolerance*2 and abs(turn-current['start'])<=tolerance*2:
                midpoint=(previous['g1']+current['g0'])/2
                append(dict(path=current['path'],start=previous['end'],end=turn,direction=previous['direction'],track=current['track'],g0=previous['g1'],g1=midpoint))
                append(dict(path=current['path'],start=turn,end=current['start'],direction=current['direction'],track=current['track'],g0=midpoint,g1=current['g0']))
                append(current);continue
        if previous['path']==current['path'] and previous['direction']==current['direction']:
            advance=(current['start']-previous['end'])*current['direction']
            if advance>=-.5:
                # The removed GPX excursion rejoins the same mapped line.
                if advance>.02:append(dict(path=current['path'],start=previous['end'],end=current['start'],direction=current['direction'],track=current['track'],g0=previous['g1'],g1=current['g0']))
                elif advance<0:current['start']=previous['end']
                append(current);continue
        bridge=_connect(paths,index,report['projection'],previous,current,gap,cancel)
        if bridge is not None:
            lengths=[abs(run['end']-run['start']) for run in bridge];length=sum(lengths);at=0
            g0,g1=previous['g1'],current['g0']
            for run,span in zip(bridge,lengths):
                run['g0']=g0+(g1-g0)*at/max(.001,length);at+=span
                run['g1']=g0+(g1-g0)*at/max(.001,length);append(run)
        else:
            p,q=paths[previous['path']],paths[current['path']]
            end=p.total if previous['direction']>0 else 0
            start=0 if current['direction']>0 else q.total
            if abs(end-previous['end'])<=tolerance*2 and abs(start-current['start'])<=tolerance*2 and meters(p.at(end),q.at(start))<=max(25,tolerance*2):
                previous['end']=end;current['start']=start
            distance=meters(p.at(previous['end']),q.at(current['start']))
            if distance>.1:unconnected+=1;unconnected_m+=distance
        append(current)
    # Extend only the actual end of each GPX segment, not the end before a detour.
    for n,run in enumerate(fragments):
        if n==len(fragments)-1 or fragments[n+1]['track']!=run['track']:extend_endpoint(run,False)
    for run in known:
        if run.get('forced') and not any(f['path']==run['path'] and min(f['start'],f['end'])-.1<=run['start']<=max(f['start'],f['end'])+.1 and abs(f['end']-f['start'])>.02 for f in fragments):
            raise ValueError('Nie można odtworzyć przebiegu przez wskazane miejsce. Przesuń strzałkę na połączony odcinek trasy.')
    parts=[];track_ids=[];guides=[];cumulative=0.
    for run in fragments:
        if abs(run['end']-run['start'])<.02:continue
        check_cancel(cancel);coords=paths[run['path']].clip(run['start'],run['end'])
        length=sum(meters(a,b) for a,b in zip(coords,coords[1:]))
        guides.append((cumulative,offsets[run['track']]+run['g0']));cumulative+=length
        guides.append((cumulative,offsets[run['track']]+run['g1']))
        if parts and track_ids[-1]==run['track'] and meters(parts[-1][-1],coords[0])<.1:parts[-1].extend(coords[1:])
        else:parts.append(coords);track_ids.append(run['track'])
    total=sum(meters(a,b) for part in parts for a,b in zip(part,part[1:]))
    if total<1:raise ValueError('Za mało zgodnej geometrii, aby wyznaczyć kierunek poprawionej trasy.')
    prepared=[route_record('Poprawiona trasa','',[make_line(part) for part in parts],[True]*len(parts))]
    return prepared,dict(total_m=total,gpx_m=report['total_m'],difference_m=report['total_m']-total,
        unconnected=unconnected,unconnected_m=unconnected_m,matched_m=report['matched_m'],guides=guides)
