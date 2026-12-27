"""Gabarito: compara os tubos convertidos com a resposta certa e conta certos, inventados e perdidos.

A resposta certa só pode vir de dois lugares: de um desenho gerado, em que ela é conhecida antes de
converter, ou de uma pessoa que conferiu o desenho. O próprio programa nunca é fonte de gabarito.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Literal

from cbim_sdk import CBIMProject
from cbim_sdk.models import Fitting, Pipe
from pydantic import BaseModel, ConfigDict, Field, model_validator
from shapely.geometry import LineString
from shapely.strtree import STRtree

POSITION_TOLERANCE_M = .05
ANGLE_TOLERANCE_DEG = 5
FITTING_TOLERANCE_M = .10


class KeyModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class AnswerPipe(KeyModel):
    system: str
    path: list[tuple[float, float, float]] = Field(min_length=2)
    diameter_mm: float | None = None
    # Falso quando ninguém conferiu a bitola deste tubo; sem bitola e conferido quer dizer que o desenho não informa.
    diameter_checked: bool = True


class AnswerFitting(KeyModel):
    system: str
    kind: str
    at: tuple[float, float, float]


class AnswerKey(KeyModel):
    drawing: str
    source: Literal['generated', 'person']
    checked_by: str | None = None
    # Planta sem altura escrita: compara só a posição em planta.
    flat: bool = False
    pipes: list[AnswerPipe]
    fittings: list[AnswerFitting] = Field(default_factory=list)
    # Em quantas redes separadas cada sistema deveria ficar.
    networks: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode='after')
    def _person_is_named(self):
        if self.source == 'person' and not (self.checked_by or '').strip():
            raise ValueError('Gabarito feito por pessoa precisa do nome de quem conferiu')
        return self

    @classmethod
    def load(cls, path: str | Path) -> 'AnswerKey':
        return cls.model_validate_json(Path(path).read_text(encoding='utf-8-sig'))


class SystemScore(KeyModel):
    expected_m: float = 0
    found_m: float = 0
    correct_m: float = 0
    missing_m: float = 0
    invented_m: float = 0
    # O tubo existe, mas foi criado em outro sistema.
    wrong_system_m: float = 0
    diameter_correct_m: float = 0
    diameter_wrong_m: float = 0
    diameter_missing_m: float = 0
    # O desenho não informa e o programa preencheu.
    diameter_invented_m: float = 0
    expected_pipes: int = 0
    correct_pipes: int = 0
    partial_pipes: int = 0
    missing_pipes: int = 0
    invented_pipes: int = 0
    expected_fittings: int = 0
    correct_fittings: int = 0
    invented_fittings: int = 0
    networks: int | None = None
    expected_networks: int | None = None

    @property
    def recall(self) -> float:
        return self.correct_m / self.expected_m if self.expected_m else 1

    @property
    def precision(self) -> float:
        return self.correct_m / self.found_m if self.found_m else 1


class AnswerScore(KeyModel):
    drawing: str
    source: str
    checked_by: str | None = None
    systems: dict[str, SystemScore]
    total: SystemScore


class _Leg:
    def __init__(self, owner, system, diameter_mm, a, b):
        self.owner, self.system, self.diameter_mm, self.a, self.b = owner, system, diameter_mm, a, b
        self.length = math.dist(a, b)
        self.unit = tuple((q - p) / self.length for p, q in zip(a, b))
        self.shape = LineString([a[:2], b[:2]])

    def overlap(self, other: '_Leg') -> tuple[float, float] | None:
        """Trecho deste segmento coberto pelo outro, se os dois correm juntos."""
        if abs(sum(u * v for u, v in zip(self.unit, other.unit))) < math.cos(math.radians(ANGLE_TOLERANCE_DEG)):
            return None
        spans = []
        for point in (other.a, other.b):
            t = sum((p - q) * u for p, q, u in zip(point, self.a, self.unit))
            spans.append((t, math.dist(point, tuple(q + t * u for q, u in zip(self.a, self.unit)))))
        (t0, d0), (t1, d1) = sorted(spans)
        lo, hi = max(0, t0), min(self.length, t1)
        if hi - lo <= 1e-6:
            return None

        def distance(t):
            return d0 if t1 - t0 < 1e-9 else abs(d0 + (d1 - d0) * (t - t0) / (t1 - t0))
        return (lo, hi) if max(distance(lo), distance(hi)) <= POSITION_TOLERANCE_M else None


def _legs(owner, system, diameter_mm, path, flat):
    points = [(x, y, 0. if flat else z) for x, y, z in path]
    return [_Leg(owner, system, diameter_mm, a, b) for a, b in zip(points, points[1:]) if math.dist(a, b) > 1e-6]


def _union(spans) -> float:
    total, end = 0., -math.inf
    for lo, hi in sorted(spans):
        total += max(0, hi - max(lo, end))
        end = max(end, hi)
    return total


def _minus(spans, cover) -> list[tuple[float, float]]:
    result = list(spans)
    for lo, hi in cover:
        result = [piece for a, b in result for piece in ((a, min(b, lo)), (max(a, hi), b)) if piece[1] - piece[0] > 1e-9]
    return result


def _same_size(truth, found) -> bool:
    return abs(truth - found) <= max(1.0, .05 * truth)


def score_project(key: AnswerKey, project: CBIMProject) -> AnswerScore:
    systems = {s.id: s.classification or s.name for s in project.systems}
    pipes = [e for e in project.elements if isinstance(e, Pipe)]
    truth = [leg for i, p in enumerate(key.pipes) for leg in _legs(i, p.system, p.diameter_mm, p.path, key.flat)]
    found = [leg for p in pipes for leg in _legs(p.id, systems.get(p.system_id, 'sem sistema'), None if p.diameter is None else 1000 * p.diameter,
                                                 [(q.x, q.y, q.z) for q in p.path], key.flat)]
    scores: dict[str, SystemScore] = defaultdict(SystemScore)
    truth_tree = STRtree([leg.shape for leg in truth])
    found_tree = STRtree([leg.shape for leg in found])

    covered = defaultdict(float)
    for leg in truth:
        s = scores[leg.system]
        s.expected_m += leg.length
        hits = [(found[int(i)], span) for i in found_tree.query(leg.shape.buffer(2 * POSITION_TOLERANCE_M)) if (span := leg.overlap(found[int(i)]))]
        mine = [(other, span) for other, span in hits if other.system == leg.system]
        good = _union(span for _, span in mine)
        s.correct_m += good
        covered[leg.owner] += good
        swapped = _union(_minus([span for other, span in hits if other.system != leg.system], [span for _, span in mine]))
        s.wrong_system_m += swapped
        s.missing_m += leg.length - good - swapped
        if not key.pipes[leg.owner].diameter_checked:
            continue
        if leg.diameter_mm is None:
            s.diameter_invented_m += _union(span for other, span in mine if other.diameter_mm is not None)
            continue
        right = [span for other, span in mine if other.diameter_mm is not None and _same_size(leg.diameter_mm, other.diameter_mm)]
        wrong = _minus([span for other, span in mine if other.diameter_mm is not None and not _same_size(leg.diameter_mm, other.diameter_mm)], right)
        s.diameter_correct_m += _union(right)
        s.diameter_wrong_m += _union(wrong)
        s.diameter_missing_m += good - _union(right) - _union(wrong)

    # Dois tubos em cima do mesmo tubo certo: o segundo é inventado.
    claimed = defaultdict(list)
    extra, size = defaultdict(float), defaultdict(float)
    for leg in sorted(found, key=lambda item: -item.length):
        s = scores[leg.system]
        s.found_m += leg.length
        size[leg.owner] += leg.length
        ok = 0.
        for i in truth_tree.query(leg.shape.buffer(2 * POSITION_TOLERANCE_M)):
            other = truth[int(i)]
            span = other.overlap(leg)
            if span and other.system == leg.system:
                ok += _union(_minus([span], claimed[int(i)]))
                claimed[int(i)].append(span)
            elif span:
                ok += span[1] - span[0]  # Já contado como sistema trocado.
        extra[leg.owner] += max(0., leg.length - ok)
        s.invented_m += max(0., leg.length - ok)

    owners = {leg.owner: leg.system for leg in found}
    for owner, system in owners.items():
        if size[owner] and extra[owner] / size[owner] > .5:
            scores[system].invented_pipes += 1
    lengths = defaultdict(float)
    for leg in truth:
        lengths[leg.owner] += leg.length
    for i, pipe in enumerate(key.pipes):
        s, share = scores[pipe.system], covered[i] / lengths[i] if lengths[i] else 0
        s.expected_pipes += 1
        s.correct_pipes += share >= .9
        s.missing_pipes += share < .1
        s.partial_pipes += .1 <= share < .9

    if key.fittings:
        free = [(e, systems.get(e.system_id)) for e in project.elements if isinstance(e, Fitting)]
        for item in key.fittings:
            s = scores[item.system]
            s.expected_fittings += 1
            where = item.at if not key.flat else (*item.at[:2], 0.)
            match = next((f for f in free if f[1] == item.system and f[0].fitting_type == item.kind
                          and math.dist(where, (f[0].position.x, f[0].position.y, 0. if key.flat else f[0].position.z)) <= FITTING_TOLERANCE_M), None)
            if match:
                s.correct_fittings += 1
                free.remove(match)
        for _, system in free:
            scores[system or 'sem sistema'].invented_fittings += 1
    if key.networks:
        from ..connectivity import MEPConnectivityEngine
        actual = {n.system: n.pieces for n in MEPConnectivityEngine().summarize(project)}
        for system, expected in key.networks.items():
            scores[system].expected_networks, scores[system].networks = expected, actual.get(system, 0)

    total = SystemScore()
    for name in SystemScore.model_fields:
        values = [getattr(s, name) for s in scores.values() if getattr(s, name) is not None]
        setattr(total, name, round(sum(values), 3) if values else None)
        for s in scores.values():
            if isinstance(getattr(s, name), float):
                setattr(s, name, round(getattr(s, name), 3))
    return AnswerScore(drawing=key.drawing, source=key.source, checked_by=key.checked_by, systems=dict(sorted(scores.items())), total=total)
