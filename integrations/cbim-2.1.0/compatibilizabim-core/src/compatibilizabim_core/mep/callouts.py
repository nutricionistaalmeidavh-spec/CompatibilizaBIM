"""Evidência de tubo que o texto ao lado da linha não dá: seta de chamada e amostra de legenda."""
from __future__ import annotations

import math
import re

from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from ..cad.model import CadDocument, CadText
from .text_intelligence import _plain, parse_text_facts

TIP_REACH_M = .12
SAMPLE_MAX_LENGTH_M = 3.0
MIN_STROKE_STEP_M, MAX_STROKE_STEP_M = .05, .50
_SAMPLE_WORD = re.compile(r'^(?:-\s*)?(TUBULACAO|TUBULACOES|TUBO|TUBOS|REDE|RAMAL|RAMAIS|COLETOR|COLUNA|CANALIZACAO|TRECHO|LINHA)\b')


def leader_diameters(document: CadDocument, lines: dict[str, LineString]) -> dict[str, tuple[float, str, str]]:
    """Bitola do texto que está no fim da seta, para o tubo em que a ponta toca."""
    texts = [(t, facts) for t in document.entities if isinstance(t, CadText) and (facts := parse_text_facts(t.text)).diameter_mm]
    if not document.leaders or not texts or not lines:
        return {}
    text_tree = STRtree([Point(t.position.x, t.position.y) for t, _ in texts])
    ids = list(lines)
    line_tree = STRtree([lines[i] for i in ids])
    result: dict[str, tuple[float, str, str]] = {}
    for leader in document.leaders:
        tip, tail = Point(leader.points[0].x, leader.points[0].y), Point(leader.points[-1].x, leader.points[-1].y)
        near = [texts[int(i)] for i in text_tree.query(tail.buffer(1.0))]
        # O texto começa encostado no fim da seta: a folga é proporcional à altura da letra.
        near = [(tail.distance(Point(t.position.x, t.position.y)), t, facts) for t, facts in near]
        near = [item for item in near if item[0] <= max(.15, 3 * (item[1].height or .1))]
        pipes = [(lines[ids[int(i)]].distance(tip), ids[int(i)]) for i in line_tree.query(tip.buffer(TIP_REACH_M))]
        pipes = [item for item in pipes if item[0] <= TIP_REACH_M]
        if near and pipes:
            _, text, facts = min(near, key=lambda item: (item[0], item[1].id))
            result.setdefault(min(pipes)[1], (facts.diameter_mm, text.id, text.text))
    return result


def legend_samples(document: CadDocument, lines: dict[str, LineString]) -> set[str]:
    """Linha curta e solta com "Tubulação de esgoto" escrito ao lado: é amostra da legenda, não tubo."""
    labels = [t for t in document.entities if isinstance(t, CadText) and _SAMPLE_WORD.match(_plain(t.text))]
    if not labels or not lines:
        return set()
    ids = list(lines)
    tree = STRtree([lines[i] for i in ids])
    samples = set()
    for text in labels:
        height = text.height or .1
        at = Point(text.position.x, text.position.y)
        for i in tree.query(at.buffer(max(.6, 6 * height))):
            line = lines[ids[int(i)]]
            (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
            level = (y0 + y1) / 2
            # O nome fica à direita da amostra, na mesma altura dela.
            beside = abs(y1 - y0) < .02 and -.5 * height <= level - text.position.y <= 1.5 * height and 0 <= text.position.x - max(x0, x1) <= max(.6, 6 * height)
            if beside and line.length <= SAMPLE_MAX_LENGTH_M and not any(
                    int(j) != int(i) and lines[ids[int(j)]].distance(line) <= .15 for j in tree.query(line.buffer(.15))):
                samples.add(ids[int(i)])
    return samples


def regular_strokes(lines: dict[str, LineString], *, keep: set[str]) -> set[str]:
    """Conjuntos de traços paralelos com passo regular que não chegam em nenhum outro tubo."""
    ids = [i for i, line in lines.items() if i not in keep and .05 < line.length <= 10]
    if len(ids) < 5:
        return set()
    shapes = [lines[i] for i in ids]
    tree = STRtree(shapes)
    parent = list(range(len(ids)))
    steps: dict[int, float] = {}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, shape in enumerate(shapes):
        middle = shape.interpolate(.5, normalized=True)
        for j in map(int, tree.query(shape.buffer(MAX_STROKE_STEP_M))):
            if j == i or angle_between(shape, shapes[j]) > math.radians(3) or not .6 <= shape.length / shapes[j].length <= 1 / .6:
                continue
            step = shapes[j].distance(middle)
            # Lado a lado: o meio de um cai sobre o outro, não na ponta dele.
            if MIN_STROKE_STEP_M <= step <= MAX_STROKE_STEP_M and 0 < shapes[j].project(middle) < shapes[j].length:
                steps[i] = min(step, steps.get(i, step))
                parent[root(i)] = root(j)
    groups: dict[int, list[int]] = {}
    for i in steps:
        groups.setdefault(root(i), []).append(i)
    regular = []
    for members in groups.values():
        # Feixe de cinco tubos compridos existe; de oito, soltos e com o mesmo passo, é hachura.
        if len(members) < (5 if max(shapes[i].length for i in members) <= 3 else 8):
            continue
        values = [steps[i] for i in members]
        mean = sum(values) / len(values)
        if math.sqrt(sum((v - mean) ** 2 for v in values) / len(values)) <= .35 * mean:
            regular.append({ids[i] for i in members})
    in_groups = set().union(*regular) if regular else set()
    # Traço curto na ponta do degrau faz parte do degrau; tubo de verdade é maior ou tem evidência própria.
    others = [line for i, line in lines.items() if i not in in_groups and (line.length >= .25 or i in keep)]
    return set().union(*(g for g in regular if _joined_share([lines[i] for i in g], others) <= .3)) if regular else set()


def _joined_share(members: list[LineString], others: list[LineString], *, reach: float = .2) -> float:
    """Parte do conjunto que chega em outro tubo pela ponta. Só cruzar por cima não é ligação."""
    if not others:
        return 0
    tree = STRtree(others)
    joined = 0
    for line in members:
        ends = [Point(line.coords[0]), Point(line.coords[-1])]
        joined += any(min(end.distance(others[int(j)]) for end in ends) <= reach for j in tree.query(line.buffer(reach)))
    return joined / len(members)


def angle_between(a: LineString, b: LineString) -> float:
    def direction(line):
        (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
        return math.atan2(y1 - y0, x1 - x0) % math.pi
    difference = abs(direction(a) - direction(b))
    return min(difference, math.pi - difference)
