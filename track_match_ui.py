from studio_text import tr, both
"""Native dialogs for generating a coloured loop from GPX and a reference KMZ."""
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox,simpledialog
from route_tools import parse_routes
from track_match import build_result,MatchCancelled


class MatchSettingsDialog(simpledialog.Dialog):
    def __init__(self,parent,gpx,documents,active,loader):
        self.gpx=gpx;self.loader=loader
        self.references=[(doc['model'],label) for key,doc,label in documents]
        self.initial=next((i for i,(key,doc,label) in enumerate(documents) if key==active),0)
        super().__init__(parent,tr('Koloruj trasę GPX według mapy KMZ'))
    def body(self,master):
        master.columnconfigure(0,weight=1)
        ttk.Label(master,text='Ślad GPX: '+self.gpx.name,wraplength=570).grid(row=0,column=0,columnspan=2,sticky='w',pady=(4,12))
        ttk.Label(master,text=tr('Mapa wzorcowa z oznaczeniami nawierzchni:')).grid(row=1,column=0,columnspan=2,sticky='w')
        self.reference=ttk.Combobox(master,state='readonly',width=58,values=[label for model,label in self.references])
        self.reference.grid(row=2,column=0,sticky='ew',pady=5)
        if self.references:self.reference.current(min(self.initial,len(self.references)-1))
        ttk.Button(master,text=tr('Wybierz KMZ…'),command=self.browse).grid(row=2,column=1,padx=(8,0))
        ttk.Label(master,text=tr('Tolerancja dopasowania GPS (m):')).grid(row=3,column=0,columnspan=2,sticky='w',pady=(10,0))
        self.tolerance=ttk.Spinbox(master,from_=2,to=50,increment=1,width=10);self.tolerance.set('15')
        self.tolerance.grid(row=4,column=0,sticky='w',pady=5)
        ttk.Label(master,text='Powstanie nowa karta zawierająca tylko przejechaną trasę.\n'
            'Program przytnie kopie odcinków KMZ i zachowa ich kolory oraz warstwy.\n'
            'Brakujące lub niejednoznaczne fragmenty GPX będą szare, w warstwie do sprawdzenia.\n'
            'Mniejsza tolerancja ogranicza pomyłki na równoległych drogach; większa uwzględnia większy błąd GPS.',
            wraplength=570,justify='left').grid(row=5,column=0,columnspan=2,sticky='w',pady=(10,4))
        return self.reference if self.references else self.tolerance
    def browse(self):
        path=filedialog.askopenfilename(parent=self,title=tr('Wybierz wzorcową mapę KMZ'),filetypes=[('Mapa KMZ','*.kmz')])
        if not path:return
        try:model=self.loader(path)
        except Exception as error:messagebox.showerror('Nie udało się otworzyć mapy',str(error),parent=self);return
        self.references.append((model,model.path.name+' — '+str(model.path.parent)))
        self.reference.configure(values=[label for model,label in self.references]);self.reference.current(len(self.references)-1)
    def validate(self):
        if not 0<=self.reference.current()<len(self.references):
            messagebox.showinfo(tr('Wybierz mapę'),'Wskaż otwartą mapę albo wybierz plik KMZ z dysku.',parent=self);return False
        model=self.references[self.reference.current()][0]
        if not any(row['groupable'] for row in model.rows):
            messagebox.showinfo(tr('Brak odcinków'),'Wybrana mapa nie zawiera odcinków liniowych. Wybierz mapę z oznaczeniami nawierzchni.',parent=self);return False
        try:
            tolerance=float(self.tolerance.get().replace(',','.'))
            if not 2<=tolerance<=50:raise ValueError()
        except ValueError:
            messagebox.showinfo('Tolerancja GPS','Podaj wartość od 2 do 50 metrów.',parent=self);return False
        return True
    def apply(self):self.result=(self.references[self.reference.current()][0],float(self.tolerance.get().replace(',','.')))


