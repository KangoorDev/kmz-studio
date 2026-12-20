from studio_text import tr, both
"""Open a panorama at the point where the Street View button is dropped."""
import os
import subprocess
from tkinter import messagebox, TclError
from urllib.parse import urlencode
import webbrowser


def panorama_url(lon, lat):
    return 'https://www.google.com/maps/@?' + urlencode({
        'api': 1, 'map_action': 'pano', 'viewpoint': f'{lat:.7f},{lon:.7f}',
        'pitch': -15, 'fov': 85, 'kmz_split': 1})


def open_panorama(url, split):
    editor,mode,ratio=split if isinstance(split,tuple) else (2,1 if split else 3,1)
    where={1:'left' if editor==3 else 'right',2:'max',3:'tab',4:'other',5:'last'}[mode]
    url+=f'&kmz_window={where}&kmz_ratio={ratio}'
    if mode!=3:
        # A separate window avoids bringing a maximized browsing session
        # in front of the editor. The companion extension positions the tab.
        for root in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
            if not os.environ.get(root):
                continue
            chrome = os.path.join(os.environ[root], 'Google', 'Chrome', 'Application', 'chrome.exe')
            if os.path.isfile(chrome):
                try:
                    subprocess.Popen([chrome, '--new-window', url])
                    return True
                except OSError:
                    continue
    return webbrowser.open(url)


class StreetDrag:
    def __init__(self, app, button):
        self.app = app
        self.button = button
        self.canvas = app.map_view.canvas
        self.source = None
        button.bind('<ButtonPress-1>', self.press)
        button.bind('<B1-Motion>', self.motion)
        button.bind('<ButtonRelease-1>', self.release)
        button.bind('<Escape>', self.cancel)
        button.bind('<Unmap>', self.cancel)
        button.bind('<FocusOut>', self.cancel)

    def current_map(self):
        planner=self.app.route_planner
        if planner.active:
            return planner.model
        return None if self.app.document_busy() else self.app.map

    def press(self, event):
        if self.button.instate(['disabled']) or self.current_map() is None:
            return 'break'
        self.button.focus_set()
        self.source = self.current_map()
        self.button.state(['pressed'])
        self.button.configure(cursor='crosshair')
        self.app.status.configure(text=tr('Puść przycisk nad mapą, aby otworzyć Street View. Esc anuluje.'))
        return 'break'

    def position(self, event):
        if self.source is None or self.source is not self.current_map():
            return None
        # The button receives drag events even when the pointer leaves it.
        # Ignore panels floating over the map as well as other windows.
        try:
            if self.canvas.winfo_containing(event.x_root, event.y_root) is not self.canvas:
                return None
        except (TclError, KeyError):
            return None
        return event.x_root - self.canvas.winfo_rootx(), event.y_root - self.canvas.winfo_rooty()

    def motion(self, event):
        if self.source is None:
            return 'break'
        self.canvas.delete('street-target')
        pos = self.position(event)
        if pos is not None:
            x, y = pos
            self.canvas.create_polygon(x, y, x-8, y-15, x+8, y-15,
                                       fill='#ffbc25', outline='#493716', tags='street-target')
            self.canvas.create_oval(x-9, y-29, x+9, y-11, fill='#ffbc25',
                                    outline='#493716', tags='street-target')
            self.canvas.create_oval(x-4, y-24, x+4, y-16, fill='white',
                                    outline='#493716', tags='street-target')
        return 'break'

    def cancel(self, event=None):
        if self.source is None:
            return
        self.source = None
        self.canvas.delete('street-target')
        self.button.state(['!pressed'])
        self.button.configure(cursor='hand2')
        self.app.status.configure(text=tr('Anulowano wybór miejsca w Street View.'))
        return 'break'

    def release(self, event):
        pos = self.position(event)
        self.cancel()
        if pos is None:
            return 'break'
        lon, lat = self.app.map_view.lonlat(*pos)
        try:
            if not open_panorama(panorama_url(lon, lat), self.app.window_mode):
                raise OSError
            self.app.status.configure(text=f'Street View · {lat:.6f}, {lon:.6f}')
        except (OSError, webbrowser.Error):
            self.app.status.configure(text=tr('Nie udało się otworzyć Street View.'))
            messagebox.showwarning('Street View', 'Nie udało się otworzyć przeglądarki.', parent=self.app)
        return 'break'
