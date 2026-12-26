"""Liga as pontas dos tubos onde o desenho mostra uma conexão.

O CAD desenha a conexão como um bloco e para a linha do tubo na borda dele. As pontas,
então, não se tocam. Aqui cada ponta é estendida pelo próprio eixo até encontrar outra
ponta (joelho), o meio de outro tubo (tê) ou uma caixa. Com um bloco de conexão no lugar,
o alcance é maior; sem bloco, só fecha o vão do tamanho da própria conexão.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass

from cbim_sdk import CBIMProject
from cbim_sdk.models import Equipment, Fitting, Pipe, Point3D, SourceRef
from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree

from ..cad.model import CadDocument, CadInsert, recognition_layer
from ..geometry.footprint import BlockFootprints
from .semantics import classify_layer_role, is_box_block

TOUCH_M = .03
REACH_WITH_FITTING_M = .35
REACH_PLAIN_MAX_M = .20
REACH_PLAIN_UNKNOWN_M = .08
MAX_DZ_M = .05
MIN_BOX_SIDE_M = .18
MAX_BOX_SIDE_M = 6.0


@dataclass(frozen=True)
class ConnectionReport:
    joined_ends: int = 0
    tees: int = 0
    box_ends: int = 0
    boxes: int = 0


@dataclass
class _End:
    pipe: Pipe
    last: bool
    point: Point3D
    direction: tuple[float, float]


def _ends(pipe: Pipe) -> list[_End]:
    rows = []
    for last in (False, True):
        point, inner = (pipe.path[-1], pipe.path[-2]) if last else (pipe.path[0], pipe.path[1])
        dx, dy = point.x - inner.x, point.y - inner.y
        length = math.hypot(dx, dy)
        if length > 1e-6:
            rows.append(_End(pipe, last, point, (dx / length, dy / length)))
    return rows


def _meet(end: _End, a, b):
    """Onde o eixo da ponta cruza a reta a-b: (distância à frente, posição em a-b de 0 a 1, x, y)."""
    ux, uy = end.direction
    vx, vy = b[0] - a[0], b[1] - a[1]
    cross = ux * vy - uy * vx
    length = math.hypot(vx, vy)
    # Quase paralelo: o cruzamento fica longe e não representa uma conexão.
    if length < 1e-9 or abs(cross) < math.sin(math.radians(10)) * length:
        return None
    wx, wy = a[0] - end.point.x, a[1] - end.point.y
    ahead = (wx * vy - wy * vx) / cross
    along = (wx * uy - wy * ux) / cross
    return ahead, along, end.point.x + ahead * ux, end.point.y + ahead * uy


class _Nodes:
    """Pontas do mesmo encontro caem no mesmo ponto exato."""

    def __init__(self):
        self.cells: dict[tuple[int, int], tuple[float, float]] = {}

    def snap(self, x: float, y: float) -> tuple[float, float]:
        cx, cy = round(x / TOUCH_M), round(y / TOUCH_M)
        near = [self.cells[c] for c in ((cx + i, cy + j) for i in (-1, 0, 1) for j in (-1, 0, 1)) if c in self.cells]
        best = min(near, key=lambda q: math.dist(q, (x, y)), default=None)
        if best is not None and math.dist(best, (x, y)) <= TOUCH_M:
            return best
        self.cells[(cx, cy)] = (x, y)
        return x, y


class PipeConnector:
    def connect(self, document: CadDocument, project: CBIMProject) -> tuple[CBIMProject, ConnectionReport]:
        p = project.model_copy(deep=True)
        pipes = [e for e in p.elements if isinstance(e, Pipe)]
        if not pipes:
            return p, ConnectionReport()
        footprints = BlockFootprints(document)
        inserts = {e.id: e for e in document.entities if isinstance(e, CadInsert)}
        fittings = []
        for fitting in (e for e in p.elements if isinstance(e, Fitting)):
            source = inserts.get(fitting.source_refs[0].entity_id) if fitting.source_refs else None
            bounds = footprints.of(source) if source else None
            area = box(*bounds) if bounds else Point(fitting.position.x, fitting.position.y)
            fittings.append((fitting, area.buffer(TOUCH_M)))
        by_system = defaultdict(list)
        for pipe in pipes:
            by_system[pipe.system_id].append(pipe)
        joined = tees = 0
        boxed, boxes, box_ends = self._boxes(document, footprints, inserts, pipes)
        for system_id, group in by_system.items():
            own = [(f, area) for f, area in fittings if f.system_id == system_id]
            a, b = self._system(group, own, boxed)
            joined += a
            tees += b
        p.elements.extend(boxes)
        p.metadata['network_joined_end_count'] = joined
        p.metadata['network_drawn_tee_count'] = tees
        p.metadata['network_box_count'] = len(boxes)
        p.metadata['network_box_end_count'] = box_ends
        return CBIMProject.model_validate(p.model_dump(exclude_computed_fields=True)), ConnectionReport(joined, tees, box_ends, len(boxes))

    @staticmethod
    def _boxes(document, footprints, inserts, pipes):
        """Caixa só entra no modelo quando um tubo chega nela."""
        ends = [end for pipe in pipes for end in _ends(pipe)]
        tree = STRtree([Point(e.point.x, e.point.y) for e in ends])
        boxed: set[tuple[str, bool]] = set()
        rows, total = [], 0
        for insert in inserts.values():
            if not is_box_block(insert.block_name) or classify_layer_role(recognition_layer(insert)) in {'annotation', 'architecture', 'context'}:
                continue
            bounds = footprints.of(insert)
            if not bounds:
                continue
            width, depth = bounds[2] - bounds[0], bounds[3] - bounds[1]
            if min(width, depth) < MIN_BOX_SIDE_M or max(width, depth) > MAX_BOX_SIDE_M:
                continue
            reached = [ends[int(i)] for i in tree.query(box(*bounds).buffer(TOUCH_M), predicate='intersects')]
            reached = [e for e in reached if (e.pipe.id, e.last) not in boxed]
            if not reached:
                continue
            boxed.update((e.pipe.id, e.last) for e in reached)
            total += len(reached)
            system_id = Counter(e.pipe.system_id for e in reached).most_common(1)[0][0]
            rows.append(Equipment(
                position=Point3D(x=(bounds[0] + bounds[2]) / 2, y=(bounds[1] + bounds[3]) / 2, z=insert.position.z),
                equipment_type=insert.block_name, system_id=system_id, rotation_deg=insert.rotation_deg, confidence=.9,
                source_refs=[SourceRef(source_id=document.source_id, entity_id=insert.id, layer=insert.layer)],
                properties={'network_box': True, 'connected_pipe_ids': ','.join(sorted({e.pipe.id for e in reached})),
                            'footprint_x_m': round(width, 4), 'footprint_y_m': round(depth, 4)}))
        return boxed, rows, total

    def _system(self, pipes, fittings, boxed):
        ends = [end for pipe in pipes for end in _ends(pipe) if (end.pipe.id, end.last) not in boxed]
        if not ends:
            return 0, 0
        end_tree = STRtree([Point(e.point.x, e.point.y) for e in ends])
        legs = [(pipe, i, (a.x, a.y), (b.x, b.y)) for pipe in pipes for i, (a, b) in enumerate(zip(pipe.path, pipe.path[1:]))]
        leg_tree = STRtree([LineString([a, b]) for _, _, a, b in legs])
        areas = [area for _, area in fittings]
        fitting_tree = STRtree(areas) if areas else None

        def fitting_at(x, y):
            found = fitting_tree.query(Point(x, y), predicate='intersects') if fitting_tree is not None else []
            return min((int(i) for i in found), key=lambda i: areas[i].area, default=None)

        def reach(end, x, y):
            if fitting_at(x, y) is not None:
                return REACH_WITH_FITTING_M
            if end.pipe.diameter is None:
                return REACH_PLAIN_UNKNOWN_M
            return min(REACH_PLAIN_MAX_M, max(REACH_PLAIN_UNKNOWN_M, 1.5 * end.pipe.diameter))

        targets = {}
        for index, end in enumerate(ends):
            x, y, z = end.point.x, end.point.y, end.point.z
            options = []
            around = Point(x, y).buffer(REACH_WITH_FITTING_M)
            for j in end_tree.query(around):
                other = ends[int(j)]
                if other.pipe.id == end.pipe.id or abs(other.point.z - z) > MAX_DZ_M:
                    continue
                distance = math.hypot(other.point.x - x, other.point.y - y)
                if distance <= TOUCH_M:
                    options.append((distance, 0, other.point.x, other.point.y, None))
                    continue
                met = _meet(end, (other.point.x, other.point.y), (other.point.x - other.direction[0], other.point.y - other.direction[1]))
                if met and met[0] >= -TOUCH_M and met[1] <= TOUCH_M and -met[1] <= reach(other, met[2], met[3]) and met[0] <= reach(end, met[2], met[3]):
                    options.append((max(met[0], -met[1]), 0, met[2], met[3], None))
                elif met is None:
                    # Tubos alinhados com uma conexão entre as pontas, como luva ou registro.
                    facing = end.direction[0] * other.direction[0] + end.direction[1] * other.direction[1]
                    mx, my = (x + other.point.x) / 2, (y + other.point.y) / 2
                    if facing < -.99 and distance <= REACH_WITH_FITTING_M and fitting_at(mx, my) is not None:
                        options.append((distance / 2, 0, mx, my, None))
            for j in leg_tree.query(around):
                pipe, leg, a, b = legs[int(j)]
                if pipe.id == end.pipe.id:
                    continue
                length = math.dist(a, b)
                met = _meet(end, a, b)
                if not met or not -TOUCH_M <= met[0]:
                    continue
                margin = TOUCH_M / length
                height = pipe.path[leg].z + (pipe.path[leg + 1].z - pipe.path[leg].z) * min(1, max(0, met[1]))
                if margin < met[1] < 1 - margin and met[0] <= reach(end, met[2], met[3]) and abs(height - z) <= MAX_DZ_M:
                    options.append((abs(met[0]), 1, met[2], met[3], (pipe, leg)))
            if options:
                targets[index] = min(options, key=lambda o: (round(o[0], 3), o[1]))

        joined, tees, cuts = 0, 0, defaultdict(list)
        nodes = _Nodes()
        for index, (_, _, x, y, host) in sorted(targets.items()):
            end = ends[index]
            key = nodes.snap(x, y)
            position = Point3D(x=key[0], y=key[1], z=end.point.z)
            path = list(end.pipe.path)
            path[-1 if end.last else 0] = position
            end.pipe.path = path
            joined += 1
            if host:
                tees += 1
                cuts[host[0].id].append((host[0], host[1], position))
            attached = fitting_at(x, y)
            if attached is not None:
                fitting = fittings[attached][0]
                fitting.position = Point3D(x=key[0], y=key[1], z=fitting.position.z)
                fitting.properties['placed_at_pipe_node'] = True
        for rows in cuts.values():
            self._cut(rows[0][0], [position for _, _, position in rows])
        return joined, tees

    @staticmethod
    def _cut(pipe: Pipe, positions: list[Point3D]):
        """Cria um vértice no tubo principal onde o ramal chega; o comprimento não muda."""
        for position in positions:
            best = None
            for i, (a, b) in enumerate(zip(pipe.path, pipe.path[1:])):
                line = LineString([(a.x, a.y), (b.x, b.y)])
                distance = line.distance(Point(position.x, position.y))
                if best is None or distance < best[0]:
                    best = (distance, i)
            _, i = best
            a, b = pipe.path[i], pipe.path[i + 1]
            if min(math.dist((q.x, q.y), (position.x, position.y)) for q in (a, b)) > 1e-6:
                pipe.path = [*pipe.path[:i + 1], position, *pipe.path[i + 1:]]
