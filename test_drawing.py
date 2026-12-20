"""Offline Tk regression tests for starting, committing and reopening sketches."""
import os
from pathlib import Path
import tempfile
import time
import traceback
import unittest
from unittest.mock import patch

import edytor_kmz as editor
from route_planner import MODE_MANUAL


class DrawingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        env = patch.dict(os.environ, LOCALAPPDATA=temp.name, GRAPHHOPPER_API_KEY='')
        env.start()
        self.addCleanup(env.stop)
        self.errors = []
        for name in ('showerror', 'showwarning', 'showinfo', 'askyesno'):
            self.enterContext(patch('tkinter.messagebox.' + name,
                                    side_effect=lambda *args, **kw: self.errors.append(args)))
        self.enterContext(patch('graphhopper_key.load', return_value=''))
        self.enterContext(patch('map_view.MapView.request_tile'))
        self.app = editor.App()
        self.addCleanup(self.close_app)
        self.app.withdraw()
        self.app.map_view.basemap.set(False)
        self.app.report_callback_exception = lambda *exc: self.errors.append(
            ''.join(traceback.format_exception(*exc)))
        self.planner = self.app.route_planner
        self.update_ui()

    def close_app(self):
        for task in self.app.tk.call('after', 'info'):
            self.app.tk.call('after', 'cancel', task)
        self.app.destroy()

    def update_ui(self):
        self.app.update()
        self.assertFalse(self.errors, self.errors)

    def start_route(self, manual=True):
        planner = self.planner
        if manual:
            planner.draw_mode.set(MODE_MANUAL)
            planner.draw_mode_changed()
        planner.new_button.invoke()
        self.update_ui()
        self.assertTrue(planner.active and self.app.busy)
        self.assertEqual(planner.commit_button.master.winfo_manager(), 'pack')
        self.assertIs(self.app.map_view.route_editor, planner)
        planner.click(400, 240)
        planner.click(450, 240)
        self.update_ui()

    def commit(self):
        self.assertFalse(self.planner.commit_button.instate(['disabled']))
        self.planner.commit_button.invoke()
        self.update_ui()
        self.assertFalse(self.planner.active or self.app.busy)
        self.assertEqual(self.planner.launch_actions.winfo_manager(), 'pack')

    def test_draw_without_tab_then_edit_and_reopen(self):
        planner = self.planner
        planner.layer.current(len(planner.layer['values']) - 1)
        with patch.object(editor, 'GroupNameDialog') as dialog:
            dialog.return_value.result = 'Paths'
            self.start_route()
        self.commit()
        self.assertEqual(len(self.app.documents), 1)
        self.assertIn('Paths', self.app.map.layer_names)
        self.app.preview_row = 0
        self.app.update_count()
        planner.edit_button.invoke()
        self.update_ui()
        self.assertEqual(planner.edit_index, 0)
        planner.set_route_name('Edited')
        self.commit()
        path = self.folder / 'sample.kmz'
        self.app.map.export(path)
        saved = editor.MapFile(path)
        self.assertEqual([row['name'] for row in saved.rows], ['Edited'])

    def test_draw_with_suggested_action(self):
        self.app.add_document(editor.MapFile(Path(__file__).parent / 'Examples' / 'Example.kmz'))
        model = self.app.map
        count = len(model.rows)
        model.profile['layers'][model.layer_names[1]] = dict(names={'Trail': dict(color='#aabbcc')})
        planner = self.planner
        planner.layer.current(2)
        planner.name.set('Trail')
        planner.name.event_generate('<<ComboboxSelected>>')
        self.update_ui()
        self.start_route()
        self.assertTrue(planner.applies_name_preset)
        self.commit()
        self.assertEqual(len(model.rows), count + 1)
        self.assertEqual(next(row['color'] for row in model.rows if row['name'] == 'Trail'), 'ffccbbaa')

    def test_cancel_and_restart_on_blank_map_with_road_routing(self):
        self.app.new_document()
        planner = self.planner
        planner.layer.current(1)
        planner.new_button.invoke()
        self.update_ui()
        self.assertTrue(planner.cancel())
        self.assertFalse(self.app.map.rows)
        with patch('route_planner.fetch_leg', side_effect=lambda a, b, *args, **kw:
                   [(*a, 0), (*b, 0)]) as router:
            self.start_route(manual=False)
            deadline = time.monotonic() + 4
            while planner.routing_requested and time.monotonic() < deadline:
                self.update_ui()
                time.sleep(0.02)
            router.assert_called_once()
            self.commit()
        self.assertEqual(len(self.app.map.rows), 1)
