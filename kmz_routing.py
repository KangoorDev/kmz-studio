from studio_text import tr, both
"""Route over the current map and flag unmapped links separately."""
from collections import defaultdict
from colorsys import rgb_to_hsv
from heapq import heappop, heappush

from name_presets import layer_name_category
from route_tools import meters
from track_match import Projection, ReferenceIndex, check_cancel, reference_paths


KMZ_PROFILE = 'kmz'
REVIEW_LAYER = 'DO WERYFIKACJI — routing KMZ'
REVIEW_COLOR = 'ff007fff'
REVIEW_PREVIEW = '#ff7f00'
JOIN_DISTANCE = .5
SNAP_DISTANCE = 35
GAP_LIMIT = 50
COLORS = ('Niebieski', 'Zielony', 'Fioletowy', 'Czerwony', 'Czarny')


def color_rank(color, layer):
    category = layer_name_category('', color)
    if category in COLORS:
        return COLORS.index(category)
    if color and len(color.strip()) == 8:
        color = color.strip()
        try:
            red, green, blue = (int(color[i:i+2], 16)/255 for i in (6, 4, 2))
        except ValueError:
            pass
        else:
            hue, saturation, brightness = rgb_to_hsv(red, green, blue)
            if brightness < .26:
                return 4
            if saturation >= .35:
                for rank, (low, high) in enumerate(((172, 265), (72, 172), (265, 333), (333, 380))):
                    if low <= hue*360 < high or rank == 3 and hue*360 < 20:
                        return rank
    category = layer_name_category(layer)
    if 'czarn' in layer.casefold():
        return 4
    return COLORS.index(category) if category in COLORS else None


class GapEnd(tuple):
    """A coordinate reached by a link that needs verification."""


class KmzEnd(tuple):
    """A coordinate with the source layer and color of its incoming edge."""

    def __new__(cls, point, appearance):
        coord = super().__new__(cls, point)
        coord.appearance = appearance
        return coord


def edge_appearance(point):
    return getattr(point, 'appearance', None)


def move_coordinate(point, position):
    if isinstance(point, KmzEnd):
        return KmzEnd(position, point.appearance)
    if isinstance(point, GapEnd):
        return GapEnd(position)
    return position


def split_route(points):
    sections, gaps = [], []
    section = [points[0]]
    for previous, point in zip(points, points[1:]):
        if isinstance(point, GapEnd):
            if len(section) > 1:
                sections.append(section)
            gaps.append((previous, point))
            section = []
        section.append(point)
    if len(section) > 1:
        sections.append(section)
    return sections, gaps


def split_by_appearance(sections):
    for section in sections:
        run = [section[0]]
        appearance = edge_appearance(section[1])
        for previous, point in zip(section, section[1:]):
            follows = edge_appearance(point)
            if follows != appearance:
                yield appearance, run
                run = [previous]
                appearance = follows
            run.append(point)
        yield appearance, run


class Weight(tuple):
    """Cost used by routing and the independent cycle generator."""
    def __new__(cls, costs, rank, blocked=False):
        result=super().__new__(cls,costs)
        result.priority=float('inf') if blocked else rank
        result.blocked=blocked
        return result

def slope_direction(model,mark,path):
    from track_match import points
    from route_tools import K
    warning=model.styles.get(model.arrow_warning_id(mark))
    if warning is None:return 0
    for line in warning.iter(K+'LineString'):
        pts=points(line)
        if len(pts)!=3:continue
        a,tip,b=pts
        base=tuple((x+y)/2 for x,y in zip(a,b))
        i=min(range(len(path.points)-1),key=lambda j:meters(tip,path.points[j])+meters(tip,path.points[j+1]))
        start,end=path.points[i:i+2]
        return 1 if sum((tip[k]-base[k])*(end[k]-start[k]) for k in (0,1))>=0 else -1
    return 0

def add_edge(graph, a, b, rank, appearance=None, *, gap=False,block=0):
    if a == b:
        return
    length = meters(a, b)
    if length == 0:
        return
    cost=(length if gap else 0., length*(1+rank*rank),0.,0.,0.,length)
    graph[a].append((b, Weight(cost,rank,block==1), gap, appearance))
    graph[b].append((a, Weight(cost,rank,block==-1), gap, appearance))


