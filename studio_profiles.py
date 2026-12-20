from studio_text import tr, both
"""Local settings, portable map profiles and atomic preset actions."""
from pathlib import Path
from copy import copy,deepcopy
import os,json,re
import xml.etree.ElementTree as ET
from name_presets import layer_name_category,write_custom_names
from route_tools import K

DEFAULT_WIDTH=3

def line_width(settings):
    return settings.get('width',(DEFAULT_WIDTH,))[0]

EMPTY='Neutral'
LABELS=[tr('Bez zmian'),tr('Ciągła'),tr('Przerywana'),both('Zygzak','Zigzag'),tr('Groty 1'),tr('Groty 2')]
def rgb(c):
    return '#'+c[6:8]+c[4:6]+c[2:4] if c and len(c)==8 else ''
def kml(c):return 'ff'+c[5:7]+c[3:5]+c[1:3]
def folder():return Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.cache')/'KMZStudio'
def empty():return dict(layers={},stairs=False,downhill=False,gaps=True,roller=False)
def map_layers(model):
    """Read actual KMZ styles without inheriting the map's profile or geometry."""
    from collections import Counter, defaultdict
    colors=defaultdict(Counter)
    points=defaultdict(Counter)
    used=set()
    for row in model.rows:
        index=row['layer']
        used.add(index)
        c=(row.get('color') or '').strip().lower()
        if re.fullmatch('[a-f0-9]{8}',c):
            target=points if row.get('kind')=='point' else colors
            target[index][rgb(c)]+=1
    result={}
    for i,name in enumerate(model.layer_names):
        if i==0 and i not in used:continue
        if not name.strip():continue
        counts=colors[i] or points[i]
        assigned=getattr(model,'layer_defaults',{}).get(i)
        result[name]=rgb(assigned) if assigned else counts.most_common(1)[0][0] if counts else ''
    return result

def import_layers(profile,colors,update=False):
    """Add missing definitions and only replace explicitly requested colors."""
    layers=deepcopy(profile['layers'])
    keys={name.casefold():name for name in layers}
    added=updated=0
    for name,color in colors.items():
        key=keys.get(name.casefold())
        if key is None:
            layers[name]=dict(color=color,priority=50,names={})
            keys[name.casefold()]=name
            added+=1
        elif update and color and layers[key].get('color','').lower()!=color.lower():
            layers[key]['color']=color
            updated+=1
    validate(dict(profile,layers=layers))
    profile['layers']=layers
    return added,updated

def validate(p):
    def check(ok):
        if not ok:raise ValueError(tr('Nieprawidłowy format profilu.'))
    def text(t):return isinstance(t,str) and len(t)<=512
    def color(t):return text(t) and (not t or re.fullmatch('#[0-9a-fA-F]{6}',t))
    check(isinstance(p,dict) and set(p)<=set(empty()) and isinstance(p.get('layers'),dict))
    for k in set(p)-{'layers'}:check(isinstance(p[k],bool))
    for layer,v in p['layers'].items():
        check(text(layer) and layer.strip() and isinstance(v,dict) and set(v)<={'meaning','priority','color','exclude','names'})
        check(text(v.get('meaning','')) and color(v.get('color','')) and isinstance(v.get('exclude',False),bool))
        check(isinstance(v.get('priority',50),int) and 0<=v.get('priority',50)<=100)
        check(isinstance(v.get('names',{}),dict))
        for n,a in v.get('names',{}).items():
            check(text(n) and n.strip() and isinstance(a,dict) and set(a)<={'kind','a','b','width','color','target','reverse'})
            check(a.get('kind',0) in range(6) and isinstance(a.get('kind',0),int) and color(a.get('color','')) and text(a.get('target','')))
            check(isinstance(a.get('reverse',False),bool))
            for key in ('a','b','width'):
                if key in a:check(type(a[key]) in (int,float) and 0<a[key]<=(100 if key=='width' else 10000))
    return p

