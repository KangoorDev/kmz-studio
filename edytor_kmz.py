"""Lokalny edytor linii KMZ. Python 3 + standardowa biblioteka."""
from __future__ import annotations
from studio_text import tr, both
import studio_profiles as profiles
import bisect
import collections
import copy
import io
import hashlib
import json
import math
import os
import sys
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import uuid
import unicodedata
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from color_palette import ColorDialog
from color_selection import ColorSelection, color_groups
from map_view import MapView, line_style
from elevation import load_elevation_profiles
from gpx_export import export_gpx
from route_tools import parse_routes, route_arrows, is_arrow, ArrowObstacles
from route_planner import RoutePlanner,GroupPartPicker
from map_tools import MapTools
from snapping import insert_junctions
from ui_theme import save_default_button, tooltip
from stairs import validate_stairs, zigzag, PREFIX as ZIGZAG_PREFIX
from icons import point_style
from name_presets import name_category
from kmz_documents import DocumentTabsMixin
from file_tabs import FileTabStrip
from track_match_ui import colorize_gpx,create_continuity
from track_directions import START_HINT,create_directions,create_line_directions,recalculate_direction_drop
from layer_tools import manage_layers,bind_layer_context
from surface_review import StreetDrag
from ui_theme import ACCENT, MUTED, PANEL, SURFACE, ToolPage, install_theme

K = "{http://www.opengis.net/kml/2.2}"
SEARCH_HISTORY_LIMIT = 12


def read_search_history(path):
    try:
        entries = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if not isinstance(entries, list):
        return []
    return [item.strip() for item in entries[:SEARCH_HISTORY_LIMIT] if isinstance(item, str) and item.strip()]


def same_xml(a, b):
    """Compare untouched KML subtrees without serializing them on every edit."""
    for left, right in zip(a.iter(), b.iter()):
        if (left.tag != right.tag or left.attrib != right.attrib or len(left) != len(right)
                or left.text != right.text or left.tail != right.tail):
            return False
    # Equal child counts at each position guarantee equal traversal lengths.
    return True


def length_m(a, b):
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(math.radians(b[0]-a[0])/2)**2
    return 12742017.6 * math.asin(min(1.0, math.sqrt(h)))


def coordinates(line):
    points = [tuple(map(float, token.split(','))) for token in line.findtext(K+'coordinates', '').split()]
    if len(points) < 2 or any(len(p) not in (2, 3) or not all(math.isfinite(x) for x in p) for p in points):
        raise ValueError(tr('Nieprawidłowe współrzędne linii.'))
    if len({len(p) for p in points}) != 1:
        raise ValueError('Linia zawiera współrzędne o różnej liczbie składowych.')
    return points


def dashed_geometry(line, gap_limit):
    points = coordinates(line)
    cum = [0.0]
    for a, b in zip(points, points[1:]):
        cum.append(cum[-1]+length_m(a, b))
    total = cum[-1]
    if total <= 0:
        raise ValueError(tr('Linia ma zerową długość.'))
    count = max(2, math.ceil((total+gap_limit)/(2*gap_limit)))
    if count > 50000:
        raise ValueError('Za dużo kresek. Zwiększ długość przerw.')
    gap = min(gap_limit, total/(2*count-1))
    dash = (total-gap*(count-1))/count

    def point_at(distance):
        if distance <= 0:
            return points[0]
        if distance >= total:
            return points[-1]
        j = min(len(points)-2, bisect.bisect_right(cum, distance)-1)
        fraction = (distance-cum[j])/(cum[j+1]-cum[j])
        return tuple(a+(b-a)*fraction for a, b in zip(points[j], points[j+1]))

    result = ET.Element(K+'MultiGeometry')
    result.tail = line.tail
    for i in range(count):
        start = i*(dash+gap)
        end = total if i == count-1 else start+dash
        section = [point_at(start)] + [p for j, p in enumerate(points) if start < cum[j] < end] + [point_at(end)]
        part = copy.deepcopy(line)
        part.attrib.pop('id', None)
        part.find(K+'coordinates').text = '\n'+'\n'.join(','.join(format(x, '.12f').rstrip('0').rstrip('.') for x in p) for p in section)+'\n'
        result.append(part)
    return result


def infer_modes(mark, depth=0):
    """Recover continuous members from groups saved by version 2."""
    parts = list(mark.iter(K+'LineString'))
    if mark.find(K+'LineString') is not None and len(parts)==1:
        return (True,)
    # A KML MultiGeometry describes parts, not whether they are dashes.
    # Only the editor's own geometry IDs provide positive dash evidence.
    fallback = tuple(False if is_arrow(p) or p.get('id','').startswith('kmz-editor-dash-') else None for p in parts)
    if depth >= 10:
        return fallback
    fields = mark.findall(K+'ExtendedData/'+K+'Data')
    for field in reversed(fields):
        if not field.get('name','').startswith('kmz_group_sources'):
            continue
        try:
            sources = [ET.fromstring(item['kml']) for item in json.loads(field.findtext(K+'value',''))]
            original_parts = [line for source in sources for line in source.iter(K+'LineString')]
            if [coordinates(line) for line in parts] == [coordinates(line) for line in original_parts]:
                return tuple(flag for source in sources for flag in infer_modes(source, depth+1))
        except (ValueError, KeyError, TypeError, ET.ParseError):
            continue
    return fallback


def validate_arrows(spacing, size):
    if not math.isfinite(spacing) or not 10 <= spacing <= 10000 or not math.isfinite(size) or not .5 <= size <= 500:
        raise ValueError('Odstęp musi wynosić od 10 do 10 000 m, a wielkość grotu od 0,5 do 500 m.')


MARKING_FIELDS = {
    'dash': ('gap',),
    'width': ('width_entry',),
    'stairs': ('stair_spacing', 'stair_amplitude'),
    'arrows': ('arrow_spacing', 'arrow_size'),
}


def marking_values(group, values):
    try:
        numbers = tuple(float(str(value).replace(',', '.')) for value in values)
        if len(numbers) != len(MARKING_FIELDS[group]):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(tr('Wpisz poprawne wartości liczbowe.')) from None
    if group == 'dash':
        if not 1 <= numbers[0] <= 10000:
            raise ValueError('Przerwa musi wynosić od 1 do 10 000 metrów.')
    elif group == 'width':
        if not 0 < numbers[0] <= 100:
            raise ValueError('Podaj grubość większą od 0 i nie większą niż 100 px.')
    else:
        validator = validate_stairs if group == 'stairs' else validate_arrows
        validator(*numbers)
    return numbers


def read_markings(path):
    defaults = {'stairs': (2, 2), 'arrows': (30, 30), 'dash': (30,), 'width': (profiles.DEFAULT_WIDTH,)}
    try:
        data = json.loads(path.read_text('utf8'))
    except (OSError, ValueError):
        return defaults
    if isinstance(data, dict):
        for group in defaults:
            if isinstance(data.get(group), list):
                try:
                    defaults[group] = marking_values(group, data[group])
                except ValueError:
                    pass
    return defaults


def meter_text(value):
    return str(value).removesuffix('.0').replace('.', ',')


