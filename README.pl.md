[![KMZ Studio – Your maps. Your routes. Your rules.](docs/brand/banner.webp)](https://kangoordev.github.io/kmz-studio/pl/)

[English](README.md) · **Polski**　|　[Strona programu](https://kangoordev.github.io/kmz-studio/pl/) · [Przejedź przykładową pętlę](https://kangoordev.github.io/kmz-studio/pl/#demo) · [Wydania](https://github.com/KangoorDev/kmz-studio/releases)

# KMZ Studio

**Bezpłatny edytor tras KMZ, KML i GPX dla Windows.** Wytnij fragment trasy dwoma kliknięciami na mapie, uporządkuj odcinki według koloru i sprawdź, którędy pojedziesz, zanim wyeksportujesz ślad GPX.

## Pobierz v148 na Windows x64

| Wersja | Którą wybrać? |
| --- | --- |
| **[Pobierz instalator](https://github.com/KangoorDev/kmz-studio/releases/download/v148/KMZ-Studio-v148-Setup.exe)** | Do regularnej pracy. Dodaje skrót w menu Start, opcjonalny skrót na pulpicie i wpis w menu „Otwórz za pomocą” dla KMZ. Zachowuje domyślną aplikację do map. |
| **[Pobierz Portable](https://github.com/KangoorDev/kmz-studio/releases/download/v148/KMZ-Studio-v148-Portable.exe)** | Na próbę lub do pracy bez instalacji. Uruchom pobrany plik EXE. Program zapisuje ustawienia i pamięć podręczną w profilu użytkownika Windows. |

Obie wersje zawierają Pythona. Przy pierwszym uruchomieniu interfejs jest po angielsku. Aby włączyć polski, otwórz **Settings → Windows and Street View**, wybierz język, zapisz ustawienia i uruchom program ponownie.

Pliki EXE nie mają podpisu cyfrowego. Porównaj wynik polecenia `Get-FileHash .\KMZ-Studio-v148-Setup.exe` w PowerShell z plikiem [SHA256SUMS.txt w wydaniu v148](https://github.com/KangoorDev/kmz-studio/releases/tag/v148). Dla wersji Portable wpisz nazwę pobranego pliku.

![KMZ Studio v148 z przykładową pętlą, warstwami i tabelą odcinków](docs/pl/editor.png)

## GPX czy KMZ?

- **Eksportuj GPX** — połącz osobne linie w ciągły ślad na rolki, rower lub spacer. Przed zapisem sprawdź kierunek i kolejność odcinków w symulacji.
- **Eksportuj KMZ** — zapisz całą mapę z kolorami linii, warstwami i punktami. Plik możesz potem otworzyć w KMZ Studio lub zaimportować do usługi [Moje Mapy Google](https://support.google.com/mymaps/answer/3024836?hl=pl). Po imporcie sprawdź wygląd mapy, bo część stylów może się różnić.

## Wypróbuj pętlę w minutę

Co się stanie, gdy do pętli dojeżdżasz tą samą drogą, którą wracasz? Na mapie wystarczy jedna linia. W śladzie GPX ten odcinek powinien pojawić się dwa razy. [Zobacz przejazd w przeglądarce](https://kangoordev.github.io/kmz-studio/pl/#demo) lub sprawdź go w programie.

1. Pobierz [przykładową mapę KMZ](https://raw.githubusercontent.com/KangoorDev/kmz-studio/main/Examples/Example.kmz) i otwórz ją w KMZ Studio.
2. Wybierz **Eksportuj GPX → Przygotuj ciągłą trasę GPX**, całą mapę i wariant **Pętla**.
3. Kliknij **Symuluj przejazd**. Zobacz, jak znacznik pokonuje pomarańczowy odcinek w obu kierunkach.
4. Przed zapisem sprawdź ewentualne czerwone fragmenty. Dla porównania możesz pobrać [gotowy ślad GPX](https://raw.githubusercontent.com/KangoorDev/kmz-studio/main/Examples/Example.gpx).

![Symulacja przejazdu z kierunkiem jazdy i wspólnym odcinkiem w obu kierunkach](docs/pl/ride.png)

## Praca na mapie

Kliknij linię, żeby ją podświetlić. **Ctrl + kliknięcie** zaznacza kolejne odcinki. Możesz też zaznaczyć obszar na mapie lub użyć pól wyboru w tabeli. **Ctrl+C** i **Ctrl+V** działają między kartami.

### Jak podzielić trasę lub wydzielić fragment?

Kliknij linię prawym przyciskiem w miejscu cięcia i wybierz **Podziel tutaj**. Żeby wydzielić fragment ze środka trasy, wybierz **Wydziel fragment** i wskaż drugą granicę na tej samej linii. Pomarańczowy podgląd pokazuje wybrany odcinek. Na zamkniętej pętli użyj dwóch granic.

**Łączenie** tworzy jedną linię ze stykających się odcinków. **Grupowanie** zachowuje osobne części bez dorysowywania połączeń.

### Jak uporządkować warstwę z wieloma kolorami?

1. Ustaw filtr warstwy i wyszukiwanie, aby ograniczyć listę odcinków.
2. Pod tabelą kliknij **Zaznacz według koloru**. Wybierz jeden lub kilka kolorów. Nowy wybór zastąpi poprzednie zaznaczenie.
3. W **Odcinki → Warstwa** wybierz miejsce docelowe. Aby zachować pierwotne kolory, odznacz **Użyj koloru warstwy**. Kliknij **Przenieś do warstwy**.

![Wybór kilku kolorów i liczba pasujących odcinków](docs/pl/select-by-color.png)

### Trasowanie i własne reguły

- Rysuj ręcznie, wyznaczaj trasę po drogach rowerem lub pieszo albo korzystaj z linii w KMZ. Przeciągaj punkty na mapie, żeby poprawić przebieg.
- Dopasuj ślad GPX do wzorcowej mapy KMZ, sprawdź niedopasowane fragmenty, dodaj kilometraż lub wygeneruj losową pętlę.
- Zacznij od pustego profilu **Neutralny**. W **Ustawienia → Profile i warstwy** dodaj warstwy i określ ich priorytet podczas trasowania. Zapisanie profilu i zastosowanie go do mapy to osobne czynności.
- W **Podpowiedzi i akcje** przypisz działanie do nazwy. Na przykład wybór podpowiedzi może zmienić linię na przerywaną. Dla koloru, grubości i warstwy docelowej osobno wybierzesz **Bez zmian**.

## Opcjonalny dodatek do Chrome

Przeciągnij **Obejrzyj w Street View** na wybrane miejsce na mapie. Dodatek ułatwia ustawienie okna Chrome i podział widoku między panoramę a mapę.

1. Uruchom KMZ Studio i znajdź folder dodatku w **Ustawienia → Okna i Street View**.
2. Otwórz w Chrome `chrome://extensions` i włącz **Tryb dewelopera**.
3. Kliknij **Załaduj rozpakowane** i wskaż folder dodatku. Przy nowej instalacji jest to `%LOCALAPPDATA%\KMZ Studio\Street View`.
4. Program aktualizuje pliki przy uruchomieniu. Po aktualizacji odśwież dodatek w Chrome.

## Dane, rozwój i licencja

Mapy edytujesz lokalnie. Podkłady map, wyszukiwanie miejsc, trasowanie po drogach, pobieranie wysokości i Street View korzystają z usług zewnętrznych. Opcjonalny GraphHopper wymaga własnego klucza API. [Usługi i dane lokalne](SERVICES.md)

[Budowanie i testy na Windows](installer/BUILD.md) · [Zgłoś błąd](https://github.com/KangoorDev/kmz-studio/issues) · [Logo i baner](docs/brand/)

Do zgłoszenia dołącz mały przykład. Usuń z niego prywatne lokalizacje, ścieżki do plików i klucze API.

[Licencja MIT](LICENSE) zezwala na używanie, modyfikowanie i rozpowszechnianie programu i dodatku, również komercyjnie. Zachowaj informację o prawach autorskich i treść licencji. [Komponenty zewnętrzne](licenses/) mają własne licencje. Dane mapowe i usługi podlegają warunkom dostawców.