def load():
    path=folder()/'studio134.json'
    try:
        data=json.loads(path.read_text('utf8'))
        assert data['profiles'] and data['default'] in data['profiles']
        for p in data['profiles'].values():validate(p)
        return data
    except (OSError,ValueError,TypeError,KeyError,AttributeError,AssertionError):
        return dict(profiles={EMPTY:empty()},default=EMPTY,windows=[0,0,0],language='en',maps={})

def save(data):
    for p in data['profiles'].values():validate(p)
    write_custom_names(folder()/'studio134.json',data)

def checked_profile_name(profiles,value,old=None):
    name=value.strip()
    if not name or len(name)>512 or any(ord(c)<32 for c in name):
        raise ValueError(both('Wpisz nazwę profilu (od 1 do 512 znaków).',
                              'Enter a profile name (1 to 512 characters).'))
    if any(k!=old and k.strip().casefold()==name.casefold() for k in profiles):
        raise ValueError(both('Profil o tej nazwie już istnieje.', 'A profile with this name already exists.'))
    return name

def remap_profile_names(model,changes):
    # These are references to profiles, not changes to the map itself.
    if not changes:return
    model.profile_name=changes.get(model.profile_name,model.profile_name)
    for stack in (model.undo_stack,model.redo_stack):
        for i,state in enumerate(stack):
            if len(state)==3 and state[2] in changes:
                stack[i]=(state[0],state[1],changes[state[2]])

def profile_layer_name(profile,old,value):
    name=value.strip()
    if not name or len(name)>512 or any(ord(c)<32 for c in name):
        raise ValueError(both('Wpisz nazwę warstwy (od 1 do 512 znaków).',
                              'Enter a layer name (1 to 512 characters).'))
    if any(key!=old and key.strip().casefold()==name.casefold() for key in profile['layers']):
        raise ValueError(both('W tym profilu jest już warstwa o tej nazwie.',
                              'This profile already has a layer with that name.'))
    return name

def rename_profile_layer(profile,old,value):
    # Only edit the profile draft. Preserve order and all layer properties.
    if old not in profile['layers']:raise ValueError(tr('Podaj nazwę warstwy.'))
    name=profile_layer_name(profile,old,value)
    if name==old:return name
    profile['layers']={name if key==old else key:info for key,info in profile['layers'].items()}
    for info in profile['layers'].values():
        for action in info.get('names',{}).values():
            if action.get('target','').strip()==old:
                action['target']=name
    return name

def layer_targets(profile,name):
    # The same exact target comparison is used when moving a Placemark.
    return [action for layer,info in profile['layers'].items() if layer!=name
            for action in info.get('names',{}).values()
            if action.get('target','').strip()==name]

def without_profile(data,name,reserved=()):
    # Keep one valid fallback. Never write other edits from the settings draft.
    remaining={key:value for key,value in data['profiles'].items() if key!=name}
    if not remaining:
        base=EMPTY if name!=EMPTY else both('Pusty profil','Blank profile')
        candidate=base
        n=1
        while candidate in reserved or candidate==name:
            n+=1
            candidate=f'{base} {n}'
        remaining[candidate]=empty()
    default=data['default']
    if default not in remaining:default=EMPTY if EMPTY in remaining else next(iter(remaining))
    assignments={path:(default if key==name else key) for path,key in data['maps'].items()}
    return dict(profiles=remaining,default=default,maps=assignments)

def attach(app,model):
    data=app.preferences
    key=getattr(model,'profile_name',data['maps'].get(str(model.path),data['default']))
    if key not in data['profiles']:key=data['default']
    model.profile_name=key
    model.profile=data['profiles'][key]
    model.defaults=app.markings
    model.settings=app.preferences

def map_plan(model,profile,requested=(),edited=(),all_layers=False):
    # Explicit names win over localized surface aliases. A coincidental color
    # never authorizes painting or combining existing map layers.
    layers=profile['layers']
    matches={}
    taken=set()
    for name in model.layer_names if model is not None else ():
        key,_=lookup(profile,name)
        if key in layers:
            matches[name]=key
            taken.add(key)
    new={k:v.get('color','') for k,v in layers.items()
         if k not in taken and (all_layers or k in requested)}
    updates={}
    for name,key in matches.items():
        color=layers[key].get('color','')
        if key in edited or (color and (all_layers or key in requested)):
            updates[name]=color
    return new,updates,matches


