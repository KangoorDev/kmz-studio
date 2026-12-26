"""Export an open KMZ as a GPX 1.1 document."""
import os
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from elevation import build_profile, profile_key, route_parts, terrain_samples
from icons import point_style
from route_tools import K, checked_point


GPX_NAMESPACE = 'http://www.topografix.com/GPX/1/1'


def decimal(value):
    return format(value, '.12f').rstrip('0').rstrip('.') or '0'


def add_point(parent, tag, point, elevation=None):
    lon, lat = map(decimal, point[:2])
    node = ET.SubElement(parent, tag, {'lat': lat, 'lon': '-180' if lon == '180' else lon})
    if elevation is not None:
        ET.SubElement(node, 'ele').text = decimal(elevation)
    return node


def add_name_and_description(node, mark):
    for kml, gpx in (('name', 'name'), ('description', 'desc')):
        text = mark.findtext(K+kml, '').strip()
        if text:
            ET.SubElement(node, gpx).text = text


def track_parts(model, parts):
    profile = build_profile(parts)
    heights = model.elevation_profiles.get(profile_key(parts)) if model.elevation_profiles else None
    if not heights:
        for part in profile['parts']:
            yield [(sample['p'], sample['z']) for sample in part]
        return

    samples = terrain_samples(profile)
    terrain = [{} for part in parts]
    if len(samples) == len(heights):
        for (index, distance, point), height in zip(samples, heights):
            if height is not None:
                terrain[index][round(distance, 6)] = (point, height)
    for part, measured in zip(profile['parts'], terrain):
        # Retain every original vertex, including bends between terrain samples.
        original = []
        for sample in part:
            distance = round(sample['d'], 6)
            extra = measured.pop(distance, None)
            height = sample['z']
            if height is None and extra is not None:
                height = extra[1]
            original.append((distance, sample['p'], height))
        original.extend((distance, point, height) for distance, (point, height) in measured.items())
        original.sort(key=lambda row: row[0])
        yield [(point, height) for _, point, height in original]


def export_gpx(model, output):
    output = Path(output)
    if output.suffix.lower() != '.gpx':
        raise ValueError('Wybierz nazwę pliku z rozszerzeniem .gpx.')
    root = ET.Element('gpx', {'xmlns': GPX_NAMESPACE, 'version': '1.1', 'creator': 'KMZ Studio v148'})
    metadata = ET.SubElement(root, 'metadata')
    ET.SubElement(metadata, 'name').text = model.path.stem
    tracks = []
    waypoint_count = 0
    for index, mark in enumerate(model.marks):
        if mark.get('id', '').startswith('kmz-direction-'):
            continue
        points = list(mark.iter(K+'Point'))
        if points and not point_style(model, mark)['direction_marker']:
            for point in points:
                tokens = point.findtext(K+'coordinates', '').split()
                if len(tokens) != 1:
                    continue
                try:
                    coordinate = checked_point(*tokens[0].split(','))
                except (TypeError, ValueError):
                    continue
                height = coordinate[2] if abs(coordinate[2]) > .01 else None
                waypoint = add_point(root, 'wpt', coordinate, height)
                add_name_and_description(waypoint, mark)
                waypoint_count += 1
        if next(mark.iter(K+'LineString'), None) is None:
            continue
        parts = [part for part in route_parts(model, index, complete_dashes=True)
                 if any(point[:2] != part[0][:2] for point in part[1:])]
        if parts:
            track = ET.Element('trk')
            add_name_and_description(track, mark)
            for part in track_parts(model, parts):
                segment = ET.SubElement(track, 'trkseg')
                for point, height in part:
                    add_point(segment, 'trkpt', point, height)
            tracks.append(track)
    if not tracks and not waypoint_count:
        raise ValueError('Ta mapa nie zawiera śladów ani punktów do eksportu.')
    root.extend(tracks)
    ET.indent(root, space='  ')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=output.parent, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            ET.ElementTree(root).write(stream, encoding='utf-8', xml_declaration=True)
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return len(tracks), waypoint_count