class MapFile:
    def __init__(self, filename):
        self.path = Path(filename).resolve()
        with zipfile.ZipFile(self.path) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith('.kml')]
            if len(names) != 1:
                raise ValueError('Program obsługuje KMZ z jednym plikiem KML. W tym archiwum znaleziono: '+str(len(names)))
            self.kml_name = names[0]
            # Reading each entry through ZipFile already checks its CRC.
            try:
                self.members = [(copy.copy(info), archive.read(info)) for info in archive.infolist()]
            except zipfile.BadZipFile as error:
                raise ValueError('Uszkodzone archiwum KMZ.') from error
            raw = next(data for info,data in self.members if info.filename == self.kml_name)
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        elements = ET.iterparse(io.BytesIO(raw), events=['start-ns'], parser=parser)
        for _, pair in elements:
            if not (pair[0].startswith('ns') and pair[0][2:].isdigit()):
                ET.register_namespace(*pair)
        self.root = elements.root
        if self.root.tag != K+'kml':
            raise ValueError('Nieobsługiwany format KML (wymagany KML 2.2).')
        self.modes = {}
        self.dash_sources = {}
        self.zigzag_sources = {}
        self.direction_sources = {}
        self.elevation_profiles = {}
        self.undo_stack = []
        self.redo_stack = []
        state = next((data for info,data in self.members if info.filename == 'kmz-editor-state.json'), None)
        if state:
            try:
                state = json.loads(state)
                if state.get('sha256') == hashlib.sha256(raw).hexdigest():
                    self.dash_sources = state.get('dash_sources', {})
                    self.zigzag_sources = state.get('zigzag_sources', {})
                    sources=state.get('direction_sources', {})
                    self.direction_sources=sources if isinstance(sources,dict) else {}
                    self.elevation_profiles=load_elevation_profiles(state.get('elevation_profiles'))
                    marks = list(self.root.iter(K+'Placemark'))
                    for index, flags in state.get('modes', {}).items():
                        mark = marks[int(index)]
                        if len(flags)==len(list(mark.iter(K+'LineString'))) and all(f is None or type(f) is bool for f in flags):
                            if state.get('mode_schema',1)<2:
                                inferred=infer_modes(mark)
                                # Older releases conflated unknown multipart objects with dashes.
                                flags=[True if flag is True else evidence for flag,evidence in zip(flags,inferred)]
                            self.modes[mark] = tuple(flags)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                pass
        self.reindex()
        self.saved_digest = self.digest()

    def digest(self):
        cached = self._digest_cache
        if cached is not None and cached[0] is self.elevation_profiles:
            return cached[1]
        modes=[self.modes.get(mark,()) for mark in self.marks]
        digest=hashlib.sha256(ET.tostring(self.root)+json.dumps(modes).encode('utf-8'))
        if self.elevation_profiles:
            digest.update(json.dumps(self.elevation_profiles,sort_keys=True).encode('utf-8'))
        result = digest.hexdigest()
        self._digest_cache = (self.elevation_profiles, result)
        return result

    @property
    def dirty(self):
        return self.digest() != self.saved_digest

    def reindex(self):
        self._digest_cache = None
        self.document = self.root.find(K+'Document')
        if self.document is None:
            raise ValueError(tr('Brak głównego dokumentu KML.'))
        self.parents = {c:p for p in self.root.iter() for c in p}
        self.styles = {e.get('id'):e for e in self.root.iter() if e.get('id')}
        self.marks = list(self.root.iter(K+'Placemark'))
        self.folders = [self.document]+list(self.root.iter(K+'Folder'))
        self.layer_names = []
        folder_indices = {folder:index for index,folder in enumerate(self.folders)}
        for i, folder in enumerate(self.folders):
            pieces = []
            current = folder
            while current is not self.document:
                if current.tag == K+'Folder':
                    pieces.append(current.findtext(K+'name', 'Bez nazwy'))
                current = self.parents.get(current, self.document)
            base = ' / '.join(reversed(pieces)) if pieces else tr('(Główna warstwa)')
            label = base
            if label in self.layer_names:
                label += f' [{i}]'
            self.layer_names.append(label)
        self.rows = []
        previous_lengths = getattr(self, '_part_lengths', {})
        part_lengths = {}
        self.layer_colors = collections.defaultdict(collections.Counter)
        self.layer_defaults = {}
        for index,folder in enumerate(self.folders):
            for style in folder.findall(K+'Style'):
                if style.get('id'):continue
                raw=style.findtext(K+'LineStyle/'+K+'color','').strip().lower()
                if len(raw)==8 and all(x in '0123456789abcdef' for x in raw):
                    self.layer_defaults[index]=raw
                    break
        layer_counts = collections.Counter()
        for index, mark in enumerate(self.marks):
            folder = self.parents[mark]
            while folder not in folder_indices:
                folder = self.parents[folder]
            layer = folder_indices[folder]
            layer_counts[layer] += 1
            parts = list(mark.iter(K+'LineString'))
            if not parts:
                points=list(mark.iter(K+'Point'))
                if len(points)==1 and not any(list(mark.iter(K+kind)) for kind in ('Polygon','Model','Track','MultiTrack')):
                    try:
                        coords=[tuple(map(float,t.split(','))) for t in points[0].findtext(K+'coordinates','').split()]
                        if len(coords)!=1 or len(coords[0]) not in (2,3):continue
                        from route_tools import checked_point
                        point=checked_point(*coords[0][:3])
                    except (ValueError,TypeError):continue
                    self.modes[mark]=()
                    icon=point_style(self,mark)
                    self.rows.append(dict(id=index,name=mark.findtext(K+'name','Bez nazwy'),layer=layer,layer_no=layer_counts[layer],
                        kind='point',point=point,icon_style=icon,color=icon['kml_color'],selectable=True,
                        length=None,simple=False,groupable=False,multipart=False,dashable=False,stairs_ready=False,stairs_restore=False,status='Ikona / punkt'))
                continue
            color = self.color(mark)
            if color:
                self.layer_colors[layer][color] += 1
            line = mark.find(K+'LineString')
            simple = line is not None and len(parts) == 1
            groupable = not any(list(mark.iter(K+kind)) for kind in ('Point','Polygon','Model','Track','MultiTrack'))
            distance = None
            try:
                distance = 0
                for part in parts:
                    raw_coords = part.findtext(K+'coordinates','')
                    part_length = part_lengths.get(raw_coords, previous_lengths.get(raw_coords))
                    if part_length is None:
                        pts = coordinates(part)
                        part_length = sum(length_m(a,b) for a,b in zip(pts,pts[1:]))
                    part_lengths[raw_coords] = part_length
                    if part_length <= 0:
                        groupable = False
                    if not is_arrow(part):
                        distance += part_length
                simple = simple and groupable and distance > 0
            except (ValueError, TypeError):
                simple = groupable = False
                distance = None
            flags = self.modes.get(mark)
            if flags is None:
                flags = infer_modes(mark)
                self.modes[mark] = flags
            flags = tuple(False if is_arrow(part) else flag for flag,part in zip(flags,parts))
            self.modes[mark] = flags
            dashable = groupable and any(flags)
            base_flags=[flag for flag,part in zip(flags,parts) if not is_arrow(part)]
            simple = simple and base_flags==[True]
            if any(flag is None for flag in base_flags):
                status=tr('Grupa — typ nieustalony')
            elif all(base_flags):
                status=tr('Ciągła') if len(base_flags)==1 else tr('Grupa ciągłych')
            elif any(base_flags):
                status=tr('Grupa mieszana')
            else:
                status=tr('Przerywana')
            stair_parts=[part for part in parts if part.get('id','').startswith(ZIGZAG_PREFIX)]
            if stair_parts:
                status=tr('Zygzak / schody') if len(stair_parts)==len(base_flags) else tr('Grupa ze schodami')
            if any(is_arrow(part) for part in parts):
                status = tr('Strzałki zjazdu') if not base_flags else 'Strzałki zjazdu / '+status
            self.rows.append(dict(dashable=dashable, id=index, name=mark.findtext(K+'name', 'Bez nazwy'), layer=layer,
                                  layer_no=layer_counts[layer], groupable=groupable,
                                  length=distance, simple=simple, color=color, multipart=len(base_flags)>1,
                                  stairs_ready=groupable and all(base_flags) and not any(is_arrow(p) for p in parts),
                                  stairs_restore=not any(is_arrow(p) for p in parts) and any(p.get('id') in self.zigzag_sources for p in stair_parts),
                                  kind='line',selectable=groupable,status=status if groupable else 'Nieobsługiwana geometria'))
        self._part_lengths = part_lengths
        self.rows_by_id = {row['id']:row for row in self.rows}
        self.groupable_ids = {row['id'] for row in self.rows if row['groupable']}
        self.selectable_ids = {row['id'] for row in self.rows if row['selectable']}
        self.has_review_lines = any('do sprawdzenia' in self.layer_names[row['layer']].casefold()
                                    for row in self.rows if row['groupable'])

    def color(self, mark):
        inline = mark.find(K+'Style/'+K+'LineStyle/'+K+'color')
        if inline is not None:
            return (inline.text or '').strip()
        ref = mark.findtext(K+'styleUrl', '').strip()
        seen = set()
        while ref.startswith('#') and ref not in seen:
            seen.add(ref)
            style = self.styles.get(ref[1:])
            if style is None:
                break
            if style.tag == K+'Style':
                return style.findtext(K+'LineStyle/'+K+'color', '').strip() or None
            pairs = list(style.findall(K+'Pair'))
            pair = next((p for p in pairs if p.findtext(K+'key') == 'normal'), None)
            if pair is None:
                break
            direct = pair.findtext(K+'Style/'+K+'LineStyle/'+K+'color', '').strip()
            if direct:
                return direct
            ref = pair.findtext(K+'styleUrl', '').strip()
        return None

    def apply(self, selected_ids, gap_limit=30, target_layer=None, operation='dash', group_name='', custom_color=None, *, use_layer_color=True):
        if operation=='group':
            target_layer=None
            custom_color=None
        if operation not in ('dash','group','style'):
            raise ValueError('Nieznana operacja.')
        if operation == 'dash' and (not math.isfinite(gap_limit) or not 1 <= gap_limit <= 10000):
            raise ValueError('Przerwa musi wynosić od 1 do 10 000 metrów.')
        ids = set(selected_ids)
        eligible = {r['id'] for r in self.rows if r['dashable' if operation == 'dash' else 'selectable' if operation=='style' else 'groupable']}
        if not ids or not ids <= eligible:
            raise ValueError('Do przerywania zaznacz linie ciągłe; do grupowania poprawne obiekty liniowe.')
        if operation == 'group' and (len(ids) < 2 or not group_name.strip()):
            raise ValueError('Do grupowania wybierz przynajmniej dwie trasy i podaj nazwę grupy.')
        color = custom_color
        if color is not None and (len(color)!=8 or any(c not in '0123456789abcdefABCDEF' for c in color)):
            raise ValueError(tr('Nieprawidłowy kolor.'))
        if operation == 'style' and target_layer is None and color is None:
            raise ValueError('Wybierz kolor lub warstwę docelową.')
        if target_layer is not None:
            if not 0 <= target_layer < len(self.folders):
                raise ValueError(tr('Nieprawidłowa warstwa docelowa.'))
            if use_layer_color and color is None:
                color=self.layer_defaults.get(target_layer)
                if color is None:
                    colors=self.layer_colors[target_layer]
                    color=colors.most_common(1)[0][0] if colors else self.import_style(target_layer)[0]
        root = copy.deepcopy(self.root)
        document = root.find(K+'Document')
        marks = list(root.iter(K+'Placemark'))
        modes = {mark:self.modes.get(self.marks[i], ()) for i,mark in enumerate(marks)}
        folders = [document]+list(root.iter(K+'Folder'))
        parents = {c:p for p in root.iter() for c in p}
        styles = {e.get('id'):e for e in root.iter() if e.get('id')}
        style_cache = {}
        added = []

        def recolor(reference, active=None):
            if reference in style_cache:
                return style_cache[reference]
            active = set() if active is None else active
            if reference in active:
                raise ValueError('Zapętlone odwołania stylów w pliku.')
            active.add(reference)
            original = styles.get(reference.removeprefix('#')) if reference.startswith('#') else None
            if original is None:
                if reference:
                    raise ValueError('Nie można odczytać stylu: '+reference)
                new = ET.Element(K+'Style')
                ls = ET.SubElement(new, K+'LineStyle')
                ET.SubElement(ls, K+'width').text = '3'
            else:
                new = copy.deepcopy(original)
            identifier = f'kmz-dashed-{len(styles)+len(added)+1}'
            while identifier in styles:
                identifier += '-x'
            new.set('id', identifier)
            styles[identifier] = new
            if new.tag == K+'StyleMap':
                for ref in new.iter(K+'styleUrl'):
                    ref.text = recolor(ref.text or '', active.copy())
                for inline in new.iter(K+'Style'):
                    ls = inline.find(K+'LineStyle')
                    if ls is None:
                        ls = ET.SubElement(inline, K+'LineStyle')
                    c = ls.find(K+'color')
                    if c is None:
                        c = ET.Element(K+'color')
                        ls.insert(0, c)
                    c.text = color
            else:
                ls = new.find(K+'LineStyle')
                if ls is None:
                    ls = ET.SubElement(new, K+'LineStyle')
                c = ls.find(K+'color')
                if c is None:
                    c = ET.Element(K+'color')
                    ls.insert(0, c)
                c.text = color
            styles[identifier] = new
            added.append(new)
            result = '#'+identifier
            style_cache[reference] = result
            return result

        dash_count = 0
        for index in sorted(ids):
            mark = marks[index]
            position = next(i for i,e in enumerate(mark) if e.tag in (K+'LineString',K+'MultiGeometry',K+'Point'))
            if operation == 'dash':
                old_parts = list(mark.iter(K+'LineString'))
                old_flags = modes[mark]
                local_parents = {c:p for p in mark.iter() for c in p}
                new_flags = []
                for line, can_dash in zip(old_parts, old_flags):
                    if not can_dash:
                        new_flags.append(False)
                        continue
                    geometry = dashed_geometry(line, gap_limit)
                    source_id = 'kmz-editor-dash-'+uuid.uuid4().hex
                    part_ids = []
                    for number, part in enumerate(geometry):
                        part_id = source_id+'-'+str(number)
                        part.set('id',part_id)
                        part_ids.append(part_id)
                    self.dash_sources[source_id] = dict(xml=ET.tostring(line,encoding='unicode'),parts=part_ids)
                    dash_count += len(geometry)
                    par = local_parents[line]
                    offset = list(par).index(line)
                    par.remove(line)
                    par.insert(offset, geometry)
                    new_flags.extend(False for _ in geometry)
                modes[mark] = tuple(new_flags)
                # Keep the same flat MultiGeometry representation used by the maps.
                containers = [e for e in mark if e.tag in (K+'LineString', K+'MultiGeometry')]
                flat = ET.Element(K+'MultiGeometry', dict(containers[0].attrib))
                flat.tail = containers[0].tail
                for part in mark.iter(K+'LineString'):
                    flat.append(part)
                offset = list(mark).index(containers[0])
                for container in containers:
                    mark.remove(container)
                mark.insert(offset, flat)
            if color is not None:
                if list(mark.iter(K+'Point')):
                    inline=mark.find(K+'Style')
                    if inline is None:
                        inline=ET.Element(K+'Style');mark.insert(position,inline)
                    icon=inline.find(K+'IconStyle')
                    if icon is None:icon=ET.SubElement(inline,K+'IconStyle')
                    tint=icon.find(K+'color')
                    if tint is None:tint=ET.SubElement(icon,K+'color')
                    tint.text=color
                ref = mark.find(K+'styleUrl')
                if ref is None:
                    ref = ET.Element(K+'styleUrl')
                    mark.insert(position, ref)
                ref.text = recolor(ref.text or '')
                inline = mark.find(K+'Style')
                if inline is not None:
                    ls = inline.find(K+'LineStyle')
                    if ls is None:
                        ls = ET.SubElement(inline, K+'LineStyle')
                    c = ls.find(K+'color')
                    if c is None:
                        c = ET.Element(K+'color')
                        ls.insert(0, c)
                    c.text = color
            if target_layer is not None:
                old = parents[mark]
                target = folders[target_layer]
                if old is not target:
                    old.remove(mark)
                    target.append(mark)
        if operation == 'group':
            ordered = sorted(ids)
            first = marks[ordered[0]]
            geometry = ET.Element(K+'MultiGeometry')
            for index in ordered:
                for line in marks[index].iter(K+'LineString'):
                    geometry.append(copy.deepcopy(line))
            dash_count = len(geometry)
            for child in list(first):
                if child.tag in (K+'LineString',K+'MultiGeometry'):
                    first.remove(child)
            name = first.find(K+'name')
            if name is None:
                name = ET.Element(K+'name')
                first.insert(0,name)
            name.text = group_name.strip()
            # Keep the first source's own description, without generating text.
            # Do not carry legacy editor-generated source fields into new groups.
            extended = first.find(K+'ExtendedData')
            if extended is not None:
                for field in list(extended):
                    if field.tag == K+'Data' and field.get('name','').startswith('kmz_group_sources'):
                        extended.remove(field)
                if not len(extended):
                    first.remove(extended)
            first.append(geometry)
            modes[first] = tuple(flag for index in ordered for flag in modes[marks[index]])
            current_parents = {c:p for p in root.iter() for c in p}
            for index in ordered[1:]:
                current_parents[marks[index]].remove(marks[index])
        for style in added:
            # Shared styles precede map features, matching the KML document order.
            first_feature = next((i for i,e in enumerate(document) if e.tag in (K+'Folder', K+'Placemark')), len(document))
            document.insert(first_feature, style)
        for index, original in enumerate(self.marks):
            if index not in ids and not same_xml(original, marks[index]):
                raise ValueError('Kontrola wykryła zmianę niezaznaczonego obiektu.')
        expected_count = len(self.marks) - (len(ids)-1 if operation == 'group' else 0)
        if len(list(root.iter(K+'Placemark'))) != expected_count:
            raise ValueError('Nieprawidłowa liczba obiektów po zmianie.')
        self.undo_stack.append((self.root, self.modes))
        if len(self.undo_stack)>30:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.root = root
        self.modes = modes
        self.reindex()
        selection = {self.marks.index(marks[min(ids)])} if operation=='group' else {self.marks.index(marks[i]) for i in ids}
        return selection, dash_count

    def standardize_width(self, width):
        if not math.isfinite(width) or not 0 < width <= 100:
            raise ValueError('Podaj grubość większą od 0 i nie większą niż 100 px.')
        value = format(width, '.10g')
        root = copy.deepcopy(self.root)
        document = root.find(K+'Document')
        marks = list(root.iter(K+'Placemark'))
        targets = [p for p in marks if list(p.iter(K+'LineString'))]
        if not targets:
            raise ValueError(tr('W pliku nie ma obiektów liniowych.'))
        styles = {e.get('id'):e for e in root.iter() if e.get('id')}
        cache, added = {}, []

        def set_width(style):
            line = style.find(K+'LineStyle')
            if line is None:
                line = ET.Element(K+'LineStyle')
                # LineStyle comes before PolyStyle, BalloonStyle and ListStyle.
                position = next((i for i,e in enumerate(style) if e.tag in
                                 (K+'PolyStyle',K+'BalloonStyle',K+'ListStyle')),len(style))
                style.insert(position,line)
            element = line.find(K+'width')
            if element is None:
                element = ET.SubElement(line,K+'width')
            element.text = value

        def clone_style(reference, visiting=None):
            if reference in cache:
                return cache[reference]
            visiting = set() if visiting is None else visiting
            if reference in visiting:
                raise ValueError('Zapętlone odwołania stylów w pliku.')
            visiting.add(reference)
            original = styles.get(reference[1:]) if reference.startswith('#') else None
            if original is None and reference:
                raise ValueError('Nie można odczytać stylu: '+reference)
            style = copy.deepcopy(original) if original is not None else ET.Element(K+'Style')
            identifier = 'kmz-width-'+str(len(styles)+1)
            while identifier in styles:
                identifier += '-x'
            style.set('id',identifier)
            styles[identifier] = style
            if style.tag == K+'StyleMap':
                for ref in style.iter(K+'styleUrl'):
                    ref.text = clone_style(ref.text or '',visiting.copy())
                for inline in style.iter(K+'Style'):
                    set_width(inline)
            elif style.tag == K+'Style':
                set_width(style)
            else:
                raise ValueError('Nieobsługiwany rodzaj stylu: '+reference)
            added.append(style)
            cache[reference] = '#'+identifier
            return cache[reference]

        for mark in targets:
            ref = mark.find(K+'styleUrl')
            if ref is None:
                ref = ET.Element(K+'styleUrl')
                position = next((i for i,e in enumerate(mark) if e.tag in
                                (K+'Style',K+'StyleMap',K+'ExtendedData',K+'LineString',K+'MultiGeometry')),len(mark))
                mark.insert(position,ref)
            ref.text = clone_style(ref.text or '')
            for inline in mark.findall(K+'Style'):
                set_width(inline)
            for stylemap in mark.findall(K+'StyleMap'):
                for inline in stylemap.iter(K+'Style'):
                    set_width(inline)
                for local_ref in stylemap.iter(K+'styleUrl'):
                    local_ref.text = clone_style(local_ref.text or '')
        for style in added:
            position = next((i for i,e in enumerate(document) if e.tag in (K+'Folder',K+'Placemark')),len(document))
            document.insert(position,style)
        for original, changed in zip(self.marks,marks):
            if not list(original.iter(K+'LineString')) and not same_xml(original, changed):
                raise ValueError('Kontrola wykryła zmianę obiektu innego niż linia.')
        self.undo_stack.append((self.root,self.modes))
        if len(self.undo_stack)>30:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        modes = {mark:self.modes.get(original,()) for original,mark in zip(self.marks,marks)
                 if original in self.modes}
        self.root,self.modes = root,modes
        self.reindex()
        return len(targets)

    @classmethod
    def empty(cls,filename='Nowa mapa.kmz'):
        model = cls.__new__(cls)
        model.path = Path(filename).resolve()
        ET.register_namespace('',K[1:-1])
        model.kml_name = 'doc.kml'
        model.root = ET.Element(K+'kml')
        document = ET.SubElement(model.root,K+'Document')
        ET.SubElement(document,K+'name').text = model.path.stem
        data = ET.tostring(model.root,encoding='utf-8',xml_declaration=True)
        model.members = [(zipfile.ZipInfo('doc.kml'),data)]
        model.modes = {}
        model.dash_sources = {}
        model.zigzag_sources = {}
        model.direction_sources = {}
        model.elevation_profiles = {}
        model.undo_stack,model.redo_stack = [],[]
        model.reindex()
        model.saved_digest = model.digest()
        return model

    def commit(self,root,modes):
        self.undo_stack.append((self.root,self.modes))
        if len(self.undo_stack)>30:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.root,self.modes = root,modes
        self.reindex()

    def import_style(self,target_layer=None,new_layer_name=''):
        color,width='ffd18802',profiles.line_width(getattr(self,'defaults',{}))
        names=[new_layer_name]
        if target_layer is not None:
            names=self.layer_names[target_layer].split(' / ')+[self.folders[target_layer].findtext(K+'name','')]
            candidates=[r for r in self.rows if r['layer']==target_layer]
            if candidates:
                dominant=self.layer_colors[target_layer].most_common(1)
                chosen=next((r for r in candidates if dominant and r['color']==dominant[0][0]),candidates[0])
                color=chosen['color'] or color
        for name in names:
            plain=''.join(c for c in unicodedata.normalize('NFKD',name.casefold()) if not unicodedata.combining(c)).strip()
            if plain in ('schody','strome zjazdy'):
                color='ff5252ff'
                break
        profile=getattr(self,'profile',{})
        key,info=profiles.lookup(profile,names[-1])
        if target_layer in self.layer_defaults:
            color=self.layer_defaults[target_layer]
        elif info.get('color') and (key==names[-1] or target_layer is None or not self.layer_colors.get(target_layer)):
            color=profiles.kml(info['color'])
        return color,width

    def import_records(self,records,target_layer=None,new_layer_name='',connections=(),resources=None,*,line_color=None):
        if not records:
            raise ValueError('Brak tras do importu.')
        if target_layer is None and not new_layer_name.strip():
            raise ValueError('Wybierz warstwę docelową lub podaj nazwę nowej.')
        if target_layer is not None and not 0<=target_layer<len(self.folders):
            raise ValueError(tr('Nieprawidłowa warstwa docelowa.'))
        root = copy.deepcopy(self.root)
        document = root.find(K+'Document')
        marks = list(root.iter(K+'Placemark'))
        modes = {mark:self.modes[original] for original,mark in zip(self.marks,marks) if original in self.modes}
        folders = [document]+list(root.iter(K+'Folder'))
        color,width = self.import_style(target_layer,new_layer_name)
        if target_layer is not None:
            destination = folders[target_layer]
        else:
            destination = ET.SubElement(document,K+'Folder')
            ET.SubElement(destination,K+'name').text = new_layer_name.strip()
        identifier = 'kmz-import-style-'+uuid.uuid4().hex
        style = ET.Element(K+'Style',{'id':identifier})
        ls = ET.SubElement(style,K+'LineStyle')
        ET.SubElement(ls,K+'color').text = line_color or color
        ET.SubElement(ls,K+'width').text = format(width,'.10g')
        position = next((i for i,e in enumerate(document) if e.tag in (K+'Folder',K+'Placemark')),len(document))
        document.insert(position,style)
        icon_style=ET.SubElement(style,K+'IconStyle')
        ET.SubElement(icon_style,K+'color').text=color
        imported = []
        for source,flags in records:
            mark = copy.deepcopy(source)
            parts = list(mark.iter(K+'LineString'))
            if mark.find(K+'Point') is not None and not parts:
                from route_tools import checked_point
                point=mark.findtext(K+'Point/'+K+'coordinates','').split()
                if len(point)!=1:raise ValueError('Nieprawidłowy punkt.')
                checked_point(*map(float,point[0].split(',')))
            elif not parts or len(parts)!=len(flags):
                raise ValueError('Nieprawidłowa geometria importowanej trasy.')
            for part in parts:
                coordinates(part)
            ref = ET.Element(K+'styleUrl')
            ref.text = '#'+identifier
            position = next((i for i,e in enumerate(mark) if e.tag in (K+'ExtendedData',K+'LineString',K+'MultiGeometry',K+'Point')),len(mark))
            mark.insert(position,ref)
            destination.append(mark)
            modes[mark] = tuple(False if is_arrow(part) else (None if flag is None else bool(flag)) for flag,part in zip(flags,parts))
            imported.append(mark)
        insert_junctions(marks,connections)
        self.commit(root,modes)
        if resources:
            self.members=list(self.members)+[(zipfile.ZipInfo(path),data) for path,data in resources.items()]
        return {self.marks.index(mark) for mark in imported},self.folders.index(destination)

    def add_route_review_gaps(self,name,gaps):
        from kmz_routing import REVIEW_COLOR, REVIEW_LAYER
        from route_tools import route_record, make_line

        unique=dict.fromkeys(tuple(sorted((a,b))) for a,b in gaps)
        records=[route_record(f'Do weryfikacji | {name}','',[make_line(gap)],(True,)) for gap in unique]
        layer=next((i for i,label in enumerate(self.layer_names)
                    if self.normalized_label(label)==self.normalized_label(REVIEW_LAYER)),None)
        indices,_=self.import_records(records,layer,REVIEW_LAYER,line_color=REVIEW_COLOR)
        return indices,len(unique)

    @staticmethod
    def normalized_label(value):
        value=value.casefold().replace('ł','l')
        return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',value) if not unicodedata.combining(c)).split())

    @classmethod
    def ensure_folder(cls,root,name):
        folder=next((f for f in root.iter(K+'Folder') if cls.normalized_label(f.findtext(K+'name',''))==cls.normalized_label(name)),None)
        if folder is None:
            folder=ET.SubElement(root.find(K+'Document'),K+'Folder')
            ET.SubElement(folder,K+'name').text=name
        return folder

    @classmethod
    def move_mark_to_folder(cls,root,mark,name):
        parents={c:p for p in root.iter() for c in p}
        parent=parents[mark];ancestor=parent
        while ancestor in parents:
            if ancestor.tag==K+'Folder' and cls.normalized_label(ancestor.findtext(K+'name',''))==cls.normalized_label(name):return
            ancestor=parents[ancestor]
        destination=cls.ensure_folder(root,name)
        parent.remove(mark);destination.append(mark)

    def split_legacy_warnings(self):
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={new:self.modes[old] for old,new in zip(self.marks,marks) if old in self.modes}
        parents={c:p for p in root.iter() for c in p}
        legacy=[f for f in root.iter(K+'Folder') if self.normalized_label(f.findtext(K+'name','')).startswith('ostrzezenia')]
        legacy_marks={m for f in legacy for m in f.iter(K+'Placemark')}
        moved=0
        for mark in legacy_marks:
            name=self.normalized_label(mark.findtext(K+'name',''))
            parts=list(mark.iter(K+'LineString'))
            destination=None
            if name.startswith('schod') or any(p.get('id','').startswith(ZIGZAG_PREFIX) for p in parts):destination='Schody'
            elif (parts and all(is_arrow(p) for p in parts)) or ('strom' in name and 'zjazd' in name) or (list(mark.iter(K+'Point')) and ('gorka' in name or 'downhill' in name)):destination='Strome zjazdy'
            if destination:
                # My Maps exports can strip our geometry IDs. Recover only clear
                # multi-chevron symbols, never infer a link to a nearby route.
                if destination=='Strome zjazdy' and len(parts)>1 and not any(is_arrow(p) for p in parts):
                    try:
                        chevrons=True
                        for part in parts:
                            points=coordinates(part)
                            if len(points)!=3:chevrons=False;break
                            a,b,c=points
                            x,y,base=length_m(a,b),length_m(b,c),length_m(a,c)
                            if min(x,y)<.1 or max(x,y)/min(x,y)>1.15 or not .4<base/((x+y)/2)<1.5:chevrons=False;break
                        if chevrons:
                            for part in parts:part.set('id','kmz-editor-arrow-'+uuid.uuid4().hex)
                            modes[mark]=tuple(False for _ in parts)
                    except ValueError:pass
                self.move_mark_to_folder(root,mark,destination);moved+=1
        remaining=len({m for f in legacy for m in f.iter(K+'Placemark')})
        # Drop only empty legacy folders, retaining any unknown objects and styles.
        for folder in reversed(legacy):
            if not list(folder.iter(K+'Placemark')) and all(c.tag in (K+'name',K+'visibility',K+'open') for c in folder):
                parents[folder].remove(folder)
        if ET.tostring(root)!=ET.tostring(self.root):self.commit(root,modes)
        return moved,remaining

    @staticmethod
    def arrow_warning_id(mark):
        source_id=mark.get('id','')
        return 'kmz-editor-warning-arrows-'+hashlib.sha256(source_id.encode('utf-8')).hexdigest() if source_id else None

    def apply_arrows(self,selected_ids,spacing=30,size=30,reverse=False,remove=False,variant=1,*,arrow_width=None):
        if not remove:
            validate_arrows(spacing,size)
        if not remove and variant not in (1,2):
            raise ValueError('Wybierz wariant strzałek 1 lub 2.')
        ids=set(selected_ids)
        eligible={r['id'] for r in self.rows if r['groupable']}
        if not ids or not ids<=eligible:
            raise ValueError('Zaznacz poprawne obiekty liniowe.')
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        document=root.find(K+'Document')
        parents={child:parent for parent in root.iter() for child in parent}
        modes={mark:self.modes[old] for old,mark in zip(self.marks,marks) if old in self.modes}
        by_id={mark.get('id'):mark for mark in marks if mark.get('id')}
        source_by_warning={self.arrow_warning_id(mark):i for i,mark in enumerate(marks)
                           if any(not is_arrow(line) for line in mark.iter(K+'LineString')) and mark.get('id')}
        sources=set()
        detached=set()
        for index in ids:
            mark=marks[index]
            if any(not is_arrow(line) for line in mark.iter(K+'LineString')):
                sources.add(index)
            elif mark.get('id') in source_by_warning:
                sources.add(source_by_warning[mark.get('id')])
            elif remove:
                detached.add(mark)
            else:
                raise ValueError('Nie znaleziono trasy bazowej tych strzałek. Zaznacz linię, na której mają powstać groty.')
        old_warnings=set(detached)
        had_arrows=bool(detached)
        for index in sources:
            mark=marks[index]
            linked=by_id.get(self.arrow_warning_id(mark))
            if linked is not None:old_warnings.add(linked)
            had_arrows=had_arrows or linked is not None or any(is_arrow(line) for line in mark.iter(K+'LineString'))
            if not mark.get('id') and not remove:
                mark.set('id','kmz-editor-route-'+uuid.uuid4().hex)
        if remove and not had_arrows:
            raise ValueError('Wybrane trasy nie mają strzałek dodanych tym programem.')
        for mark in old_warnings:
            parents[mark].remove(mark)
            modes.pop(mark,None)
        obstacles=None if remove else ArrowObstacles(
            line for i,mark in enumerate(marks) if mark not in old_warnings
            for line in mark.iter(K+'LineString') if not (i in sources and is_arrow(line)))
        destination=None
        if not remove:
            destination=self.ensure_folder(root,'Strome zjazdy')
        total_heads=0
        depths=[]
        for index in sorted(sources):
            mark=marks[index]
            originals=list(mark.iter(K+'LineString'))
            paths=[(line,flag) for line,flag in zip(originals,modes[mark]) if not is_arrow(line)]
            if not paths:raise ValueError('Brak linii bazowej do umieszczenia strzałek.')
            arrows=[]
            if not remove:
                for line,flag in paths:
                    arrows.extend(route_arrows(line,spacing,size,reverse,variant,obstacles))
                    if total_heads+len(arrows)>50000:
                        raise ValueError('Za dużo grotów. Zwiększ odstęp lub wybierz mniej tras.')
                total_heads+=len(arrows)
                for arrow in arrows:
                    a,tip,b=coordinates(arrow)
                    depths.append(length_m(tip,((a[0]+b[0])/2,(a[1]+b[1])/2)))
            # Older KMZ files kept arrow geometries inside the original route.
            # Strip only those old heads; preserve the source's style and folder.
            if any(is_arrow(line) for line in originals):
                containers=[e for e in mark if e.tag in (K+'LineString',K+'MultiGeometry')]
                position=list(mark).index(containers[0])
                for container in containers:mark.remove(container)
                geometry=ET.Element(K+'MultiGeometry')
                geometry.extend(line for line,flag in paths)
                mark.insert(position,geometry[0] if len(geometry)==1 else geometry)
                modes[mark]=tuple(flag for line,flag in paths)
            if arrows:
                warning=ET.SubElement(destination,K+'Placemark',id=self.arrow_warning_id(mark))
                ET.SubElement(warning,K+'name').text='Stromy zjazd'
                style=ET.SubElement(warning,K+'Style')
                line_style_node=ET.SubElement(style,K+'LineStyle')
                ET.SubElement(line_style_node,K+'color').text=self.color(self.marks[index]) or 'ffd18802'
                width=arrow_width if arrow_width is not None else profiles.line_width(getattr(self,'defaults',{}))
                ET.SubElement(line_style_node,K+'width').text=format(width,'.10g')
                geometry=ET.SubElement(warning,K+'MultiGeometry')
                geometry.extend(arrows)
                modes[warning]=tuple(False for _ in arrows)
        if not remove and total_heads==0:
            raise ValueError('Nie znaleziono miejsca na groty bez ostrych zakrętów i kolizji z innymi liniami. Zmniejsz ich wielkość lub wybierz inny odcinek.')
        self.commit(root,modes)
        if sources:self.last_arrow_index=self.marks.index(marks[min(sources)])
        self.arrow_size_report=(min(depths),max(depths),size) if depths else None
        return total_heads

    def has_dashes(self,index):
        return any(flag is False and not is_arrow(line) for line,flag in
                   zip(self.marks[index].iter(K+'LineString'),self.modes[self.marks[index]]))

    def classify_parts(self,selected_ids,dashed=False):
        """Explicitly identify multipart data; never connect or redraw its paths."""
        eligible={r['id'] for r in self.rows if r['groupable'] and r['multipart']}
        if not selected_ids or not set(selected_ids)<=eligible:
            raise ValueError('Wybierz poprawne obiekty z co najmniej dwiema częściami.')
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={mark:self.modes[old] for old,mark in zip(self.marks,marks) if old in self.modes}
        count=0
        for index in selected_ids:
            mark=marks[index]
            flags=tuple(False if is_arrow(part) else not dashed for part in mark.iter(K+'LineString'))
            if flags!=modes[mark]:
                modes[mark]=flags
                count+=1
        if count:
            self.commit(root,modes)
        return count

    def solid_parts(self,mark):
        """Restore recorded source curves; legacy gaps can only be joined straight."""
        parts=list(mark.iter(K+'LineString'))
        flags=self.modes[mark]
        sources={value['parts'][0]:value for value in self.dash_sources.values() if value.get('parts')}
        result=[]
        legacy=False
        i=0
        while i<len(parts):
            line=parts[i]
            if flags[i] is not False or is_arrow(line):
                result.append((copy.deepcopy(line),flags[i]))
                i+=1
                continue
            source=sources.get(line.get('id'))
            if source and [p.get('id') for p in parts[i:i+len(source['parts'])]]==source['parts']:
                result.append((ET.fromstring(source['xml']),True))
                i+=len(source['parts'])
                continue
            # Older files contain only the visible dashes. Preserve their order,
            # joining adjacent endpoints without guessing missing bends.
            legacy=True
            points=list(coordinates(line))
            j=i+1
            while j<len(parts) and flags[j] is False and not is_arrow(parts[j]) and parts[j].get('id') not in sources:
                more=coordinates(parts[j])
                points.extend(more[1:] if points[-1]==more[0] else more)
                j+=1
            restored=copy.deepcopy(line)
            restored.attrib.pop('id',None)
            restored.find(K+'coordinates').text=' '.join(','.join(str(x) for x in point) for point in points)
            result.append((restored,True))
            i=j
        return result,legacy

    def make_continuous(self,selected_ids):
        ids={i for i in selected_ids if i in {r['id'] for r in self.rows} and self.has_dashes(i)}
        if not ids:
            return 0
        prepared={i:self.solid_parts(self.marks[i])[0] for i in ids}
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={mark:self.modes[old] for old,mark in zip(self.marks,marks) if old in self.modes}
        for i,parts in prepared.items():
            mark=marks[i]
            containers=[e for e in mark if e.tag in (K+'LineString',K+'MultiGeometry')]
            position=list(mark).index(containers[0])
            for e in containers:
                mark.remove(e)
            geometry=ET.Element(K+'MultiGeometry')
            geometry.extend(line for line,flag in parts)
            mark.insert(position,geometry[0] if len(parts)==1 else geometry)
            modes[mark]=tuple(flag for line,flag in parts)
        self.commit(root,modes)
        return len(ids)

    def replace_route_part(self,index,part_index,points,name,connections=(),*,additional_sections=()):
        if not name.strip():
            raise ValueError(tr('Nazwa trasy nie może być pusta.'))
        old=self.marks[index]
        parts=list(old.iter(K+'LineString'))
        if not self.modes[old][part_index] or any(is_arrow(p) for p in parts):
            raise ValueError('Do edycji punktów wybierz ciągłą część bez strzałek.')
        from route_tools import checked_point
        sections=[[checked_point(*p[:3]) for p in section] for section in (points,*additional_sections)]
        if any(len(section)<2 for section in sections) or sum(
            length_m(a,b) for section in sections for a,b in zip(section,section[1:])
        )<1:
            raise ValueError('Trasa musi mieć co najmniej dwa różne punkty.')
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={mark:self.modes[original] for original,mark in zip(self.marks,marks) if original in self.modes}
        mark=marks[index]
        part=list(mark.iter(K+'LineString'))[part_index]
        insert_junctions(marks,connections)
        part.attrib.pop('id',None)
        replacements=[part]+[copy.deepcopy(part) for _ in sections[1:]]
        for line,section in zip(replacements,sections):
            line.find(K+'coordinates').text=' '.join(','.join(format(v,'.12f').rstrip('0').rstrip('.') or '0' for v in p) for p in section)
        if len(sections)>1:
            parent=next(parent for parent in mark.iter() if part in list(parent))
            position=list(parent).index(part)
            parent.remove(part)
            if parent.tag==K+'MultiGeometry':
                parent[position:position]=replacements
            else:
                geometry=ET.Element(K+'MultiGeometry')
                geometry.extend(replacements)
                parent.insert(position,geometry)
            flags=modes[mark]
            modes[mark]=flags[:part_index]+(True,)*len(sections)+flags[part_index+1:]
        title=mark.find(K+'name')
        if title is None:
            title=ET.Element(K+'name')
            mark.insert(0,title)
        title.text=name.strip()
        self.commit(root,modes)

    def apply_stairs(self,selected_ids,spacing=2,amplitude=2,remove=False,move=True):
        eligible={r['id'] for r in self.rows if r['stairs_restore' if remove else 'stairs_ready']}
        ids=set(selected_ids)
        if not ids or not ids<=eligible:
            raise ValueError('Wybierz linie ciągłe bez strzałek. Dla grup określ najpierw ich rodzaj.')
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={mark:self.modes[old] for old,mark in zip(self.marks,marks) if old in self.modes}
        for index in ids:
            mark=marks[index]
            parents={c:p for p in mark.iter() for c in p}
            for line in list(mark.iter(K+'LineString')):
                source=self.zigzag_sources.get(line.get('id'))
                if remove and source is None:
                    continue
                original=ET.fromstring(source) if source is not None else copy.deepcopy(line)
                replacement=original if remove else zigzag(original,spacing,amplitude)
                if not remove:
                    identifier=ZIGZAG_PREFIX+uuid.uuid4().hex
                    replacement.set('id',identifier)
                    self.zigzag_sources[identifier]=ET.tostring(original,encoding='unicode')
                parent=parents[line];position=list(parent).index(line)
                parent.remove(line);parent.insert(position,replacement)
        if not remove and move:
            for index in ids:self.move_mark_to_folder(root,marks[index],'Schody')
        self.commit(root,modes)
        self.last_stairs_indices={index:self.marks.index(marks[index]) for index in ids}
        return len(ids)

    def rename_with_preset(self,index,name,apply_preset=False,*,stairs=(2,2),gap_limit=30):
        self.last_renamed_index=index
        normalized=' '.join(name.replace('\xa0',' ').split()).casefold()
        if not apply_preset or normalized not in ('asfalt gorszej jakości','schody'):
            return self.rename_line(index,name)
        working=copy.copy(self)
        working.undo_stack=[];working.redo_stack=[]
        working.dash_sources=dict(self.dash_sources)
        working.zigzag_sources=dict(self.zigzag_sources)
        working.rename_line(index,name)
        row=next(r for r in working.rows if r['id']==index)
        if normalized=='asfalt gorszej jakości':
            if row['dashable']:
                working.apply({index},gap_limit=gap_limit,operation='dash')
            elif not working.has_dashes(index):
                raise ValueError('Najpierw określ rodzaj grupy jako linie ciągłe, aby zmienić ją na przerywaną.')
        else:
            if row.get('kind')=='point':
                working.move_object_to_layer(index,'Schody')
                self.last_renamed_index=working.last_moved_index
            elif not row['stairs_ready']:
                raise ValueError('Do oznaczenia schodów potrzebna jest linia ciągła bez strzałek. Najpierw przywróć ciągłość lub określ rodzaj grupy.')
            else:
                working.apply_stairs({index},*stairs)
                self.last_renamed_index=working.last_stairs_indices[index]
        if working.digest()==self.digest():return False
        self.dash_sources=working.dash_sources
        self.zigzag_sources=working.zigzag_sources
        self.commit(working.root,working.modes)
        return True

    def rename_line(self,index,name):
        if index not in {row['id'] for row in self.rows}:
            raise ValueError('Wybierz wiersz z trasą do zmiany nazwy.')
        name = name.strip()
        if not name:
            raise ValueError(tr('Nazwa trasy nie może być pusta.'))
        if self.marks[index].findtext(K+'name','')==name:
            return False
        root = copy.deepcopy(self.root)
        marks = list(root.iter(K+'Placemark'))
        modes = {mark:self.modes[original] for original,mark in zip(self.marks,marks) if original in self.modes}
        element = marks[index].find(K+'name')
        if element is None:
            element = ET.Element(K+'name')
            marks[index].insert(0,element)
        element.text = name
        self.commit(root,modes)
        return True

    def move_object_to_layer(self,index,name):
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={new:self.modes[old] for old,new in zip(self.marks,marks) if old in self.modes}
        mark=marks[index]
        self.move_mark_to_folder(root,mark,name)
        self.commit(root,modes)
        self.last_moved_index=self.marks.index(mark)

    def move_point(self,index,lon,lat):
        from route_tools import checked_point
        row=next((r for r in self.rows if r['id']==index and r.get('kind')=='point'),None)
        if row is None:raise ValueError(tr('Wybierz ikonę.'))
        point=checked_point(lon,lat,row['point'][2])
        if length_m(row['point'],point)<.01:return False
        root=copy.deepcopy(self.root);marks=list(root.iter(K+'Placemark'))
        modes={new:self.modes[old] for old,new in zip(self.marks,marks) if old in self.modes}
        next(marks[index].iter(K+'Point')).find(K+'coordinates').text=','.join(format(v,'.12g') for v in point)
        self.commit(root,modes)
        return True

    def set_point(self,name,lon,lat,target_layer=None,new_layer_name='',href='',image_path='',index=None):
        from route_tools import checked_point
        old=next((r for r in self.rows if r['id']==index and r.get('kind')=='point'),None)
        point=checked_point(lon,lat,old['point'][2] if old else 0)
        if not name.strip():raise ValueError('Podaj nazwę ikony.')
        if target_layer is None and not new_layer_name.strip():raise ValueError('Wybierz warstwę lub podaj nazwę nowej.')
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={new:self.modes[old] for old,new in zip(self.marks,marks) if old in self.modes}
        if index is None:
            mark=ET.Element(K+'Placemark',id='kmz-editor-point-'+uuid.uuid4().hex)
            ET.SubElement(mark,K+'name')
            node=ET.SubElement(mark,K+'Point')
            ET.SubElement(node,K+'coordinates')
        else:
            if not any(r['id']==index and r.get('kind')=='point' for r in self.rows):raise ValueError(tr('Wybierz ikonę.'))
            mark=marks[index]
            {c:p for p in root.iter() for c in p}[mark].remove(mark)
        folder=self.ensure_folder(root,new_layer_name.strip()) if target_layer is None else ([root.find(K+'Document')]+list(root.iter(K+'Folder')))[target_layer]
        folder.append(mark)
        title=mark.find(K+'name')
        if title is None:title=ET.SubElement(mark,K+'name')
        title.text=name.strip()
        next(mark.iter(K+'Point')).find(K+'coordinates').text=','.join(format(v,'.12f').rstrip('0').rstrip('.') or '0' for v in point)
        inline=mark.find(K+'Style')
        if inline is None:
            inline=ET.Element(K+'Style')
            position=next(i for i,e in enumerate(mark) if e.tag in (K+'Point',K+'MultiGeometry'))
            mark.insert(position,inline)
        icon=inline.find(K+'IconStyle')
        if icon is None:icon=ET.SubElement(inline,K+'IconStyle')
        resources=[]
        if image_path:
            data=Path(image_path).read_bytes()
            if len(data)>2*1024*1024 or not data.startswith((b'\x89PNG\r\n\x1a\n',b'GIF87a',b'GIF89a')):raise ValueError('Wybierz obraz PNG/GIF do 2 MB.')
            href='images/kmz-point-'+uuid.uuid4().hex+('.png' if data.startswith(b'\x89PNG') else '.gif')
            resources=[(zipfile.ZipInfo(href),data)]
        child=icon.find(K+'Icon')
        if child is None:child=ET.SubElement(icon,K+'Icon')
        address=child.find(K+'href')
        if address is None:address=ET.SubElement(child,K+'href')
        address.text=href
        if index is None:
            color='ffffffff' if href else self.import_style(target_layer,new_layer_name)[0]
            ET.SubElement(icon,K+'color').text=color
        elif image_path:
            color_node=icon.find(K+'color')
            if color_node is None:color_node=ET.SubElement(icon,K+'color')
            color_node.text='ffffffff'
        modes[mark]=()
        self.commit(root,modes)
        if resources:self.members=list(self.members)+resources
        return self.marks.index(mark)

    def delete_lines(self,selected_ids):
        ids = set(selected_ids)
        available = {row['id'] for row in self.rows}
        if not ids or not ids<=available:
            raise ValueError('Zaznacz co najmniej jeden obiekt liniowy do usunięcia.')
        root = copy.deepcopy(self.root)
        marks = list(root.iter(K+'Placemark'))
        parents = {child:parent for parent in root.iter() for child in parent}
        modes = {mark:self.modes[original] for index,(original,mark) in enumerate(zip(self.marks,marks))
                 if index not in ids and original in self.modes}
        for index in sorted(ids):
            parents[marks[index]].remove(marks[index])
        if len(list(root.iter(K+'Placemark')))!=len(self.marks)-len(ids):
            raise ValueError('Nieprawidłowa liczba obiektów po usunięciu.')
        self.commit(root,modes)
        return len(ids)

    def delete_route_part(self,index,part_index):
        if index not in {r['id'] for r in self.rows if r['groupable']}:
            raise ValueError('Wybierz poprawną grupę odcinków.')
        original=self.marks[index]
        parts=list(original.iter(K+'LineString'))
        if len(parts)<2 or not 0<=part_index<len(parts):
            raise ValueError('Wybierz część grupy z co najmniej dwoma odcinkami.')
        if any(is_arrow(p) for p in parts):
            raise ValueError('Najpierw usuń starsze strzałki zapisane wewnątrz tej grupy.')
        root=copy.deepcopy(self.root)
        marks=list(root.iter(K+'Placemark'))
        modes={new:self.modes[old] for old,new in zip(self.marks,marks) if old in self.modes}
        mark=marks[index]
        part=list(mark.iter(K+'LineString'))[part_index]
        parents={c:p for p in mark.iter() for c in p}
        parents[part].remove(part)
        for geometry in reversed(list(mark.iter(K+'MultiGeometry'))):
            parent=parents[geometry]
            if not list(geometry):
                parent.remove(geometry)
            elif len(geometry)==1 and geometry[0].tag in (K+'LineString',K+'MultiGeometry'):
                position=list(parent).index(geometry)
                parent.remove(geometry);parent.insert(position,geometry[0])
        modes[mark]=tuple(flag for i,flag in enumerate(modes[mark]) if i!=part_index)
        if modes[mark]==(None,):
            modes[mark]=(True,)
        self.commit(root,modes)

    def delete_arrow(self,index,part_index):
        parts=list(self.marks[index].iter(K+'LineString'))
        if not 0<=part_index<len(parts) or not is_arrow(parts[part_index]):
            raise ValueError('Wybierz pojedynczy grot na mapie.')
        root=copy.deepcopy(self.root);marks=list(root.iter(K+'Placemark'))
        modes={new:self.modes[old] for old,new in zip(self.marks,marks) if old in self.modes}
        mark=marks[index];part=list(mark.iter(K+'LineString'))[part_index]
        parents={c:p for p in root.iter() for c in p}
        parents[part].remove(part)
        modes[mark]=tuple(flag for i,flag in enumerate(modes[mark]) if i!=part_index)
        for geometry in reversed(list(mark.iter(K+'MultiGeometry'))):
            parent=parents[geometry]
            if not list(geometry):parent.remove(geometry)
            elif len(geometry)==1:
                position=list(parent).index(geometry);parent.remove(geometry);parent.insert(position,geometry[0])
        if not list(mark.iter(K+'LineString')):
            parents[mark].remove(mark);modes.pop(mark,None)
        self.commit(root,modes)

    def commit_sync(self,change,previous_profile):
        # Store the tab's profile only for a profile switch. Ordinary edits
        # must never roll back shared settings or affect other open maps.
        if change is None and self.profile_name==previous_profile:return
        self.commit(*(change or (self.root,self.modes)))
        if self.profile_name!=previous_profile:
            self.undo_stack[-1]+=(previous_profile,)

    def _restore_history(self,source,destination):
        if not source:return False
        state=source.pop()
        current=(self.root,self.modes)
        if len(state)==3:
            current+=(self.profile_name,)
            if state[2] in self.settings['profiles']:
                self.profile_name=state[2]
                self.profile=self.settings['profiles'][state[2]]
        destination.append(current)
        self.root,self.modes=state[:2]
        self.reindex()
        return True

    def undo(self):
        return self._restore_history(self.undo_stack,self.redo_stack)

    def redo(self):
        return self._restore_history(self.redo_stack,self.undo_stack)

    def export(self, output):
        output = Path(output).resolve()
        expected_count = len(self.marks)
        data = ET.tostring(self.root, encoding='utf-8', xml_declaration=True)
        active_line_ids = {e.get('id') for e in self.root.iter(K+'LineString')}
        active_dash_sources={key:value for key,value in self.dash_sources.items()
                             if active_line_ids.intersection(value['parts'])}
        recoverable_ids=set(active_line_ids)
        for value in active_dash_sources.values():
            try:
                recoverable_ids.update(e.get('id') for e in ET.fromstring(value['xml']).iter(K+'LineString'))
            except (ET.ParseError,KeyError,TypeError):
                pass
        editor_state = json.dumps({'mode_schema':2, 'sha256':hashlib.sha256(data).hexdigest(), 'modes':{
            str(i):self.modes[mark] for i,mark in enumerate(self.marks) if mark in self.modes
        }, 'dash_sources': active_dash_sources,
            'zigzag_sources':{key:value for key,value in self.zigzag_sources.items() if key in recoverable_ids},
            'elevation_profiles':self.elevation_profiles,
            'direction_sources':{key:value for key,value in self.direction_sources.items()
                if any(mark.get('id','').startswith('kmz-direction-'+key+'-') for mark in self.marks)}}).encode('utf-8')
        output.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='kmz-', suffix='.tmp', dir=output.parent)
        os.close(fd)
        try:
            with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                for info, original in self.members:
                    if info.filename == 'kmz-editor-state.json':
                        continue
                    archive.writestr(copy.copy(info), data if info.filename == self.kml_name else original)
                archive.writestr('kmz-editor-state.json',editor_state)
            with zipfile.ZipFile(temporary) as archive:
                if archive.testzip() is not None:
                    raise ValueError('Nie udało się zweryfikować archiwum wynikowego.')
                parsed = ET.fromstring(archive.read(self.kml_name))
                if len(list(parsed.iter(K+'Placemark'))) != expected_count:
                    raise ValueError('Kontrola pliku wynikowego nie powiodła się.')
                for info, original in self.members:
                    if info.filename not in (self.kml_name,'kmz-editor-state.json') and archive.read(info.filename) != original:
                        raise ValueError('Zmienił się załącznik archiwum.')
            os.replace(temporary, output)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        self.saved_digest = self.digest()

        self.path=output
        self.new_document=False


