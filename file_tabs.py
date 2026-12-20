"""A header-only document tab strip: no notebook pages can cover the map."""
import tkinter as tk
from tkinter import ttk,font
from ui_theme import ACCENT, ACCENT_DARK, ACCENT_LIGHT, BORDER, INK, MUTED, PANEL, SURFACE


class FileTabStrip(tk.Canvas):
    def __init__(self,parent,**kwargs):
        kwargs.pop('style',None);kwargs.pop('height',None)
        super().__init__(parent,height=31,highlightthickness=0,borderwidth=0,
                         background=ttk.Style(parent).lookup('TFrame','background'),**kwargs)
        self._tabs={};self._selected='';self._boxes=[];self._offset=0;self._hover=None
        self._font=font.Font(self,family='Segoe UI',size=10)
        self.bind('<Configure>',lambda e:self.draw())
        self.bind('<Motion>',self.hover)
        self.bind('<Leave>',lambda e:self.hover(None))
        self.bind('<MouseWheel>',self.wheel)

    def add(self,child,text=''):
        # Keep only an identifier. The child is deliberately never mapped.
        self._tabs[str(child)]=text;self.draw()

    def tabs(self):return tuple(self._tabs)

    def tab(self,key,option=None,**kwargs):
        key=str(key)
        if 'text' in kwargs and self._tabs[key]!=kwargs['text']:
            self._tabs[key]=kwargs['text']
            self.draw()
        if option=='text':return self._tabs[key]
        if option is None:return {'text':self._tabs[key]}

    def select(self,key=None):
        if key is None:return self._selected
        key=str(key)
        if key not in self._tabs:raise tk.TclError('Unknown tab')
        if key==self._selected:return
        self._selected=key
        widths=self.widths();at=list(self._tabs).index(key);start=sum(widths[:at]);end=start+widths[at]
        available=max(1,self.winfo_width())
        if start<self._offset:self._offset=start
        elif end>self._offset+available:self._offset=max(0,end-available)
        self.draw();self.event_generate('<<NotebookTabChanged>>',when='tail')

    def forget(self,key):
        key=str(key);self._tabs.pop(key,None)
        if self._selected==key:self._selected=''
        self.draw()

    def widths(self):
        count=len(self._tabs)
        if not count:return []
        natural=[min(250,max(105,self._font.measure(text)+42)) for text in self._tabs.values()]
        available=max(1,self.winfo_width())
        if sum(natural)>available:
            return [min(width,max(90,available//count)) for width in natural]
        return natural

    def draw(self):
        self.delete('all');self._boxes=[]
        widths=self.widths();total=sum(widths);available=max(1,self.winfo_width())
        self._offset=max(0,min(self._offset,max(0,total-available)))
        left=-self._offset
        for (key,text),width in zip(self._tabs.items(),widths):
            right=left+width-3;self._boxes.append((key,left,right))
            selected=key==self._selected
            fill=ACCENT_LIGHT if selected else PANEL if key==self._hover else SURFACE
            self.create_rectangle(left+1,2,right,28,fill=fill,outline=BORDER,width=1)
            if selected:
                self.create_rectangle(left+1,26,right,28,fill=ACCENT,outline='')
            dirty=text.endswith(' *')
            caption=text[:-2] if dirty else text
            available=width-40-(11 if dirty else 0)
            while caption and self._font.measure(caption)>available:caption=caption[:-2]+'…' if len(caption)>2 else ''
            self.create_text(left+10,14,text=caption,font=self._font,anchor='w',fill=ACCENT_DARK if selected else INK)
            if dirty:
                self.create_oval(right-28,11,right-22,17,fill=ACCENT,outline='')
            self.create_text(right-12,14,text='×',font=('Segoe UI',13),fill=MUTED)
            left+=width

    def index(self,spec):
        if isinstance(spec,int):return spec
        if isinstance(spec,str) and spec.startswith('@'):
            x,y=map(float,spec[1:].split(','))
            if 0<=y<=30:
                for i,(key,left,right) in enumerate(self._boxes):
                    if left<=x<=right:return i
            raise tk.TclError('No tab at this position')
        return list(self._tabs).index(str(spec))

    def identify(self,x,y):
        try:index=self.index(f'@{x},{y}')
        except tk.TclError:return ''
        _,left,right=self._boxes[index]
        return 'Browser.close' if right-22<=x<=right-3 and 4<=y<=24 else 'Browser.label'

    def hover(self,event):
        key=None
        if event:
            try:key=self.tabs()[self.index(f'@{event.x},{event.y}')]
            except tk.TclError:pass
        if key!=self._hover:self._hover=key;self.draw()

    def wheel(self,event):
        self._offset+=-90 if event.delta>0 else 90;self.draw();return 'break'

    def enable_traversal(self):
        top=self.winfo_toplevel()
        top.bind('<Control-Tab>',lambda e:self.cycle(1))
        top.bind('<Control-Shift-Tab>',lambda e:self.cycle(-1))

    def cycle(self,step):
        if self._tabs:
            keys=self.tabs();at=keys.index(self._selected) if self._selected in keys else 0
            self.select(keys[(at+step)%len(keys)])
        return 'break'
