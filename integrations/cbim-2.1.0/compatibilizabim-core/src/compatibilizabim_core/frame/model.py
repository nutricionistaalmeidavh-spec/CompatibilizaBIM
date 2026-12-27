"""Do IFC ao pórtico: eixos, nós, trechos, painéis de laje e o que precisa de olho humano.

Nada aqui é carga nem apoio decidido. O que o desenho sugere vai como sugestão, e a conta só roda
depois que uma pessoa confere.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
import numpy as np
from pydantic import BaseModel
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

from .section import Section, describe, slice_mesh

TOUCH = .05          # folga entre peças que ainda conta como encostada
SAME_LEVEL = .10     # vigas com topo até 10 cm de diferença ficam no mesmo plano de cálculo
SHORTEST = .05


class FrameInputError(ValueError):
    def __init__(self, message: str, items: list[str] | None = None):
        super().__init__(message)
        self.items = items or []


class Bar(BaseModel):
    id: str
    guid: str
    name: str
    kind: str                     # column | beam
    storey: str = ''
    a: tuple[float, float, float]
    b: tuple[float, float, float]
    section: str
    area: float
    iy: float
    iz: float
    j: float
    height: float
    width: float
    up: tuple[float, float, float]
    material: str = ''
    notices: list[str] = []


class FrameNode(BaseModel):
    id: str
    x: float
    y: float
    z: float


class Member(BaseModel):
    id: str
    bar: str
    i: str
    j: str
    length: float


class Panel(BaseModel):
    id: str
    level: str
    area: float
    slab_cover: float             # parte do painel coberta por laje no IFC
    slab_thickness_m: float | None = None
    outline: list[tuple[float, float]]
    shares: dict[str, float]      # trecho de viga -> área que descarrega nele


class Level(BaseModel):
    id: str
    z: float
    name: str = ''


class Frame(BaseModel):
    bars: dict[str, Bar]
    nodes: dict[str, FrameNode]
    members: dict[str, Member]
    levels: dict[str, Level]
    panels: dict[str, Panel]
    suggested_supports: list[str]
    free_ends: list[str]
    loose_bars: list[str]
    ignored: dict[str, int]
    notices: list[str]


@dataclass
class _Piece:
    guid: str
    name: str
    kind: str
    storey: str
    material: str
    start: np.ndarray
    end: np.ndarray
    section: Section
    top: float
    bottom: float
    footprint: Polygon
    notices: list[str] = field(default_factory=list)


def _axis(vertices, faces, kind: str):
    """Eixo pela posição do centro da seção perto das duas pontas."""
    if kind == 'column':
        rough = np.array([0., 0., 1.])
    else:
        box = MultiPoint(vertices[:, :2]).minimum_rotated_rectangle
        if not isinstance(box, Polygon):
            return None
        p = np.asarray(box.exterior.coords)
        edges = [p[1] - p[0], p[2] - p[1]]
        long = max(edges, key=np.linalg.norm)
        rough = np.array([*long / np.linalg.norm(long), 0.])
        if (rough[0], rough[1]) < (0, 0):
            rough = -rough
    along = vertices @ rough
    low, high = along.min(), along.max()
    if high - low < SHORTEST:
        return None
    centre = vertices.mean(axis=0)
    right, up = _frame(rough)
    found = []
    for part in (.1, .3, .5, .7, .9):
        origin = centre + rough * (low + (high - low) * part - centre @ rough)
        shape = slice_mesh(vertices, faces, origin, rough, right, up)
        if shape is None or shape.is_empty:
            return None
        c = shape.centroid
        found.append((origin + right * c.x + up * c.y, shape.area))
    first, last = found[0][0], found[-1][0]
    direction = (last - first) / np.linalg.norm(last - first)
    if abs(direction @ rough) > .99999:
        direction = rough
    middle = found[2][0]
    reach = lambda value: middle + direction * ((value - middle @ rough) / (direction @ rough))
    areas = [a for _, a in found]
    varies = max(areas) - min(areas) > .03 * max(areas)
    # Uma abertura no meio não pode virar a seção da barra: vale a maior das cinco.
    at = max(range(5), key=lambda i: (round(areas[i], 6), -abs(i - 2)))
    return reach(low), reach(high), direction, found[at][0], varies


def _frame(axis):
    axis = np.asarray(axis, float)
    if abs(axis[2]) > .9:
        right = np.array([1., 0., 0.])
        right -= axis * (right @ axis)
    else:
        right = np.cross(axis, [0., 0., 1.])
    right /= np.linalg.norm(right)
    return right, np.cross(right, axis)


def _pieces(model) -> tuple[list[_Piece], list[tuple[Polygon, float, float]], dict[str, int], list[str]]:
    import ifcopenshell.geom
    import ifcopenshell.util.element as element_util
    settings = ifcopenshell.geom.settings()
    settings.set('use-world-coords', True)
    pieces, slabs, notices = [], [], []
    wanted = [e for t in ('IfcColumn', 'IfcBeam', 'IfcSlab') for e in model.by_type(t)]
    ignored = {t: len(model.by_type(t)) for t in ('IfcMember', 'IfcWall', 'IfcPlate', 'IfcFooting', 'IfcPile', 'IfcStair', 'IfcRamp') if model.by_type(t)}
    failed = []
    for element in wanted:
        kind = 'column' if element.is_a('IfcColumn') else 'beam' if element.is_a('IfcBeam') else 'slab'
        name = element.Name or element.is_a()[3:]
        try:
            shape = ifcopenshell.geom.create_shape(settings, element)
        except RuntimeError:
            failed.append(name)
            continue
        vertices = np.asarray(shape.geometry.verts, float).reshape(-1, 3)
        faces = np.asarray(shape.geometry.faces, int).reshape(-1, 3)
        if not len(faces):
            failed.append(name)
            continue
        if kind == 'slab':
            low, high = vertices[:, 2].min(), vertices[:, 2].max()
            area = unary_union([p for p in (Polygon(vertices[f][:, :2]) for f in faces) if p.area > 1e-8])
            slabs.append((area, float(low), float(high)))
            continue
        axis = _axis(vertices, faces, kind)
        if axis is None:
            failed.append(name)
            continue
        start, end, direction, station, varies = axis
        right, up = _frame(direction)
        cut = slice_mesh(vertices, faces, station, direction, right, up)
        section, _, _ = describe(cut, right, up, column=kind == 'column')
        container = element_util.get_container(element)
        material = element_util.get_material(element, should_skip_usage=True)
        texts = [getattr(m, 'Name', None) for m in ([material] if material else [])]
        if material is not None and not texts[0]:
            parts = getattr(material, 'MaterialProfiles', None) or getattr(material, 'MaterialLayers', None) or getattr(material, 'Materials', None) or ()
            texts = [getattr(getattr(p, 'Material', p), 'Name', '') for p in parts]
        extra = list(section.notices)
        if varies:
            extra.append('a seção muda ao longo da peça: usei a maior')
        pieces.append(_Piece(element.GlobalId, name, kind, getattr(container, 'Name', '') or '', ', '.join(t for t in texts if t),
                             start, end, section, float(vertices[:, 2].max()), float(vertices[:, 2].min()),
                             MultiPoint(vertices[:, :2]).convex_hull, extra))
    if failed:
        notices.append(f'{len(failed)} peça(s) sem geometria que eu consiga medir ficaram de fora: ' + ', '.join(sorted(failed)[:8]))
    return pieces, slabs, ignored, notices


def _cluster(values: list[float], tolerance: float) -> list[list[float]]:
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][0] <= tolerance:
            groups[-1].append(value)
        else:
            groups.append([value])
    return groups


class _Nodes:
    """Pontos do pórtico; dois pontos a menos de 5 cm são o mesmo nó."""

    def __init__(self):
        self.points: list[np.ndarray] = []
        self._cells: dict[tuple, list[int]] = defaultdict(list)

    def at(self, point) -> int:
        point = np.asarray(point, float)
        cell = tuple(int(math.floor(v / TOUCH)) for v in point)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for index in self._cells.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ()):
                        if np.linalg.norm(self.points[index] - point) <= TOUCH:
                            return index
        self.points.append(point)
        self._cells[cell].append(len(self.points) - 1)
        return len(self.points) - 1


def _cross(p, r, q, s):
    """Parâmetros em que p + t·r encontra q + u·s, ou nada se forem paralelas."""
    d = r[0] * s[1] - r[1] * s[0]
    if abs(d) < .17 * np.linalg.norm(r) * np.linalg.norm(s):
        return None
    w = q - p
    return (w[0] * s[1] - w[1] * s[0]) / d, (w[0] * r[1] - w[1] * r[0]) / d


def build_frame(source: str | Path) -> Frame:
    import ifcopenshell
    try:
        model = ifcopenshell.open(str(source))
    except Exception as error:
        raise FrameInputError('Não consegui abrir o arquivo como IFC.') from error
    pieces, slabs, ignored, notices = _pieces(model)
    columns = sorted((p for p in pieces if p.kind == 'column'), key=lambda p: (round(p.bottom, 2), round(p.start[1], 2), round(p.start[0], 2)))
    beams = sorted((p for p in pieces if p.kind == 'beam'), key=lambda p: (round(p.top, 2), round(p.start[1], 2), round(p.start[0], 2)))
    if not columns and not beams:
        raise FrameInputError('O IFC não tem pilares nem vigas (IfcColumn e IfcBeam) com geometria.')
    if not columns:
        raise FrameInputError('O IFC tem vigas, mas nenhum pilar. Sem pilar não há por onde a carga descer.')

    # Planos de cálculo: o topo das vigas.
    flat = [b for b in beams if abs(b.end[2] - b.start[2]) < .02 * np.linalg.norm(b.end - b.start)]
    levels = []
    for group in _cluster([b.top for b in flat], SAME_LEVEL):
        z = max(set(round(v, 3) for v in group), key=[round(v, 3) for v in group].count)
        levels.append(z)
        if group[-1] - group[0] > .011:
            notices.append(f'Vigas com topo entre {group[0]:.2f} m e {group[-1]:.2f} m foram para o mesmo plano, {z:.2f} m.')
    plane = lambda z: min(levels, key=lambda v: abs(v - z)) if levels else z
    for beam in beams:
        if beam in flat:
            beam.start[2] = beam.end[2] = plane(beam.top)

    column_tree = STRtree([c.footprint.buffer(TOUCH) for c in columns])
    touching: dict[int, list[int]] = defaultdict(list)
    for bi, beam in enumerate(beams):
        for ci in column_tree.query(beam.footprint, predicate='intersects'):
            column = columns[ci]
            if column.bottom - .30 <= beam.top and column.top + TOUCH >= beam.bottom:
                touching[bi].append(int(ci))
    depth_at: dict[tuple[int, float], float] = {}
    for bi, found in touching.items():
        beam = beams[bi]
        for ci in found:
            key = (ci, round(max(beam.start[2], beam.end[2]), 3))
            depth_at[key] = max(depth_at.get(key, 0), beam.top - beam.bottom)
    # O pilar costuma parar embaixo da viga e recomeçar em cima da laje: as pontas vão para o plano.
    for ci, column in enumerate(columns):
        low, high = (column.start, column.end) if column.start[2] <= column.end[2] else (column.end, column.start)
        for end in (low, high):
            near = [z for (c, z), depth in depth_at.items() if c == ci and z - depth - SAME_LEVEL <= end[2] <= z + .30]
            if near:
                end[2] = min(near, key=lambda z: abs(z - end[2]))
        column.start, column.end = low, high
    short = [c for c in columns if c.end[2] - c.start[2] < SHORTEST]
    if short:
        notices.append(f'{len(short)} pilar(es) mais baixos que a viga ficaram de fora: ' + ', '.join(c.name for c in short[:8]))

    # Lances do mesmo pilar ficam na mesma prumada.
    order = sorted((i for i, c in enumerate(columns) if c not in short), key=lambda i: columns[i].start[2])
    above: dict[int, int] = {}
    for i in order:
        upper = columns[i]
        for j in column_tree.query(upper.footprint, predicate='intersects'):
            lower = columns[int(j)]
            if int(j) != i and lower not in short and abs(lower.end[2] - upper.start[2]) <= .30 and lower.start[2] < upper.start[2]:
                shift = lower.end[:2] - upper.start[:2]
                move = float(np.linalg.norm(shift))
                if move > .01:
                    upper.notices.append(f'eixo levado {move * 100:.0f} cm até o lance de baixo')
                upper.start[:2] += shift
                upper.end[:2] += shift
                upper.start[2] = lower.end[2]
                above[i] = int(j)
                break

    nodes = _Nodes()
    column_points: dict[int, list[tuple[float, int]]] = {}
    for i in order:
        c = columns[i]
        column_points[i] = [(0., nodes.at(c.start)), (1., nodes.at(c.end))]

    def on_column(ci: int, z: float) -> int | None:
        c = columns[ci]
        if ci not in column_points or not c.start[2] - TOUCH <= z <= c.end[2] + TOUCH:
            return None
        t = min(1., max(0., (z - c.start[2]) / (c.end[2] - c.start[2])))
        node = nodes.at(c.start + (c.end - c.start) * t)
        column_points[ci].append((t, node))
        return node

    beam_points: dict[int, list[tuple[float, int]]] = {i: [] for i in range(len(beams))}
    held: dict[int, set[int]] = {i: set() for i in range(len(beams))}
    for bi, beam in enumerate(beams):
        run = beam.end - beam.start
        length2 = float(run[:2] @ run[:2])
        for ci in touching.get(bi, ()):
            c = columns[ci]
            t = float((c.start[:2] - beam.start[:2]) @ run[:2]) / length2
            z = beam.start[2] + run[2] * min(1., max(0., t))
            node = on_column(ci, z)
            if node is None:
                continue
            reach = (max(c.section.height, c.section.width) / 2 + TOUCH) / math.sqrt(length2)
            away = abs(float(np.cross(np.append(run[:2], 0), np.append(c.start[:2] - beam.start[:2], 0))[2])) / math.sqrt(length2)
            if away > .02:
                beam.notices.append(f'eixo a {away * 100:.0f} cm do eixo do pilar {c.name}: a excentricidade não entra na conta')
            beam_points[bi].append((t, node))
            for side, value in ((0, 0.), (1, 1.)):
                if abs(t - value) <= reach or (t - value) * (1 if side else -1) > 0:
                    held[bi].add(side)

    beam_tree = STRtree([b.footprint.buffer(TOUCH) for b in beams]) if beams else None
    crossings = 0
    for bi, beam in enumerate(beams):
        run = beam.end - beam.start
        for other in beam_tree.query(beam.footprint, predicate='intersects'):
            oi = int(other)
            if oi == bi:
                continue
            mate = beams[oi]
            if min(beam.top, mate.top) < max(beam.bottom, mate.bottom) - TOUCH:
                continue
            hit = _cross(beam.start[:2], run[:2], mate.start[:2], (mate.end - mate.start)[:2])
            if hit is None:
                # Vigas em linha, uma continuando a outra.
                for side, end in ((0, beam.start), (1, beam.end)):
                    for mate_side, mate_end in ((0, mate.start), (1, mate.end)):
                        if side not in held[bi] and mate_side not in held[oi] and np.linalg.norm(end - mate_end) <= 2 * TOUCH:
                            node = nodes.at((end + mate_end) / 2)
                            beam_points[bi].append((float(side), node))
                            beam_points[oi].append((float(mate_side), node))
                            held[bi].add(side)
                            held[oi].add(mate_side)
                continue
            t, u = hit
            slack = (mate.section.width / 2 + TOUCH) / float(np.linalg.norm(run[:2]))
            mate_length = float(np.linalg.norm((mate.end - mate.start)[:2]))
            mate_slack = (beam.section.width / 2 + TOUCH) / mate_length
            if not -slack <= t <= 1 + slack or not -mate_slack <= u <= 1 + mate_slack:
                continue
            place = beam.start + run * t
            # Encontro em cima de um pilar já tem nó.
            if any(np.linalg.norm(nodes.points[n][:2] - place[:2]) <= max(.30, beam.section.width) for _, n in beam_points[bi] if n in {m for _, m in beam_points[oi]}):
                continue
            place[2] = mate.start[2] + (mate.end[2] - mate.start[2]) * min(1., max(0., u))
            node = nodes.at(place)
            beam_points[bi].append((t, node))
            beam_points[oi].append((u, node))
            for index, value, room in ((bi, t, slack), (oi, u, mate_slack)):
                if value <= room:
                    held[index].add(0)
                if value >= 1 - room:
                    held[index].add(1)
            if slack < t < 1 - slack and mate_slack < u < 1 - mate_slack and bi < oi:
                crossings += 1
    if crossings:
        notices.append(f'{crossings} cruzamento(s) de vigas no meio do vão viraram ligação rígida.')

    free: list[int] = []
    for bi, beam in enumerate(beams):
        for side, end in ((0, beam.start), (1, beam.end)):
            if side not in held[bi]:
                node = nodes.at(end)
                beam_points[bi].append((float(side), node))
                free.append(node)

    raw_members: list[tuple[str, int, int]] = []
    bars: dict[str, Bar] = {}

    def add(prefix: str, number: int, piece: _Piece, points: list[tuple[float, int]]):
        ident = f'{prefix}{number}'
        chain = []
        for _, node in sorted(points, key=lambda p: p[0]):
            if node not in chain:
                chain.append(node)
        s = piece.section
        first, last = nodes.points[chain[0]], nodes.points[chain[-1]]
        bars[ident] = Bar(id=ident, guid=piece.guid, name=piece.name, kind=piece.kind, storey=piece.storey, a=tuple(first), b=tuple(last),
                          section=s.label, area=s.area, iy=s.iy, iz=s.iz, j=s.j, height=s.height, width=s.width, up=s.up, material=piece.material,
                          notices=list(dict.fromkeys(piece.notices)))
        raw_members.extend((ident, a, b) for a, b in zip(chain, chain[1:]))

    for number, i in enumerate(order, 1):
        add('P', number, columns[i], column_points[i])
    for number, bi in enumerate(range(len(beams)), 1):
        add('V', number, beams[bi], beam_points[bi])
    # Duas peças no mesmo lugar dariam rigidez dobrada.
    seen: dict[frozenset, str] = {}
    kept = []
    for bar, a, b in raw_members:
        key = frozenset((a, b))
        if key in seen:
            notices.append(f'{bars[bar].name} ({bar}) está no mesmo lugar que {bars[seen[key]].name} ({seen[key]}) e ficou de fora.')
            continue
        seen[key] = bar
        kept.append((bar, a, b))

    used = sorted({n for _, a, b in kept for n in (a, b)}, key=lambda n: tuple(np.round(nodes.points[n][[2, 1, 0]], 3)))
    names = {n: f'N{i}' for i, n in enumerate(used, 1)}
    frame_nodes = {names[n]: FrameNode(id=names[n], **{k: round(float(v), 6) for k, v in zip('xyz', nodes.points[n])}) for n in used}
    members: dict[str, Member] = {}
    count: dict[str, int] = defaultdict(int)
    for bar, a, b in kept:
        count[bar] += 1
        ident = f'{bar}.{count[bar]}'
        members[ident] = Member(id=ident, bar=bar, i=names[a], j=names[b], length=float(np.linalg.norm(nodes.points[a] - nodes.points[b])))
    for bar in [b for b in bars if not count[b]]:
        del bars[bar]

    carried = {columns_node for i in order if i in above for columns_node in [column_points[i][0][1]]}
    beam_nodes = {n for m in members.values() if bars[m.bar].kind == 'beam' for n in (m.i, m.j)}
    supports, born = [], []
    for i in order:
        base = column_points[i][0][1]
        if base in carried or base not in names:
            continue
        (born if names[base] in beam_nodes else supports).append(names[base])
    if born:
        notices.append(f'{len(born)} pilar(es) nascem em viga: ' + ', '.join(sorted(set(born))[:10]))
    supports = sorted(set(supports), key=lambda n: int(n[1:]))

    graph = nx.Graph()
    for m in members.values():
        graph.add_edge(m.i, m.j, bar=m.bar)
    loose = set()
    for group in nx.connected_components(graph):
        if not group & set(supports):
            loose |= {d['bar'] for _, _, d in graph.edges(group, data=True)}

    level_models = {f'L{i}': Level(id=f'L{i}', z=z) for i, z in enumerate(levels, 1)}
    storeys = {s.Name: None for s in model.by_type('IfcBuildingStorey')}
    for level in level_models.values():
        inside = [bars[m.bar].storey for m in members.values() if bars[m.bar].kind == 'beam' and abs(frame_nodes[m.i].z - level.z) < 1e-3]
        inside = [n for n in inside if n in storeys]
        level.name = max(set(inside), key=inside.count) if inside else ''
    panels = _panels(level_models, frame_nodes, members, bars, slabs)
    return Frame(bars=bars, nodes=frame_nodes, members=members, levels=level_models, panels=panels, suggested_supports=supports,
                 free_ends=sorted({names[n] for n in free if n in names}, key=lambda n: int(n[1:])),
                 loose_bars=sorted(loose, key=lambda b: (b[0], int(b[1:]))), ignored=ignored, notices=notices)


def _panels(levels, nodes, members, bars, slabs) -> dict[str, Panel]:
    """Vãos fechados por vigas em cada plano, com a área que descarrega em cada trecho."""
    found: dict[str, Panel] = {}
    for level in levels.values():
        edges = {}
        for m in members.values():
            a, b = nodes[m.i], nodes[m.j]
            if bars[m.bar].kind == 'beam' and abs(a.z - level.z) < 1e-3 and abs(b.z - level.z) < 1e-3:
                edges[m.id] = LineString([(a.x, a.y), (b.x, b.y)])
        if not edges:
            continue
        floor = [(area, high - low) for area, low, high in slabs if low - .30 <= level.z <= high + .30]
        cover = unary_union([a for a, _ in floor]) if floor else Polygon()
        ids, lines = list(edges), list(edges.values())
        tree = STRtree(lines)
        shapes = sorted(polygonize(unary_union(lines)), key=lambda p: (round(p.centroid.y, 2), round(p.centroid.x, 2)))
        for shape in shapes:
            if shape.area < .25:
                continue
            border = [int(i) for i in tree.query(shape.buffer(.01), predicate='intersects')
                      if shape.exterior.buffer(.01).intersection(lines[int(i)]).length > .5 * lines[int(i)].length]
            if not border:
                continue
            shares = _shares(shape, {ids[i]: lines[i] for i in border})
            covered = shape.intersection(cover).area / shape.area if not cover.is_empty else 0.
            thick = [t for a, t in floor if a.intersects(shape.representative_point())]
            ident = f'Q{len(found) + 1}'
            found[ident] = Panel(id=ident, level=level.id, area=shape.area, slab_cover=round(covered, 3), slab_thickness_m=round(min(thick), 3) if thick else None,
                                 outline=[(round(x, 3), round(y, 3)) for x, y in shape.exterior.coords[:-1]], shares=shares)
    return found


def _shares(shape: Polygon, edges: dict[str, LineString], grid: int = 120) -> dict[str, float]:
    """Cada ponto da laje descarrega na viga mais próxima: num retângulo, é a divisão a 45°."""
    import shapely
    from shapely.affinity import rotate
    # Alinha a grade com o painel, para o resultado não depender do giro do prédio.
    side = np.asarray(shape.minimum_rotated_rectangle.exterior.coords)
    turn = -math.degrees(math.atan2(*(side[1] - side[0])[::-1]))
    centre = shape.centroid
    shape, edges = rotate(shape, turn, origin=centre), {k: rotate(v, turn, origin=centre) for k, v in edges.items()}
    x0, y0, x1, y1 = shape.bounds
    xs = x0 + (np.arange(grid) + .5) * (x1 - x0) / grid
    ys = y0 + (np.arange(grid) + .5) * (y1 - y0) / grid
    px, py = (v.ravel() for v in np.meshgrid(xs, ys))
    inside = shapely.contains_xy(shape, px, py)
    p = np.column_stack([px[inside], py[inside]])
    distances = []
    for line in edges.values():
        a, b = np.asarray(line.coords[0]), np.asarray(line.coords[-1])
        t = np.clip(((p - a) @ (b - a)) / ((b - a) @ (b - a)), 0, 1)
        distances.append(np.linalg.norm(p - (a + t[:, None] * (b - a)), axis=1))
    distances = np.array(distances)
    tie = distances <= distances.min(axis=0) + 1e-9
    weight = (tie / tie.sum(axis=0)).sum(axis=1)
    return {k: float(shape.area * w / weight.sum()) for k, w in zip(edges, weight)}