class KmzNetwork:
    def __init__(self, model, origin, cancel, excluded=None, *, include_other_colors=False):
        self.projection = Projection(origin)
        from studio_profiles import lookup
        prefs=getattr(model,'profile',{})
        self.allow_gaps=prefs.get('gaps',True)
        self.paths, self.ranks, self.appearances = [], [], []
        self.blocks=[]
        self.blocked_ends=set()
        for path in reference_paths(model, self.projection, cancel, excluded=excluded, join_legacy_dashes=False):
            row = model.rows_by_id[path.mark]
            layer = model.layer_names[row['layer']]
            color = (row['color'] or '').strip()
            _,rule=lookup(prefs,layer,color)
            stairs=path.kind=='stairs' or 'schod' in layer.casefold()
            if 'do weryfikacji' in layer.casefold():continue
            if (stairs and prefs.get('stairs',True)) or rule.get('exclude'):
                self.blocked_ends.update(tuple(round(x,7) for x in pt[:2]) for pt in (path.points[0],path.points[-1]))
                continue
            rank=color_rank(color, layer)
            if 'priority' in rule:rank=(100-rule['priority'])/20
            elif prefs and not prefs.get('roller'):rank=2.5
            if rank is None and (include_other_colors or prefs):rank=5
            if rank is not None:
                self.blocks.append(slope_direction(model,model.marks[path.mark],path) if prefs.get('downhill') else 0)
                self.paths.append(path)
                self.ranks.append(rank)
                if len(color)!=8 or any(value not in '0123456789abcdefABCDEF' for value in color):
                    color='ffd18802'
                self.appearances.append((layer, color))
        if not self.paths:
            raise ValueError(tr('W tej mapie KMZ nie ma odcinków w kolorach używanych do trasowania.'))
        self.index = ReferenceIndex(self.paths, (-float('inf'),)*2+(float('inf'),)*2, GAP_LIMIT, cancel)
        self.nodes = {}
        self.cuts = defaultdict(list)
        self.graph = defaultdict(list)
        self._bridge_links = None
        self.ends = []
        for pid, path in enumerate(self.paths):
            check_cancel(cancel)
            for point in path.points:
                self.node(point)
            for idx in (0, len(path.points)-1):
                self.ends.append((pid, path.xy[idx], self.node(path.points[idx])))
        for pid, xy, endpoint in self.ends:
            check_cancel(cancel)
            for distance, key, fraction in self.projections(xy, JOIN_DISTANCE):
                if key[0] == pid:
                    continue
                point = self.node(self.point(key, fraction))
                self.cuts[key].append((fraction, point))
                joined = pid if self.ranks[pid] >= self.ranks[key[0]] else key[0]
                add_edge(self.graph, endpoint, point, self.ranks[joined], self.appearances[joined])
        for pid, path in enumerate(self.paths):
            check_cancel(cancel)
            for segment in range(len(path.points)-1):
                self.link_segment(self.graph, (pid, segment), ())

    def node(self, point):
        key = tuple(round(v, 8) for v in point[:2])
        return self.nodes.setdefault(key, point)

    def point(self, key, fraction):
        pid, segment = key
        a, b = self.paths[pid].points[segment:segment+2]
        point = tuple(x+(y-x)*fraction for x, y in zip(a, b))
        key = tuple(round(v, 8) for v in point[:2])
        return self.nodes.get(key, point)

    def projections(self, xy, radius):
        for pid, segment in self.index.nearby_segments(xy, radius):
            path = self.paths[pid]
            distance, station, _, _ = path.project(xy, [segment])
            if distance <= radius:
                start, end = path.cum[segment:segment+2]
                fraction = max(0., min(1., (station-start)/(end-start)))
                yield distance, (pid, segment), fraction

    def link_segment(self, graph, key, extra):
        pid, segment = key
        points = self.paths[pid].points
        first, last = self.node(points[segment]), self.node(points[segment+1])
        ordered = sorted([(0., first), (1., last), *self.cuts.get(key, ()), *extra])
        for (_, a), (_, b) in zip(ordered, ordered[1:]):
            add_edge(graph, a, b, self.ranks[pid], self.appearances[pid],block=self.blocks[pid])

    def nearest(self, point):
        candidates = self.projections(self.projection.xy(point), SNAP_DISTANCE)
        match = min(candidates, key=lambda match: (round(match[0], 3), self.ranks[match[1][0]], match[1]), default=None)
        if match is None:
            raise ValueError(f'Kliknij bliżej odcinka KMZ (do {SNAP_DISTANCE} m).')
        _, key, fraction = match
        return key, fraction, self.point(key, fraction)

    def review_links(self, cancel):
        if self._bridge_links is not None:
            return self._bridge_links
        component = {}
        for root in self.graph:
            if root in component:
                continue
            check_cancel(cancel)
            component[root] = root
            pending = [root]
            while pending:
                node = pending.pop()
                for other, _, _, _ in self.graph[node]:
                    if other not in component:
                        component[other] = root
                        pending.append(other)
        bridges = []
        for _, xy, endpoint in self.ends:
            check_cancel(cancel)
            source = component.get(endpoint)
            if source is None:
                continue
            closest = {}
            for distance, key, fraction in self.projections(xy, GAP_LIMIT):
                pid, segment = key
                target = component.get(self.node(self.paths[pid].points[segment]))
                if target is None or target == source or distance <= JOIN_DISTANCE:
                    continue
                candidate = (distance, key, fraction)
                if target not in closest or candidate < closest[target]:
                    closest[target] = candidate
            for _, key, fraction in closest.values():
                bridges.append((endpoint, key, fraction, self.point(key, fraction)))
        self._bridge_links = bridges
        return bridges

    def route(self, start, end, cancel, *, before=None, after=None):
        positions = defaultdict(list)
        endpoints = []
        for point in (start, end):
            key, fraction, node = self.nearest(point)
            positions[key].append((fraction, node))
            endpoints.append(node)
        if meters(*endpoints) < 1:
            raise ValueError('Wskaż dwa różne miejsca na trasach KMZ, oddalone o co najmniej metr.')
        overlay = defaultdict(list)
        for key, values in positions.items():
            self.link_segment(overlay, key, values)
        result = self.search(*endpoints, overlay, cancel)
        if result is None and self.allow_gaps:
            for endpoint, key, fraction, node in self.review_links(cancel):
                if any(tuple(round(x,7) for x in p[:2]) in self.blocked_ends for p in (endpoint,node)):continue
                positions[key].append((fraction, node))
                add_edge(overlay, endpoint, node, 0, gap=True)
            for key, values in positions.items():
                self.link_segment(overlay, key, values)
            result = self.search(*endpoints, overlay, cancel)
            if result is None:
                if not self.allow_gaps or self.blocked_ends or any(self.blocks):raise ValueError(tr('Brak połączenia. Sprawdź wykluczenia i dozwolone kierunki w profilu.'))
            raise ValueError(f'Brak połączenia w KMZ. Najdłuższe dopuszczalne uzupełnienie to {GAP_LIMIT} m. Możesz dorysować brak ręcznie.')
        for endpoint, at_start in ((before, True), (after, False)):
            edge_point = result[0 if at_start else -1]
            if endpoint is None or endpoint == edge_point:
                continue
            length = meters(endpoint, edge_point)
            if length>JOIN_DISTANCE and not self.allow_gaps:raise ValueError(tr('Wyłączono uzupełnianie luk w profilu.'))
            if length > GAP_LIMIT:
                raise ValueError('Sąsiedni fragment leży zbyt daleko od sieci KMZ. Połącz go ręcznie.')
            if at_start:
                if length > JOIN_DISTANCE:
                    result[0] = GapEnd(edge_point)
                elif isinstance(result[1], KmzEnd):
                    result[0] = KmzEnd(edge_point, result[1].appearance)
                result.insert(0, endpoint)
            else:
                result.append(GapEnd(endpoint) if length > JOIN_DISTANCE else
                              KmzEnd(endpoint, edge_point.appearance) if isinstance(edge_point, KmzEnd) else endpoint)
        return result

    def search(self, start, end, overlay, cancel):
        pending = [((0.,)*6, start)]
        best = {start: pending[0][0]}
        previous = {}
        searched = 0
        while pending:
            cost, node = heappop(pending)
            if cost != best[node]:
                continue
            if node == end:
                route = []
                while node != start:
                    parent, gap, appearance = previous[node]
                    route.append(GapEnd(node) if gap else KmzEnd(node, appearance))
                    node = parent
                return [start, *reversed(route)]
            searched += 1
            if searched % 512 == 0:
                check_cancel(cancel)
            for other, step, gap, appearance in (*self.graph.get(node, ()), *overlay.get(node, ())):
                if getattr(step,"blocked",False):continue
                total = tuple(a+b for a, b in zip(cost, step))
                if other not in best or total < best[other]:
                    best[other] = total
                    previous[other] = (node, gap, appearance)
                    heappush(pending, (total, other))
        return None