class GroupNameDialog(simpledialog.Dialog):
    def __init__(self, parent, initial_name, title=tr('Nazwa grupy'), prompt=tr('Nazwa wspólnego obiektu:')):
        self.initial_name = initial_name
        self.prompt = prompt
        super().__init__(parent, title=title)

    def body(self, master):
        self.resizable(True, False)
        master.pack_configure(fill='x', expand=True)
        master.columnconfigure(0, weight=1)
        ttk.Label(master, text=self.prompt).grid(row=0, column=0, sticky='w', padx=8, pady=(8,4))
        self.entry = ttk.Entry(master, width=60)
        self.entry.grid(row=1, column=0, sticky='ew', padx=8, pady=(0,8))
        self.entry.insert(0, self.initial_name)
        self.entry.selection_range(0, tk.END)
        return self.entry

    def apply(self):
        self.result = self.entry.get()





class RouteNameDialog(GroupNameDialog):
    def __init__(self,parent,initial_name,category='Niebieski'):
        self.choices={k:v.get('names',{}) for k,v in parent.map.profile['layers'].items()}
        self.choices.setdefault(category,{})
        self.initial_category=category
        self.selected_preset=None
        self.apply_preset=False
        super().__init__(parent,initial_name,title=tr('Zmień nazwę trasy'),prompt=tr('Nazwa trasy — wybierz lub wpisz własną:'))

    def body(self,master):
        self.resizable(True,False)
        master.pack_configure(fill='x',expand=True)
        master.columnconfigure(0,weight=1)
        ttk.Label(master,text=tr('Podpowiedzi według koloru / warstwy:')).grid(row=0,column=0,sticky='w',padx=8,pady=(8,4))
        self.category=ttk.Combobox(master,state='readonly',width=60,values=list(self.choices))
        self.category.set(self.initial_category)
        self.category.grid(row=1,column=0,sticky='ew',padx=8,pady=(0,8))
        ttk.Label(master,text=self.prompt).grid(row=2,column=0,sticky='w',padx=8,pady=(0,4))
        self.name_value=tk.StringVar(master=self,value=self.initial_name)
        self.name_value.trace_add('write',self.name_edited)
        self.entry=ttk.Combobox(master,width=60,textvariable=self.name_value,values=list(self.choices[self.initial_category]))
        self.entry.grid(row=3,column=0,sticky='ew',padx=8,pady=(0,8))
        self.entry.selection_range(0,tk.END)
        self.category.bind('<<ComboboxSelected>>',self.category_changed)
        self.entry.bind('<<ComboboxSelected>>',self.preset_selected)
        ttk.Label(master,text=tr('Wybór z listy stosuje akcję profilu. Własny wpis zmienia tylko nazwę.'),
                  wraplength=570,justify='left').grid(row=4,column=0,sticky='w',padx=8,pady=(0,8))
        return self.entry

    def name_edited(self,*args):
        self.selected_preset=None

    def category_changed(self,event=None):
        self.selected_preset=None
        self.entry.configure(values=list(self.choices[self.category.get()]))

    def preset_selected(self,event=None):
        name=self.entry.get()
        self.selected_preset=name if name in self.choices[self.category.get()] else None

    def apply(self):
        self.result=self.entry.get()
        self.action=self.choices[self.category.get()].get(self.result,{}) if self.selected_preset==self.result else {}
        self.apply_preset=self.selected_preset is not None and self.result==self.selected_preset


