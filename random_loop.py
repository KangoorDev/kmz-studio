from studio_text import tr, both
"""Random closed rides over the active KMZ's real connections."""
from collections import defaultdict
from math import isfinite
import tkinter as tk
from tkinter import ttk
from random import Random
from time import monotonic
from tkinter import messagebox, simpledialog

from route_tools import meters
from kmz_routing import add_edge, KmzEnd, KmzNetwork, color_rank, split_by_appearance
from track_match import K, check_cancel, points


def snap_start(network, click):
    # Split the actual subsegment between junctions, never bypass existing cuts.
    key, fraction, point = network.nearest(click)
    pid, segment = key
    first, last = network.paths[pid].points[segment:segment+2]
    cuts = sorted([(0., network.node(first)), *network.cuts[key], (1., network.node(last))])
    for (_, a), (end, b) in zip(cuts, cuts[1:]):
        if fraction > end:
            continue
        for node in (a, b):
            if meters(node, point) < .01:
                return node
        graph = network.graph
        for u, v in ((a, b), (b, a)):
            graph[u] = [edge for edge in graph[u] if edge[0] != v]
            add_edge(graph, u, point, network.ranks[pid], network.appearances[pid],block=network.blocks[pid]*(1 if u==a else -1))
        return point
    raise ValueError('Wskaż punkt na linii KMZ.')


def in_view(node, bounds):
    if bounds is None:
        return True
    west, south, east, north = bounds
    x, y = node[:2]
    return south <= y <= north and (west <= x <= east if west <= east else x >= west or x <= east)


def junctions(graph, cancel, bounds=None, start_node=None):
    # Collapse chains between junctions, retaining both directions and styles.
    # Coincident copies of a road must not form a loop on their own.
    roads, ranks = {}, {}
    for node, edges in graph.items():
        check_cancel(cancel)
        if not in_view(node, bounds):
            continue
        roads[node] = {}
        for other, cost, gap, style in edges:
            if gap or not in_view(other, bounds):
                continue
            if style not in ranks:
                rank = color_rank(style[1], style[0])
                ranks[style] = 5 if rank is None else rank
            rank = getattr(cost,'priority',ranks[style])
            if other not in roads[node] or rank < roads[node][other][0]:
                roads[node][other] = rank, cost[-1], style
    result = defaultdict(list)
    seen = set()
    for ring in (False, True):
        for start, links in roads.items():
            if (len(links) == 2 and start != start_node) != ring:
                continue
            check_cancel(cancel)
            for dest in links:
                if (start, dest) in seen:
                    continue
                a, b = start, dest
                length = penalty = backward = 0.
                forward, reverse = [], []
                while True:
                    seen.add((a, b))
                    seen.add((b, a))
                    rank, distance, style = roads[a][b]
                    length += distance
                    penalty += rank * distance
                    backward += roads[b][a][0]*distance
                    forward.append(KmzEnd(b, style))
                    reverse.append(KmzEnd(a, style))
                    if b == start or b == start_node or len(roads[b]) != 2:
                        break
                    x, y = roads[b]
                    a, b = b, x if x != a else y
                key = len(seen)
                result[start]
                if penalty<float('inf'):result[start].append((b, key, length, penalty, forward))
                reverse.reverse()
                result[b]
                if backward<float('inf'):result[b].append((start, key, length, backward, reverse))
    return result


AREA_RADIUS = 10000  # metres between representative loop centres


def loop_center(coords):
    return tuple((min(axis) + max(axis))/2 for axis in zip(*(p[:2] for p in coords)))


def trim_detours(graph, path, cancel=None, fixed=False):
    """Replace local excursions with real KMZ links, including across the seam."""
    from heapq import heappop, heappush

    while True:
        check_cancel(cancel)
        stations = [0.]
        costs = [0.]
        for edge in path:
            stations.append(stations[-1] + edge[2])
            costs.append(costs[-1] + edge[3])
        length = stations[-1]
        limit = min(2200., length * .22)
        indexes = {edge[0]: (i+1) % len(path) for i, edge in enumerate(path)}
        best = None
        for node, i in indexes.items():
            check_cancel(cancel)
            # Do not follow the loop itself. Stop at the first re-entry so
            # that a shortcut cannot pass through another part of the ride.
            blocked = {path[i-1][1], path[i][1]}
            queue = [(0., node, 0., [])]
            seen = {node: 0.}
            while queue:
                dist, here, cost, links = heappop(queue)
                if dist > seen[here]:
                    continue
                if links and here in indexes:
                    j = indexes[here]
                    if 0 < j < i and fixed:
                        continue
                    old = stations[j] - stations[i] + (length if j < i else 0)
                    saving = old - dist
                    if old > limit or saving < 40 or old < dist * 1.65:
                        continue
                    old_cost = costs[j] - costs[i] + (costs[-1] if j < i else 0)
                    if cost > (old_cost / old + .35) * dist:
                        continue
                    if best is None or saving > best[0]:
                        best = saving, i, j, links
                    continue
                for edge in graph[here]:
                    other, key, step, penalty, _ = edge
                    total = dist + step
                    if key in blocked or total > 650 or total >= seen.get(other, float('inf')):
                        continue
                    seen[other] = total
                    heappush(queue, (total, other, cost + penalty, links + [edge]))
        if best is None:
            return path
        _, i, j, links = best
        if j == 0:
            path = path[:i] + links
        elif i < j:
            path = path[:i] + links + path[j:]
        else:
            path = links + path[j:i]


