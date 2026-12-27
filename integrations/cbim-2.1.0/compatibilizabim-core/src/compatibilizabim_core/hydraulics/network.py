"""Rede de um sistema em trechos: de derivação a derivação, com bitola única."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict

from cbim_sdk import CBIMProject
from cbim_sdk.models import Equipment, Fitting, Pipe, SanitaryTerminal
from pydantic import BaseModel, ConfigDict, Field

from ..connectivity import MEPConnectivityEngine

DIAMETER_ORIGIN = {
    'nearby_text': 'texto ao lado do tubo', 'leader_text': 'texto ligado por seta', 'same_run': 'trecho vizinho, pelo joelho',
    'explicit_token': 'nome da camada', 'reviewer': 'pessoa, na revisão', 'informed': 'pessoa, no cálculo', 'missing': 'sem bitola',
}


class HydraulicInputError(ValueError):
    """O que falta para calcular, escrito para quem vai resolver."""

    def __init__(self, message: str, items: list[str] | None = None):
        super().__init__(message)
        self.items = items or []


class HydraulicModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class NetworkPoint(HydraulicModel):
    id: str
    x: float
    y: float
    z: float
    storey: str | None = None
    kind: str = 'joint'  # end | joint | box
    label: str | None = None


class Stretch(HydraulicModel):
    id: str
    a: str
    b: str
    length_m: float
    nominal_mm: float | None = None
    diameter_origin: str = 'missing'
    material: str | None = None
    slope: float | None = None
    slope_origin: str | None = None
    # Peças no meio do trecho; as das pontas dependem do sentido e entram no cálculo.
    fittings: list[str] = Field(default_factory=list)
    pipe_ids: list[str] = Field(default_factory=list)
    path: list[tuple[float, float]] = Field(default_factory=list)


class PipeNetwork(HydraulicModel):
    system: str
    name: str
    points: dict[str, NetworkPoint]
    stretches: dict[str, Stretch]
    # Tipo da peça em cada derivação e direções não são guardadas: saem da geometria.
    junction_fittings: dict[str, str] = Field(default_factory=dict)
    unknown_fittings: int = 0

    def without(self, excluded: list[str]) -> PipeNetwork:
        unknown = [i for i in excluded if i not in self.stretches]
        if unknown:
            raise HydraulicInputError('Há trechos retirados do cálculo que não existem na rede.', unknown)
        return self.model_copy(update={'stretches': {k: s for k, s in self.stretches.items() if k not in excluded}})

    def neighbours(self) -> dict[str, list[tuple[str, str]]]:
        result = defaultdict(list)
        for s in self.stretches.values():
            result[s.a].append((s.b, s.id))
            result[s.b].append((s.a, s.id))
        return result

    def reached_from(self, start: str) -> set[str]:
        neighbours, seen, stack = self.neighbours(), {start}, [start]
        while stack:
            for other, _ in neighbours[stack.pop()]:
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
        return seen


def _plain(text: str) -> str:
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().upper()


_SLOPE = re.compile(r'(?<![A-Z0-9])I\s*(?:MIN\.?)?\s*[=:]?\s*(\d+(?:[.,]\d+)?)\s*(%|M\s*/\s*M)')


def slope_from_text(text: str | None) -> float | None:
    """Declividade escrita como "i=1%" ou "i=0,010m/m", em m/m."""
    match = _SLOPE.search(_plain(text or ''))
    if not match:
        return None
    value = float(match.group(1).replace(',', '.')) / (100 if match.group(2) == '%' else 1)
    return value if 0 < value <= .5 else None


def fitting_kind(element) -> str | None:
    """Peça que causa perda localizada. None quando o programa não sabe o que é."""
    if isinstance(element, Fitting):
        if element.fitting_type == 'elbow':
            return 'elbow_45' if abs(float(element.properties.get('angle_deg') or 90) - 45) < 10 else 'elbow_90'
        return {'tee': 'tee', 'cross': 'tee', 'reducer': 'reducer', 'coupling': 'coupling', 'cap': 'coupling'}.get(element.fitting_type)
    label = _plain(getattr(element, 'equipment_type', ''))
    if 'REGISTRO' in label or 'VALV' in label:
        return 'valve_globe' if 'PRESS' in label else 'valve_gate'
    return None


def build_network(project: CBIMProject, system: str) -> PipeNetwork:
    systems = [s for s in project.systems if (s.classification or '') == system]
    if not systems:
        raise HydraulicInputError('O modelo não tem tubos deste sistema.')
    elements = {e.id: e for e in project.elements}
    storeys = {s.id: s.name for s in project.storeys}
    points: dict[str, NetworkPoint] = {}
    edges: list[tuple[str, str, float, str]] = []
    junctions: dict[str, str] = {}
    unknown = 0
    for mep in MEPConnectivityEngine().build(project):
        if mep.system_id not in {s.id for s in systems}:
            continue
        parent = {n.id: n.id for n in mep.nodes}

        def root(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        # A caixa é um ponto só: tudo que chega nela se encontra ali.
        for node in mep.nodes:
            for box in (elements[i] for i in node.element_ids if isinstance(elements.get(i), Equipment) and elements[i].properties.get('network_box')):
                half = [float(box.properties.get(k) or .2) / 2 + .03 for k in ('footprint_x_m', 'footprint_y_m')]
                ids = set(str(box.properties.get('connected_pipe_ids') or '').split(','))
                for other in mep.nodes:
                    if ids & set(other.element_ids) and abs(other.x - box.position.x) <= half[0] and abs(other.y - box.position.y) <= half[1]:
                        parent[root(other.id)] = root(node.id)
        for node in mep.nodes:
            here = [elements[i] for i in node.element_ids if i in elements]
            r = root(node.id)
            storey = next((storeys.get(e.storey_id) for e in here if e.storey_id in storeys), None)
            box = next((e for e in here if isinstance(e, Equipment) and e.properties.get('network_box')), None)
            terminal = next((e for e in here if isinstance(e, SanitaryTerminal)), None)
            current = points.get(r)
            if current is None or box is not None:
                points[r] = NetworkPoint(id=r, x=node.x, y=node.y, z=node.z, storey=storey, kind='box' if box else 'joint',
                                         label=box.equipment_type if box else terminal.terminal_type if terminal else None)
            for e in here:
                if isinstance(e, (Fitting, Equipment)) and not e.properties.get('network_box'):
                    kind = fitting_kind(e)
                    if kind:
                        junctions[r] = kind
                    elif not isinstance(e, Equipment) and r not in junctions:
                        unknown += 1
        edges += [(root(e.from_node_id), root(e.to_node_id), e.length, e.pipe_id) for e in mep.edges if root(e.from_node_id) != root(e.to_node_id)]
    if not edges:
        raise HydraulicInputError('O modelo não tem tubos deste sistema.')

    # Pontos sem tubo são conexões soltas do desenho: não fazem parte da rede calculada.
    used = {n for a, b, *_ in edges for n in (a, b)}
    points = {k: v for k, v in points.items() if k in used}
    degree = defaultdict(list)
    for i, (a, b, *_) in enumerate(edges):
        degree[a].append(i)
        degree[b].append(i)

    def signature(i):
        pipe: Pipe = elements[edges[i][3]]
        return pipe.diameter, pipe.properties.get('material_hint') or pipe.properties.get('confirmed_material')

    def passes(n):
        """Ponto que só liga dois tubos iguais: some dentro do trecho."""
        if len(degree[n]) != 2 or points[n].kind == 'box' or points[n].label or junctions.get(n) == 'reducer':
            return False
        i, j = degree[n]
        ends = [points[b if a == n else a] for a, b, *_ in (edges[i], edges[j])]
        # Ponto alto fica na lista: é onde a pressão pode faltar.
        return signature(i) == signature(j) and not all(points[n].z > e.z + .01 for e in ends)
    names = {}
    for number, n in enumerate(sorted((n for n in points if not passes(n)), key=lambda n: (-points[n].y, points[n].x, points[n].z)), 1):
        names[n] = f'P{number}'
    stretches: dict[str, Stretch] = {}
    seen: set[int] = set()
    for start in sorted(names, key=lambda n: int(names[n][1:])):
        for first in degree[start]:
            if first in seen:
                continue
            path, chain, n, i, inside = [start], [], start, first, []
            while True:
                seen.add(i)
                chain.append(i)
                a, b, *_ = edges[i]
                n = b if a == n else a
                path.append(n)
                if n in names:
                    break
                if n in junctions:
                    inside.append(junctions[n])
                i = next((j for j in degree[n] if j != i), None)
                if i is None or i in seen:
                    break
            if n not in names:
                continue  # Anel fechado sem derivação: não leva água a lugar nenhum.
            pipes = [elements[edges[i][3]] for i in chain]
            slope, origin = _slope(pipes)
            stretches[f'T{len(stretches) + 1}'] = Stretch(
                id=f'T{len(stretches) + 1}', a=names[start], b=names[n], length_m=round(sum(edges[i][2] for i in chain), 4),
                nominal_mm=None if pipes[0].diameter is None else round(1000 * pipes[0].diameter, 1),
                diameter_origin='missing' if pipes[0].diameter is None else next(
                    (str(p.properties.get('diameter_source')) for p in pipes if p.properties.get('diameter_source') != 'same_run'), 'same_run'),
                material=signature(chain[0])[1], slope=slope, slope_origin=origin, fittings=inside,
                pipe_ids=list(dict.fromkeys(p.id for p in pipes)), path=[(round(points[q].x, 3), round(points[q].y, 3)) for q in path])
    named = {names[n]: points[n].model_copy(update={'id': names[n]}) for n in names}
    for n in names:
        if len(degree[n]) == 1 and named[names[n]].kind != 'box':
            named[names[n]].kind = 'end'
    return PipeNetwork(system=system, name=systems[0].name, points=named, stretches=stretches,
                       junction_fittings={names[n]: k for n, k in junctions.items() if n in names}, unknown_fittings=unknown)


def _slope(pipes) -> tuple[float | None, str | None]:
    for pipe in pipes:
        written = slope_from_text(str(pipe.properties.get('nearby_text_evidence') or ''))
        if written:
            return written, 'texto do desenho'
    first, last = pipes[0].path[0], pipes[-1].path[-1]
    run = sum(math.hypot(b.x - a.x, b.y - a.y) for p in pipes for a, b in zip(p.path, p.path[1:]))
    drop = abs(first.z - last.z)
    return (drop / run, 'cotas do modelo') if run > .1 and .0005 < drop / run <= .5 else (None, None)