def polish_dialog_buttons(dialog,accept):
    box=ttk.Frame(dialog)
    ttk.Button(box,text=accept,command=dialog.ok,width=15).pack(side='left',padx=5,pady=5)
    ttk.Button(box,text=tr('Anuluj'),command=dialog.cancel,width=15).pack(side='left',padx=5,pady=5)
    box.pack()
    dialog.bind('<Return>',dialog.ok)
    dialog.bind('<Escape>',dialog.cancel)


class PointDialog(simpledialog.Dialog):
    def __init__(self,parent,model,lon,lat,index=None,initial_layer=-1):
        self.model,self.index,self.lon,self.lat=model,index,lon,lat
        self.initial_layer=initial_layer
        self.image_path=''
        super().__init__(parent,title='Edytuj ikonę' if index is not None else 'Dodaj ikonę')

    def body(self,master):
        master.columnconfigure(0,weight=1)
        self.resizable(True,False)
        master.pack_configure(fill='x',expand=True)
        ttk.Label(master,text=tr('Nazwa ikony:')).grid(row=0,column=0,sticky='w',padx=8,pady=(8,2))
        self.name=ttk.Entry(master,width=65)
        self.name.insert(0,self.model.marks[self.index].findtext(K+'name','') if self.index is not None else 'Nowa ikona')
        self.name.grid(row=1,column=0,sticky='ew',padx=8,pady=(0,6))
        ttk.Label(master,text=tr('Warstwa:')).grid(row=2,column=0,sticky='w',padx=8)
        self.layer=ttk.Combobox(master,state='readonly',values=[tr('Wybierz warstwę…')]+self.model.layer_names+[tr('+ Nowa warstwa')])
        self.layer.current(self.initial_layer+1 if self.initial_layer>=0 else len(self.model.layer_names)+1 if len(self.model.layer_names)==1 else 0)
        self.layer.grid(row=3,column=0,sticky='ew',padx=8,pady=4)
        self.new_layer=ttk.Entry(master)
        self.new_layer.insert(0,'Obiekty')
        self.new_layer.grid(row=4,column=0,sticky='ew',padx=8,pady=(0,6))
        self.layer.bind('<<ComboboxSelected>>',lambda e:self.new_layer.configure(state='normal' if self.layer.current()==len(self.model.layer_names)+1 else 'disabled'))
        self.layer.event_generate('<<ComboboxSelected>>')
        self.icon_choices={both('Domyślny znacznik','Default marker'):''}
        for row in self.model.rows:
            if row.get('kind')=='point' and row['icon_style']['href']:
                self.icon_choices[f"{row['name']} · {row['id']+1}"]=row['icon_style']['href']
        if self.index is not None:self.icon_choices[tr('Obecna ikona')]=point_style(self.model,self.model.marks[self.index])['href']
        ttk.Label(master,text=tr('Wygląd (możesz użyć ikony już obecnej w pliku):')).grid(row=5,column=0,sticky='w',padx=8)
        self.icon=ttk.Combobox(master,state='readonly',values=list(self.icon_choices))
        self.icon.set(tr('Obecna ikona') if self.index is not None else both('Domyślny znacznik','Default marker'))
        self.icon.grid(row=6,column=0,sticky='ew',padx=8,pady=4)
        ttk.Button(master,text=tr('Wybierz własny obraz PNG / GIF…'),command=self.choose_image).grid(row=7,column=0,sticky='ew',padx=8)
        self.image_label=ttk.Label(master,text=tr('Wybrany obraz będzie zapisany wewnątrz KMZ.'))
        self.image_label.grid(row=8,column=0,sticky='w',padx=8,pady=4)
        coords=ttk.Frame(master);coords.grid(row=9,column=0,sticky='ew',padx=8,pady=8)
        ttk.Label(coords,text=tr('Szerokość:')).grid(row=0,column=0)
        self.lat_entry=ttk.Entry(coords,width=23);self.lat_entry.insert(0,str(self.lat));self.lat_entry.grid(row=0,column=1,padx=5)
        ttk.Label(coords,text=tr('Długość:')).grid(row=0,column=2)
        self.lon_entry=ttk.Entry(coords,width=23);self.lon_entry.insert(0,str(self.lon));self.lon_entry.grid(row=0,column=3,padx=5)
        self.name.selection_range(0,tk.END)
        return self.name

    def choose_image(self):
        path=filedialog.askopenfilename(parent=self,title=tr('Wybierz obraz ikony'),filetypes=[('Obrazy PNG / GIF','*.png *.gif')])
        if path:
            self.image_path=path;self.image_label.configure(text=Path(path).name)

    def buttonbox(self):
        polish_dialog_buttons(self,tr('Zapisz'))

    def validate(self):
        try:
            from route_tools import checked_point
            checked_point(float(self.lon_entry.get().replace(',','.')),float(self.lat_entry.get().replace(',','.')))
            if not self.name.get().strip():raise ValueError('Podaj nazwę ikony.')
            if self.layer.current()<=0:raise ValueError(tr('Wybierz warstwę.'))
            if self.layer.current()==len(self.model.layer_names)+1 and not self.new_layer.get().strip():raise ValueError(tr('Podaj nazwę nowej warstwy.'))
            if self.image_path:
                if Path(self.image_path).stat().st_size>2*1024*1024:raise ValueError('Obraz może mieć do 2 MB.')
                image=tk.PhotoImage(file=self.image_path,master=self)
                if image.width()>2048 or image.height()>2048:raise ValueError('Obraz może mieć najwyżej 2048 × 2048 pikseli.')
            return True
        except Exception as error:
            messagebox.showerror(tr('Sprawdź dane ikony'),str(error),parent=self)
            return False

    def apply(self):
        new=self.layer.current()==len(self.model.layer_names)+1
        self.result=dict(name=self.name.get(),lon=float(self.lon_entry.get().replace(',','.')),lat=float(self.lat_entry.get().replace(',','.')),
            target_layer=None if new else self.layer.current()-1,new_layer_name=self.new_layer.get() if new else '',
            href=self.icon_choices[self.icon.get()],image_path=self.image_path,index=self.index)


class RouteSearchDialog(simpledialog.Dialog):
    def __init__(self,parent,model,initial_query=''):
        self.model=model
        self.initial_query=initial_query
        super().__init__(parent,title=tr('Szukaj we wszystkich warstwach'))

    @staticmethod
    def normalized(value):
        value=value.casefold().replace('ł','l')
        return ''.join(c for c in unicodedata.normalize('NFKD',value) if not unicodedata.combining(c))

    def body(self,master):
        self.resizable(True,True)
        master.pack_configure(fill='both',expand=True)
        master.columnconfigure(0,weight=1)
        master.rowconfigure(2,weight=1)
        ttk.Label(master,text=tr('Nazwa trasy lub warstwa — przeszukiwany jest cały plik:')).grid(row=0,column=0,sticky='w',padx=8,pady=(8,4))
        self.query=tk.StringVar(master=self,value=self.initial_query)
        self.entry=ttk.Combobox(master,textvariable=self.query,width=85,values=self.parent.recent_searches)
        self.entry.grid(row=1,column=0,sticky='ew',padx=8,pady=(0,8))
        container=ttk.Frame(master)
        container.grid(row=2,column=0,sticky='nsew',padx=8)
        container.columnconfigure(0,weight=1);container.rowconfigure(0,weight=1)
        self.results=ttk.Treeview(container,columns=('name','layer'),show='headings',selectmode='browse',height=12)
        self.results.heading('name',text=tr('Nazwa trasy'))
        self.results.heading('layer',text=tr('Warstwa'))
        self.results.column('name',width=440,minwidth=160)
        self.results.column('layer',width=290,minwidth=120)
        self.results.grid(row=0,column=0,sticky='nsew')
        scroll=ttk.Scrollbar(container,orient='vertical',command=self.results.yview)
        scroll.grid(row=0,column=1,sticky='ns')
        self.results.configure(yscrollcommand=scroll.set)
        self.count=ttk.Label(master)
        self.count.grid(row=3,column=0,sticky='w',padx=8,pady=8)
        self.query.trace_add('write',lambda *a:self.refresh_results())
        self.results.bind('<Double-Button-1>',self.choose_row)
        self.entry.bind('<Down>',self.focus_results)
        self.bind('<Control-f>',self.focus_query)
        self.bind('<Control-F>',self.focus_query)
        self.refresh_results()
        self.entry.selection_range(0,tk.END)
        self.minsize(600,350)
        return self.entry

    def refresh_results(self):
        words=self.normalized(self.query.get()).split()
        self.results.delete(*self.results.get_children())
        for row in self.model.rows:
            layer=self.model.layer_names[row['layer']]
            haystack=self.normalized(row['name']+' '+layer)
            if all(word in haystack for word in words):
                self.results.insert('', 'end',iid=str(row['id']),values=(row['name'],layer))
        ids=self.results.get_children()
        self.count.configure(text=both(f'Wyniki: {len(ids)}. Enter lub dwuklik pokazuje trasę na mapie.',f'{len(ids)} matches. Press Enter or double-click to locate the route.'))
        if ids:
            self.results.selection_set(ids[0]);self.results.focus(ids[0])

    def focus_results(self,event=None):
        self.results.focus_set()
        return 'break'

    def focus_query(self,event=None):
        self.entry.focus_set();self.entry.selection_range(0,tk.END)
        return 'break'

    def choose_row(self,event):
        iid=self.results.identify_row(event.y)
        if iid:
            self.results.selection_set(iid);self.ok()
        return 'break'

    def validate(self):
        return bool(self.results.selection())

    def buttonbox(self):
        polish_dialog_buttons(self,both('Pokaż na mapie','Show on map'))

    def apply(self):
        self.parent.remember_search(self.query.get())
        self.result=int(self.results.selection()[0])


class ImportLayerDialog(simpledialog.Dialog):
    def __init__(self,parent,layers,filename,summary,initial_layer=-1,new_map=False):
        self.layers,self.filename,self.summary = layers,Path(filename),summary
        self.initial_layer,self.new_map = initial_layer,new_map
        super().__init__(parent,title=tr('Import tras — wybierz warstwę'))

    def body(self,master):
        self.resizable(True,False)
        master.pack_configure(fill='x',expand=True)
        master.columnconfigure(0,weight=1)
        text = f'{self.filename.name}\nObiektów: {self.summary["objects"]} • części: {self.summary["parts"]} • punktów: {self.summary["points"]}'
        ttk.Label(master,text=text,wraplength=570).grid(row=0,column=0,sticky='w',padx=8,pady=8)
        ttk.Label(master,text=tr('Do której warstwy dodać obiekty?')).grid(row=1,column=0,sticky='w',padx=8)
        self.layer_choice = ttk.Combobox(master,state='readonly',width=60,
            values=[tr('Wybierz warstwę…')]+self.layers+[tr('+ Utwórz nową warstwę')])
        self.layer_choice.current(len(self.layers)+1 if self.new_map else (self.initial_layer+1 if self.initial_layer>=0 else 0))
        self.layer_choice.grid(row=2,column=0,sticky='ew',padx=8,pady=6)
        ttk.Label(master,text=tr('Nazwa nowej warstwy:')).grid(row=3,column=0,sticky='w',padx=8)
        self.new_name = ttk.Entry(master,width=60)
        self.new_name.insert(0,self.filename.stem)
        self.new_name.grid(row=4,column=0,sticky='ew',padx=8,pady=(4,8))
        def choice(event=None):
            self.new_name.configure(state='normal' if self.layer_choice.current()==len(self.layers)+1 else 'disabled')
        self.layer_choice.bind('<<ComboboxSelected>>',choice)
        choice()
        return self.layer_choice

    def validate(self):
        selected = self.layer_choice.current()
        if selected<=0:
            messagebox.showerror(tr('Wybierz warstwę'),tr('Wskaż warstwę docelową importu.'),parent=self)
            return False
        if selected==len(self.layers)+1 and not self.new_name.get().strip():
            messagebox.showerror(tr('Nazwa warstwy'),tr('Podaj nazwę nowej warstwy.'),parent=self)
            return False
        return True

    def apply(self):
        selected = self.layer_choice.current()
        self.result = (None,self.new_name.get().strip()) if selected==len(self.layers)+1 else (selected-1,'')


