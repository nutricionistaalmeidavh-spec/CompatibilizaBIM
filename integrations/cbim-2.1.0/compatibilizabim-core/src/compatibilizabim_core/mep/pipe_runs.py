"""Junta o tubo que foi partido só no desenho.

Quando dois tubos se cruzam na planta, quem desenha interrompe o que passa por baixo.
Para o CAD são duas linhas; para a obra é um tubo só. Sem juntar, a rede quebra e a
bitola escrita num pedaço não chega ao outro.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree

from ..cad.model import CadDocument, CadInsert, CadLine, recognition_layer
from ..geometry.footprint import BlockFootprints
from .common import fitting_type_from_label
from .semantics import classify_layer_role, classify_mep_entity, is_box_block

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
        merged.append(CadLine(id=min(ids), layer=group[0].layer, start=points[0], end=points[-1], metadata={
            **metadata, 'merged': True, 'merged_entity_count': len(ids), 'merged_entity_ids': ','.join(ids),
            'bridged_gap_count': len(gaps[root]), 'bridged_gap_m': round(sum(gaps[root]), 4)}))
        replaced.update(e.id for e in group)
    entities = sorted([e for e in document.entities if e.id not in replaced] + merged, key=lambda e: (e.layer, e.kind, e.id))
    return document.model_copy(update={'entities': entities, 'metadata': {
        **document.metadata, 'bridged_pipe_gap_count': sum(len(v) for v in gaps.values())}})