def find_loop(graph, target, cancel, rng, start_node=None, recent=()):
    # Each non-tree edge to a current ancestor closes a simple cycle.
    # Shuffle DFS trees to discover different loops, including parallel paths.
    nodes = list(graph) if start_node is None else [start_node]
    areas = {}
    deadline = monotonic() + 1.8
    best = None
    for attempt in range(160):
        rng.shuffle(nodes)
        visited = set()
        for root in nodes:
            if root in visited:
                continue
            if root not in graph:
                continue
            visited.add(root)
            active = {root: (0, 0.)}
            stack = [(root, None, iter(rng.sample(graph[root], len(graph[root]))))]
            while stack:
                check_cancel(cancel)
                node, incoming, edges = stack[-1]
                edge = next(edges, None)
                if edge is None:
                    del active[node]
                    stack.pop()
                    continue
                other, key, length, _, _ = edge
                if incoming and incoming[1] == key:
                    continue
                _, total = active[node]
                total += length
                if start_node is not None and attempt % 5 and total + meters(other, root) > target*1.15:
                    continue
                if other not in visited:
                    visited.add(other)
                    active[other] = len(stack), total
                    links = graph[other]
                    stack.append((other, edge, iter(rng.sample(links, len(links)))))
                elif other in active and (start_node is None or other == root):
                    index, offset = active[other]
                    distance = total - offset
                    if distance < 1:
                        continue
                    error = abs(distance-target)/target
                    # A longer candidate can become a better fit after cleanup.
                    if best is not None and (distance < target*.90 and error+.10 >= best[0]
                                             or distance > target*1.35 and best[0] < .10):
                        continue
                    path = [item[1] for item in stack[index+1:]] + [edge]
                    path = trim_detours(graph, path, cancel, fixed=start_node is not None)
                    distance = sum(link[2] for link in path)
                    error = abs(distance-target)/target
                    score = error + .10
                    if error <= .10:
                        difficulty = sum(link[3] for link in path)/distance
                        score = max(0., error-.035) + .012*difficulty + rng.random()*.045
                    if error <= .10 or best is None or score < best[0]:
                        candidate = score, distance, path[-1][0], path
                        if best is None or score < best[0]:
                            best = candidate
                        if error <= .10 and start_node is None:
                            center = loop_center([p for edge in path for p in edge[4]])
                            area = next((a for a in areas if meters(center, a) < AREA_RADIUS), center)
                            if area not in areas or score < areas[area][0]:
                                areas[area] = candidate
        if monotonic() >= deadline or (attempt >= 14 and best and best[0] < .05):
            break
    if areas:
        centers = {a: loop_center([p for edge in item[3] for p in edge[4]])
                   for a, item in areas.items()}
        for skip in range(len(recent)+1):
            available = [a for a, center in centers.items()
                         if all(meters(center, prev) >= AREA_RADIUS for prev in recent[skip:])]
            if available:
                best = areas[rng.choice(available)]
                break
    if not best:
        if start_node is not None:
            raise ValueError('Nie znaleziono zamkniętej pętli przez wskazany punkt. Wybierz inny odcinek, np. przy skrzyżowaniu.')
        raise ValueError('Nie znaleziono zamkniętej pętli. Sprawdź połączenia odcinków lub zwiększ widoczny obszar.')
    _, distance, start, path = best
    return [start] + [point for edge in path for point in edge[4]], distance


def generate(model, target, cancel=None, progress=lambda text: None, *, bounds=None, click=None, recent=()):
    progress(tr('Sprawdzam połączenia odcinków w KMZ…'))
    origin = next((p[0] for row in model.rows if row['groupable']
                   for line in model.marks[row['id']].iter(K+'LineString')
                   if (p := points(line))), None)
    if origin is None:
        raise ValueError('W aktywnej karcie brakuje linii do wyznaczenia pętli.')
    network = KmzNetwork(model, origin, cancel, include_other_colors=True)
    start_node = snap_start(network, click) if click is not None else None
    graph = junctions(network.graph, cancel, bounds, start_node)
    del network
    progress('Szukam zamkniętej pętli o podanej długości…')
    return find_loop(graph, target, cancel, Random(), start_node, recent)


