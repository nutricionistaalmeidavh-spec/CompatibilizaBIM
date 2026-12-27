"""Junta o tubo que foi partido só no desenho.

Quando dois tubos se cruzam na planta, quem desenha interrompe o que passa por baixo.
Para o CAD são duas linhas; para a obra é um tubo só. Sem juntar, a rede quebra e a
bitola escrita num pedaço não chega ao outro.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree

from ..cad.model import CadDocument, CadInsert, CadLine, CadPoint, recognition_layer
from ..geometry.footprint import BlockFootprints
from ..geometry.normalize import joint_text
from .common import fitting_type_from_label
from .semantics import classify_layer_role, classify_mep_entity, is_box_block
from .text_intelligence import TextEvidenceIndex

MAX_CROSSING_GAP_M = 1.0
# Vão curto e alinhado é traço do desenho mesmo sem nada passando no meio.
MAX_PLAIN_GAP_M = .12
# Registro ou luva desenhado no meio do tubo interrompe a linha só no tamanho dele.
MAX_INLINE_FITTING_GAP_M = .5
MIN_CROSSING_LENGTH_M = .3
MAX_ANGLE_DEG = 1.5
MAX_OFFSET_M = .015
MAX_DZ_M = .02


def _unit(line: CadLine):
    dx, dy = line.end.x - line.start.x, line.end.y - line.start.y
    length = math.hypot(dx, dy)
    return (dx / length, dy / length) if length > 1e-6 else None


def bridge_drawn_gaps(document: CadDocument) -> CadDocument:
    """Une linhas de tubo da mesma camada, alinhadas, separadas por um cruzamento ou por um vão curto."""
    lines = []
    for entity in document.entities:
        if isinstance(entity, CadLine) and _unit(entity):
            semantic = classify_mep_entity(entity)
            if semantic and semantic.target == 'pipe':
                lines.append(entity)
    if len(lines) < 2:
        return document
    # Cada linha tem duas pontas: (índice da linha, ponto, direção para fora).
    ends = []
    for index, line in enumerate(lines):
        ux, uy = _unit(line)
        ends += [(index, line.start, (-ux, -uy)), (index, line.end, (ux, uy))]
    end_tree = STRtree([Point(p.x, p.y) for _, p, _ in ends])
    # O que passa por cima pode ser de outro sistema, ou de uma camada que ainda não tem regra.
    crossing_tree = STRtree([
        LineString([(e.start.x, e.start.y), (e.end.x, e.end.y)]) for e in document.entities
        if isinstance(e, CadLine) and classify_layer_role(recognition_layer(e)) in {'mep', 'unknown'}
        and math.hypot(e.end.x - e.start.x, e.end.y - e.start.y) >= MIN_CROSSING_LENGTH_M])
    footprints = BlockFootprints(document)
    inline, boxes = [], []
    for entity in (e for e in document.entities if isinstance(e, CadInsert)):
        bounds = footprints.of(entity) if is_box_block(entity.block_name) else None
        if bounds:
            boxes.append(box(*bounds))
        elif fitting_type_from_label(f'{entity.layer} {entity.block_name}')[0] in {'coupling', 'other'}:
            inline.append(Point(entity.position.x, entity.position.y))
    inline_tree, box_tree = STRtree(inline), STRtree(boxes)
    cos_limit = math.cos(math.radians(MAX_ANGLE_DEG))

    def candidates(position):
        index, point, (ux, uy) = ends[position]
        for other in end_tree.query(Point(point.x, point.y).buffer(MAX_CROSSING_GAP_M)):
            other_index, q, (vx, vy) = ends[int(other)]
            if other_index == index or lines[other_index].layer != lines[index].layer or abs(q.z - point.z) > MAX_DZ_M:
                continue
            dx, dy = q.x - point.x, q.y - point.y
            along, offset = dx * ux + dy * uy, abs(dx * uy - dy * ux)
            if 0 < along <= MAX_CROSSING_GAP_M and offset <= MAX_OFFSET_M and ux * vx + uy * vy <= -cos_limit:
                yield along, int(other)

    nearest = {}
    for position in range(len(ends)):
        best = min(candidates(position), default=None)
        if best:
            nearest[position] = best

    parent = list(range(len(lines)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    gaps: dict[int, list[float]] = {}
    for position, (gap, other) in nearest.items():
        if position > other or nearest.get(other, (0, -1))[1] != position:
            continue
        a, b = ends[position], ends[other]
        if gap > MAX_PLAIN_GAP_M:
            segment = LineString([(a[1].x, a[1].y), (b[1].x, b[1].y)])
            crossed = len(crossing_tree.query(segment, predicate='crosses')) > 0
            middle = segment.interpolate(.5, normalized=True).buffer(gap / 2 - .01)
            fitted = gap <= MAX_INLINE_FITTING_GAP_M and any(
                segment.distance(inline[int(i)]) <= MAX_OFFSET_M for i in inline_tree.query(middle, predicate='intersects'))
            # Caixa entre dois tubos alinhados é um nó da rede, não um tubo contínuo.
            if len(box_tree.query(segment, predicate='intersects')):
                continue
            if not crossed and not fitted:
                continue
        left, right = find(a[0]), find(b[0])
        if left == right:
            continue
        parent[right] = left
        gaps[left] = gaps.pop(left, []) + gaps.pop(right, []) + [gap]
    if not gaps:
        return document

    groups: dict[int, list[CadLine]] = {}
    for index, line in enumerate(lines):
        groups.setdefault(find(index), []).append(line)
    replaced, merged = set(), []
    for root, group in groups.items():
        if len(group) < 2:
            continue
        ux, uy = _unit(max(group, key=lambda e: math.hypot(e.end.x - e.start.x, e.end.y - e.start.y)))
        points = sorted((p for e in group for p in (e.start, e.end)), key=lambda p: p.x * ux + p.y * uy)
        ids = sorted({i for e in group for i in str(e.metadata.get('merged_entity_ids') or e.id).split(',')})
        metadata = {key: value for e in group for key, value in e.metadata.items()}
        # Cada emenda continua anotada, porque a bitola pode mudar nela.
        known = [tuple(map(float, q.split())) for e in group for q in str(e.metadata.get('joint_points') or '').split(';') if q]
        known += [((a.x + b.x) / 2, (a.y + b.y) / 2) for a, b in zip(points[1:-1:2], points[2:-1:2])]
        metadata['joint_points'] = joint_text(CadPoint(x=x, y=y) for x, y in known)
        merged.append(CadLine(id=min(ids), layer=group[0].layer, start=points[0], end=points[-1], metadata={
            **metadata, 'merged': True, 'merged_entity_count': len(ids), 'merged_entity_ids': ','.join(ids),
            'bridged_gap_count': len(gaps[root]), 'bridged_gap_m': round(sum(gaps[root]), 4)}))
        replaced.update(e.id for e in group)
    entities = sorted([e for e in document.entities if e.id not in replaced] + merged, key=lambda e: (e.layer, e.kind, e.id))
    return document.model_copy(update={'entities': entities, 'metadata': {
        **document.metadata, 'bridged_pipe_gap_count': sum(len(v) for v in gaps.values())}})


# Texto a esta distância do tubo pode ser a bitola dele.
MAX_TEXT_DISTANCE_M = .60
BRANCH_REACH_M = .25


def split_at_diameter_changes(document: CadDocument) -> CadDocument:
    """Parte o tubo reto onde o desenho escreve outra bitola do outro lado de uma emenda, de um tê ou de uma redução.

    Quem desenha segue a mesma linha reta quando a rede afina. Sem partir, o trecho todo ficaria com a bitola
    do texto mais perto. Sem um ponto de mudança entre os dois textos, a linha fica inteira.
    """
    lines = []
    for entity in document.entities:
        if isinstance(entity, CadLine) and _unit(entity):
            semantic = classify_mep_entity(entity)
            if semantic and semantic.target == 'pipe':
                lines.append(entity)
    index = TextEvidenceIndex(document, radius_m=MAX_TEXT_DISTANCE_M)
    texts = [(point, facts.diameter_mm) for point, facts in zip(index._points, index._facts) if facts.diameter_mm is not None]
    if not lines or len(texts) < 2:
        return document
    shapes = [LineString([(e.start.x, e.start.y), (e.end.x, e.end.y)]) for e in lines]
    tree = STRtree(shapes)
    written: dict[int, list[tuple[float, float]]] = {}
    for point, diameter in texts:
        near = sorted((shapes[int(i)].distance(point), int(i)) for i in tree.query(point.buffer(MAX_TEXT_DISTANCE_M)))
        # Texto que serve a dois tubos não prova mudança em nenhum deles.
        if near and near[0][0] <= MAX_TEXT_DISTANCE_M and (len(near) == 1 or near[1][0] > 1.3 * near[0][0] + .05):
            written.setdefault(near[0][1], []).append((shapes[near[0][1]].project(point), diameter))
    changing = {i: sorted(rows) for i, rows in written.items() if len({d for _, d in rows}) > 1}
    if not changing:
        return document
    ends = [(i, Point(p.x, p.y)) for i, line in enumerate(lines) for p in (line.start, line.end)]
    end_tree = STRtree([p for _, p in ends])
    reducers = [Point(e.position.x, e.position.y) for e in document.entities if isinstance(e, CadInsert)
                and fitting_type_from_label(f'{e.layer} {e.block_name}')[0] in {'reducer', 'tee', 'cross'}]
    reducer_tree = STRtree(reducers)
    pieces: dict[str, list[CadLine]] = {}
    for i, rows in changing.items():
        line, shape = lines[i], shapes[i]
        area = shape.buffer(BRANCH_REACH_M, cap_style='flat')
        places = [shape.project(Point(*map(float, q.split()))) for q in str(line.metadata.get('joint_points') or '').split(';') if q]
        places += [shape.project(ends[int(j)][1]) for j in end_tree.query(area, predicate='intersects') if ends[int(j)][0] != i]
        places += [shape.project(reducers[int(j)]) for j in reducer_tree.query(area, predicate='intersects')]
        cuts = []
        for (at, diameter), (following, other) in zip(rows, rows[1:]):
            between = [p for p in places if at < p < following and .05 < p < shape.length - .05]
            if diameter != other and between:
                middle = (at + following) / 2
                cuts.append(min(between, key=lambda p: abs(p - middle)))
        if not cuts:
            continue
        points = [line.start]
        for cut in sorted(set(cuts)):
            t = cut / shape.length
            points.append(CadPoint(x=line.start.x + t * (line.end.x - line.start.x), y=line.start.y + t * (line.end.y - line.start.y),
                                   z=line.start.z + t * (line.end.z - line.start.z)))
        points.append(line.end)
        pieces[line.id] = [line.model_copy(update={'id': line.id if n == 0 else f'{line.id}:{n + 1}', 'start': a, 'end': b,
                                                   'metadata': {**line.metadata, 'split_at_diameter_change': True}})
                           for n, (a, b) in enumerate(zip(points, points[1:]))]
    if not pieces:
        return document
    entities = [q for e in document.entities for q in pieces.get(e.id, [e])]
    return document.model_copy(update={'entities': entities, 'metadata': {
        **document.metadata, 'diameter_change_count': sum(len(v) - 1 for v in pieces.values())}})