class MatchProgress(tk.Toplevel):
    def __init__(self,parent,reference,gpx,filename,tolerance,job=None):
        super().__init__(parent);self.title('Dopasowywanie trasy');self.transient(parent);self.resizable(False,False)
        self.result=None;self.error=None;self.cancel_event=threading.Event();self.events=queue.Queue()
        body=ttk.Frame(self,padding=18);body.pack(fill='both',expand=True)
        self.info=ttk.Label(body,text=tr('Wczytywanie śladu GPX…'),width=60,wraplength=480);self.info.pack(fill='x',pady=(0,12))
        self.bar=ttk.Progressbar(body,mode='indeterminate');self.bar.pack(fill='x');self.bar.start(20)
        self.cancel_button=ttk.Button(body,text=tr('Anuluj'),command=self.cancel);self.cancel_button.pack(pady=(12,0))
        self.protocol('WM_DELETE_WINDOW',self.cancel)
        self.update_idletasks();self.geometry(f'+{max(0,parent.winfo_rootx()+(parent.winfo_width()-self.winfo_width())//2)}+{max(0,parent.winfo_rooty()+(parent.winfo_height()-self.winfo_height())//2)}')
        self.grab_set()
        def work():
            try:
                update=lambda text:self.events.put(('progress',text))
                if job is not None:result=job(self.cancel_event,update)
                else:
                    records,_=parse_routes(gpx)
                    result=build_result(reference,records,filename,tolerance,self.cancel_event,update,width=parent.markings['width'][0])
                self.events.put(('result',result))
            except MatchCancelled:self.events.put(('cancelled',None))
            except Exception as error:self.events.put(('error',str(error)))
        self.worker=threading.Thread(target=work,name='KMZ-GPX-matching',daemon=True);self.worker.start()
        self.after(70,self.poll)
    def cancel(self):
        self.cancel_event.set();self.cancel_button.configure(state='disabled');self.info.configure(text=tr('Anulowanie dopasowania…'))
    def poll(self):
        last=None
        while True:
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=='progress':last=value;continue
            if kind=='result' and not self.cancel_event.is_set():self.result=value
            elif kind=='error' and not self.cancel_event.is_set():self.error=value
            self.bar.stop();self.grab_release();self.destroy();return
        if last and not self.cancel_event.is_set():self.info.configure(text=last)
        self.after(70,self.poll)


def colorize_gpx(host):
    if host.document_busy():return
    path=filedialog.askopenfilename(parent=host,title=tr('Wybierz GPX przejechanej trasy'),filetypes=[('Ślad GPX','*.gpx')])
    if not path:return
    gpx=Path(path)
    if gpx.suffix.lower()!='.gpx':
        messagebox.showerror(tr('Wybierz ślad GPX'),'Ta funkcja wymaga pliku GPX.',parent=host);return
    labels=host.document_labels()
    documents=[(key,doc,labels[key]) for key,doc in host.documents.items() if any(r['groupable'] for r in doc['model'].rows)]
    settings=MatchSettingsDialog(host,gpx,documents,host.active_document,host.map_class).result
    if settings is None:return
    reference,tolerance=settings
    filename=gpx.with_name(gpx.stem+'_kolorowa.kmz');number=1
    open_paths={doc['model'].path for doc in host.documents.values()}
    while filename.exists() or filename.resolve() in open_paths:
        number+=1;filename=gpx.with_name(gpx.stem+f'_kolorowa_{number}.kmz')
    host.busy=True
    try:
        if host.map:host.update_count()
        progress=MatchProgress(host,reference,gpx,filename,tolerance)
        host.wait_window(progress)
    finally:
        host.busy=False
        if host.map:host.update_count()
    if progress.error:
        messagebox.showerror(tr('Nie udało się dopasować trasy'),progress.error,parent=host);return
    if progress.result is None:
        host.status.configure(text=tr('Anulowano dopasowanie. Mapy pozostają bez zmian.'));return
    result,report=progress.result
    result.match_reference_path=reference.path
    result.match_tolerance=tolerance
    host.add_document(result);host.map_view.fit_all()
    matched=report['matched_m']/1000;unknown=report['unknown_m']/1000;total=report['total_m']/1000
    summary=f'Gotowa trasa: {total:.2f} km. Dopasowano: {matched:.2f} km. Do sprawdzenia: {unknown:.2f} km.'
    host.status.configure(text=summary+' Wynik jest w nowej karcie — eksportuj KMZ po sprawdzeniu.')
    messagebox.showinfo('Kolorowa trasa gotowa',summary+'\n\n'
        'Wynik zawiera przycięte kopie geometrii mapy wzorcowej. '
        'Szare fragmenty w warstwie „DO SPRAWDZENIA” zachowują przebieg GPX.\n\n'
        'Sprawdź wynik na mapie i użyj „Eksportuj KMZ…”. Pliki źródłowe pozostają bez zmian.',parent=host)


