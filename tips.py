"""One delayed tooltip per application, including dynamically created controls."""
import tkinter as tk
from tkinter import ttk
from studio_text import both, tr, MESSAGES

TEXT = {
'Otwórz plik KMZ…':('Każdy wybrany plik otworzy się w osobnej karcie.','Open each selected file in a new tab.'),
'Otwórz GPX / KML…':('Wybierz zapis trasy, a potem docelową warstwę.','Choose a track file and its destination layer.'),
'Eksportuj KMZ…':('Zapisz aktywną mapę wraz z warstwami i oznaczeniami. Ctrl+S','Save this map with layers and markers. Ctrl+S'),
'Eksportuj GPX ▾':('Zapisz osobne ślady lub przygotuj jeden ciągły przebieg.','Save individual tracks or prepare one continuous ride.'),
'⚙ Ustawienia':('Zmień układ okien, język, profil, podpowiedzi i usługi.','Manage windows, language, profiles, suggestions and services.'),
'Warstwy…':('Dodawaj, usuwaj i zmieniaj nazwy warstw aktywnej mapy.','Create, delete and rename layers in the active map.'),
'Cofnij':('Przywróć stan przed ostatnią zmianą. Ctrl+Z','Undo the latest change. Ctrl+Z'),
'Ponów':('Przywróć cofniętą zmianę. Ctrl+Y','Redo the last change. Ctrl+Y'),
'Narzędzia':('Pokaż lub ukryj prawy panel.','Show or hide the right sidebar.'),
'Zwiń':('Ukryj zawartość panelu, aby powiększyć widok mapy.','Collapse this panel to give the map more room.'),
'Rozwiń':('Pokaż zawartość panelu.','Show panel contents.'),
'+':('Przybliż mapę o jeden poziom.','Zoom in one level.'),
'−':('Oddal mapę o jeden poziom.','Zoom out one level.'),
'Cała mapa':('Obejmij widokiem wszystkie widoczne odcinki i punkty.','Fit all visible lines and points in the view.'),
'Do zaznaczenia':('Przybliż widok do podświetlonych obiektów.','Fit selected objects in view.'),
'Zaznacz obszar':('Przeciągnij prostokąt na mapie. Ctrl dodaje do zaznaczenia.','Drag a box on the map. Hold Ctrl to add to your selection.'),
'Podkład':('Pokaż lub ukryj internetowy podkład mapy.','Show or hide online map tiles.'),
'Po drogach':('Nowe odcinki będą prowadzone po drogach przez wybrany silnik.','Route new legs along roads using the selected engine.'),
'Po KMZ':('Wyznaczaj trasę po liniach z mapy według preferencji profilu. Wynik trafi do nowej karty.','Follow map lines using profile preferences. Open the result in a new tab.'),
'Ręcznie':('Połącz kolejne kliknięcia prostymi liniami.','Join subsequent clicks with straight lines.'),
'Rower':('Użyj profilu rowerowego dla kolejnych punktów.','Use cycling preferences for the next legs.'),
'Pieszo / bieganie':('Użyj profilu pieszego dla kolejnych punktów.','Use walking preferences for the next legs.'),
'OSRM':('Trasuj online bez klucza GraphHopper.','Route online without a GraphHopper key.'),
'Rysuj nową trasę':('Wybierz warstwę i dodawaj punkty na mapie. Backspace usuwa punkt.','Choose a layer and add points on the map. Backspace removes a point.'),
'Edytuj punkty':('Przeciągaj punkty jednej linii. Shift + klik wstawia nowy punkt.','Drag vertices of one line. Shift+click to insert a point.'),
'Części grupy…':('Wybierz na mapie jeden fragment grupy do edycji lub usunięcia.','Pick a group part to edit or delete.'),
'Przelicz':('Wyznacz ponownie szkic według bieżących ustawień.','Recalculate the sketch with the current routing settings.'),
'Zatwierdź trasę':('Zastosuj szkic w pamięci. Plik zapiszesz oddzielnie.','Apply the sketch in memory. Save the file separately.'),
'Przenieś do warstwy':('Przenieś aktywny obiekt lub zaznaczone w tabeli odcinki widoczne po filtrowaniu.','Move the active object or the checked lines visible after filtering.'),
'Wybierz kolor…':('Otwórz paletę z kolorami warstw. Kolor zatwierdzisz osobno.','Open the layer palette. Apply the color separately.'),
'Zastosuj kolor':('Zmień kolor aktywnych obiektów bez przenoszenia ich między warstwami.','Recolor active objects while keeping their layers.'),
'Obejrzyj w Street View':('Przeciągnij przycisk na miejsce na mapie, aby otworzyć panoramę Google.','Drag the button onto the map to open a Google panorama.'),
'Zmień na przerywane':('Dodaj przerwy do wybranych linii. Krótsze trasy dostają mniejsze przerwy.','Add gaps to selected lines. Shorter paths receive smaller gaps.'),
'Zmień na ciągłe':('Odtwórz ciągły przebieg przerywanych odcinków.','Restore the continuous geometry of dashed paths.'),
'Zygzak — oznacz schody':('Zastosuj odstęp i wychylenie i przenieś linie do warstwy Schody.','Apply the zigzag and move lines to the stairs layer.'),
'Dodaj / odśwież strzałki':('Dodaj groty na osobnej warstwie. Zachowaj linię na jej warstwie.','Place arrowheads on a separate layer and keep the original line.'),
'Ujednolić wszystkie linie':('Zastosuj grubość do całej mapy, także poza filtrem.','Apply width to the whole map, including hidden lines.'),
'Generuj losową pętlę…':('Wybierz dystans i obszar. Gotowa pętla otworzy się w nowej karcie.','Choose length and area. Open the resulting loop in a new tab.'),
'Zaznacz wszystkie':('Zaznacz wszystkie obiekty widoczne w tabeli po filtrowaniu.','Check all objects visible after filtering.'),
'Odznacz wszystkie':('Usuń także zaznaczenia poza filtrem.','Clear checks even outside the filter.'),
'Do grupy: ciągłe':('Zaznacz widoczne pojedyncze linie ciągłe.','Check visible single solid lines.'),
'Do grupy: grupy / przerywane':('Zaznacz widoczne grupy i linie przerywane.','Check visible groups and dashed lines.'),
'Kopiuj do innej mapy…':('Skopiuj zaznaczenie do innej karty. Możesz też użyć Ctrl+C i Ctrl+V.','Copy the selection to another tab. You can also use Ctrl+C and Ctrl+V.'),
'Pobierz teren online':('Wyślij próbki współrzędnych do Open Topo Data. Zapisz profil razem z KMZ.','Send coordinates to Open Topo Data. Save the profile with the KMZ.'),
'▶ Symuluj przejazd':('Śledź przejazd od startu do mety. Zmieniaj tempo lub przewijaj suwakiem.','Watch the ride from start to finish. Adjust speed or scrub the slider.'),
'Następny problem':('Pokaż miejsce wymagające decyzji przed eksportem.','Zoom to the next unresolved connection.'),
'Dodaj kilometraż…':('Wyznacz odległości po zatwierdzonym przebiegu, łącznie z powrotami.','Mark the prepared ride including all return legs.'),
'Zapisz GPX…':('Zapisz jeden ślad bez zmiany mapy źródłowej.','Save one track without changing the source map.'),
'Zastosuj':('Zapisz ustawienia na tym komputerze.','Save preferences on this computer.'),
'Anuluj':('Zamknij bez zatwierdzania zmian.','Close without applying changes.'),
'OK':('Zatwierdź wybrane ustawienia.','Confirm your choices.'),
'…':('Otwórz paletę barw.','Open the color picker.'),
'×':('Zamknij ten panel.','Close this panel.'),
'':('Wybierz otwartą kartę z listy.','Choose an open tab from the list.'),
}
TEXT.update({"+ Dodaj kolor":["Zapisz wskazany kolor w osobistej palecie.","Save the selected color to your own palette."],"Usuń kolor":["Usuń wybrany kolor z osobistej palety.","Remove the current color from your palette."],"Więcej kolorów…":["Wybierz dokładny odcień z palety Windows.","Pick an exact shade with the system color picker."],"Wybierz":["Zatwierdź wybraną wartość i wróć do edytora.","Confirm the choice and return to the editor."],"Przywróć zwykłą linię":["Odtwórz przebieg sprzed dodania zygzaka.","Restore the geometry from before the zigzag."],"Usuń strzałki":["Usuń groty zjazdu powiązane z wybraną linią.","Remove the downhill arrows linked to the selected line."],"Wybierz własny obraz PNG / GIF…":["Dołącz obraz do pliku KMZ jako ikonę punktu.","Embed a point icon image in the KMZ."],"Użyj koloru warstwy":["Przy przenoszeniu nadaj obiektom kolor warstwy docelowej.","Use the target color when moving objects."],"Wyczyść":["Anuluj wybór koloru dla następnej operacji.","Reset the pending color choice."],"Odwrócony kierunek":["Skieruj groty przeciwnie do kolejności punktów.","Point arrows against the vertex order."],"Odwróć kierunek":["Zmień kierunek przejazdu, zachowując punkty trasy.","Switch travel direction while preserving route geometry."],"Edytuj nazwę warstwy…":["Zmień nazwę warstwy bez przenoszenia jej obiektów.","Rename the layer without moving its objects."],"Usuń warstwę…":["Usuń wskazaną warstwę razem z jej zawartością. Ctrl+Z cofa tę operację.","Delete this layer and all its contents. Ctrl+Z restores it."],"Dodaj warstwę…":["Utwórz pustą warstwę w aktywnej mapie.","Add an empty layer to this map."],"Zamknij":["Wróć do okna głównego.","Return to the main window."],"Szukaj":["Wyszukaj wpisany adres w serwisie Photon. Enter rozpoczyna szukanie.","Send this address to Photon. Enter starts the search."],"Usuń pinezkę":["Ukryj wynik wyszukiwania na mapie.","Clear the location pin."],"Odwróć kierunek grotów":["Dodawaj groty skierowane wstecz.","Create arrows facing the opposite way."],"Przywróć automatyczne":["Pozwól programowi dobrać okna i podział do monitora.","Let the app choose the window sizes and split."],"Domyślny profil dla nowych map":["Użyj tych ustawień również przy otwieraniu kolejnych map.","Use these preferences for new maps."],"Wyklucz":["Nie używaj tej warstwy podczas trasowania po KMZ i losowania pętli.","Skip this layer in KMZ routes and random loops."],"Edytuj wybraną część":["Przesuwaj punkty tylko wybranego fragmentu grupy.","Edit vertices of the chosen group part."],"Usuń wybraną część (Backspace)":["Usuń tylko tę część i zachowaj resztę grupy.","Remove only this part. Keep the rest of the group."],"Usuń punkt":["Usuń aktywny lub ostatni punkt szkicu. Backspace.","Remove the active or last draft point. Backspace."],"Otwórz panel GraphHopper":["Otwórz w przeglądarce panel zarządzania kluczami API.","Open the account dashboard in your browser."],"Magnes — do tej i innych linii":["Przyciągaj punkty do sąsiednich linii i wcześniejszych fragmentów szkicu.","Snap to nearby lines or earlier parts of this path."],"Usuń zapisany klucz":["Usuń lokalny wpis z Menedżera poświadczeń Windows.","Remove the local entry from Windows Credential Manager."],"Wybierz GPX…":["Wskaż ślad GPS z przejazdu.","Choose the recording of your ride."],"Wybierz KMZ…":["Wskaż wzorcowy plik z przebiegiem i kolorami dróg.","Choose the reference file with road geometry and colors."],"Zastąp wcześniejsze oznaczenia kierunku w tej mapie":["Usuń poprzednie oznaczenia kilometrażu przy dodawaniu nowych.","Remove existing distance markers when adding new ones."],"Licz dystans po poprawionej trasie KMZ":["Zachowaj kierunek GPX i pomiń usunięte objazdy.","Keep GPX direction while skipping removed detours."],"Przejazd tam i z powrotem":["Dolicz powrót tą samą drogą do startu.","Include the way back to the start."],"Wskaż start":["Wybierz na linii początek kilometrażu i symulacji.","Pick the start of the ride and its distance markers."],"Wskaż metę":["Ustaw miejsce zakończenia trasy A–B.","Set the last point of a one-way ride."],"Wskaż nawrót":["Wybierz punkt powrotu do startu.","Choose where to turn back."],"Resetuj wybór":["Usuń wskazania startu, mety i wybory na rozgałęzieniach.","Reset start, finish and junction choices."],"Ⅱ Pauza":["Zatrzymaj znacznik w bieżącym miejscu.","Pause at the current position."],"Wybierz odcinek":["Kontynuuj wzdłuż wskazanej odnogi.","Continue along this branch."],"Osobne pliki GPX…":["Zapisz każdą połączoną sieć osobno bez dorabiania połączeń.","Save each connected component separately."],"Pokaż łącznik":["Sprawdź przebieg i długość propozycji przed dodaniem.","Review the proposed path and length before adding it."],"Dodaj łącznik":["Zatwierdź połączenie wyłącznie w podglądzie przejazdu.","Include this connection in the ride preview only."],"Nowy":["Utwórz pusty profil z własną nazwą.","Create a new blank profile."],"Duplikuj":["Zacznij nowy profil od kopii aktualnych ustawień.","Create a copy of the active profile."],"Usuń":["Usuń wybrany wpis z ustawień profilu.","Remove this entry from profile settings."],"Importuj…":["Wczytaj profil z pliku JSON pod nową nazwą.","Load a JSON profile under a new name."],"Eksportuj…":["Zapisz profil do JSON bez ustawień okien i kluczy.","Save a JSON profile without keys or window settings."],"+ Warstwa profilu":["Przygotuj ustawienia dla warstwy o danej nazwie, także zanim utworzysz ją w KMZ.","Set up a layer by name before adding it to a map."],"Dodaj…":["Utwórz podpowiedź dla tej warstwy i wybierz akcję.","Create a suggestion with an optional action."],"Edytuj…":["Zmień nazwę lub parametry zaznaczonej podpowiedzi.","Modify the selected suggestion or its actions."],"Ustaw, zmień lub usuń klucz…":["Zarządzaj lokalnym kluczem API GraphHopper. Zmiana działa od razu.","Manage your local GraphHopper API key immediately."],"Konto GraphHopper ↗":["Otwórz stronę logowania i rejestracji.","Open sign-in and registration."],"Omijaj schody":["Pomiń schody przy wyznaczaniu trasy po KMZ.","Avoid stairs in KMZ routing."],"Omijaj strome zjazdy":["Pomiń przejazd zgodny z kierunkiem powiązanych grotów.","Avoid downhill travel in the direction of linked arrows."],"Dopuszczaj luki":["Dopuść oznaczone łączniki do weryfikacji przy braku połączenia.","Allow marked gaps to review when no continuous route exists."],"Cofnij punkt":["Przywróć poprzedni stan szkicu.","Restore the previous sketch."],"Anuluj szkic":["Odrzuć szkic i wróć do mapy.","Discard this sketch and return to the map."],"Anuluj wybór części":["Zakończ wskazywanie fragmentu bez zmian.","Stop picking a group part without edits."],"Widoczny obszar mapy":["Szukaj pętli wyłącznie w obecnym widoku.","Find loops inside the visible area only."],"Wskazany punkt startowy":["Po zatwierdzeniu wskaż na mapie miejsce rozpoczęcia pętli.","Choose the start on the map after confirming."]})
TEXT.update({
    'Aktualizuj kolory istniejących warstw profilu': ('Zastąp kolory warstw o tych samych nazwach. Podpowiedzi i priorytety zostaną zachowane.', 'Replace colors for matching layer names. Keep suggestions and priorities.'),
    '+ Warstwa profilu':('Dodaj warstwę do profilu. Na mapie pojawi się po zastosowaniu profilu.','Add a profile layer. Apply the profile to add the layer to the map.'),
    'Przemaluj istniejące odcinki':('Zastosuj kolory profilu także do obecnych linii w dopasowanych warstwach lub sam je dopasuj.','Apply profile colors to existing lines in matched layers or match them yourself.'),
    'Nowy': ('Utwórz pusty profil. Wybierz bieżącą lub nową kartę w polu „Zastosuj profil do”.', 'Create an empty profile. Choose the current or a new tab under Apply profile to.'),
    'Importuj warstwy z KMZ…':('Pobierz nazwy i kolory warstw z otwartej karty do profilu. Zastosuj profil, aby dodać warstwy do mapy bez kopiowania obiektów.', 'Import names and colors from an open tab. Apply the profile to add the layers to the map without copying features.'),
})
REVERSE={v:k for k,v in MESSAGES.items()}
def tip_for(app,w):
    if w is app.new_document_button:return both('Utwórz pustą kartę bez warstw profilu (Ctrl+T).','Create a blank tab without profile layers (Ctrl+T).')
    if w is app.table:return both('Kliknij kwadracik lub przytrzymaj Ctrl i kliknij odcinek na mapie albo wiersz w tabeli. Ponowny Ctrl + klik usuwa zaznaczenie tego odcinka.','Click a checkbox or hold Ctrl and click a line or row. Ctrl+click again to uncheck it.')
    if hasattr(w,'help_text'):return w.help_text
    if isinstance(w,tk.Canvas):return ''
    label=str(w.cget('text'))
    key=REVERSE.get(label,label)
    desc=getattr(w,'studio_tip',None) or (both(*TEXT[key]) if key in TEXT else both('Wybierz działanie w tym oknie — ','Use this control in the current window — ')+label)
    if str(w.cget('state'))=='disabled' or hasattr(w,'instate') and w.instate(['disabled']):
        if w in (app.group_button,app.join_button):why=both('Zaznacz co najmniej dwie linie przez Ctrl + klik.','Ctrl+click at least two lines.')
        elif key in ('Cofnij','Ponów','Cofnij punkt'):why=both('Brak zmian do przywrócenia.','No changes to restore.')
        elif key in ('▶ Symuluj przejazd','Zapisz GPX…','Dodaj kilometraż…'):why=both('Rozwiąż problemy na trasie.','Resolve the route issues.')
        elif key=='Przemaluj istniejące odcinki':why=both('Wybierz bieżącą kartę z odcinkami.','Choose the current tab containing lines.')
        elif key=='Importuj warstwy z KMZ…':why=both('Otwórz mapę KMZ z warstwami.', 'Open a KMZ map with layers.')
        elif not app.map:why=both('Otwórz lub utwórz mapę.','Open or create a map.')
        elif key=='Zastosuj kolor':why=both('Podświetl linię i wybierz kolor.','Highlight a line and choose a color.')
        elif key=='Przenieś do warstwy':why=both('Wybierz obiekt i warstwę docelową.','Select an object and target layer.')
        elif key=='Części grupy…':why=both('Podświetl jedną grupę.','Highlight one group.')
        else:why=both('Sprawdź zaznaczenie i zakończ bieżącą operację.','Check the selection and finish the current operation.')
        desc+='\n'+why
    return desc

