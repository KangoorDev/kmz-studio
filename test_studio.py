"""Neutral, offline regression tests. Run with python -m unittest test_studio."""
import math,random,tempfile,unittest,os,json,io
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from edytor_kmz import MapFile
from journey import Plan, node, write_gpx, segments, paths_from
from route_tools import K, route_record, make_line, meters, R
from track_directions import add_directions,direction_stations,line_start_at
from line_edits import split, chain, geometry, rewrite, length
from map_view import line_style
from kmz_routing import KmzNetwork
from random_loop import junctions,find_loop
from preferences import layout
import studio_profiles as profiles
import routing

def point(x,y=0,z=100):
    return math.degrees(x/R),math.degrees(y/R),z

def model_for(paths,layer='Test'):
    m=MapFile.empty('Example.kmz')
    m.import_records([route_record('A','',[make_line(p)],(True,)) for p in paths],None,layer)
    return m

def stem_loop():
    a,b=point(0),point(2000)
    c,d,e=point(3500),point(3500,1500),point(2000,1500)
    return [[a,b],[c,b],[c,d,e],[b,e]]

class Studio(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        env=patch.dict(os.environ,LOCALAPPDATA=tmp.name)
        env.start()
        self.addCleanup(env.stop)
    def test_loop_with_stem(self):
        p=Plan(stem_loop())
        self.assertAlmostEqual(p.cum[-1],10000,places=3)
        self.assertEqual(p.track[0],p.track[-1])
        self.assertEqual(p.counts[0],2)
        marks,total=direction_stations(p.records())
        self.assertLess(meters(marks[1][1],marks[9][1]),.001)
        self.assertLess(math.cos(marks[1][2]-marks[9][2]),-.999)
        m=model_for(stem_loop())
        ids,total=add_directions(m,p.records(),source=p.source())
        self.assertEqual(len(ids),10)
        positions=[m.marks[i].find('.//'+K+'hotSpot').get('y') for i in sorted(ids)]
        self.assertNotEqual(positions[1],positions[9])
        rec,src=line_start_at(p.source(),point(2500))
        self.assertAlmostEqual(direction_stations(rec)[1],total,delta=.1)
        gp=self.folder/'trip.gpx'
        write_gpx(p,gp)
        doc=ET.parse(gp)
        self.assertEqual(len(doc.findall('.//{*}trkseg')),1)
        self.assertEqual(len(doc.findall('.//{*}trkpt')),len(p.track))
        self.assertFalse(doc.findall('.//{*}time'))
        self.assertAlmostEqual(p.at(1000)[0][0],p.at(9000)[0][0],places=8)
    def test_choice(self):
        a,b,c,d,e=point(0),point(100),point(0,200),point(-200),point(0,-100)
        paths=[[a,b,c,a],[a,d,e,a]]
        p=Plan(paths)
        self.assertTrue(p.options)
        p=Plan(paths,choices=[p.options[0]])
        self.assertFalse(p.problems)
        self.assertEqual(len(p.walk),2)
        self.assertFalse(Plan(paths,flags={1:0}).problems)
    def test_gap(self):
        a,b,c,d=map(point,(0,100,150,300))
        p=Plan([[a,b],[c,d]],1)
        self.assertFalse(p.track)
        self.assertEqual(len(p.components),2)
        with self.assertRaises(ValueError):p.records()
        p=Plan([[a,b],[d,c],[b,c]],1)
        self.assertAlmostEqual(p.cum[-1],300)
        p=Plan([[a,b],[d,c],[b,c]],2)
        self.assertAlmostEqual(p.cum[-1],600)
        self.assertTrue(Plan([[a,b]],2,flags={0:1}).problems)
    def test_chain(self):
        for count in (2,3,15):
            paths=[[point(10*i),point(10*i+10)][::(-1)**i] for i in range(count)]
            random.Random(99).shuffle(paths)
            out=chain(paths)
            self.assertEqual(len(out),count+1)
            self.assertAlmostEqual(length(out),count*10)
        a,b,c,d=map(point,(0,5,10,20))
        self.assertEqual(chain([[a,b],[c,b],[c,a]])[0],a)
        for paths in ([[a,b],[b,c],[d,b]],[[a,b],[c,d]],[[a,b],[point(5.5),d]]):
            with self.assertRaises(ValueError):chain(paths)
    def test_edit(self):
        path=[point(0),point(500,z=200),point(1000,z=300)]
        m=model_for([path])
        parts,sel=split(geometry(m,0)[0],.4,.56)
        self.assertAlmostEqual(length(parts[sel]),80,places=4)
        self.assertAlmostEqual(parts[sel][0][2],140)
        original=m.root
        rewrite(m,[0],0,parts,active=sel)
        self.assertEqual(len(m.rows),3)
        m.undo()
        self.assertIs(m.root,original)
        m.redo()
        rewrite(m,[0,1,2],0,[chain([geometry(m,i)[0] for i in (0,2,1)])])
        file=self.folder/'result.kmz'
        m.export(file)
        m=MapFile(file)
        self.assertEqual(len(m.rows),1)
        self.assertTrue(m.rows[0]['simple'])
        self.assertAlmostEqual(m.rows[0]['length'],1000,delta=.1)
        with self.assertRaises(ValueError):split(path,0)
        ring=path+[point(500,500),path[0]]
        for x,y in [(1,2),(1.2,3.8),(3,.2)]:
            parts,k=split(ring,x,y)
            self.assertAlmostEqual(sum(length(p) for p in parts),length(ring),delta=.001)
            self.assertEqual(k,int(x>y))
    def test_group_cut(self):
        paths=stem_loop()
        m=MapFile.empty()
        m.import_records([route_record('Group','',list(map(make_line,paths)),(True,)*4)],0)
        items,index=split(geometry(m,0)[1],.5)
        rewrite(m,[0],0,items,1)
        self.assertEqual(len(m.rows),3)
        self.assertEqual(len(geometry(m,0)),3)
        self.assertEqual(len(list(paths_from(m,m.groupable_ids))),5)
    def test_preset(self):
        m=model_for([[point(0),point(200)]])
        original=m.root
        profiles.preset(m,0,'Schody',{})
        self.assertFalse(m.rows[0]['stairs_restore'])
        m.undo()
        action=dict(kind=2,width=5,color='#ffaa01',target='Test2',a=10)
        profiles.preset(m,0,'Work',action)
        i=m.last_renamed_index
        self.assertEqual(line_style(m,m.marks[i]),('#ffaa01',5))
        self.assertTrue(m.has_dashes(i))
        self.assertEqual(m.layer_names[m.rows_by_id[i]['layer']],'Test2')
        m.undo()
        self.assertIs(m.root,original)
        profiles.preset(m,0,'Stairs',dict(kind=3,target='Stairs'))
        self.assertTrue(m.rows[0]['stairs_restore'])
        m.undo()
        profiles.preset(m,0,'Arrows',dict(kind=5,a=30,b=20))
        self.assertEqual(len(m.rows),2)
        with self.assertRaises(ValueError):geometry(m,0)
    def test_profile_folders(self):
        from layer_tools import profile_layer_edit
        from color_palette import layer_legend
        m=MapFile.empty()
        p=profiles.empty()
        p['layers']={'New':dict(color='#19A342'),'Blue':dict(color='#123456')}
        added,updates,matches=profiles.map_plan(m,p,requested={'New'})
        self.assertEqual(added,{'New':'#19A342'})
        m.commit(*profile_layer_edit(m,added,updates))
        self.assertTrue(m.dirty)
        self.assertEqual(m.layer_names[1:],['New'])
        self.assertEqual(layer_legend(m),[('New',('#19A342',))])
        self.assertIsNone(profile_layer_edit(m,{'new':'#19a342'},{}))
        self.assertTrue(m.undo())
        self.assertFalse(m.dirty)
        self.assertTrue(m.redo())
        path=self.folder/'map.kmz'
        m.export(path)
        doc=MapFile(path)
        self.assertEqual(doc.import_style(1)[0].lower(),'ff42a319')
        self.assertEqual(profiles.map_layers(doc)['New'].upper(),'#19A342')
        doc.import_records([route_record('A','',[make_line([point(1),point(5)])],(True,))],1)
        self.assertEqual(doc.rows[0]['color'].lower(),'ff42a319')
        self.assertEqual(profiles.map_plan(doc,p,all_layers=True)[0],{'Blue':'#123456'})

    def test_profile_apply_existing(self):
        from layer_tools import profile_layer_edit
        m=MapFile(Path(__file__).parent/'Examples'/'Example.kmz')
        old=m.digest()
        colors=[r['color'] for r in m.rows]
        p=profiles.empty()
        p['layers']={'a · START':dict(color='#78c451'),'Missing':dict(color='#000001')}
        add,update,matched=profiles.map_plan(m,p,all_layers=True)
        self.assertEqual(matched,{'A · Start':'a · START'})
        self.assertEqual(list(add),['Missing'])
        m.commit(*profile_layer_edit(m,add,update))
        self.assertEqual(colors,[r['color'] for r in m.rows])
        self.assertEqual(m.import_style(1)[0],'ff51c478')
        self.assertTrue(m.undo())
        self.assertEqual(m.digest(),old)
        m.commit(*profile_layer_edit(m,add,update,paint=True))
        self.assertEqual(m.rows[0]['color'],'ff51c478')
        self.assertEqual([r['color'] for r in m.rows[1:]],colors[1:])
        self.assertEqual(m.layer_names.count('Missing'),1)
        self.assertTrue(m.undo())
        self.assertEqual(m.digest(),old)

    def test_default_line_width(self):
        from edytor_kmz import read_markings
        defaults=read_markings(self.folder/'markings.json')
        self.assertEqual(profiles.line_width(defaults),3)
        m=model_for([[point(0),point(500)]])
        m.standardize_width(8)
        m.defaults=defaults
        self.assertEqual(m.import_style(1)[1],3)
        self.assertEqual(line_style(m,m.marks[0])[1],8)
        m.apply_arrows({0})
        self.assertEqual(line_style(m,m.marks[1])[1],3)
        m.undo()
        defaults['width']=(4.5,)
        record=route_record('B','',[make_line([point(10),point(250)])],(True,))
        m.import_records([record],1)
        self.assertEqual(line_style(m,m.marks[1])[1],4.5)
        self.assertEqual(line_style(m,m.marks[0])[1],8)
        profiles.preset(m,1,'New',dict(width=6))
        self.assertEqual(line_style(m,m.marks[1])[1],6)
        out=self.folder/'widths.kmz'
        m.export(out)
        reloaded=MapFile(out)
        self.assertEqual([line_style(reloaded,x)[1] for x in reloaded.marks],[8,6])

    def test_match_line_width(self):
        from track_match import build_result
        from route_tools import parse_routes
        examples=Path(__file__).parent/'Examples'
        source=MapFile(examples/'Example.kmz')
        source.standardize_width(7)
        digest=source.digest()
        records,_=parse_routes(examples/'Example.gpx')
        for width in (None,4.5):
            out,_=build_result(source,records,self.folder/'route.kmz',width=width)
            self.assertEqual({line_style(out,m)[1] for m in out.marks},{width or 3})
            self.assertEqual(source.digest(),digest)

    def test_new_tab_only_uses_template_on_explicit_apply(self):
        from kmz_documents import DocumentTabsMixin
        from layer_tools import add_layer
        from unittest.mock import Mock
        app=Mock()
        app.preferences=profiles.load()
        profile=profiles.empty()
        profile['layers']={'A':dict(color='#123456'),'B':dict(color='#ff0033'),'C':{}}
        app.preferences['profiles']['Template']=profile
        app.preferences['default']='Template'
        profiles.save(app.preferences)
        app.preferences=profiles.load()
        app.document_busy.return_value=False
        app._new_document_counter=0
        app.available_document_path.return_value=(self.folder/'test.kmz',1)
        app.map_class=MapFile
        DocumentTabsMixin.new_document(app)
        blank=app.add_document.call_args.args[0]
        self.assertEqual(blank.layer_names[1:],[])
        self.assertEqual(blank.marks,[])
        self.assertFalse(blank.dirty or blank.undo_stack or blank.layer_defaults)
        DocumentTabsMixin.new_document(app,profile_name='Template')
        m=app.add_document.call_args.args[0]
        self.assertEqual(m.profile_name,'Template')
        self.assertEqual(m.layer_names[1:],['A','B','C'])
        self.assertEqual(m.layer_defaults,{1:'ff563412',2:'ff3300ff'})
        self.assertFalse(m.dirty)
        self.assertFalse(m.undo())
        add_layer(m,'Other')
        self.assertTrue(m.undo())
        self.assertEqual(m.layer_names[1:],['A','B','C'])
        m.export(self.folder/'template.kmz')
        self.assertEqual(MapFile(self.folder/'template.kmz').layer_defaults,m.layer_defaults)
        DocumentTabsMixin.new_document(app,profile_name=profiles.EMPTY)
        self.assertEqual(len(app.add_document.call_args.args[0].layer_names),1)
        self.assertEqual(app.preferences['default'],'Template')
        profile=app.preferences['profiles']['Template']
        profile['layers']={m.layer_names[0]:dict(color='#0066ff')}
        DocumentTabsMixin.new_document(app,profile_name='Template')
        self.assertEqual(app.add_document.call_args.args[0].layer_defaults,{0:'ffff6600'})

    def test_profile_name_validation(self):
        names={'Śląsk':{},'Park':{}}
        self.assertEqual(profiles.checked_profile_name(names,'  ŚLĄSK  ','Śląsk'),'ŚLĄSK')
        self.assertEqual(profiles.checked_profile_name(names,'Las','Park'),'Las')
        for bad in ['   ',' śLąSk ','a\nb','x'*513]:
            with self.assertRaises(ValueError):profiles.checked_profile_name(names,bad,'Park')

    def test_profile_rename_history(self):
        m=model_for([[point(0),point(100)]],'Path')
        previous=m.digest()
        m.profile_name='New'
        m.settings=dict(profiles={'New':profiles.empty(),'Earlier':profiles.empty()})
        m.commit_sync(None,'Old')
        profiles.remap_profile_names(m,{'Old':'Earlier'})
        self.assertTrue(m.undo())
        self.assertEqual(m.profile_name,'Earlier')
        profiles.remap_profile_names(m,{'Earlier':'Saved','New':'Final'})
        m.settings['profiles']={'Saved':profiles.empty(),'Final':profiles.empty()}
        self.assertEqual(m.profile_name,'Saved')
        self.assertTrue(m.redo())
        self.assertEqual(m.profile_name,'Final')
        self.assertEqual(m.digest(),previous)

    def test_rename_profile_layer(self):
        p=profiles.empty()
        p['layers']={
            'A':dict(names={'Turn':dict(kind=2,target='B',a=30)}),
            'B':dict(color='#123456',priority=75,meaning='Trail',exclude=True,
                     names={'Path':dict(kind=3,target='B')}),
            'C':dict(names={'Other':dict(target='A')})}
        self.assertEqual(profiles.rename_profile_layer(p,'B','  Ścieżka  '),'Ścieżka')
        self.assertEqual(list(p['layers']),['A','Ścieżka','C'])
        self.assertEqual(p['layers']['Ścieżka'],dict(color='#123456',priority=75,
            meaning='Trail',exclude=True,names={'Path':dict(kind=3,target='Ścieżka')}))
        self.assertEqual(p['layers']['A']['names']['Turn'],dict(kind=2,target='Ścieżka',a=30))
        self.assertEqual(p['layers']['C']['names']['Other']['target'],'A')
        profiles.validate(p)
        profiles.rename_profile_layer(p,'Ścieżka','ŚCIEŻKA')
        self.assertEqual(p['layers']['A']['names']['Turn']['target'],'ŚCIEŻKA')

    def test_invalid_profile_layer_name_keeps_draft(self):
        p=profiles.empty()
        p['layers']={'A':dict(names={'Path':dict(target='B')}),'B':{}}
        before=json.dumps(p)
        for value in ('','  ',' a ','x'*513,'a\nb'):
            with self.assertRaises(ValueError):profiles.rename_profile_layer(p,'B',value)
            self.assertEqual(json.dumps(p),before)

    def test_remove_single_profile_layer(self):
        from preferences import Settings
        from unittest.mock import Mock
        w=Mock()
        w.profile=dict(layers={
            'A':dict(names={'Path':dict(kind=1)}),
            'B':dict(names={'Turn':dict(kind=2,target='A'),'Tree':dict(target='C')}),
            'C':dict(names={})})
        w.layer='B'
        w.paint_choices={}
        w.layers.get.return_value='B'
        w.name_layers.get.return_value='A'
        w.recolors={}
        w.current='Sample'
        with patch('preferences.messagebox.askyesno',return_value=False):
            Settings.remove_layer(w,True)
        self.assertIn('A',w.profile['layers'])
        with patch('preferences.messagebox.askyesno',return_value=True):
            Settings.remove_layer(w,True)
        self.assertEqual(list(w.profile['layers']),['B','C'])
        self.assertEqual(w.layer,'B')
        self.assertEqual(w.profile['layers']['B']['names'],{'Turn':dict(kind=2),'Tree':dict(target='C')})
        w.persist.assert_not_called()
        profiles.validate(w.profile)

    def test_neutral_first_start(self):
        from unittest.mock import Mock
        host=Mock()
        host.preferences=profiles.load()
        import studio_text
        self.assertEqual(studio_text.language(),'en')
        self.assertEqual(host.preferences['language'],'en')
        self.assertEqual(host.preferences['profiles'],{'Neutral':profiles.empty()})
        self.assertEqual(host.preferences['default'],'Neutral')
        m=MapFile.empty()
        profiles.attach(host,m)
        self.assertEqual(m.profile_name,'Neutral')
        self.assertFalse(m.layer_names[1:])
        self.assertFalse(profiles.choices(m,'Niebieski')[1])

    def test_blank_map_inherits_rules_without_layers(self):
        from unittest.mock import Mock
        host=Mock()
        host.preferences=profiles.load()
        host.preferences['profiles']['Neutral']['layers']['Roads']=dict(names={'Path':{}},priority=100)
        m=MapFile.empty()
        profiles.attach(host,m)
        self.assertFalse(m.layer_names[1:])
        self.assertIn('Path',profiles.choices(m,'Roads')[1])
        self.assertEqual(profiles.lookup(m.profile,'Roads')[1]['priority'],100)
        self.assertFalse(m.layer_names[1:])

    def test_delete_saved_profile(self):
        data=profiles.load()
        data['profiles']['Sample']=profiles.empty()
        data['default']='Sample'
        data['profiles']['Other']=profiles.empty()
        data['maps']={'a':'Sample','b':'Other'}
        change=profiles.without_profile(data,'Sample')
        self.assertIn('Sample',data['profiles'])
        self.assertNotIn('Sample',change['profiles'])
        self.assertEqual(change['default'],profiles.EMPTY)
        self.assertEqual(change['maps'],{'a':profiles.EMPTY,'b':'Other'})
        profiles.save({**data,**change})
        self.assertNotIn('Sample',profiles.load()['profiles'])

    def test_delete_last_profile(self):
        data=dict(profiles={profiles.EMPTY:profiles.empty()},default=profiles.EMPTY,maps={'a':profiles.EMPTY})
        change=profiles.without_profile(data,profiles.EMPTY)
        fallback=change['default']
        self.assertNotEqual(fallback,profiles.EMPTY)
        self.assertEqual(change['profiles'],{fallback:profiles.empty()})
        self.assertEqual(change['maps'],{'a':fallback})

    def test_profile_save_does_not_sync(self):
        from preferences import Settings
        from unittest.mock import Mock
        from copy import deepcopy
        app=Mock()
        app.preferences=profiles.load()
        app.map=m=model_for([[point(0),point(100)]],'Existing')
        app.documents={'test':{'model':m}}
        profiles.attach(app,m)
        old=m.digest(),m.profile_name,len(m.undo_stack)
        w=Mock()
        w.persist=lambda **fields:Settings.persist(w,**fields)
        w.host=app
        w.current='Template'
        w.data=deepcopy(app.preferences)
        w.data.update(default=w.current,language='pl')
        w.profiles=w.data['profiles']
        w.profile_keys={k:k for k in w.profiles}
        w.profiles[w.current]=profiles.empty()
        w.profiles[w.current]['layers']['New']=dict(color='#558866')
        self.assertTrue(Settings.save_profile(w))
        w.profiles[w.current]['layers'].clear()
        saved=profiles.load()
        self.assertEqual(saved['profiles']['Template']['layers']['New']['color'],'#558866')
        self.assertEqual(saved['default'],'Template')
        self.assertEqual(saved['language'],'en')
        self.assertEqual(app.preferences,saved)
        self.assertEqual(old,(m.digest(),m.profile_name,len(m.undo_stack)))
        self.assertEqual(m.layer_names[1:],['Existing'])
        app.new_document.assert_not_called()
        app.refresh.assert_not_called()

    def test_manual_profile_colors(self):
        from layer_sync import SyncPlan
        m=MapFile(Path(__file__).parent/'Examples'/'Example.kmz')
        old=m.digest()
        colors=[row['color'] for row in m.rows]
        p=profiles.empty()
        p['layers']={'A · Start':dict(color='#123456'),'Other':dict(color='#abcdef')}
        selections={'A · Start':(None,None),'B · North':('Other',None),'C · South':(None,'#492400')}
        plan=SyncPlan(m,p,paint=True,overrides=selections)
        self.assertEqual(plan.matches['B · North'],'Other')
        self.assertEqual(plan.new,{})
        self.assertEqual(plan.outside,[])
        m.commit(*plan.prepare({}))
        self.assertEqual([r['color'].lower() for r in m.rows],[colors[0].lower(),'ffefcdab','ff002449'])
        self.assertEqual(len(m.layer_names),4)
        self.assertTrue(m.undo())
        self.assertEqual(m.digest(),old)
        self.assertEqual(SyncPlan(m,p,paint=False,overrides=selections).paint_colors,{})
        self.assertEqual(SyncPlan(m,p,paint=True).paint_colors,{'A · Start':'#123456'})

    def test_custom_line_colors_leave_points_unchanged(self):
        from layer_sync import SyncPlan
        m=model_for([[point(0),point(100)]],'Path')
        icon=ET.SubElement(m.folders[1],K+'Placemark')
        ET.SubElement(ET.SubElement(icon,K+'Point'),K+'coordinates').text='19,50,0'
        m.reindex()
        old=ET.tostring(icon)
        plan=SyncPlan(m,profiles.empty(),paint=True,overrides={'Path':(None,'#ff3344')})
        self.assertEqual(plan.line_counts,{'Path':1})
        m.commit(*plan.prepare({}))
        self.assertEqual(m.rows[0]['color'].lower(),'ff4433ff')
        self.assertEqual(ET.tostring(m.marks[-1]),old)

    def test_chrome_install_and_repair(self):
        import street_view_install as ext
        local=self.folder/'local'
        result=ext.install(local=local,home=self.folder)
        self.assertEqual(result.status,'installed')
        target=local/'KMZ Studio'/'Street View'
        self.assertEqual(result.folder,target)
        self.assertEqual({p.name for p in target.iterdir()},set(ext.FILES))
        with patch.object(ext,'_write',side_effect=AssertionError):
            self.assertEqual(ext.install(local=local,home=self.folder).status,'current')
        (target/'mapa.js').unlink()
        self.assertEqual(ext.install(local=local,home=self.folder).status,'updated')
        self.assertEqual((target/'mapa.js').read_bytes(),(ext.BUNDLED/'mapa.js').read_bytes())

    def test_chrome_legacy_upgrade_and_no_downgrade(self):
        import street_view_install as ext
        local=self.folder/'AppData'/'Local'
        target=self.folder/'Documents'/'Codex'/'KMZ Studio - Street View'
        target.mkdir(parents=True)
        manifest=json.loads((ext.BUNDLED/'manifest.json').read_bytes())
        manifest['version']='1.45'
        (target/'manifest.json').write_text(json.dumps(manifest),'utf8')
        (target/'okno.js').write_text('previous','utf8')
        (target/'extra.txt').write_text('extra','utf8')
        result=ext.install(local=local,home=self.folder)
        self.assertEqual((result.status,result.folder),('updated',target))
        for filename in ext.FILES:self.assertEqual((ext.BUNDLED/filename).read_bytes(),(target/filename).read_bytes())
        self.assertEqual((target/'extra.txt').read_text('utf8'),'extra')
        manifest['version']='1.200'
        (target/'manifest.json').write_text(json.dumps(manifest),'utf8')
        (target/'okno.js').write_text('newer','utf8')
        self.assertEqual(ext.install(local=local,home=self.folder).status,'newer')
        self.assertEqual((target/'okno.js').read_text('utf8'),'newer')

    def test_chrome_update_failure_restores_old_files(self):
        import street_view_install as ext
        local=self.folder/'local'
        target=ext.install(local=local,home=self.folder).folder
        for filename in ('mapa.js','okno.js'):(target/filename).write_text('previous','utf8')
        original=ext._write
        def fail_second(path,data):
            if path.name=='okno.js':raise PermissionError('locked')
            original(path,data)
        with patch.object(ext,'_write',side_effect=fail_second):
            self.assertEqual(ext.install(local=local,home=self.folder).status,'error')
        for filename in ('mapa.js','okno.js'):self.assertEqual((target/filename).read_text('utf8'),'previous')

    def test_frozen_restart(self):
        from edytor_kmz import App
        from types import SimpleNamespace
        import sys
        app=SimpleNamespace(map=None,documents={})
        exe=str(self.folder/'KMZ Studio v148.exe')
        with patch.object(sys,'frozen',True,create=True),patch.object(sys,'executable',exe),patch('subprocess.Popen') as start:
            App.restart_editor(app)
        self.assertEqual(start.call_args.args[0],[exe])
        self.assertEqual(start.call_args.kwargs['env']['PYINSTALLER_RESET_ENVIRONMENT'],'1')
        self.assertEqual(Path(start.call_args.kwargs['cwd']),self.folder.resolve())

    def test_restart_passes_saved_maps_and_restores_active_tab(self):
        from edytor_kmz import App
        from types import SimpleNamespace
        path=Path(__file__).parent/'Examples'/'Example.kmz'
        m=MapFile(path)
        other=MapFile(path)
        other.path=self.folder/'Second.kmz'
        other.path.write_bytes(path.read_bytes())
        draft=MapFile.empty()
        draft.new_document=True
        app=SimpleNamespace(map=m,documents={i:dict(model=x) for i,x in enumerate((m,draft,other))})
        with patch('subprocess.Popen') as start:App.restart_editor(app)
        self.assertEqual(start.call_args.args[0][-3:],[str(m.path),str(other.path),str(m.path)])
        self.assertNotIn(str(draft.path),start.call_args.args[0])

    def test_profile_sync_roundtrip(self):
        from layer_sync import SyncPlan, MOVE, DELETE
        from layer_tools import add_layer
        m=MapFile(Path(__file__).parent/'Examples'/'Example.kmz')
        add_layer(m,'Empty')
        old=m.digest()
        colors=[r['color'] for r in m.rows]
        p=profiles.empty()
        p['layers']={'a · START':dict(color='#78c451'),'New':dict(color='#000001')}
        plan=SyncPlan(m,p)
        self.assertEqual(plan.empty,['Empty'])
        self.assertEqual(plan.matches,{'A · Start':'a · START'})
        self.assertEqual(plan.counts,{'B · North':1,'C · South':1})
        original_count=len(m.undo_stack)
        change=plan.prepare({'B · North':(MOVE,'New'),'C · South':(DELETE,None)})
        self.assertEqual(old,m.digest())
        m.settings=dict(profiles={'old':profiles.empty(),'new':p})
        m.profile_name='new'
        m.profile=p
        m.commit_sync(change,'old')
        self.assertEqual(len(m.undo_stack),original_count+1)
        self.assertEqual(m.layer_names[1:],['A · Start','New'])
        self.assertEqual([r['color'] for r in m.rows],colors[:2])
        self.assertEqual(m.import_style(2)[0],'ff010000')
        self.assertIsNone(SyncPlan(m,p).prepare({}))
        new=m.digest()
        m.export(self.folder/'export.kmz')
        restored=MapFile(self.folder/'export.kmz')
        self.assertEqual(restored.layer_names,m.layer_names)
        self.assertEqual(len(restored.marks),2)
        self.assertTrue(m.undo())
        self.assertEqual((m.profile_name,m.digest()),('old',old))
        self.assertTrue(m.redo())
        self.assertEqual((m.profile_name,m.digest()),('new',new))

    def test_profile_sync_nested_and_hidden(self):
        from layer_sync import SyncPlan, MOVE, KEEP, DELETE
        m=model_for([[point(0),point(100)]],'Parent')
        folder=m.folders[1]
        child=ET.SubElement(folder,K+'Folder')
        ET.SubElement(child,K+'name').text='Child'
        ET.SubElement(ET.SubElement(child,K+'Placemark'),K+'Polygon')
        ET.SubElement(child,K+'GroundOverlay')
        extra=ET.SubElement(m.document,K+'Folder')
        ET.SubElement(extra,K+'name').text='Metadata'
        ET.SubElement(extra,K+'ExtendedData')
        empty=ET.SubElement(m.document,K+'Folder')
        ET.SubElement(empty,K+'name').text='Empty'
        ET.SubElement(empty,K+'Style',id='shared')
        m.reindex()
        plan=SyncPlan(m,profiles.empty())
        self.assertEqual(plan.counts,{'Parent':1,'Parent / Child':2})
        self.assertEqual(plan.empty,['Empty'])
        m.commit(*plan.prepare({'Parent':(DELETE,None),'Parent / Child':(KEEP,None)}))
        self.assertEqual(m.layer_names[1:],['Parent','Parent / Child','Metadata'])
        self.assertIn('shared',m.styles)
        self.assertEqual(len(m.marks),1)
        self.assertIsNotNone(m.marks[0].find(K+'Polygon'))
        plan=SyncPlan(m,profiles.empty())
        m.commit(*plan.prepare({'Parent / Child':(MOVE,m.layer_names[0])}))
        self.assertEqual(m.layer_names[1:],['Metadata'])
        self.assertIsNotNone(m.document.find(K+'GroundOverlay'))
        self.assertIsNotNone(m.document.find(K+'Placemark/'+K+'Polygon'))

    def test_profile_sync_requires_valid_decisions(self):
        from layer_sync import SyncPlan, MOVE, KEEP, DELETE
        from layer_tools import add_layer
        m=MapFile(Path(__file__).parent/'Examples'/'Example.kmz')
        plan=SyncPlan(m,profiles.empty())
        old=m.digest()
        keep={k:(KEEP,None) for k in plan.counts}
        self.assertIsNone(plan.prepare(keep))
        for bad in [{},{**keep,'B · North':(MOVE,'B · North')},
                    {**keep,'B · North':(MOVE,'C · South'),'C · South':(DELETE,None)},
                    {**keep,'C · South':(MOVE,'Missing')}]:
            with self.assertRaises(ValueError):plan.prepare(bad)
        self.assertEqual(old,m.digest())
        add_layer(m,'Other')
        with self.assertRaises(ValueError):plan.prepare(keep)

    def test_profile_sync_aliases_and_root(self):
        from layer_sync import SyncPlan
        m=model_for([[point(0),point(100)]],'NIEBIESKI – asfalt')
        p=dict(profiles.empty(),roller=True,layers={'Niebieski':{}})
        plan=SyncPlan(m,p)
        self.assertEqual(plan.matches,{'NIEBIESKI – asfalt':'Niebieski'})
        self.assertNotIn('Niebieski',plan.new)
        self.assertNotIn(m.layer_names[0],plan.outside)
        self.assertIn('Niebieski',SyncPlan(None,p).new)
        self.assertEqual(SyncPlan(m,profiles.empty()).counts,{'NIEBIESKI – asfalt':1})

    def test_profile_import(self):
        from copy import deepcopy
        source=MapFile(Path(__file__).parent/'Examples'/'Example.kmz')
        layers=profiles.map_layers(source)
        self.assertEqual(layers,{'A · Start':'#9c27b0','B · North':'#0288d1','C · South':'#0f9d58'})
        self.assertFalse(profiles.map_layers(MapFile.empty()))
        p=profiles.empty()
        self.assertEqual(profiles.import_layers(p,layers),(3,0))
        entry=p['layers']['B · North']
        entry.update(priority=75,color='#123456',names={'Route':dict(kind=2)})
        previous=deepcopy(p)
        self.assertEqual(profiles.import_layers(p,layers),(0,0))
        self.assertEqual(p,previous)
        self.assertEqual(profiles.import_layers(p,layers,update=True),(0,1))
        previous['layers']['B · North']['color']='#0288d1'
        self.assertEqual(p,previous)
        with self.assertRaises(ValueError):
            profiles.import_layers(p,{'Invalid':'?','Other':'#112233'})
        self.assertEqual(p,previous)

    def test_profile_dominant_color(self):
        from types import SimpleNamespace
        m=SimpleNamespace(layer_names=['Root','Tracks','Markers','Empty'],rows=[
            dict(layer=1,color='ff0000ff'),dict(layer=1,color='ff00ff00'),
            dict(layer=1,color='ff00ff00'),dict(layer=2,color='ffff0000',kind='point')])
        self.assertEqual(profiles.map_layers(m),{'Tracks':'#00ff00','Markers':'#0000ff','Empty':''})
        p=profiles.empty()
        self.assertFalse(profiles.choices(SimpleNamespace(profile=p),'Niebieski','ffd18802')[1])
        self.assertFalse(p['layers'])

    def test_preferences(self):
        import studio_profiles as pr
        data=pr.load()
        pr.save(data)
        self.assertEqual(pr.load(),data)
        with self.assertRaises(ValueError):pr.validate(dict(layers={},unexpected=True))
        self.assertEqual(layout([0]*3,(1920,1080),1920,1040),(1,2,2))
        for res in ((3440,1440),(3840,2160)):
            for scale in (1,1.25,1.5):self.assertEqual(layout([0]*3,res,res[0]/scale,res[1]/scale),(2,1,1))
        self.assertEqual(layout([3,4,3],(1920,1080),1920,1040),(3,4,3))
    def test_router(self):
        a,b,c=point(0),point(200),point(100,50)
        m=model_for([[a,b]],'A')
        m.import_records([route_record('B','',[make_line([a,c,b])],(True,))],None,'B')
        m.profile=dict(layers={'A':dict(priority=10),'B':dict(priority=100)})
        n=KmzNetwork(m,a,None)
        self.assertEqual(len(n.route(a,b,None)),3)
        m.profile['layers']['B']['exclude']=True
        n=KmzNetwork(m,a,None)
        self.assertEqual(len(n.route(a,b,None)),2)
        self.assertEqual(len(n.paths),1)
        m.apply_arrows({0})
        m.profile['downhill']=True
        n=KmzNetwork(m,a,None)
        with self.assertRaises(ValueError):n.route(a,b,None)
        self.assertEqual(len(n.route(b,a,None)),2)
    def test_cycle(self):
        m=model_for(stem_loop()[1:])
        n=KmzNetwork(m,point(0),None)
        graph=junctions(n.graph,None)
        self.assertTrue(find_loop(graph,6000,None,random.Random(1)))
    def test_quota(self):
        calls=[]
        def fetch(req,timeout):
            calls.append(req.host)
            if 'graphhopper' in req.host:
                raise routing.urllib.error.HTTPError(req.full_url,429,'Limit',{'X-RateLimit-Remaining':'0'},None)
            self.assertNotIn('fake-test',req.full_url)
            return io.BytesIO(b'{"code":"Ok","routes":[{"geometry":{"coordinates":[[19,50],[19.01,50]]}}]}')
        balance=routing.GraphHopperBalance()
        with patch.object(routing,'_reserve_osrm'):
            for _ in range(2):
                routing.fetch_leg((19,50),(19.01,50),'trekking',fetch,api_key='fake-test',balance=balance)
        self.assertEqual(calls,['graphhopper.com','routing.openstreetmap.de','routing.openstreetmap.de'])

if __name__=='__main__':unittest.main()