TITLE = tr('Generuj losową pętlę')


class LoopDialog(simpledialog.Dialog):
    def body(self, master):
        ttk.Label(master, text=tr('Przybliżona długość pętli (km)')).pack(anchor='w')
        self.distance = ttk.Entry(master)
        self.distance.insert(0, getattr(self.parent, 'loop_km', '20'))
        self.distance.selection_range(0, 'end')
        self.distance.pack(fill='x', pady=(4, 10))
        self.mode = tk.StringVar(self, 'all')
        for mode, name, hint in (
            ('all', tr('Cała mapa'), tr('Losuj w różnych okolicach aktywnego pliku KMZ.')),
            ('view', tr('Widoczny obszar mapy'), tr('Cała pętla musi zmieścić się w obecnym widoku.')),
            ('start', tr('Wskazany punkt startowy'), tr('Po kliknięciu OK wskaż start do 35 m od trasy.'))):
            ttk.Radiobutton(master, text=name, value=mode, variable=self.mode).pack(anchor='w')
            ttk.Label(master, text=hint, foreground='#526879').pack(anchor='w', padx=(22, 8), pady=(0, 9))
        return self.distance

    def destroy(self):
        self.mode = None
        super().destroy()

    def buttonbox(self):
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=10, pady=(0, 10))
        ttk.Button(bar, text=tr('Anuluj'), command=self.cancel).pack(side='right')
        ttk.Button(bar, text='OK', command=self.ok).pack(side='right', padx=6)
        self.bind('<Return>', self.ok)
        self.bind('<Escape>', self.cancel)

    def validate(self):
        try:
            self.target = float(self.distance.get().replace(',', '.')) * 1000
            if isfinite(self.target) and self.target > 0:
                return True
        except ValueError:
            pass
        messagebox.showwarning(TITLE, tr('Podaj liczbę kilometrów większą od zera.'), parent=self)
        return False

    def apply(self):
        self.parent.loop_km = self.distance.get()
        self.result = self.target, self.mode.get()


def random_loop(host):
    if not host.map or host.document_busy():
        return
    settings = LoopDialog(host, TITLE).result
    if not settings:
        return
    target, mode = settings
    view = host.map_view
    if mode == 'start':
        def place(lon, lat):
            view.point_action = None
            view.canvas.configure(cursor='fleur')
            host.busy = False
            host.status.configure(text=tr('Szukam pętli…'))
            run_loop(host, target, click=(lon, lat))
        view.area_mode.set(False)
        view.point_action = place
        host.busy = True
        view.canvas.configure(cursor='crosshair')
        view.canvas.focus_set()
        host.status.configure(text=tr('Kliknij punkt startowy na trasie KMZ lub do 35 m od niej. Esc anuluje wybór.'))
        host.update_count()
        return
    bounds = None
    if mode == 'view':
        west, north = view.lonlat(0, 0)
        east, south = view.lonlat(view.canvas.winfo_width(), view.canvas.winfo_height())
        bounds = west, south, east, north
    run_loop(host, target, bounds=bounds)


def run_loop(host, target, *, bounds=None, click=None):
    from track_match_ui import MatchProgress
    title = TITLE
    whole_map = bounds is None and click is None
    recent = getattr(host.map, 'recent_loop_areas', ()) if whole_map else ()
    model = host.map
    host.busy = True
    try:
        host.update_count()
        progress = MatchProgress(host, model, None, None, None,
                                 job=lambda cancel, update: generate(model, target, cancel, update,
                                     bounds=bounds, click=click, recent=recent))
        progress.title(title)
        progress.info.configure(text=tr('Sprawdzam połączenia odcinków w KMZ…'))
        host.wait_window(progress)
    finally:
        host.busy = False
        host.update_count()
    host.status.configure(text='Generowanie pętli zakończone.' if progress.result else 'Nie utworzono pętli.')
    if progress.error:
        messagebox.showwarning(title, progress.error, parent=host)
        return
    if progress.result is None:
        return
    route, distance = progress.result
    label = f'{distance/1000:.2f} km'.replace('.', ',')
    if abs(distance-target) > .15*target and not messagebox.askyesno(
            title, f'Nie znalazłem pętli w granicach ±15%. Znaleziona pętla ma {label}.\nOtworzyć ją w nowej karcie?', parent=host):
        return
    name = 'Losowa pętla ' + label
    host.finish_colored_route(None, name, split_by_appearance([route]), [])
    if whole_map:
        model.recent_loop_areas = (*recent[-2:], loop_center(route))
    host.map_view.fit_all()
    host.status.configure(text=f'Gotowa pętla ma {label}. Użyj „Eksportuj KMZ…”, aby ją zapisać.')