class ContinuitySettingsDialog(simpledialog.Dialog):
    browse=MatchSettingsDialog.browse
    def __init__(self,parent,current,references,loader,limit=20,join_tolerance=10):
        self.current=current;self.references=references;self.loader=loader;self.limit=limit;self.join_tolerance=join_tolerance
        super().__init__(parent,tr('Utwórz ciągłość według KMZ'))
    def body(self,master):
        master.columnconfigure(0,weight=1)
        ttk.Label(master,text='Mapa do poprawy: '+self.current.path.name,wraplength=570).grid(row=0,column=0,columnspan=2,sticky='w',pady=(4,12))
        ttk.Label(master,text=tr('Pierwotna mapa KMZ z pełnymi odcinkami:')).grid(row=1,column=0,columnspan=2,sticky='w')
        self.reference=ttk.Combobox(master,state='readonly',width=58,values=[label for model,label in self.references])
        self.reference.grid(row=2,column=0,sticky='ew',pady=5)
        if self.references:
            default=next((i for i,(model,label) in enumerate(self.references) if model.path==getattr(self.current,'match_reference_path',None)),0)
            self.reference.current(default)
        ttk.Button(master,text=tr('Wybierz KMZ…'),command=self.browse).grid(row=2,column=1,padx=(8,0))
        ttk.Label(master,text=tr('Maksymalna długość skrawka do uzupełnienia (m):')).grid(row=3,column=0,columnspan=2,sticky='w',pady=(10,0))
        self.maximum=ttk.Spinbox(master,from_=1,to=2000,increment=1,width=10);self.maximum.set(f'{self.limit:g}')
        self.maximum.grid(row=4,column=0,sticky='w',pady=5)
        ttk.Label(master,text=tr('Tolerancja przesunięcia końców (m):')).grid(row=5,column=0,columnspan=2,sticky='w',pady=(8,0))
        self.join=ttk.Spinbox(master,from_=.1,to=50,increment=1,width=10);self.join.set(f'{self.join_tolerance:g}')
        self.join.grid(row=6,column=0,sticky='w',pady=5)
        ttk.Label(master,text='Program szuka połączenia w KMZ między kolorowymi odcinkami przy luce.\n'
            'Uwzględnia także środek dłuższej linii i usuwa skrawki już pokryte kolorową trasą.\n'
            'Uzupełnia krótkie szare fragmenty w całej mapie, zachowując kolory i granice warstw.\n'
            'Tolerancja pozwala dopasować przesunięte końce i połączyć drobne przerwy we wzorcu.\n'
            'Większa tolerancja obejmuje większe przesunięcia, ale wymaga uważniejszego sprawdzenia sąsiednich dróg.\n'
            'Zgodne fragmenty o tej samej nazwie i stylu są scalane. Większe luki, niepewne połączenia\n'
            'i przerwy przekraczające tolerancję pozostają do sprawdzenia. Jedno Cofnij przywróci całość.',
            wraplength=570,justify='left').grid(row=7,column=0,columnspan=2,sticky='w',pady=(10,4))
        return self.maximum
    def validate(self):
        index=self.reference.current()
        if not 0<=index<len(self.references):
            messagebox.showinfo('Wybierz wzorzec','Wybierz pierwotny KMZ z pełnymi odcinkami.',parent=self);return False
        reference=self.references[index][0]
        if reference is self.current or reference.path==self.current.path:
            messagebox.showinfo('Wybierz wzorzec','Wskaż pierwotną mapę nawierzchni, a nie mapę wynikową ze skrawkami.',parent=self);return False
        try:
            limit=float(self.maximum.get().replace(',','.'))
            if not 1<=limit<=2000:raise ValueError()
        except ValueError:
            messagebox.showinfo('Długość skrawka','Podaj limit od 1 do 2000 m. Domyślna wartość to 20 m.',parent=self);return False
        try:
            value=float(self.join.get().replace(',','.'))
            if not .1<=value<=50:raise ValueError()
        except ValueError:
            messagebox.showinfo('Tolerancja końców','Podaj tolerancję od 0,1 do 50 m. Domyślnie 10 m.',parent=self);return False
        return True
    def apply(self):self.result=(self.references[self.reference.current()][0],float(self.maximum.get().replace(',','.')),float(self.join.get().replace(',','.')))


