"""Copy selected KML lines and points between documents."""
import copy
import hashlib
import posixpath
import uuid
import zipfile
import xml.etree.ElementTree as ET

K='{http://www.opengis.net/kml/2.2}'
PREFIXES=('kmz-editor-arrow-','kmz-editor-dash-','kmz-editor-zigzag-')


def copy_lines(source,target,selected):
    ids=set(selected)
    eligible={r['id'] for r in source.rows if r['selectable']}
    if source is target or not ids or not ids<=eligible:
        raise ValueError('Wybierz odcinki lub ikony oraz inną otwartą mapę docelową.')
    root=copy.deepcopy(target.root)
    document=root.find(K+'Document')
    target_marks=list(root.iter(K+'Placemark'))
    modes={new:target.modes[old] for old,new in zip(target.marks,target_marks) if old in target.modes}
    id_map={}
    def remap(value):
        if value not in id_map:
            prefix=next((p for p in PREFIXES if value.startswith(p)),'kmz-editor-copy-')
            id_map[value]=prefix+uuid.uuid4().hex
        return id_map[value]
    selected_marks=[source.marks[i] for i in sorted(ids)]
    for mark in selected_marks:
        for node in mark.iter():
            if node.get('id'):remap(node.get('id'))
    # Preserve the explicit source/head link only when both objects are copied.
    selected_by_id={m.get('id'):m for m in selected_marks if m.get('id')}
    for mark in selected_marks:
        linked=source.arrow_warning_id(mark)
        if linked in selected_by_id:
            id_map[linked]='kmz-editor-warning-arrows-'+hashlib.sha256(remap(mark.get('id')).encode('utf-8')).hexdigest()
    resources={}
    members={info.filename:data for info,data in source.members}
    resource_map={}
    copied_refs=set()
    def add_dependency(node):
        position=next((i for i,e in enumerate(document) if e.tag in (K+'Folder',K+'Placemark')),len(document))
        document.insert(position,node)
    def rewrite(node):
        for item in node.iter():
            if item.get('id'):item.set('id',remap(item.get('id')))
            for attr in ('targetId',):
                if item.get(attr) in id_map:item.set(attr,id_map[item.get(attr)])
            if item.tag in (K+'styleUrl',K+'schemaUrl') and item.text and item.text.startswith('#'):
                old=item.text[1:];dependency=source.styles.get(old)
                if dependency is not None and dependency.tag in (K+'Style',K+'StyleMap',K+'Schema'):
                    if old not in copied_refs:
                        copied_refs.add(old);remap(old)
                        add_dependency(rewrite(copy.deepcopy(dependency)))
                    item.text='#'+remap(old)
            if item.tag==K+'SchemaData' and item.get('schemaUrl','').startswith('#'):
                old=item.get('schemaUrl')[1:];dependency=source.styles.get(old)
                if dependency is not None:
                    if old not in copied_refs:
                        copied_refs.add(old);remap(old);add_dependency(rewrite(copy.deepcopy(dependency)))
                    item.set('schemaUrl','#'+remap(old))
            if item.tag==K+'href' and item.text:
                href=item.text.strip()
                if '://' in href or href.startswith('data:'):continue
                location=posixpath.normpath(posixpath.join(posixpath.dirname(source.kml_name),href.replace('\\','/')))
                if location not in members:continue
                if location not in resource_map:
                    suffix=posixpath.splitext(location)[1]
                    prefix='kmz-direction-' if posixpath.basename(location).startswith('kmz-direction-') else ''
                    destination='kmz-copy-assets/'+prefix+uuid.uuid4().hex+suffix
                    resource_map[location]=destination;resources[destination]=members[location]
                item.text=posixpath.relpath(resource_map[location],posixpath.dirname(target.kml_name) or '.')
        return node
    def destination(mark):
        chain=[];parent=source.parents.get(mark)
        while parent is not None and parent is not source.document:
            if parent.tag==K+'Folder':chain.append(parent.findtext(K+'name','Bez nazwy'))
            parent=source.parents.get(parent)
        folder=document
        for name in reversed(chain):
            found=next((f for f in folder.findall(K+'Folder') if target.normalized_label(f.findtext(K+'name',''))==target.normalized_label(name)),None)
            if found is None:
                found=ET.SubElement(folder,K+'Folder');ET.SubElement(found,K+'name').text=name
            folder=found
        return folder
    copied=[]
    for original in selected_marks:
        mark=rewrite(copy.deepcopy(original));destination(original).append(mark)
        modes[mark]=source.modes[original];copied.append(mark)
    # Carry reversible dash/stair geometry along with its remapped IDs.
    active_ids={node.get('id') for mark in selected_marks for node in mark.iter(K+'LineString')}
    dashes=dict(target.dash_sources);zigzags=dict(target.zigzag_sources)
    for key,value in source.dash_sources.items():
        if not active_ids.intersection(value.get('parts',())):continue
        original=ET.fromstring(value['xml'])
        # Keep the exact original coordinates and metadata; only IDs change.
        original=rewrite(original)
        dashes[remap(key)]=dict(xml=ET.tostring(original,encoding='unicode'),parts=[remap(p) for p in value['parts']])
        for node in ET.fromstring(value['xml']).iter(K+'LineString'):
            if node.get('id') in source.zigzag_sources:active_ids.add(node.get('id'))
    for key,value in source.zigzag_sources.items():
        if key in active_ids:zigzags[remap(key)]=ET.tostring(rewrite(ET.fromstring(value)),encoding='unicode')
    target.dash_sources=dashes;target.zigzag_sources=zigzags
    target.commit(root,modes)
    if resources:target.members=list(target.members)+[(zipfile.ZipInfo(path),data) for path,data in resources.items()]
    return {target.marks.index(mark) for mark in copied}