def window_is_sizing():
    """Windows can pause Tk timers during its native move/size loop."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes
    class ThreadInfo(ctypes.Structure):
        _fields_ = [('size',wintypes.DWORD),('flags',wintypes.DWORD),
                    ('windows',wintypes.HWND*6),('caret',wintypes.RECT)]
    info=ThreadInfo()
    info.size=ctypes.sizeof(info)
    thread=ctypes.windll.kernel32.GetCurrentThreadId()
    return bool(ctypes.windll.user32.GetGUIThreadInfo(thread,ctypes.byref(info)) and info.flags & 2)


def primary_resolution(root):
    """Use physical pixels even when Tk coordinates are DPI virtualized."""
    try:
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        user.GetDC.restype = wintypes.HDC
        dc = user.GetDC(None)
        if dc:
            try:
                caps = ctypes.windll.gdi32.GetDeviceCaps
                width, height = (caps(wintypes.HDC(dc), code) for code in (118,117))
                if width and height:
                    return width,height
            finally:
                user.ReleaseDC(None,wintypes.HDC(dc))
    except (AttributeError,OSError):
        pass
    return root.winfo_screenwidth(),root.winfo_screenheight()


class App(DocumentTabsMixin,tk.Tk):
    def __init__(self):
        super().__init__()
        from street_view_install import install as install_street_view
        self.street_view_addon=install_street_view()
        self.preferences=profiles.load()
        icon=Path(__file__).resolve().parent/'launcher'/'Studio.ico'
        if icon.is_file():
            try:self.iconbitmap(default=str(icon))
            except tk.TclError:pass
        self.title('KMZ Studio v148')
        # Tk geometry is the client area. Reserve space for the Windows frame.
        frame_width,frame_height = 16,39
        left,top,right,bottom = 0,0,self.winfo_screenwidth(),self.winfo_screenheight()-50
        try:
            import ctypes
            from ctypes import wintypes
            area = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030,0,ctypes.byref(area),0):
                left,top,right,bottom = area.left,area.top,area.right,area.bottom
            border = wintypes.RECT()
            if ctypes.windll.user32.AdjustWindowRectEx(ctypes.byref(border),0x00CF0000,False,0):
                frame_width = border.right-border.left
                frame_height = border.bottom-border.top
        except (AttributeError,OSError):
            pass
        available_width,available_height = right-left,bottom-top
        import preferences
        self.desktop=(available_width,available_height,left,top,frame_width,frame_height,primary_resolution(self))
        width,height=preferences.apply_windows(self)
        self.minsize(min(760,width),min(480,height))
        self.bind('<F11>',lambda e:self.state('normal' if self.state()=='zoomed' else 'zoomed'))
        self.bind('<Escape>',self.escape_action)
        self.map = None
        self.map_class=MapFile
        self.documents={};self.active_document=None;self._switching_documents=False
        self.checked = set()
        self.visible = []
        self.visible_ids = set()
        self.busy = False
        self.custom_color = None
        self.protocol('WM_DELETE_WINDOW', self.close_app)
        self.bind('<Control-s>', lambda e:self.save_file())
        self.bind('<Control-z>', lambda e:self.history(False))
        self.bind('<Control-y>', lambda e:self.history(True))
        self.bind('<Control-f>',self.search_all_layers)
        self.bind('<Control-F>',self.search_all_layers)
        for shortcut in ('<Control-c>','<Control-C>'):self.bind(shortcut,self.copy_routes_shortcut)
        for shortcut in ('<Control-v>','<Control-V>'):self.bind(shortcut,self.paste_routes_shortcut)
        install_theme(self)
        outer = ttk.Frame(self,style='Shell.TFrame',padding=(14,12,14,8))
        self.content_frame=outer
        self.content_size=None
        self.resize_job=None
        outer.place(x=0,y=0,width=width,height=height)
        outer.columnconfigure(0,weight=1)
        outer.rowconfigure(3,weight=1)
        header = ttk.Frame(outer,style='Panel.TFrame',padding=(12,8))
        header.grid(row=0,column=0,sticky='ew')
        header.columnconfigure(1,weight=1)
        brand=ttk.Frame(header)
        brand.grid(row=0,column=0,sticky='w')
        emblem=tk.Canvas(brand,width=32,height=32,background=SURFACE,highlightthickness=0)
        emblem.create_rectangle(1,1,31,31,fill=ACCENT,outline='')
        emblem.create_line(8,23,13,13,19,17,25,8,fill=SURFACE,width=2,capstyle='round',joinstyle='round')
        emblem.create_oval(6,21,10,25,fill=SURFACE,outline='')
        emblem.create_oval(23,6,27,10,fill=SURFACE,outline='')
        emblem.pack(side='left',padx=(0,10))
        ttk.Label(brand,text='KMZ Studio v148',style='Title.TLabel').pack(side='left')
        actions=ttk.Frame(header)
        actions.grid(row=0,column=2,sticky='e')
        self.save_button = ttk.Button(actions,text=tr('Eksportuj KMZ…'),style='Accent.TButton',command=self.save_file,state='disabled')
        self.save_button.pack(side='right')
        from journey_ui import export_menu,open_ride,HINT
        self.export_gpx_button = ttk.Button(actions,text=tr('Eksportuj GPX ▾'),command=lambda:export_menu(self),state='disabled')
        self.export_gpx_button.pack(side='right',padx=(5,0))
        self.redo_button = ttk.Button(actions,text=tr('Ponów'),command=lambda:self.history(True),state='disabled')
        self.redo_button.pack(side='right',padx=5)
        self.undo_button = ttk.Button(actions,text=tr('Cofnij'),command=lambda:self.history(False),state='disabled')
        self.undo_button.pack(side='right')
        top = ttk.Frame(header)
        top.grid(row=0,column=1,sticky='w',padx=18)
        ttk.Button(top,text=tr('Otwórz plik KMZ…'),command=self.open_file).grid(row=0,column=0,sticky='w')
        ttk.Button(top,text=tr('Otwórz GPX / KML…'),command=self.import_file).grid(row=0,column=1,sticky='w',padx=(6,0))
        ttk.Button(top,text=tr('⚙ Ustawienia'),command=lambda:preferences.Settings(self)).grid(row=0,column=2,padx=6)
        def layout_header(event):
            inline=event.width>=brand.winfo_reqwidth()+top.winfo_reqwidth()+actions.winfo_reqwidth()+64
            if inline:
                top.grid(row=0,column=1,columnspan=1,sticky='w',padx=18,pady=0)
            else:
                top.grid(row=1,column=0,columnspan=3,sticky='w',padx=0,pady=(8,0))
        header.bind('<Configure>',layout_header)
        filters = ttk.Frame(outer,style='Panel.TFrame',padding=(10,6))
        filters.grid(row=2,column=0,sticky='ew',pady=8)
        filters.columnconfigure(1,weight=1)
        filters.columnconfigure(3,weight=1)
        ttk.Button(filters,text=tr('Warstwy…'),command=lambda:manage_layers(self)).grid(row=0,column=0)
        self.layer = ttk.Combobox(filters,state='readonly',width=24,values=[tr('Wszystkie warstwy')])
        self.layer.current(0)
        self.layer.grid(row=0,column=1,sticky='ew',padx=(6,12))
        self.layer.bind('<<ComboboxSelected>>',lambda e:self.refresh())
        bind_layer_context(self,self.layer)
        ttk.Label(filters,text=tr('Szukaj'),style='Muted.TLabel').grid(row=0,column=2)
        self.query = tk.StringVar()
        settings_dir = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.cache')/'KMZStudio'
        self.markings_path = settings_dir/'markings.json'
        self.markings = read_markings(self.markings_path)
        self.search_history_path = settings_dir/'search-history.json'
        self.recent_searches = read_search_history(self.search_history_path)
        self._query_refresh = None
        self.query.trace_add('write',self.schedule_query_refresh)
        self.search_box = ttk.Combobox(filters,textvariable=self.query,width=15,values=self.recent_searches)
        self.search_box.grid(row=0,column=3,sticky='ew',padx=(6,0))
        self.search_box.bind('<Return>',self.commit_search)
        self.search_box.bind('<FocusOut>',lambda event:self.remember_search(self.query.get()))
        self.search_box.bind('<<ComboboxSelected>>',self.commit_search)
        # Keep the hint outside the actual filter and recent searches.
        self.search_hint=tk.Label(self.search_box,text=tr('Szukaj w warstwach'),
            foreground='#777777',background=SURFACE,anchor='w',cursor='xterm',
            font='TkTextFont',borderwidth=0,padx=0,pady=0)
        self.search_hint.bind('<Button-1>',lambda event:self.search_box.focus_set())
        self.search_box.bind('<FocusIn>',lambda event:self.search_hint.place_forget(),add='+')
        self.search_box.bind('<FocusOut>',self.update_search_hint,add='+')
        self.query.trace_add('write',self.update_search_hint)
        self.update_search_hint()
        self.toolbox_visible=tk.BooleanVar(value=True)
        self.automatic_toolbox_layout=True
        ttk.Checkbutton(filters,text=tr('Narzędzia'),variable=self.toolbox_visible,
                        command=self.toggle_toolbox).grid(row=0,column=4,padx=(12,0))
        workspace = ttk.Panedwindow(outer,orient='horizontal')
        self.workspace=workspace
        workspace.grid(row=3,column=0,sticky='nsew')
        left = ttk.Frame(workspace,style='Panel.TFrame',padding=6)
        workspace.add(left,weight=3)
        left.columnconfigure(0,weight=1)
        left.rowconfigure(0,weight=1)
        split = ttk.Panedwindow(left,orient='vertical')
        self.map_split=split
        split.grid(row=0,column=0,sticky='nsew')
        self.map_view = MapView(split,self.map_toggle)
        from line_edits import Cutter,merge
        self.map_view.cutter=Cutter(self)
        self.tabs_separator=ttk.Separator(self.map_view.toolbar,orient='vertical')
        tabbar=ttk.Frame(self.map_view.toolbar)
        self.document_tabbar=tabbar
        tabbar.grid(row=0,column=2,sticky='ew')
        self.map_view.toolbar.columnconfigure(2,weight=1)
        self.map_view.toolbar.bind('<Configure>',self.layout_map_toolbar,add='+')
        self.close_document_button=ttk.Button(tabbar,command=self.close_document,state='disabled')
        tab_list=ttk.Menubutton(tabbar,width=1,style='Compact.TMenubutton')
        self.document_list_button=tab_list
        self.document_menu=tk.Menu(tab_list,tearoff=False,postcommand=self.build_document_menu)
        tab_list.configure(menu=self.document_menu)
        self.new_document_button=ttk.Button(tabbar,text='+',width=2,style='Compact.TButton',command=self.new_document)
        self.new_document_button.pack(side='right',padx=4)
        self.file_tabs=FileTabStrip(tabbar)
        self.file_tabs.help_text=both('Kliknij kartę, aby zmienić mapę. × zamyka kartę.','Click to switch maps. × closes a tab.')
        self.file_tabs.bind('<<NotebookTabChanged>>',self.document_tab_changed)
        self.file_tabs.bind('<ButtonPress-1>',self.browser_tab_press)
        self.file_tabs.bind('<ButtonRelease-1>',self.browser_tab_release)
        self.file_tabs.bind('<Button-2>',self.browser_tab_middle)
        self.file_tabs.enable_traversal()
        self.bind('<Control-w>',lambda e:self.close_document())
        self.bind('<Control-t>',lambda e:self.new_document())
        self.map_view.on_rename=lambda index:self.rename_row(index=index)
        self.map_view.on_check=self.toggle_group_route
        self.map_view.on_select_area=self.select_map_area
        self.map_view.on_add_point=lambda lon,lat:self.icon_dialog(lon,lat)
        self.map_view.on_edit_point=lambda index:self.edit_icon(index)
        self.map_view.on_move_point=self.move_icon
        self.map_view.on_point_drop=self.drop_icon
        self.map_view.on_profile_open=self.reserve_profile_space
        self.map_view.on_elevation_saved=self.elevation_saved
        self.map_view.on_arrow_select=self.select_arrow
        self.map_view.on_arrow_delete=self.delete_single_arrow
        self.map_split.bind('<Configure>',lambda e:self.reserve_profile_space(),add='+')
        split.add(self.map_view,weight=3)
        table_frame = ttk.Frame(split,height=220)
        split.add(table_frame,weight=2)
        table_header=ttk.Frame(table_frame,padding=(4,3,6,5))
        table_header.grid(row=0,column=0,columnspan=2,sticky='ew')
        ttk.Label(table_header,text=tr('Odcinki i punkty'),style='Section.TLabel').pack(side='left')
        self.count=ttk.Label(table_header,text=tr('Zaznaczono 0'),style='Muted.TLabel')
        self.count.pack(side='right')
        self.selection_tip=ttk.Label(table_header,text=tr('Kliknij, aby podświetlić. Przytrzymaj Ctrl i klikaj odcinki, aby zaznaczyć kilka.'),style='Small.TLabel')
        self.selection_tip.pack(side='left',padx=10,fill='x',expand=True)
        table_header.bind('<Configure>',lambda ev:self.selection_tip.configure(wraplength=max(140,ev.width-self.count.winfo_reqwidth()-165)))
        cols=('check','layer_no','id','name','layer','length','status')
        self.table=ttk.Treeview(table_frame,columns=cols,show='headings',selectmode='none')
        for col,title,width in [('check',tr('Wybierz'),66),('layer_no',tr('Nr w warstwie'),102),('id',tr('Nr w pliku'),79),('name',tr('Nazwa'),235),('layer',tr('Warstwa'),190),('length',tr('Długość'),85),('status',tr('Rodzaj obiektu'),190)]:
            self.table.heading(col,text=title)
            self.table.column(col,width=width,minwidth=45,stretch=col in ('name','layer','status'))
        self.table.column('check',anchor='center')
        self.table.column('layer_no',anchor='center')
        self.table.column('id',anchor='center')
        self.table.column('length',anchor='e')
        scroll=ttk.Scrollbar(table_frame,orient='vertical',command=self.table.yview)
        horizontal=ttk.Scrollbar(table_frame,orient='horizontal',command=self.table.xview)
        def table_scroll(first,last):
            self.close_type_editor()
            scroll.set(first,last)
            if float(first)<=0 and float(last)>=1:
                scroll.grid_remove()
            else:
                scroll.grid()
        def table_horizontal(first,last):
            self.close_type_editor()
            horizontal.set(first,last)
            if float(first)<=0 and float(last)>=1:
                horizontal.grid_remove()
            else:
                horizontal.grid()
        self.table.configure(yscrollcommand=table_scroll,xscrollcommand=table_horizontal)
        self.table.grid(row=1,column=0,sticky='nsew')
        scroll.grid(row=1,column=1,sticky='ns')
        horizontal.grid(row=2,column=0,sticky='ew')
        table_frame.rowconfigure(1,weight=1)
        table_frame.columnconfigure(0,weight=1)
        self.table.tag_configure('unsupported',foreground=MUTED)
        self.table.tag_configure('alternate',background=PANEL)
        self.table.bind('<Button-1>',self.click_row)
        self.table.bind('<Double-Button-1>',self.rename_row)
        self.table.bind('<F2>',lambda event:self.rename_row())
        self.table.bind('<space>',self.space_row)
        self.table.bind('<BackSpace>',self.delete_shortcut)
        self.map_view.canvas.bind('<BackSpace>',self.delete_shortcut)
        self.type_editor=None
        self.type_cells={}
        self.table.bind('<Configure>',lambda e:self.close_type_editor())
        controls=ttk.Frame(left,padding=(0,7,0,0))
        controls.grid(row=1,column=0,sticky='ew')
        group_continuous=ttk.Button(controls,text=tr('Do grupy: ciągłe'),style='Compact.TButton',command=self.select_visible)
        group_parts=ttk.Button(controls,text=tr('Do grupy: grupy / przerywane'),style='Compact.TButton',command=lambda:self.select_visible(True))
        self.select_all_button=ttk.Button(controls,text=tr('Zaznacz wszystkie'),style='Compact.TButton',command=self.select_all_visible)
        clear_selection=ttk.Button(controls,text=tr('Odznacz wszystkie'),style='Compact.TButton',command=self.clear)
        self.copy_document_button=ttk.Button(controls,text=tr('Kopiuj do innej mapy…'),style='Compact.TButton',command=self.copy_to_document,state='disabled')
        self.select_color_button=ttk.Button(controls,text=both('Zaznacz według koloru…','Select by color…'),
            style='Compact.TButton',command=self.select_by_color,state='disabled')
        self.select_color_button.studio_tip=both(
            'Wybierz kolory odcinków widocznych w tabeli. Uwzględnia filtr warstwy i wyszukiwanie.',
            'Check visible lines by color. Both the layer and search filters apply.')
        table_actions=(self.select_all_button,self.select_color_button,clear_selection,group_continuous,group_parts,self.copy_document_button)
        def layout_table_actions(available):
            remaining=available
            row=column=0
            for button in table_actions:
                width=button.winfo_reqwidth()+4
                if width>remaining and column:
                    row+=1
                    column=0
                    remaining=available
                button.grid(row=row,column=column,sticky='w',padx=(0,4),pady=(3 if row else 0,0))
                column+=1
                remaining-=width
        layout_table_actions(1000)
        controls.bind('<Configure>',lambda event:layout_table_actions(event.width))
        self.toolbox=ttk.Frame(workspace,style='Panel.TFrame')
        workspace.add(self.toolbox,weight=0)
        ttk.Label(self.toolbox,text=tr('Narzędzia'),style='Section.TLabel',padding=(12,10,12,8)).pack(anchor='w')
        notebook=ttk.Notebook(self.toolbox)
        notebook.pack(fill='both',expand=True)
        segment_tools, marker_tools, map_tools = [ToolPage(notebook) for _ in range(3)]
        for page,label in ((segment_tools,tr('Odcinki')),(marker_tools,tr('Oznaczenia')),(map_tools,tr('Mapa'))):
            notebook.add(page,text=label)
        self.toolbox_tabs=notebook
        def section(page,title):
            frame=ttk.LabelFrame(page.body,text=title,padding=(10,8))
            frame.pack(fill='x',pady=(0,9))
            return frame
        def note(parent,text):
            label=ttk.Label(parent,text=text,wraplength=250,justify='left',style='Small.TLabel')
            label.pack(fill='x',pady=(5,0))
            parent.bind('<Configure>',lambda event:label.configure(wraplength=max(100,event.width-24)),add='+')
        self.map_tools=MapTools(self.map_view.canvas)
        planning=self.map_tools.content
        self.route_planner=RoutePlanner(planning,self)
        self.route_planner.pack(fill='x')
        self.bind('<BackSpace>',self.route_planner.backspace,add='+')
        bind_layer_context(self,self.route_planner.layer)
        self.group_picker=GroupPartPicker(planning,self)
        self.map_tools.bind_wheel()
        directions=section(marker_tools,tr('Kierunek i kilometraż'))
        from_gpx=ttk.Button(directions,text=tr('Dodaj strzałki z kilometrażem…'),command=lambda:create_directions(self))
        from_gpx.pack(fill='x')
        tooltip(from_gpx,tr('Wybierz GPX, aby oznaczyć kierunek jazdy. Dystans możesz liczyć po śladzie GPX lub poprawionej trasie KMZ. ') + START_HINT)
        from_lines=ttk.Button(directions,text=tr('Dodaj kilometraż z zaznaczonych linii…'),
                              command=lambda:create_line_directions(self))
        from_lines.pack(fill='x',pady=(4,0))
        tooltip(from_lines,tr('Podświetl linię lub zaznacz odcinki jednej trasy albo pętli. Wybierz kierunek i odstęp między strzałkami. GPX nie jest potrzebny. ') + START_HINT)
        ride=ttk.Button(directions,text=tr('Przygotuj ciągłą trasę GPX…'),command=lambda:open_ride(self))
        ride.pack(fill='x',pady=4)
        tooltip(ride,HINT)
        self.map_view.show_directions=tk.BooleanVar(value=True)
        visibility=ttk.Checkbutton(directions,text=tr('Pokaż kierunek i kilometraż na mapie'),
                                   variable=self.map_view.show_directions,command=self.map_view.schedule)
        visibility.pack(anchor='w',pady=(4,0))
        tooltip(visibility,tr('Pokazuje lub ukrywa strzałki z kilometrażem w podglądzie mapy. Ukryte oznaczenia pozostają w eksportowanym pliku KMZ.'))
        from random_loop import random_loop
        loops=section(map_tools,tr('Trasowanie po KMZ'))
        self.loop_button=ttk.Button(loops,text=tr('Generuj losową pętlę…'),command=lambda:random_loop(self),state='disabled')
        self.loop_button.pack(fill='x')
        matching=section(map_tools,tr('Dopasowanie śladu GPX'))
        self.match_gpx_button=ttk.Button(matching,text=tr('Koloruj GPX według KMZ…'),command=lambda:colorize_gpx(self))
        self.match_gpx_button.pack(fill='x')
        tooltip(self.match_gpx_button,tr('Wybierz ślad GPX i wzorcową mapę KMZ. W nowej karcie zobaczysz przejechaną trasę z kolorami i warstwami z KMZ. Szare fragmenty wymagają sprawdzenia.'))
        continuity=section(map_tools,tr('Ciągłość trasy'))
        self.continuity_button=ttk.Button(continuity,text=tr('Utwórz ciągłość według KMZ…'),command=lambda:create_continuity(self),state='disabled')
        self.continuity_button.pack(fill='x')
        tooltip(self.continuity_button,tr('Po kolorowaniu GPX wyszukuje krótkie luki w warstwie „Do sprawdzenia”. Wskaż wzorcowy KMZ i ustaw limit długości oraz tolerancję dopasowania, aby uzupełnić pasujące fragmenty.'))
        note(continuity,tr('Uzupełnia fragmenty z warstwy „Do sprawdzenia” przy użyciu mapy wzorcowej.'))
        layer_section=section(segment_tools,tr('Warstwa'))
        self.target=ttk.Combobox(layer_section,state='readonly',width=24,values=[tr('Wybierz warstwę…')])
        self.target.current(0)
        self.target.pack(fill='x')
        self.target.bind('<<ComboboxSelected>>',lambda event:self.sync_style_buttons())
        self.use_layer_color=tk.BooleanVar(value=True)
        ttk.Checkbutton(layer_section,text=tr('Użyj koloru warstwy'),variable=self.use_layer_color).pack(anchor='w',pady=4)
        self.layer_button=ttk.Button(layer_section,text=tr('Przenieś do warstwy'),command=lambda:self.apply_edit('layer'),state='disabled')
        self.layer_button.pack(fill='x')
        color_section=section(segment_tools,tr('Kolor'))
        color_actions=ttk.Frame(color_section)
        color_actions.pack(fill='x',pady=(2,4))
        ttk.Button(color_actions,text=tr('Wybierz kolor…'),command=self.pick_color).pack(side='left',expand=True,fill='x',padx=(0,4))
        ttk.Button(color_actions,text=tr('Wyczyść'),command=self.reset_color).pack(side='left',expand=True,fill='x')
        self.color_label=ttk.Label(color_section,text=tr('Bez własnego koloru'),style='Small.TLabel')
        self.color_label.pack(anchor='w',pady=(0,4))
        self.style_button=ttk.Button(color_section,text=tr('Zastosuj kolor'),command=lambda:self.apply_edit('color'),state='disabled')
        self.style_button.pack(fill='x')
        preview=section(segment_tools,tr('Podgląd trasy'))
        self.street_button=ttk.Button(preview,text=tr('Obejrzyj w Street View'),cursor='hand2',state='disabled')
        self.street_button.pack(fill='x')
        self.street_drag=StreetDrag(self,self.street_button)
        note(preview,tr('Przeciągnij przycisk na wybrane miejsce na mapie.'))
        grouping=section(segment_tools,tr('Grupowanie'))
        self.group_button=ttk.Button(grouping,text=tr('Zgrupuj zaznaczone'),command=lambda:self.apply_edit('group'),state='disabled')
        self.group_button.pack(fill='x')
        self.join_button=ttk.Button(grouping,text=tr('Połącz w jedną linię'),command=lambda:merge(self),state='disabled')
        self.join_button.pack(fill='x',pady=(4,0))
        tooltip(self.group_button,tr('Odcinki trafią do jednego wiersza, ale każdy zachowa swój przebieg i będzie można go edytować osobno. Odcinki nie muszą się stykać.'))
        tooltip(self.join_button,tr('Odcinki staną się jedną linią, którą edytujesz w całości. Ich końce muszą tworzyć jedną trasę bez przerw i rozgałęzień. Kolejność zaznaczania jest dowolna.'))
        dashes=section(marker_tools,tr('Linia przerywana'))
        dashes.pack(before=directions)
        dash_fields=ttk.Frame(dashes)
        dash_fields.pack(fill='x',pady=(0,5))
        dash_fields.columnconfigure(0,weight=1)
        ttk.Label(dash_fields,text=tr('Przerwy do (m)')).grid(row=0,column=0,sticky='w')
        self.gap=ttk.Entry(dash_fields,width=10)
        self.gap.insert(0,meter_text(self.markings['dash'][0]))
        self.gap.grid(row=1,column=0,sticky='ew',pady=(2,0))
        self.dash_default=save_default_button(dash_fields,lambda:self.save_markings('dash'))
        self.dash_button=ttk.Button(dashes,text=tr('Zmień na przerywane'),command=lambda:self.apply_edit('dash'),state='disabled')
        self.dash_button.pack(fill='x')
        self.solid_button=ttk.Button(dashes,text=tr('Zmień na ciągłe'),command=self.make_solid,state='disabled')
        self.solid_button.pack(fill='x',pady=(4,0))
        steps=section(marker_tools,both('Schody','Stairs'))
        steps.pack(after=dashes)
        stair_fields=ttk.Frame(steps)
        stair_fields.pack(fill='x',pady=(0,5))
        stair_fields.columnconfigure((0,1),weight=1)
        ttk.Label(stair_fields,style='Small.TLabel',text=tr('Odstęp (m)')).grid(row=0,column=0,sticky='w')
        ttk.Label(stair_fields,style='Small.TLabel',text=tr('Wychylenie (m)')).grid(row=0,column=1,sticky='w',padx=(6,0))
        self.stair_spacing=ttk.Entry(stair_fields,width=5);self.stair_spacing.insert(0,meter_text(self.markings['stairs'][0]))
        self.stair_spacing.grid(row=1,column=0,sticky='ew',pady=(2,0))
        self.stair_amplitude=ttk.Entry(stair_fields,width=5);self.stair_amplitude.insert(0,meter_text(self.markings['stairs'][1]))
        self.stair_amplitude.grid(row=1,column=1,sticky='ew',padx=(6,0),pady=(2,0))
        self.stairs_default=save_default_button(stair_fields,lambda:self.save_markings('stairs'))
        self.stair_button=ttk.Button(steps,text=tr('Zygzak — oznacz schody'),command=self.apply_stair_edit,state='disabled')
        self.stair_button.pack(fill='x')
        self.restore_stair_button=ttk.Button(steps,text=tr('Przywróć zwykłą linię'),command=lambda:self.apply_stair_edit(True),state='disabled')
        self.restore_stair_button.pack(fill='x',pady=(4,0))
        arrows=section(marker_tools,tr('Strzałki zjazdu'))
        arrows.pack(before=directions)
        self.arrow_variant=ttk.Combobox(arrows,state='readonly',width=26,values=[tr('1. Krótkie pojedyncze groty'),tr('2. Szersze pojedyncze groty')])
        self.arrow_variant.current(0)
        self.arrow_variant.pack(fill='x',pady=(0,6))
        self.arrow_variant.bind('<<ComboboxSelected>>',self.arrow_variant_changed)
        params=ttk.Frame(arrows)
        params.pack(fill='x')
        params.columnconfigure((0,1),weight=1)
        ttk.Label(params,text=tr('Odstęp (m)')).grid(row=0,column=0,sticky='w')
        ttk.Label(params,text=tr('Grot (m)')).grid(row=0,column=1,sticky='w',padx=(6,0))
        self.arrow_spacing=ttk.Entry(params,width=6)
        self.arrow_spacing.insert(0,meter_text(self.markings['arrows'][0]))
        self.arrow_spacing.grid(row=1,column=0,sticky='ew',pady=4)
        self.arrow_size=ttk.Entry(params,width=6)
        self.arrow_size.insert(0,meter_text(self.markings['arrows'][1]))
        self.arrow_size.grid(row=1,column=1,sticky='ew',padx=(6,0),pady=4)
        self.arrows_default=save_default_button(params,lambda:self.save_markings('arrows'))
        self.arrow_reverse=tk.BooleanVar(value=False)
        ttk.Checkbutton(arrows,text=tr('Odwrócony kierunek'),variable=self.arrow_reverse).pack(anchor='w')
        self.arrow_button=ttk.Button(arrows,text=tr('Dodaj / odśwież strzałki'),command=self.apply_arrow_edit,state='disabled')
        self.arrow_button.pack(fill='x',pady=(4,0))
        self.remove_arrow_button=ttk.Button(arrows,text=tr('Usuń strzałki'),command=lambda:self.apply_arrow_edit(True),state='disabled')
        self.remove_arrow_button.pack(fill='x',pady=(4,0))
        note(arrows,tr('Kliknij grot na mapie, aby sprawdzić ustawienia. Backspace usuwa wskazany grot.'))
        whole=section(map_tools,tr('Grubość linii'))
        width_fields=ttk.Frame(whole)
        width_fields.pack(fill='x',pady=(0,5))
        width_fields.columnconfigure(0,weight=1)
        ttk.Label(width_fields,text=tr('Jednolita grubość (px)')).grid(row=0,column=0,sticky='w')
        self.width_entry=ttk.Entry(width_fields,width=10)
        self.width_entry.insert(0,meter_text(self.markings['width'][0]))
        self.width_entry.grid(row=1,column=0,sticky='ew',pady=(2,0))
        self.width_default=save_default_button(width_fields,lambda:self.save_markings('width'))
        self.width_button=ttk.Button(whole,text=tr('Ujednolić wszystkie linie'),command=self.apply_width,state='disabled')
        self.width_button.pack(fill='x')
        note(whole,tr('Zapisz wartość jako domyślną dla nowych linii. Ujednolicenie zmienia wszystkie warstwy aktywnej mapy.'))
        for page in (segment_tools,marker_tools,map_tools):
            page.bind_wheel()
        footer=ttk.Frame(outer,style='Shell.TFrame')
        footer.grid(row=4,column=0,sticky='ew',pady=(8,0))
        self.filename=ttk.Label(footer,text='',style='Status.TLabel')
        self.filename.pack(side='right',padx=(12,2))
        self.status=ttk.Label(footer,text=tr('Otwórz lub utwórz mapę KMZ.'),style='Status.TLabel',wraplength=1000)
        self.status.pack(side='left',fill='x',expand=True)
        addon=self.street_view_addon
        if addon.status=='installed':
            self.status.configure(text=both('Dodatek Street View jest gotowy. Instrukcje znajdziesz w Ustawienia → Okna i Street View.',
                                            'Street View extension ready. See Settings → Windows and Street View for setup.'))
        elif addon.status=='updated':
            self.status.configure(text=both('Zaktualizowano dodatek Street View. W Chrome kliknij Odśwież przy dodatku na chrome://extensions.',
                                            'Street View extension updated. Click Reload for the extension at chrome://extensions.'))
        elif addon.status=='error':
            self.status.configure(text=both('Nie udało się przygotować dodatku Chrome. Sprawdź Ustawienia → Okna i Street View.',
                                            'Chrome extension setup failed. See Settings → Windows and Street View.'))
        def layout_footer(event):
            self.filename.configure(wraplength=max(115,int(event.width*.38)))
            self.status.configure(wraplength=max(100,event.width-self.filename.winfo_reqwidth()-16))
        footer.bind('<Configure>',layout_footer)
        from tips import install
        install(self)
        self.bind('<Configure>',self.resize_window,add='+')

    def resize_window(self,event):
        if event.widget is not self or event.width<2 or event.height<2:
            return
        size=(event.width,event.height)
        if size==self.content_size:
            return
        initial=self.content_size is None
        self.content_size=size
        if self.resize_job is not None:
            self.after_cancel(self.resize_job)
        if initial:
            self.apply_window_size()
        else:
            # Keep the existing layout clipped during a native resize. Let Tk
            # lay out the map, table and panels together when dragging stops.
            self.resize_job=self.after(125,self.apply_window_size)

    def apply_window_size(self):
        if window_is_sizing():
            self.resize_job=self.after(50,self.apply_window_size)
            return
        self.resize_job=None
        width,height=self.content_size
        if (self.content_frame.winfo_width(),self.content_frame.winfo_height())!=(width,height):
            self.content_frame.place_configure(width=width,height=height)
        self.adapt_toolbox(width)

    def toggle_toolbox(self):
        self.automatic_toolbox_layout=False
        self.layout_toolbox()

    def adapt_toolbox(self,width):
        if not self.automatic_toolbox_layout:
            return
        visible=width>=1120
        if visible!=self.toolbox_visible.get():
            self.toolbox_visible.set(visible)
            self.layout_toolbox()

    def layout_toolbox(self):
        shown=str(self.toolbox) in self.workspace.panes()
        if self.toolbox_visible.get() and not shown:
            self.workspace.add(self.toolbox,weight=0)
        elif not self.toolbox_visible.get() and shown:
            self.workspace.forget(self.toolbox)

    def layout_map_toolbar(self,event=None):
        toolbar=self.map_view.toolbar
        navigation_width=self.map_view.layout_navigation(toolbar.winfo_width())
        inline=toolbar.winfo_width()>=navigation_width+125
        if inline:
            self.document_tabbar.grid(row=0,column=2,columnspan=1,sticky='ew',pady=0)
        else:
            self.document_tabbar.grid(row=1,column=0,columnspan=3,sticky='ew',pady=(4,0))
        if inline and self.documents:
            self.tabs_separator.grid(row=0,column=1,sticky='ns',padx=8,pady=4)
        else:
            self.tabs_separator.grid_remove()

    def reserve_profile_space(self):
        height=self.map_split.winfo_height()
        if height<180:
            return
        current=self.map_split.sashpos(0)
        if not getattr(self,'_profile_space_initialized',False):
            self._profile_space_initialized=True
            table_height=max(128,min(176,int(height*.25)))
            self.map_split.sashpos(0,height-table_height)
            if height<785 and not self.map_view.elevation_panel.collapsed:
                self.map_view.elevation_panel.toggle()
        elif height-current<116:
            self.map_split.sashpos(0,height-116)

    def escape_action(self,event=None):
        if self.map_view.cutter.state:
            self.map_view.cutter.cancel();self.update_count();return 'break'
        if self.map_view.area_mode.get():
            self.map_view.cancel_area_drag()
            self.map_view.area_mode.set(False)
            return 'break'
        if getattr(self,'map_view',None) is not None and self.map_view.cancel_point_drag():return 'break'
        if getattr(self,'map_view',None) is not None and self.map_view.point_action:
            self.map_view.point_action=None;self.busy=False
            self.map_view.canvas.configure(cursor='fleur')
            self.status.configure(text=tr('Anulowano wybór miejsca na mapie.'))
            self.update_count()
        else:self.state('normal')
        return 'break'

    def icon_dialog(self,lon,lat,index=None):
        if self.busy:return
        model=self.map or MapFile.empty('Nowa mapa.kmz')
        if self.map is None:profiles.attach(self,model)
        target=next((r['layer'] for r in model.rows if r['id']==index),self.layer.current()-1 if self.map else -1)
        self.busy=True
        try:
            dialog=PointDialog(self,model,lon,lat,index,target)
            if dialog.result is None:return
            added=model.set_point(**dialog.result)
            self.map=model;self.checked.clear();self.layer.current(0);self.query.set('');self.refresh()
            self.busy=False;self.map_toggle(added)
            if index is None and len(model.rows)==1:self.map_view.fit({added})
            self.status.configure(text=tr('Zapisano ikonę w pamięci. Możesz cofnąć zmianę lub zapisać KMZ.'))
        except Exception as error:messagebox.showerror('Nie udało się zapisać ikony',str(error),parent=self)
        finally:
            self.busy=False
            if self.map:self.update_count()

    def edit_icon(self,index=None):
        if self.busy or not self.map:return
        ids=self.operation_ids()
        if index is None:index=next(iter(ids)) if len(ids)==1 else None
        row=next((r for r in self.map.rows if r['id']==index and r.get('kind')=='point'),None)
        if row:self.icon_dialog(*row['point'][:2],index=index)

    def drop_icon(self,index,lon,lat):
        if self.busy or not self.map:return
        if self.map.marks[index].get('id','').startswith('kmz-direction-'):
            recalculate_direction_drop(self,index,lon,lat)
            return
        try:
            moved=self.map.move_point(index,lon,lat)
            if moved:
                self.checked.clear();self.refresh();self.map_toggle(index)
                self.status.configure(text=tr('Przesunięto ikonę. Możesz cofnąć zmianę.'))
        except Exception as error:messagebox.showerror('Nie udało się przesunąć ikony',str(error),parent=self)

    def move_icon(self,index=None):
        if self.busy or not self.map:return
        ids=self.operation_ids()
        if index is None:index=next(iter(ids)) if len(ids)==1 else None
        row=next((r for r in self.map.rows if r['id']==index and r.get('kind')=='point'),None)
        if row is None:return
        model=self.map;source_root=model.root
        self.busy=True
        def place(lon,lat):
            try:
                if self.map is not model or model.root is not source_root:raise ValueError('Mapa zmieniła się. Wybierz ikonę ponownie.')
                moved=model.set_point(row['name'],lon,lat,target_layer=row['layer'],href=row['icon_style']['href'],index=index)
                self.map_view.point_action=None;self.busy=False;self.checked.clear();self.refresh();self.map_toggle(moved)
                self.status.configure(text=tr('Przeniesiono ikonę. Możesz cofnąć zmianę.'))
            except Exception as error:
                self.escape_action();messagebox.showerror('Nie udało się przenieść ikony',str(error),parent=self)
        self.map_view.point_action=place
        self.map_view.canvas.configure(cursor='crosshair')
        self.status.configure(text=tr('Kliknij nowe położenie ikony na mapie. Esc anuluje.'))
        self.update_count()

    def migrate_warnings(self):
        if self.busy or self.map is None:return
        moved,remaining=self.map.split_legacy_warnings()
        self.checked.clear();self.layer.current(0);self.query.set('');self.refresh()
        self.status.configure(text=f'Przeniesiono {moved} obiektów. W dawnych Ostrzeżeniach pozostaje {remaining} do ręcznego przypisania. Możesz cofnąć zmianę.')

    def search_all_layers(self,event=None):
        if self.map is None:
            self.status.configure(text=tr('Otwórz mapę lub zaimportuj trasy, aby rozpocząć wyszukiwanie.'))
            return 'break'
        if self.busy:
            self.status.configure(text=tr('Zakończ bieżącą edycję, aby wyszukać inną trasę.'))
            return 'break'
        result=RouteSearchDialog(self,self.map,self.query.get()).result
        if result is not None:
            self.layer.current(0)
            self.query.set('')
            self.refresh()
            self.map_toggle(result)
            self.map_view.fit({result})
        return 'break'

    def begin_group_parts(self):
        if self.busy or self.map is None or len(self.operation_ids())!=1:return
        index=next(iter(self.operation_ids()))
        row=next((r for r in self.map.rows if r['id']==index),None)
        if not row or not row['groupable'] or not row['multipart']:return
        parts=list(self.map.marks[index].iter(K+'LineString'))
        if any(is_arrow(p) for p in parts):
            messagebox.showinfo(tr('Starsze strzałki'),tr('Najpierw usuń strzałki zapisane wewnątrz grupy.'),parent=self)
            return
        self.group_picker.start(self.map,index,list(range(len(parts))),lambda part:self.start_existing_route(index,part))

    def begin_route_plan(self,edit=False):
        if self.busy:
            return
        planner=self.route_planner
        model=self.map or MapFile.empty()
        if self.map is None:profiles.attach(self,model)
        index=None
        part_index=0
        if edit:
            if len(self.operation_ids())!=1:
                messagebox.showinfo(tr('Wybierz trasę'),tr('Zaznacz dokładnie jedną trasę w tabeli lub na mapie.'),parent=self)
                return
            index=next(iter(self.operation_ids()))
            mark=model.marks[index]
            parts=list(mark.iter(K+'LineString'))
            if any(is_arrow(p) for p in parts):
                messagebox.showinfo(tr('Trasa ze strzałkami'),tr('Przed edycją punktów usuń strzałki przyciskiem „Usuń strzałki”. Po edycji możesz dodać je ponownie.'),parent=self)
                return
            available=[i for i,flag in enumerate(model.modes[mark]) if flag]
            if not available:
                text=(tr('Najpierw określ rodzaj obiektu przyciskiem „To grupa linii ciągłych”, jeśli to grupa osobnych tras. Nie zmieni to ich geometrii.')
                      if any(flag is None for flag in model.modes[mark]) else
                      tr('Najpierw użyj „Zmień na ciągłe”. Edycja punktów wymaga ciągłej części trasy.'))
                messagebox.showinfo(tr('Rodzaj trasy'),text,parent=self)
                return
            if len(available)>1:
                self.group_picker.start(model,index,available,lambda part:self.start_existing_route(index,part))
                return
            else:
                self.start_existing_route(index,available[0])
                return
        else:
            choice=planner.layer.current()
            if choice<=0 and not planner.uses_kmz:
                messagebox.showinfo(tr('Wybierz warstwę'),tr('W sekcji rysowania wybierz warstwę docelową lub „+ Nowa warstwa”.'),parent=self)
                return
            is_new=choice==len(planner.layer['values'])-1
            target=None if is_new or choice<=0 else choice-1
            new_layer=tr('Odcinki rysowane ręcznie') if choice<=0 else ''
            if is_new:
                new_layer=GroupNameDialog(self,'NIEBIESKA — asfalt',title=tr('Nowa warstwa'),prompt=tr('Nazwa nowej warstwy:')).result
                if not new_layer or not new_layer.strip():
                    return
            kml_color,width=model.import_style(target,new_layer)
            color='#'+kml_color[6:8]+kml_color[4:6]+kml_color[2:4]
            name=planner.name.get().strip() or tr('Nowa trasa')
        planner.set_route_name(name,preserve_preset=True)
        planner.start(model,target,new_layer,index,part_index,color,width)
        self.status.configure(text=tr('Szkic trasy: klikaj i przesuwaj punkty. Zatwierdź trasę lub anuluj szkic w panelu na mapie po lewej.'))

    def start_existing_route(self,index,part_index):
        if self.busy or self.map is None:return
        model=self.map;mark=model.marks[index]
        target=next(row['layer'] for row in model.rows if row['id']==index)
        color,width=line_style(model,mark)
        planner=self.route_planner
        planner.set_route_name(mark.findtext(K+'name','Trasa'))
        planner.start(model,target,'',index,part_index,color,width)
        self.status.configure(text=both(f'Edytujesz część {part_index+1}. Zatwierdź trasę lub anuluj szkic w panelu na mapie po lewej.',f'Editing part {part_index+1}. Apply or cancel the sketch in the left panel.'))

    def finish_route_plan(self):
        from kmz_routing import REVIEW_LAYER, split_by_appearance, split_route
        from route_tools import route_record, make_line

        planner=self.route_planner
        if not planner.active or planner.moving is not None or planner.routing_requested:
            return
        points=planner.points
        if not points:
            return
        points=planner.insert_self_junctions(points)
        name=planner.name.get().strip()
        if not name:
            messagebox.showerror(tr('Nazwa trasy'),tr('Podaj nazwę trasy.'),parent=self)
            return
        try:
            if planner.model.root is not planner.source_root:
                raise ValueError('Mapa zmieniła się podczas edycji. Anuluj szkic i rozpocznij ponownie.')
            sections,gaps=split_route(points)
            if planner.edit_index is None:
                styled=list(split_by_appearance(sections))
                if gaps or any(appearance is not None for appearance,_ in styled):
                    self.finish_colored_route(planner,name,styled,gaps)
                    return
            if planner.edit_index is not None and points==planner.initial_points and not planner.connections() and name==planner.initial_name and not planner.applies_name_preset:
                planner.stop()
                self.status.configure(text=tr('Zakończono edycję punktów bez zmian.'))
                return
            # Prepare geometry, name, layer and preset on an isolated model;
            # one final commit makes the entire result a single undoable edit.
            working=copy.copy(planner.model)
            working.undo_stack=[];working.redo_stack=[]
            working.dash_sources=dict(planner.model.dash_sources)
            working.zigzag_sources=dict(planner.model.zigzag_sources)
            index=planner.edit_index
            if index is None and sections:
                record=route_record(name,'',[make_line(section) for section in sections],(True,)*len(sections))
                imported,destination=working.import_records([record],planner.target,planner.new_layer,planner.connections())
                index=next(iter(imported))
            elif index is not None and sections:
                if points==planner.initial_points and not planner.connections():
                    working.rename_line(index,name)
                else:
                    working.replace_route_part(index,planner.part_index,sections[0],name,planner.connections(),
                                               additional_sections=sections[1:])
            if sections and planner.applies_name_preset:
                profiles.preset(working,index,name,planner.name_actions.get(name))
                index=working.last_renamed_index
            if gaps:
                review_ids,gap_count=working.add_route_review_gaps(name,gaps)
                index=min(review_ids)
            if working.digest()!=planner.model.digest():
                planner.model.dash_sources=working.dash_sources
                planner.model.zigzag_sources=working.zigzag_sources
                planner.model.commit(working.root,working.modes)
            self.map=planner.model
            self.checked.clear()
            is_new_route=planner.edit_index is None
            planner.stop()
            if is_new_route:
                self.layer.current(0)
                self.query.set('')
            self.refresh()
            if index in self.visible_ids:self.table.see(str(index))
            summary=(f'Dodano {gap_count} połączeń do warstwy „{REVIEW_LAYER}”. ' if gaps else 'Zatwierdzono trasę. ')
            self.status.configure(text=summary+'Zmiana jest w pamięci — możesz ją cofnąć lub zapisać KMZ.')
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zatwierdzić trasy'),str(error),parent=self)

    def finish_colored_route(self,planner,name,styled,gaps):
        from kmz_routing import REVIEW_LAYER
        from route_tools import route_record, make_line

        path,_=self.available_document_path('Trasa z KMZ' if planner is not None else name)
        result=self.map_class.empty(path)
        result.new_document=True
        result.profile_name=self.map.profile_name
        profiles.attach(self,result)
        initial=(result.root,result.modes)
        by_appearance=collections.defaultdict(list)
        for appearance,section in styled:
            by_appearance[appearance].append(make_line(section))
        manual=by_appearance.pop(None,[])
        if manual:
            layer=planner.new_layer if planner.target is None else planner.model.layer_names[planner.target]
            color,_=planner.model.import_style(planner.target,planner.new_layer)
            target=result.layer_names.index(layer) if layer in result.layer_names else None
            record=route_record(name,'',manual,(True,)*len(manual))
            imported,_=result.import_records([record],target,layer,line_color=color)
            if planner.applies_name_preset:
                profiles.preset(result,min(imported),name,planner.name_actions.get(name))
        for (layer,color),lines in by_appearance.items():
            target=result.layer_names.index(layer) if layer in result.layer_names else None
            record=route_record(name,'',lines,(True,)*len(lines))
            result.import_records([record],target,layer,line_color=color)
        if gaps:
            result.add_route_review_gaps(name,gaps)
        result.undo_stack=[initial]
        if planner is not None:
            planner.stop()
        self.add_document(result)
        info='Trasę z kolorami źródłowymi otwarto w nowej karcie. '
        if gaps:
            info+=f'Brakujące połączenia są w warstwie „{REVIEW_LAYER}”. '
        self.status.configure(text=info+'Użyj „Eksportuj KMZ…”, aby zapisać ją na dysku.')

    def delete_selected(self):
        selected=set(self.checked) if self.checked else self.operation_ids()
        if self.map is None or not selected or self.busy:
            return
        self.busy=True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            count=self.map.delete_lines(selected)
            self.checked.clear()
            self.selected_arrow=None
            self.refresh()
            self.status.configure(text=f'Usunięto {count} obiektów. Możesz cofnąć zmianę. Eksportuj KMZ dopiero po zakończeniu edycji.')
        except Exception as error:
            messagebox.showerror(tr('Nie udało się usunąć tras'),str(error))
        finally:
            self.busy=False
            self.configure(cursor='')

    def delete_shortcut(self,event=None):
        if self.route_planner.active:
            if self.route_planner.moving is None:self.route_planner.delete_point()
            return 'break'
        if self.group_picker.active:
            self.group_picker.delete_part()
            return 'break'
        # Scope this shortcut to the map/table, never editable text fields.
        if not self.busy:
            if self.checked:self.delete_selected()
            elif getattr(self,'selected_arrow',None):self.delete_single_arrow()
            else:self.delete_selected()
        return 'break'

    def select_arrow(self,index,part_index):
        if self.busy or self.map is None:return
        self.map_toggle(index)
        self.selected_arrow=(self.map.root,index,part_index)
        self.update_count()
        self.status.configure(text=tr('Wybrano jeden grot. Backspace usuwa tylko ten grot. Zmianę można cofnąć.'))

    def delete_single_arrow(self,index=None,part_index=None):
        if self.busy or self.map is None:return
        if index is not None:self.select_arrow(index,part_index)
        selected=getattr(self,'selected_arrow',None)
        if selected is None or selected[0] is not self.map.root:return
        self.map.delete_arrow(selected[1],selected[2])
        self.selected_arrow=None;self.preview_row=None;self.active_rows=set();self.checked.clear()
        self.refresh()
        self.status.configure(text=tr('Usunięto jeden grot. Pozostałe groty i trasa są zachowane. Możesz cofnąć zmianę.'))

    def import_file(self):
        if self.busy:
            return
        path=filedialog.askopenfilename(title=tr('Otwórz GPX / KML'),filetypes=[('Trasy GPX i KML','*.gpx *.kml'),('GPX','*.gpx'),('KML','*.kml')])
        if not path:
            return
        self.busy=True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            records,summary=parse_routes(path)
            candidate=self.map if self.map is not None else MapFile.empty(Path(path).with_suffix('.kmz'))
            if self.map is None:profiles.attach(self,candidate)
            self.configure(cursor='')
            dialog=ImportLayerDialog(self,candidate.layer_names,path,summary,
                initial_layer=self.layer.current()-1 if self.map is not None else -1,new_map=self.map is None)
            if dialog.result is None:
                return
            target,new_name=dialog.result
            self.configure(cursor='watch')
            imported,destination=candidate.import_records(records,target,new_name,resources=summary.get('resources'))
            self.map=candidate
            self.checked.clear()
            self.layer.configure(values=[tr('Wszystkie warstwy')]+self.map.layer_names)
            self.layer.current(0)
            self.target.configure(values=[tr('Wybierz warstwę…')]+self.map.layer_names)
            self.target.current(0)
            self.query.set('')
            self.refresh()
            self.active_rows=set(imported)
            self.update_count()
            if imported:
                first=str(min(imported))
                self.table.see(first)
                self.table.focus(first)
            self.map_view.fit(imported)
            self.status.configure(text=f'Dodano {len(imported)} obiektów do warstwy „{self.map.layer_names[destination]}”. Pominięte punkty/obiekty/części: {summary["skipped"]}. Zmiany są w pamięci.')
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zaimportować tras'),str(error))
        finally:
            self.busy=False
            self.configure(cursor='')

    def marking_entries(self):
        return {name: meter_text(value) for group, names in MARKING_FIELDS.items()
                for name, value in zip(names, self.markings[group])}

    def save_markings(self,group):
        try:
            values=marking_values(group,[getattr(self,name).get() for name in MARKING_FIELDS[group]])
            settings=read_markings(self.markings_path)
            settings[group]=values
            self.markings_path.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile('w',dir=self.markings_path.parent,delete=False,encoding='utf8') as f:
                json.dump(settings,f)
            os.replace(f.name,self.markings_path)
        except (ValueError,OSError) as exc:
            messagebox.showerror(tr('Nie zapisano ustawień'),str(exc),parent=self)
            return
        self.markings[group]=values
        label={'stairs':'Schody','arrows':tr('Strzałki zjazdu'),'dash':tr('Linia przerywana'),'width':tr('Grubość linii')}[group]
        unit='px' if group=='width' else 'm'
        detail=' i '.join(f'{meter_text(value)} {unit}' for value in values)
        self.status.configure(text=f'{label} — zapisano jako domyślne {detail}.')

    def arrow_variant_changed(self,event=None):
        self.arrow_size.delete(0,'end')
        self.arrow_size.insert(0,meter_text(self.markings['arrows'][1]))

    def apply_arrow_edit(self,remove=False):
        if self.map is None or not self.operation_ids() or self.busy:
            return
        try:
            spacing=float(self.arrow_spacing.get().replace(',','.')) if not remove else 30
            size=float(self.arrow_size.get().replace(',','.')) if not remove else 30
        except ValueError:
            messagebox.showerror(tr('Nieprawidłowe ustawienia'),tr('Odstęp i wielkość grotu muszą być liczbami w metrach.'))
            return
        self.busy=True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            variant=self.arrow_variant.current()+1
            count=self.map.apply_arrows(self.operation_ids(),spacing,size,self.arrow_reverse.get(),remove,variant)
            self.checked.clear()
            self.layer.current(0)
            self.query.set('')
            self.refresh()
            text='Usunięto strzałki. Zmiana jest w pamięci.' if remove else f'Dodano {count} oznaczeń do warstwy Strome zjazdy — wariant {variant}.'
            report=getattr(self.map,'arrow_size_report',None)
            if report:
                minimum,maximum,requested=report
                if minimum<requested-.05:
                    text+=f' Groty: {minimum:.1f}–{maximum:.1f} m; część dopasowano do zakrętów, długości trasy lub sąsiednich linii.'
                else:text+=f' Wielkość grotów: {requested:g} m.'
            self.status.configure(text=text)
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zmienić strzałek'),str(error))
        finally:
            self.busy=False
            self.configure(cursor='')

    def sync_layer_choices(self):
        layers=[tr('Wszystkie warstwy')]+self.map.layer_names
        if tuple(self.layer['values'])!=tuple(layers):
            old=self.layer.get()
            self.layer.configure(values=layers)
            self.layer.current(layers.index(old) if old in layers else 0)
        targets=[tr('Wybierz warstwę…')]+self.map.layer_names
        if tuple(self.target['values'])!=tuple(targets):
            old=self.target.get()
            self.target.configure(values=targets)
            self.target.current(targets.index(old) if old in targets else 0)

    def apply_width(self):
        if not self.map or self.busy:
            return
        try:
            value=float(self.width_entry.get().replace(',','.'))
        except ValueError:
            messagebox.showerror(tr('Nieprawidłowa grubość'),tr('Podaj liczbę większą od 0 i nie większą niż 100 px.'))
            return
        self.busy=True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            count=self.map.standardize_width(value)
            self.checked.clear()
            self.refresh()
            self.status.configure(text=f'Ustawiono {value:g} px dla {count} obiektów liniowych w całej mapie. Zmiana jest w pamięci.')
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zmienić grubości'),str(error))
        finally:
            self.busy=False
            self.configure(cursor='')

    def open_file(self):
        self.open_documents()

    def remember_search(self,value):
        value=value.strip()
        if not value:return
        history=[value]+[item for item in self.recent_searches if item.casefold()!=value.casefold()]
        history=history[:SEARCH_HISTORY_LIMIT]
        if history==self.recent_searches:return
        self.recent_searches=history
        self.search_box.configure(values=history)
        try:
            self.search_history_path.parent.mkdir(parents=True,exist_ok=True)
            self.search_history_path.write_text(json.dumps(history,ensure_ascii=False),encoding='utf-8')
        except OSError:
            pass

    def update_search_hint(self,*args):
        if self.query.get() or self.search_box.instate(['focus']):
            self.search_hint.place_forget()
        else:
            self.search_hint.place(x=9,rely=.5,anchor='w',relwidth=1,width=-36)

    def commit_search(self,event=None):
        self.remember_search(self.query.get())
        if self._query_refresh is not None:self.refresh()
        return 'break'

    def schedule_query_refresh(self,*_args):
        if self._query_refresh is None:
            self._query_refresh = self.after_idle(self.refresh_query)

    def refresh_query(self):
        self._query_refresh = None
        self.refresh()

    def refresh(self):
        if self._query_refresh is not None:
            self.after_cancel(self._query_refresh)
            self._query_refresh = None
        self.preview_row=None
        self.active_rows=set()
        self.close_type_editor()
        if not self.map:
            return
        self.ensure_document_tab()
        self.sync_layer_choices()
        self.table.delete(*self.table.get_children())
        self.visible = []
        self.visible_ids = set()
        query = self.query.get().casefold().strip()
        layer = self.layer.current()-1
        for row in self.map.rows:
            if layer >= 0 and row['layer'] != layer:
                continue
            if query and query not in row['name'].casefold():
                continue
            self.visible.append(row)
            self.visible_ids.add(row['id'])
            distance = '—' if row['length'] is None else f"{row['length']:,.0f} m".replace(',', ' ')
            tags=['alternate'] if len(self.visible)%2==0 else []
            if not row['selectable']:
                tags.append('unsupported')
            self.table.insert('', 'end', iid=str(row['id']), values=(
                '☑' if row['id'] in self.checked else ('☐' if row['selectable'] else '—'),
                row['layer_no'],row['id']+1,row['name'],self.map.layer_names[row['layer']],distance,row['status']),
                tags=tags)
        self.update_count()
        all_parts=self.route_planner.active or self.group_picker.active
        self.map_view.set_data(self.map,self.map.rows if all_parts else self.visible,self.highlighted_rows())

    def operation_ids(self):
        preview=getattr(self,'preview_row',None)
        return {preview} if preview is not None else set(getattr(self,'active_rows',()))

    def highlighted_rows(self):
        if self.group_picker.active:return set()
        return set(self.checked) | self.operation_ids()

    def map_toggle(self, index):
        if self.busy:return
        self.selected_arrow=None
        if index is None:
            if self.map is not None:
                self.clear()
            return
        self.preview_row=index
        self.update_count()
        if self.table.exists(str(index)):
            self.table.see(str(index))
            self.table.focus(str(index))

    def elevation_saved(self,model):
        if self.map is model:self.update_count()
        else:self.update_document_tabs()

    def update_count(self):
        selected=self.operation_ids()
        arrow=getattr(self,'selected_arrow',None)
        if arrow and (arrow[0] is not self.map.root or selected!={arrow[1]}):
            self.selected_arrow=None;arrow=None
        map_arrow=(arrow[1],arrow[2]) if arrow else None
        if self.map_view.selected_arrow!=map_arrow:
            self.map_view.selected_arrow=map_arrow
            self.map_view.schedule()
        highlighted=self.highlighted_rows()
        self.map_view.set_selected(highlighted)
        summary_ids=self.checked or selected
        if self.route_planner.active or self.group_picker.active:summary_ids=set()
        self.map_view.set_selection_distance(self.map,summary_ids)
        table_highlighted=set(highlighted)
        editing_row=None
        if self.route_planner.active:
            editing_row=self.route_planner.edit_index
        elif self.group_picker.active:
            editing_row=self.group_picker.index
        if editing_row is not None:
            table_highlighted.add(editing_row)
        visible_selection = tuple(str(i) for i in sorted(table_highlighted) if self.table.exists(str(i)))
        if visible_selection:
            self.table.selection_set(visible_selection)
            if editing_row is not None and self.table.exists(str(editing_row)):
                self.table.focus(str(editing_row))
        else:
            self.table.selection_remove(*self.table.selection())
            self.table.focus('')
        if not self.route_planner.active and not self.group_picker.active:
            selection=self.map.groupable_ids & (self.checked or selected)
            selected_for_profile={index for index in selection if self.map.rows_by_id[index]['length']}
            if len(selected_for_profile)>1:
                self.map_view.elevation_panel.show_many(self.map,selected_for_profile)
            else:
                self.map_view.show_elevation(self.map,next(iter(selected_for_profile),None))
        dirty = self._cached_dirty = self.map.dirty
        visible_checked = len(self.checked & self.visible_ids)
        hidden = len(self.checked)-visible_checked
        text = both(f'Ptaszki: {len(self.checked)} • Aktywne: {len(selected)}',f'Checked: {len(self.checked)} • Active: {len(selected)}')
        if hidden:
            text += both(f' (poza filtrem: {hidden})',f' (hidden: {hidden})')
        self.count.configure(text=text)
        self.loop_button.configure(state='normal' if self.map.groupable_ids and not self.document_busy() else 'disabled')
        self.continuity_button.configure(state='normal' if self.map.has_review_lines and not self.document_busy() else 'disabled')
        rows=[self.map.rows_by_id.get(index,{}) for index in selected]
        self.dash_button.configure(state='normal' if rows and all(row.get('dashable') for row in rows) else 'disabled')
        self.solid_button.configure(state='normal' if any(self.map.has_dashes(i) for i in selected) else 'disabled')
        self.stair_button.configure(state='normal' if rows and all(row.get('stairs_ready') for row in rows) else 'disabled')
        self.restore_stair_button.configure(state='normal' if rows and all(row.get('stairs_restore') for row in rows) else 'disabled')
        self.sync_style_buttons()
        preview_state='normal' if self.street_drag.current_map() is not None else 'disabled'
        self.street_button.configure(state=preview_state)
        arrow_state='normal' if selected and selected<=self.map.groupable_ids else 'disabled'
        self.arrow_button.configure(state=arrow_state)
        self.remove_arrow_button.configure(state=arrow_state)
        self.save_button.configure(state='normal')
        self.export_gpx_button.configure(state='normal' if self.map.rows else 'disabled')
        self.width_button.configure(state='normal')
        self.update_history_buttons()
        self.filename.configure(text=self.map.path.name+(both(' — niezapisane zmiany',' — unsaved') if dirty else ''))
        self.update_document_tabs()
        can_select_color=(not self.visible_ids.isdisjoint(self.map.groupable_ids)
                          and not self.route_planner.active and not self.group_picker.active)
        self.select_color_button.configure(state='normal' if can_select_color else 'disabled')
        group_selection=self.map.groupable_ids & self.checked
        self.join_button.configure(state='normal' if len(group_selection)>=2 and group_selection==self.checked else 'disabled')
        self.group_button.configure(state='normal' if len(group_selection)>=2 else 'disabled')
        self.route_planner.sync()
        if self.route_planner.active or self.group_picker.active:self.selection_tip.pack_forget()
        elif not self.selection_tip.winfo_manager():self.selection_tip.pack(side='left',padx=10,fill='x',expand=True)
        if self.route_planner.active or self.group_picker.active or self.map_view.point_action:
            for button in (self.dash_button,self.solid_button,self.style_button,self.layer_button,
                           self.arrow_button,self.remove_arrow_button,self.save_button,self.export_gpx_button,self.width_button,
                           self.group_button,self.join_button,
                           self.stair_button,self.restore_stair_button):
                button.configure(state='disabled')
        self.status.configure(text=both(f'Widoczne obiekty: {len(self.visible)}. ',f'Visible objects: {len(self.visible)}. ')+(tr('Masz niezapisane zmiany.') if dirty else tr('Wszystkie zmiany zapisane.')))
        self.schedule_type_cells()

    def toggle(self, iid):
        if self.group_picker.active or not self.map or not self.table.exists(iid):return
        row = self.map.rows_by_id.get(int(iid))
        if row is None or not row['selectable']:
            return
        index = row['id']
        if index in self.checked:
            self.checked.remove(index)
        else:
            self.checked.add(index)
        self.table.set(iid,'check','☑' if index in self.checked else '☐')
        self.update_count()

    def toggle_group_route(self,index):
        if self.busy:return 'break'
        self.toggle(str(index))
        if self.table.exists(str(index)):
            self.table.see(str(index));self.table.focus(str(index))
        return 'break'

    def rename_row(self,event=None,index=None):
        if self.map is None or self.busy:
            return 'break'
        if event is not None and getattr(event,'state',0) & 4:
            return self.click_row(event)
        if index is not None:
            iid=str(index)
        elif event is not None:
            if self.table.identify_column(event.x)=='#7':
                return 'break'
            if self.table.identify_region(event.x,event.y) not in ('cell','tree'):
                return 'break'
            iid = self.table.identify_row(event.y)
        else:
            iid = self.table.focus()
        if not iid or not any(str(row['id'])==iid for row in self.visible):
            return 'break'
        index = int(iid)
        old_name = self.map.marks[index].findtext(K+'name','')
        row=next(row for row in self.map.rows if row['id']==index)
        layer=self.map.layer_names[row['layer']].casefold()
        category=profiles.choices(self.map,self.map.layer_names[row['layer']],row['color'])[0]
        dialog=RouteNameDialog(self,old_name,category)
        name=dialog.result
        if name is None:
            return 'break'
        self.busy = True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            changed = profiles.preset(self.map,index,name,dialog.action)
            index=self.map.last_renamed_index
            iid=str(index)
            self.checked.clear()
            self.refresh()
            if index in self.visible_ids:self.table.see(iid)
            row = next(row for row in self.map.rows if row['id']==index)
            self.map_view.hint.configure(text=row['name']+' • '+self.map.layer_names[row['layer']])
            self.status.configure(text=both('Zmieniono nazwę / oznaczenie trasy. Zmiana jest w pamięci i można ją cofnąć.' if changed else 'Nazwa i oznaczenie pozostają bez zmian.','Name or markings updated.' if changed else 'No changes.'))
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zmienić nazwy'),str(error))
        finally:
            self.busy = False
            self.configure(cursor='')
        return 'break'

    def click_row(self,event):
        self.close_type_editor()
        if self.busy:return 'break'
        if self.table.identify_region(event.x,event.y) in ('cell','tree'):
            iid = self.table.identify_row(event.y)
            self.table.focus(iid)
            self.table.focus_set()
            if iid and getattr(event,'state',0) & 4:
                return self.toggle_group_route(int(iid))
            if self.table.identify_column(event.x)=='#7' and not self.busy and self.map:
                row=next((r for r in self.visible if str(r['id'])==iid),None)
                if row and row['groupable'] and row['multipart']:
                    self.open_type_editor(iid)
                    return 'break'
            if self.table.identify_column(event.x)=='#1':
                self.toggle(iid)
            elif iid and self.map:
                self.selected_arrow=None
                self.preview_row=int(iid)
                self.update_count()
                self.map_view.fit({int(iid)})
            return 'break'

    def close_type_editor(self):
        editor=getattr(self,'type_editor',None)
        self.type_editor=None
        if editor is not None:
            editor.tk.call('ttk::combobox::Unpost',editor)
        self.schedule_type_cells()

    def schedule_type_cells(self):
        if not getattr(self,'_type_cells_pending',None):
            self._type_cells_pending=self.after_idle(self.render_type_cells)

    def render_type_cells(self):
        self._type_cells_pending=None
        if not hasattr(self,'type_cells') or not self.map:return
        visible_ids={self.table.identify_row(y) for y in range(0,self.table.winfo_height(),5)}
        wanted={iid for iid in visible_ids if iid and (row:=self.map.rows_by_id.get(int(iid)))
                and row['groupable'] and row['multipart']}
        for iid in list(self.type_cells):
            if iid not in wanted:
                editor=self.type_cells.pop(iid)
                if self.type_editor is editor:self.type_editor=None
                editor.tk.call('ttk::combobox::Unpost',editor)
                editor.destroy()
        for iid in wanted:
            box=self.table.bbox(iid,'status')
            if not box:continue
            editor=self.type_cells.get(iid)
            if editor is None:
                editor=ttk.Combobox(self.table,state='readonly',takefocus=True,
                    values=[tr('To grupa linii ciągłych'),tr('To linia przerywana')])
                self.type_cells[iid]=editor
                editor.bind('<<ComboboxSelected>>',lambda e,i=int(iid):self.classify_row(i,e.widget.current()==1))
                editor.bind('<MouseWheel>',self.type_cell_wheel)
                editor.bind('<BackSpace>',self.delete_shortcut)
                editor.bind('<Control-Button-1>',lambda e,i=int(iid):self.toggle_group_route(i))
                editor.bind('<Control-Double-Button-1>',lambda e,i=int(iid):self.toggle_group_route(i))
            editor.set(self.table.set(iid,'status'))
            editor.configure(state='disabled' if self.busy else 'readonly')
            if box[0]>=0 and self.table.identify_region(box[0]+1,box[1])=='cell':
                editor.place(x=box[0],y=box[1],width=box[2],height=box[3])
            else:
                editor.place_forget()

    def type_cell_wheel(self,event):
        self.table.yview_scroll(-int(event.delta/120) or (-1 if event.delta>0 else 1),'units')
        return 'break'

    def open_type_editor(self,iid):
        self.close_type_editor()
        self.render_type_cells()
        editor=self.type_cells.get(iid)
        if editor is None:return
        self.type_editor=editor
        editor.bind('<Escape>',lambda e:self.close_type_editor())
        editor.focus_set()
        editor.tk.call('ttk::combobox::Post',editor)

    def classify_row(self,index,dashed):
        if self.busy or not self.map:return
        self.close_type_editor()
        self.preview_row=index
        self.classify_selected(dashed)

    def space_row(self,event):
        self.toggle(self.table.focus())
        return 'break'

    def select_visible(self, for_group=False):
        if self.group_picker.active:return
        self.checked = {r['id'] for r in self.visible if (r['groupable'] and not r['simple'] if for_group else r['simple'])}
        self.refresh()

    def select_all_visible(self):
        if self.map is None or self.document_busy():return
        self.checked={row['id'] for row in self.visible if row['groupable']}
        self.refresh()
        self.table.focus_set()

    def select_by_color(self):
        if self.map is None or self.document_busy():return
        if self._query_refresh is not None:self.refresh()
        groups=color_groups(self.visible)
        if not groups:return
        model,root=self.map,self.map.root
        result=ColorSelection(self,groups).result
        if not result or self.map is not model or model.root is not root or self.document_busy():return
        self.select_map_area(result)
        if self.checked:
            self.table.see(str(min(self.checked)))
            self.table.focus_set()
            count=len(self.checked)
            self.status.configure(text=both(
                f'Zaznaczone odcinki: {count}. Wybierz warstwę docelową i kliknij „Przenieś do warstwy”.',
                f'Lines selected: {count}. Choose a destination and click “Move to layer”.'))

    def select_map_area(self,indices,add=False):
        if self.map is None or self.document_busy():return
        selected=self.visible_ids.intersection(self.map.selectable_ids,indices)
        previous=self.checked
        self.checked=previous | selected if add else selected
        self.selected_arrow=None
        self.preview_row=None
        self.active_rows=set()
        for index in (previous ^ self.checked) & self.visible_ids:
            self.table.set(str(index),'check','☑' if index in self.checked else '☐')
        self.update_count()
        self.status.configure(text=both(f'Zaznaczone obiekty: {len(self.checked)}. Ctrl+C kopiuje zaznaczenie.',f'Checked {len(self.checked)} objects. Press Ctrl+C to copy.'))

    def clear(self):
        if self.group_picker.active:return
        self.selected_arrow=None
        self.preview_row=None
        self.active_rows=set()
        for index in self.checked:
            if self.table.exists(str(index)):
                self.table.set(str(index),'check','☐')
        self.checked.clear()
        self.update_count()

    def layer_move_ids(self):
        # Keep the existing single-preview workflow. A batch has no preview.
        return self.operation_ids() or (self.checked & self.visible_ids)

    def sync_style_buttons(self):
        ready = self.map is not None and not self.document_busy()
        self.style_button.configure(state='normal' if ready and self.operation_ids() and self.custom_color else 'disabled')
        movable=self.layer_move_ids() if ready else set()
        self.layer_button.configure(state='normal' if movable and self.target.current()>0 else 'disabled')

    def pick_color(self):
        current=self.custom_color
        initial='#'+current[6:8]+current[4:6]+current[2:4] if current else None
        choice=ColorDialog(self,self.markings_path.with_name('palette.json'),initial).result
        if choice:
            value=choice[1:].lower()
            self.custom_color='ff'+value[4:6]+value[2:4]+value[0:2]
            self.color_label.configure(text=choice)
            self.sync_style_buttons()

    def reset_color(self):
        self.custom_color = None
        self.color_label.configure(text=tr('Bez własnego koloru'))
        self.sync_style_buttons()

    def apply_stair_edit(self,remove=False):
        if not self.map or not self.operation_ids() or self.busy:
            return
        try:
            spacing=float(self.stair_spacing.get().replace(',','.')) if not remove else 2
            amplitude=float(self.stair_amplitude.get().replace(',','.')) if not remove else 2
            count=self.map.apply_stairs(self.operation_ids(),spacing,amplitude,remove)
            self.checked.clear();self.layer.current(0);self.query.set('');self.refresh()
            self.status.configure(text=f'{"Przywrócono zwykłą linię" if remove else "Oznaczono schody zygzakiem"}: {count}. Zmiany są w pamięci, możesz je cofnąć lub zapisać KMZ.')
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zmienić oznaczenia schodów'),str(error),parent=self)

    def classify_selected(self,dashed=False):
        if not self.map or not self.operation_ids() or self.busy:
            return
        try:
            count=self.map.classify_parts(self.operation_ids(),dashed)
            if count:
                self.checked.clear()
                self.refresh()
                self.status.configure(text=tr('Określono rodzaj obiektu. Geometria pozostała bez zmian. Możesz cofnąć operację lub zapisać KMZ.'))
        except Exception as error:
            messagebox.showerror(tr('Nie udało się określić rodzaju'),str(error),parent=self)

    def make_solid(self):
        if not self.map or not self.operation_ids() or self.busy:
            return
        try:
            ids=[i for i in self.operation_ids() if self.map.has_dashes(i)]
            if any(self.map.solid_parts(self.map.marks[i])[1] for i in ids):
                if not messagebox.askokcancel(tr('Uzupełnienie przerw'),
                    'Część tras pochodzi ze starszego lub zewnętrznego pliku. Brakuje pierwotnej geometrii przerw. '
                    'Kolejne kreski w tych trasach zostaną połączone prostymi odcinkami w kolejności zapisanej w pliku. '
                    'W grupie może to także połączyć oddzielne trasy. Kontynuować?',parent=self):
                    return
            count=self.map.make_continuous(ids)
            if count:
                self.checked.clear()
                self.refresh()
                self.status.configure(text=both(f'Zmieniono na ciągłe: {count}. Zmiany w pamięci — możesz je cofnąć lub zapisać KMZ.',f'Changed to solid: {count}. Undo or export KMZ.'))
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zmienić linii'),str(error),parent=self)

    def apply_edit(self, operation):
        if operation=='layer':
            if self._query_refresh is not None:self.refresh()
            selected=self.layer_move_ids()
        elif operation=='group' and self.map:
            selected=self.checked & self.map.groupable_ids
        else:
            selected=self.operation_ids()
        if not self.map or not selected or self.busy:
            return
        name = ''
        gap = 30
        if operation == 'group':
            if len(selected)<2:
                return
            first = self.map.marks[min(selected)]
            name = GroupNameDialog(self, first.findtext(K+'name','Trasy')).result
            if not name or not name.strip():
                return
        elif operation == 'dash':
            try:
                gap = float(self.gap.get().replace(',','.'))
            except ValueError:
                messagebox.showerror(tr('Nieprawidłowa przerwa'),tr('Podaj długość przerw w metrach.'))
                return
        self.busy = True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            if operation == 'color':
                if self.custom_color is None:return
                edited, parts = self.map.apply(selected, operation='style', custom_color=self.custom_color)
                self.reset_color()
            elif operation == 'layer':
                if self.target.current() < 1:return
                edited, parts = self.map.apply(selected, operation='style', target_layer=self.target.current()-1,
                                               use_layer_color=self.use_layer_color.get())
                self.target.current(0)
            else:
                edited, parts = self.map.apply(selected, gap, operation=operation, group_name=name)
            # A completed operation always clears selection.
            self.checked.clear()
            self.refresh()
            visible_edited=self.visible_ids.intersection(edited)
            if visible_edited:
                self.table.see(str(min(visible_edited)))
            label = {'group':'Utworzono grupę','dash':'Zmieniono na przerywane','color':'Zmieniono kolor','layer':'Przeniesiono do warstwy'}[operation]
            self.status.configure(text=both(label+'. Zmiany są w pamięci — możesz edytować dalej lub zapisać KMZ.','Changes applied. Continue editing or export KMZ.'))
        except Exception as error:
            messagebox.showerror(tr('Nie udało się wykonać zmiany'),str(error))
        finally:
            self.busy = False
            self.configure(cursor='')

    def update_history_buttons(self):
        if self.route_planner.active:
            undo,redo=self.route_planner.undo,self.route_planner.redo
        elif self.map and not (self.group_picker.active or self.map_view.point_action):
            undo,redo=self.map.undo_stack,self.map.redo_stack
        else:
            undo,redo=(),()
        self.undo_button.configure(state='normal' if undo else 'disabled')
        self.redo_button.configure(state='normal' if redo else 'disabled')

    def history(self, redo=False):
        if self.route_planner.active:
            self.route_planner.history(redo)
            return
        if not self.map or self.busy:
            return
        previous=self.map.profile_name
        changed = self.map.redo() if redo else self.map.undo()
        if changed:
            self.checked.clear()
            self.route_planner.kmz_network=None
            if previous!=self.map.profile_name:
                profiles.attach(self,self.map)
                self.title('KMZ Studio v148  ·  '+tr('Profil')+' — '+self.map.profile_name)
                self.route_planner.sync_name_options(force=True)
                if not getattr(self.map,'new_document',False):
                    self.preferences['maps'][str(self.map.path)]=self.map.profile_name
                    try:profiles.save(self.preferences)
                    except OSError as exc:messagebox.showwarning(tr('Profil'),str(exc),parent=self)
            self.refresh()
            self.status.configure(text=both('Ponowiono zmianę.' if redo else 'Cofnięto zmianę.','Redone.' if redo else 'Undone.'))

    def maybe_save(self,force=False):
        if not self.map or not (force or self.map.dirty):
            return True
        answer = messagebox.askyesnocancel(tr('Niezapisane zmiany'),both(f'Zapisać zmiany w mapie „{self.map.path.name}” przed zamknięciem?',f'Save changes to {self.map.path.name} before closing?'),parent=self)
        if answer is None:
            return False
        if answer:
            return self.save_file()
        return True

    def restart_editor(self):
        import subprocess
        args=[sys.executable]
        if not getattr(sys,'frozen',False):args.append(str(Path(__file__).resolve()))
        # Startup already recognizes duplicate paths and activates an open tab.
        paths=[doc['model'].path for doc in self.documents.values()
               if not getattr(doc['model'],'new_document',False)
               and doc['model'].path.suffix.lower()=='.kmz' and doc['model'].path.is_file()]
        if self.map and self.map.path in paths and self.map.path!=paths[-1]:paths.append(self.map.path)
        frozen=getattr(sys,'frozen',False)
        folder=Path(sys.executable if frozen else __file__).resolve().parent
        env={**os.environ,'PYINSTALLER_RESET_ENVIRONMENT':'1'} if frozen else None
        subprocess.Popen(args+[str(path) for path in paths],cwd=str(folder),env=env,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

    def close_app(self,restart=False):
        if restart and self.document_busy():
            messagebox.showinfo(tr('Ustawienia'),both(
                'Zakończ bieżącą edycję lub operację przed restartem. Zmiana języka została zapisana.',
                'Finish the current edit or operation before restarting. Your language choice has been saved.'),parent=self)
            return
        if self.map_view.point_action:self.escape_action()
        if self.group_picker.active:
            self.group_picker.cancel()
        if self.route_planner.active and not self.route_planner.cancel():
            return
        original=self.active_document
        self.capture_document_state()
        for key in list(self.documents):
            if not self.activate_document(key):return
            # A new map made from a template can have layers and no undo history.
            unsaved_template=(restart and getattr(self.map,'new_document',False) and
                               (len(self.map.layer_names)>1 or bool(self.map.marks)))
            if not self.maybe_save(unsaved_template):
                if original in self.documents:self.activate_document(original)
                return
        from preferences import remember
        if restart and original in self.documents:self.activate_document(original)
        remember(self)
        if restart:
            try:self.restart_editor()
            except OSError as exc:
                messagebox.showerror(both('Nie udało się uruchomić ponownie','Restart failed'),
                                     str(exc),parent=self)
                return
        self.destroy()

    def save_gpx(self):
        if not self.map or self.document_busy():
            return False
        path=filedialog.asksaveasfilename(parent=self,title=tr('Eksportuj aktywną mapę do GPX'),defaultextension='.gpx',
            initialdir=str(self.map.path.parent),initialfile=self.map.path.with_suffix('.gpx').name,
            filetypes=[('Ślad GPX','*.gpx')],confirmoverwrite=True)
        if not path:
            return False
        try:
            tracks,waypoints=export_gpx(self.map,path)
        except (OSError,ValueError,ET.ParseError) as error:
            messagebox.showerror(tr('Nie udało się wyeksportować GPX'),str(error),parent=self)
            return False
        self.status.configure(text=both(f'Zapisano GPX „{Path(path).name}”. Ślady: {tracks} • Punkty: {waypoints}.',f'Saved {Path(path).name}. Tracks: {tracks} • Points: {waypoints}.'))
        return True

    def save_file(self):
        if not self.map or self.busy:
            return False
        path = filedialog.asksaveasfilename(parent=self,title=tr('Eksportuj KMZ — wybierz istniejący plik, aby go nadpisać'),defaultextension='.kmz',
            initialdir=str(self.map.path.parent),initialfile=self.map.path.name,filetypes=[('Mapa KMZ','*.kmz')],confirmoverwrite=True)
        if not path:
            return False
        if Path(path).resolve() in {doc['model'].path for doc in self.documents.values()
                                  if doc['model'] is not self.map}:
            messagebox.showerror(tr('Plik otwarty w innej karcie'),tr('Ten plik jest otwarty w innej karcie. Zapisz zmiany w tamtej karcie albo wybierz inną nazwę.'),parent=self)
            return False
        self.busy = True
        self.configure(cursor='watch')
        self.update_idletasks()
        try:
            self.map.export(path)
            self.preferences['maps'][str(self.map.path)]=self.map.profile_name
            try:profiles.save(self.preferences)
            except OSError:pass
            self.checked.clear()
            self.layer.current(0)
            self.refresh()
            self.status.configure(text=both('Zapisano wszystkie zmiany: '+Path(path).name+'. Możesz kontynuować edycję.','Saved '+Path(path).name+'. You can continue editing.'))
            return True
        except Exception as error:
            messagebox.showerror(tr('Nie udało się zapisać KMZ'),str(error))
            return False
        finally:
            self.busy = False
            self.configure(cursor='')


if __name__ == '__main__':
    if sys.argv[1:]==['--register-kmz'] and getattr(sys,'frozen',False):
        import register_kmz
        try:register_kmz.register(folder=Path(sys.executable).parent)
        except (OSError,ValueError) as exc:
            messagebox.showerror('KMZ Studio',str(exc))
            sys.exit(1)
        messagebox.showinfo('KMZ Studio',both('Wybierz KMZ Studio w menu „Otwórz za pomocą” pliku KMZ.',
                                             'Choose KMZ Studio from Open with on a KMZ file.'))
        sys.exit(0)
    application=App()
    if len(sys.argv)>1:
        application.after_idle(lambda:application.open_startup_paths(sys.argv[1:]))
    application.mainloop()