def create_continuity(host):
    from track_continuity import fill_gaps,is_review
    if host.document_busy() or host.map is None:return
    model=host.map
    if not any(is_review(model,row) for row in model.rows):
        messagebox.showinfo(tr('Brak skrawków'),'W tej mapie nie ma warstwy z odcinkami do sprawdzenia.',parent=host);return
    labels=host.document_labels()
    references=[(doc['model'],labels[key]) for key,doc in host.documents.items() if doc['model'] is not model and any(r['groupable'] for r in doc['model'].rows)]
    settings=ContinuitySettingsDialog(host,model,references,host.map_class,getattr(host,'continuity_gap_limit',20),getattr(host,'continuity_join_tolerance',10)).result
    if settings is None:return
    reference,limit,join_tolerance=settings;host.continuity_gap_limit=limit;host.continuity_join_tolerance=join_tolerance
    host.busy=True
    try:
        host.update_count()
        progress=MatchProgress(host,reference,None,None,15,
            job=lambda cancel,update:fill_gaps(model,reference,limit,getattr(model,'match_tolerance',15),cancel,update,join_tolerance=join_tolerance))
        progress.title(tr('Tworzenie ciągłości trasy'));progress.info.configure(text=tr('Przygotowywanie połączeń w KMZ…'))
        host.wait_window(progress)
    finally:
        host.busy=False;host.update_count()
    if progress.error:
        messagebox.showerror(tr('Nie udało się utworzyć ciągłości'),progress.error,parent=host);return
    if progress.result is None:
        host.status.configure(text=tr('Anulowano tworzenie ciągłości. Mapa pozostaje bez zmian.'));return
    working,report=progress.result
    if working is not None:
        model.dash_sources=working.dash_sources;model.zigzag_sources=working.zigzag_sources;model.members=working.members
        model.commit(working.root,working.modes)
        host.checked.clear();host.selected_arrow=None;host.layer.current(0);host.query.set('');host.refresh()
    summary=f"Uzupełniono {report['filled']} z {report['total']} skrawków ({report['filled_m']:.0f} m). Scalono {report['merged']} stykających się fragmentów."
    host.status.configure(text=summary+(' Możesz cofnąć całą operację lub zapisać KMZ.' if working is not None else ' Nie zmieniono mapy.'))
    messagebox.showinfo(tr('Ciągłość trasy'),summary+f"\n\nLimit skrawka: {limit:g} m. Tolerancja końców: {join_tolerance:g} m.\nDopasowania z tolerancją: {report['snapped_connections']}. Do wnętrza linii: {report['interior_anchors']}.\nSkrawki już pokryte trasą: {report['already_covered']}.\nPonad limit: {report['too_long']}. Bez pewnego połączenia: {report['unresolved']} (w tym bez sąsiednich odcinków: {report['no_anchors']}).\n"
        'Pozostałe skrawki nadal są w warstwie DO SPRAWDZENIA. Mapa wzorcowa pozostaje bez zmian.',parent=host)