def install(app):
    pending=popup=current=None
    def hide(event=None):
        nonlocal pending,popup,current
        if pending:app.after_cancel(pending)
        pending=None
        current=None
        if popup:
            old=popup
            popup=None
            old.destroy()
    def show(w):
        nonlocal pending,popup
        pending=None
        if not w.winfo_exists() or not w.winfo_ismapped():return
        msg=tip_for(app,w)
        if not msg:return
        tip=tk.Toplevel(app)
        popup=tip
        tip.withdraw()
        tip.overrideredirect(True)
        ttk.Label(tip,text=msg,background='#17343b',foreground='#ffffff',wraplength=345,padding=(11,8),justify='left').pack()
        tip.update_idletasks()
        if popup is not tip:return
        x,y=w.winfo_pointerxy()
        top=w.winfo_toplevel()
        x=max(top.winfo_rootx(),min(x+12,top.winfo_rootx()+top.winfo_width()-tip.winfo_reqwidth()))
        y=y+22 if y+tip.winfo_reqheight()+24<top.winfo_rooty()+top.winfo_height() else y-tip.winfo_reqheight()-14
        tip.geometry(f'+{x}+{y}')
        tip.attributes('-topmost',True)
        tip.deiconify()
    def schedule(event):
        nonlocal pending,current
        w=event.widget
        if event.state&256:return
        if w is app.table:
            if w.identify_region(event.x,event.y)!='heading' or w.identify_column(event.x)!='#1':
                if current is w:hide()
                return
        elif not isinstance(w,(ttk.Button,ttk.Checkbutton,ttk.Radiobutton,ttk.Menubutton,tk.Button,tk.Checkbutton,tk.Radiobutton)) and not hasattr(w,'help_text'):return
        if w is current:return
        hide()
        current=w
        pending=app.after(420,lambda:show(w))
    app.bind_all('<Enter>',schedule,add='+')
    app.table.bind('<Motion>',schedule,add='+')
    for ev in ('<Leave>','<Unmap>','<Destroy>'):
        app.bind_all(ev,lambda event:hide() if event.widget is current else None,add='+')
    for ev in ('<ButtonPress>','<MouseWheel>','<KeyPress>'):app.bind_all(ev,hide,add='+')
