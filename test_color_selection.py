"""Color selection, search/layer scope, and batch moves in the real Tk editor."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import test_drawing
from color_selection import ColorSelection, color_groups
from edytor_kmz import MapFile
from route_tools import route_record, make_line
from test_studio import point


class ColorGroups(unittest.TestCase):
    def test_exact_rgb_and_fallback(self):
        rows = [dict(id=i, color=c, kind='line', groupable=True) for i, c in
                enumerate(('FF0000FF', '7f0000ff', 'ff0000fe', None, 'ffd18802'))]
        rows.extend([dict(id=10, color='ff0000ff', kind='point', groupable=False),
                     dict(id=11, color='ff0000ff', kind='line', groupable=False)])
        self.assertEqual(color_groups(rows), {'#FF0000': {0, 1}, '#FE0000': {2}, '#0288D1': {3, 4}})


class FilteredSelection(unittest.TestCase):
    setUp = test_drawing.DrawingTests.setUp
    close_app = test_drawing.DrawingTests.close_app
    update_ui = test_drawing.DrawingTests.update_ui

    def populate(self):
        model = MapFile.empty('Color test.kmz')
        for layer, name, color in [('Mixed', 'Path one', 'ff0000ff'),
                                   ('Mixed', 'Path two', 'ff00ff00'),
                                   ('Mixed', 'Path three', '800000FF'),
                                   ('Mixed', 'Canal', 'ff0000ff'),
                                   ('Mixed', 'Path four', 'ffff0000'),
                                   ('Other', 'Path five', 'ff0000ff')]:
            target = model.layer_names.index(layer) if layer in model.layer_names else None
            line = make_line([point(0), point(120)])
            model.import_records([route_record(name, '', [line], (True,))],
                                 target, layer if target is None else '', line_color=color)
        self.app.add_document(model)
        self.update_ui()
        return model

    def test_pick_multiple_and_move_only_visible(self):
        app = self.app
        model = self.populate()
        app.checked = {3, 5}
        app.layer.current(2)
        app.refresh()
        app.map_toggle(4)
        app.query.set('  pATH  ')
        def select(dialog, window):
            self.assertEqual(dialog.groups, {'#FF0000': {0, 2}, '#00FF00': {1}, '#0000FF': {4}})
            self.assertTrue(dialog.confirm.instate(['disabled']))
            dialog.table.update_idletasks()
            x, y, w, h = dialog.table.bbox('#FF0000')
            dialog.click_row(SimpleNamespace(y=y + h // 2))
            dialog.toggle('#00FF00')
            dialog.toggle('#0000FF')
            dialog.toggle('#0000FF')
            self.assertEqual(dialog.chosen, {'#FF0000', '#00FF00'})
            dialog.confirm.invoke()
        with patch.object(ColorSelection, 'wait_window', select):
            app.select_color_button.invoke()
        self.update_ui()
        self.assertEqual(app.checked, {0, 1, 2})
        self.assertEqual(app.map_view.selected, app.checked)
        self.assertEqual(set(app.table.selection()), {'0', '1', '2'})
        for i in app.visible_ids:
            self.assertEqual(app.table.set(str(i), 'check'), '☑' if i in app.checked else '☐')
        self.assertEqual(app.query.get(), '  pATH  ')
        self.assertEqual(app.layer.get(), 'Mixed')
        before = model.digest()
        app.use_layer_color.set(False)
        app.target.set('Other')
        app.target.event_generate('<<ComboboxSelected>>')
        self.assertFalse(app.layer_button.instate(['disabled']))
        app.layer_button.invoke()
        self.update_ui()
        self.assertEqual({r['name'] for r in model.rows if r['layer'] == 1}, {'Canal', 'Path four'})
        self.assertEqual({r['name'] for r in model.rows if r['layer'] == 2},
                         {'Path five', 'Path one', 'Path two', 'Path three'})
        self.assertEqual(app.query.get(), '  pATH  ')
        self.assertEqual(app.layer.get(), 'Mixed')
        self.assertFalse(app.checked)
        self.assertTrue(model.undo())
        self.assertEqual(model.digest(), before)

    def test_all_layers_cancel_and_empty_filter(self):
        app = self.app
        self.populate()
        app.toggle('1')
        def cancel(dialog, window):
            self.assertEqual(dialog.groups['#FF0000'], {0, 2, 3, 5})
            dialog.toggle('#FF0000')
            dialog.cancel()
        with patch.object(ColorSelection, 'wait_window', cancel):
            app.select_color_button.invoke()
        self.update_ui()
        self.assertEqual(app.checked, {1})
        app.query.set('no matches')
        self.update_ui()
        self.assertTrue(app.select_color_button.instate(['disabled']))
        self.assertFalse(app.layer_move_ids())

    def test_filter_narrowed_after_selection(self):
        app = self.app
        self.populate()
        with patch('edytor_kmz.ColorSelection', return_value=SimpleNamespace(result={0, 2, 3, 5})):
            app.select_color_button.invoke()
        app.query.set('three')
        self.update_ui()
        self.assertEqual(app.layer_move_ids(), {2})
        app.toggle('2')
        self.assertFalse(app.layer_move_ids())
