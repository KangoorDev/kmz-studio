"""Exercise the suggestion dialog and the style it saves, without user data."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import preferences
import studio_profiles as profiles
from map_view import line_style
from test_studio import model_for, point


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.root.host = SimpleNamespace(markings={'width': (3,), 'dash': (30,)})
        self.root.layers = {'values': ('A', 'B')}
        self.root.names = lambda: {}
        self.enterContext(patch('preferences.messagebox.showwarning', side_effect=AssertionError))

    def dialog(self, item):
        # Build the actual widgets without entering the modal wait loop.
        with patch.object(preferences.Action, 'wait_visibility'), \
             patch.object(preferences.Action, 'grab_set'), \
             patch.object(preferences.Action, 'wait_window'):
            return preferences.Action(self.root, 'Trail', item)

    def test_existing_suggestion_does_not_acquire_a_width(self):
        dialog = self.dialog({'kind': 2})
        self.assertTrue(all(v.get() for v in dialog.keep.values()))
        self.assertTrue(dialog.validate())
        self.assertEqual(dialog.result, ('Trail', {'kind': 2}))
        model = model_for([[point(0), point(300)]], 'A')
        model.standardize_width(7)
        before = line_style(model, model.marks[0])
        profiles.preset(model, 0, *dialog.result)
        self.assertTrue(model.has_dashes(0))
        self.assertEqual(line_style(model, model.marks[0]), before)
        self.assertEqual(model.layer_names[model.rows[0]['layer']], 'A')

    def test_independent_overrides(self):
        style = dict(color='#ab0011', width=6, target='B')
        for mask in range(8):
            with self.subTest(mask=mask):
                dialog = self.dialog(style)
                expected = dict(kind=0)
                for pos, key in enumerate(style):
                    self.assertFalse(dialog.keep[key].get())
                    if mask & (1 << pos):
                        dialog.keep_boxes[key].invoke()
                        self.assertTrue(getattr(dialog, key).instate(['disabled']))
                    else:
                        expected[key] = style[key]
                self.assertTrue(dialog.validate())
                self.assertEqual(dialog.result[1], expected)
                model = model_for([[point(0), point(300)]], 'A')
                model.standardize_width(8)
                color = line_style(model, model.marks[0])[0]
                profiles.preset(model, 0, *dialog.result)
                self.assertEqual(line_style(model, model.marks[0]),
                                 (expected.get('color', color), expected.get('width', 8)))
                self.assertEqual(model.layer_names[model.rows[0]['layer']], expected.get('target', 'A'))
                dialog.destroy()

    def test_enable_and_restore_values(self):
        d = self.dialog({})
        for key in ('color', 'width', 'target'):
            d.keep_boxes[key].invoke()
        self.assertFalse(d.palette.instate(['disabled']))
        self.assertEqual(d.width.get(), '3')
        d.color.insert(0, '#fedcba')
        d.target.set('New')
        d.keep_boxes['color'].invoke()
        self.assertTrue(d.palette.instate(['disabled']))
        self.assertTrue(d.validate())
        self.assertEqual(d.result[1], dict(kind=0, width=3, target='New'))
        d.keep_boxes['color'].invoke()
        self.assertTrue(d.validate())
        self.assertEqual(d.result[1]['color'], '#fedcba')