def lookup(profile,layer,color=''):
    layers=profile.get('layers',{})
    key=next((k for k in layers if k.strip().casefold()==layer.strip().casefold()),None)
    if not key and profile.get('roller'):
        key=layer_name_category(layer,color)
        if not key and ('czarn' in layer.lower() or rgb(color)=='#000000'):key='Czarny'
    return key or layer,layers.get(key,{})

def choices(model,layer,color=''):
    profile=getattr(model,'profile',{})
    k,info=lookup(profile,layer,color)
    return k,info.get('names',{})

def rename_profile(model,old,new):
    profile=getattr(model,'profile',None)
    if profile is None:return
    layers=profile['layers']
    if old!=new and new not in layers:
        _,info=lookup(profile,old)
        if info:layers[new]=deepcopy(info)
    for v in layers.values():
        for action in v.get('names',{}).values():
            if action.get('target')==old:action['target']=new
    if hasattr(model,'settings'):save(model.settings)

def preset(model,index,name,action):
    model.last_renamed_index=index
    if not action:return model.rename_line(index,name)
    w=copy(model)
    w.undo_stack=[];w.redo_stack=[]
    w.dash_sources=dict(model.dash_sources)
    w.zigzag_sources=dict(model.zigzag_sources)
    w.rename_line(index,name)
    kind=action.get('kind',0)
    settings=getattr(model,'defaults',dict(stairs=(2,2),arrows=(30,30),dash=(30,)))
    def args(key):
        return [action.get(k,v) for k,v in zip(('a','b'),settings[key])]
    if kind in (1,2,3) and w.has_dashes(index):
        if w.solid_parts(w.marks[index])[1]:raise ValueError('Nie można odtworzyć pełnego przebiegu linii.')
        w.make_continuous({index})
    if kind in (1,2) and w.rows_by_id[index]['stairs_restore']:w.apply_stairs({index},remove=True)
    if kind==2:
        if not w.rows_by_id[index]['dashable']:raise ValueError('Najpierw określ rodzaj grupy.')
        w.apply({index},gap_limit=args('dash')[0],operation='dash')
    if kind==3:
        w.apply_stairs({index},*args('stairs'),move=False)
    target=action.get('target','').strip()
    if target or action.get('color') or action.get('width'):
        root=deepcopy(w.root)
        marks=list(root.iter(K+'Placemark'))
        modes={new:w.modes[old] for old,new in zip(w.marks,marks) if old in w.modes}
        mark=marks[index]
        if target:
            if target in w.layer_names:
                for parent in root.iter():
                    if mark in list(parent):parent.remove(mark);break
                ([root.find(K+'Document')]+list(root.iter(K+'Folder')))[w.layer_names.index(target)].append(mark)
            else:w.move_mark_to_folder(root,mark,target)
        if action.get('color') or action.get('width'):
            style=mark.find(K+'Style')
            if style is None:
                style=ET.Element(K+'Style')
                mark.insert(max(0,len(mark)-1),style)
            line=style.find(K+'LineStyle')
            if line is None:line=ET.SubElement(style,K+'LineStyle')
            for key in ('color','width'):
                if action.get(key):
                    tag=line.find(K+key)
                    if tag is None:tag=ET.SubElement(line,K+key)
                    tag.text=kml(action[key]) if key=='color' else str(action[key])
        w.commit(root,modes)
        index=w.marks.index(mark)
    if kind in (4,5):
        w.apply_arrows({index},*args('arrows'),reverse=action.get('reverse',False),variant=kind-3,arrow_width=action.get('width'))
        index=w.last_arrow_index
    if w.digest()==model.digest():return False
    model.last_renamed_index=index
    model.dash_sources=w.dash_sources
    model.zigzag_sources=w.zigzag_sources
    model.commit(w.root,w.modes)
    return True
