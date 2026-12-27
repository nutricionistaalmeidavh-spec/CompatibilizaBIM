"""Esgoto sanitário: soma de unidades de Hunter, declividade e bitola de cada trecho, com a origem do dado."""
from __future__ import annotations

from typing import Literal

import networkx as nx
from pydantic import Field

from . import tables
from .network import DIAMETER_ORIGIN, HydraulicInputError, HydraulicModel, PipeNetwork


class SewerFixture(HydraulicModel):
    point: str
    kind: str
    name: str | None = None
    units: float | None = Field(default=None, ge=0, le=1000)
    quantity: int = Field(default=1, ge=1, le=200)


class SewerRequest(HydraulicModel):
    outlet: str
    outlet_invert_m: float | None = None
    fixtures: list[SewerFixture] = Field(min_length=1, max_length=2000)
    # Declividade por trecho e a que vale quando o desenho não traz nenhuma, em m/m.
    slopes: dict[str, float] = Field(default_factory=dict)
    default_slope: float | None = Field(default=None, gt=0, le=.5)
    diameters_mm: dict[str, float] = Field(default_factory=dict)
    # Trechos que a pessoa tirou do cálculo, como um desvio de caixa de gordura.
    excluded: list[str] = Field(default_factory=list, max_length=2000)
    # ramal, subcoletor ou queda; sem informar, vira subcoletor depois da primeira caixa.
    roles: dict[str, Literal['branch', 'collector', 'stack']] = Field(default_factory=dict)
    storeys_served: int = Field(default=1, ge=1, le=200)
    min_slopes: dict[float, float] = Field(default_factory=lambda: {75: .02, 100: .01})


class SewerStretchResult(HydraulicModel):
    id: str
    from_point: str
    to_point: str
    role: str
    length_m: float
    units: float
    fixtures: list[str]
    nominal_mm: float | None
    diameter_origin: str
    slope: float | None
    slope_origin: str
    drop_m: float | None
    invert_from_m: float | None = None
    invert_to_m: float | None = None
    limit_units: float | None = None
    limit_source: str | None = None
    notes: list[str] = Field(default_factory=list)


class SewerResult(HydraulicModel):
    kind: Literal['sewer'] = 'sewer'
    system: str
    outlet: str
    stretches: list[SewerStretchResult]
    total_units: float
    hypotheses: list[str]
    formulas: list[str]
    sources: list[str]
    engine: str = 'Cálculo próprio sobre a rede do modelo'
    unassigned_points: list[str] = Field(default_factory=list)
    out_of_calculation: list[str] = Field(default_factory=list)


ROLE_NAMES = {'branch': 'Ramal', 'collector': 'Subcoletor', 'stack': 'Tubo de queda'}


def _limit(role: str, nominal: float, slope: float | None, storeys: int) -> tuple[float | None, str | None]:
    # Bitola em polegada convertida, como 101,6 e 76,2, usa a linha de 100 e 75.
    nominal = next((d for d in (40, 50, 75, 100, 150, 200, 250, 300, 400) if abs(d - nominal) <= 2.5), nominal)
    if role == 'branch':
        return tables.BRANCH_LIMITS.get(nominal), tables.BRANCH_LIMITS_SOURCE
    if role == 'stack':
        return (tables.STACK_LIMITS_LOW if storeys <= 3 else tables.STACK_LIMITS_HIGH).get(nominal), tables.STACK_LIMITS_SOURCE
    # Entre duas colunas da tabela vale a menor declividade, que dá o limite mais baixo.
    row = tables.COLLECTOR_LIMITS.get(nominal, {})
    columns = [c for c in row if slope is not None and c <= 100 * slope + 1e-9]
    return (row[max(columns)] if columns else None), tables.COLLECTOR_LIMITS_SOURCE


def calculate_sewer(network: PipeNetwork, request: SewerRequest) -> SewerResult:
    drawn, network = network, network.without(request.excluded)
    if request.outlet not in network.points:
        raise HydraulicInputError('O ponto de saída não existe na rede.')
    fixtures = {}
    for f in request.fixtures:
        if f.point not in network.points:
            raise HydraulicInputError(f'O ponto {f.point} não existe na rede.')
        if f.point == request.outlet:
            raise HydraulicInputError('O ponto de saída não pode receber aparelho.')
        if f.kind not in tables.SEWER_FIXTURES and f.units is None:
            raise HydraulicInputError(f'Informe as unidades do aparelho em {f.point}.')
        name, units, _ = tables.SEWER_FIXTURES.get(f.kind, (f.kind, 0, None))
        fixtures.setdefault(f.point, []).append((f, f.name or name, (units if f.units is None else f.units) * f.quantity))
    graph = nx.MultiGraph()
    graph.add_nodes_from(network.points)
    graph.add_edges_from((s.a, s.b, s.id) for s in network.stretches.values())
    part = graph.subgraph(nx.node_connected_component(graph, request.outlet))
    apart = sorted({p for p in fixtures if p not in part})
    if apart:
        raise HydraulicInputError('Há aparelhos em trechos que não chegam na saída. Ligue os trechos no desenho ou na revisão.', apart)
    cycles = nx.cycle_basis(nx.Graph(part))
    doubled = [f'{a}-{b}' for a, b in {tuple(sorted(e[:2])) for e in part.edges} if part.number_of_edges(a, b) > 1]
    if cycles or doubled:
        raise HydraulicInputError('O esgoto tem um caminho fechado, e assim não dá para saber para onde ele corre. Tire do cálculo um trecho de cada um.',
                                  ['-'.join(c) for c in cycles[:10]] + doubled[:10])

    down = nx.bfs_tree(nx.Graph(part), request.outlet)  # Da saída para as pontas.
    units: dict[str, float] = {}
    served: dict[str, list[str]] = {}
    for n in reversed(list(nx.topological_sort(down))):
        own = fixtures.get(n, [])
        units[n] = sum(u for *_, u in own) + sum(units[c] for c in down.successors(n))
        served[n] = [f'{f.quantity} x {name} ({n})' if f.quantity > 1 else f'{name} ({n})' for f, name, _ in own] + [i for c in down.successors(n) for i in served[c]]

    # Do aparelho até a primeira caixa é ramal; dali em diante, subcoletor.
    boxes = {n for n, p in network.points.items() if p.kind == 'box'}
    rows, inverts = [], {request.outlet: request.outlet_invert_m}
    after_box = {n: n in boxes or any(d in boxes for d in nx.descendants(down, n)) for n in down}
    for lower in nx.topological_sort(down):
        for upper in down.successors(lower):
            s = network.stretches[next(iter(part[lower][upper]))]
            nominal = request.diameters_mm.get(s.id) or s.nominal_mm
            origin = 'informed' if s.id in request.diameters_mm else s.diameter_origin
            vertical = abs(network.points[lower].z - network.points[upper].z) > .9 * s.length_m
            role = request.roles.get(s.id) or ('stack' if vertical else 'collector' if after_box[upper] else 'branch')
            if role == 'stack':
                slope, slope_origin = None, 'vertical'
            elif s.id in request.slopes:
                slope, slope_origin = request.slopes[s.id], 'informada para o trecho'
            elif s.slope:
                slope, slope_origin = s.slope, s.slope_origin or 'modelo'
            elif request.default_slope:
                slope, slope_origin = request.default_slope, 'valor geral informado'
            else:
                slope, slope_origin = None, 'não informada'
            notes = []
            limit = source = None
            if nominal is None:
                notes.append('Sem bitola')
            else:
                limit, source = _limit(role, nominal, slope, request.storeys_served)
                if limit is not None and units[upper] > limit:
                    notes.append(f'Soma de {units[upper]:g} acima do limite de {limit:g} da tabela')
                if limit is None and role != 'collector':
                    notes.append(f'A tabela não tem limite para Ø{nominal:g}')
                elif limit is None and slope is not None:
                    notes.append(f'A tabela não tem limite para Ø{nominal:g} com {100 * slope:.2g}%')
                minimum = next((v for d, v in sorted(request.min_slopes.items()) if nominal <= d), min(request.min_slopes.values(), default=0))
                if slope is not None and slope < minimum - 1e-9:
                    notes.append(f'Declividade menor que {100 * minimum:g}%, o mínimo informado para esta bitola')
                bigger = [network.stretches[next(iter(part[upper][c]))] for c in down.successors(upper)]
                if any((request.diameters_mm.get(b.id) or b.nominal_mm or 0) > nominal for b in bigger):
                    notes.append('A bitola diminui no sentido do esgoto')
            if slope is None and role != 'stack':
                notes.append('Sem declividade')
            drop = s.length_m if role == 'stack' else None if slope is None else slope * s.length_m
            inverts[upper] = None if inverts.get(lower) is None or drop is None else inverts[lower] + drop
            rows.append(SewerStretchResult(
                id=s.id, from_point=upper, to_point=lower, role=ROLE_NAMES[role], length_m=round(s.length_m, 3), units=round(units[upper], 3),
                fixtures=served[upper], nominal_mm=nominal, diameter_origin=DIAMETER_ORIGIN.get(origin, origin), slope=slope, slope_origin=slope_origin,
                drop_m=None if drop is None else round(drop, 4), invert_from_m=None if inverts[upper] is None else round(inverts[upper], 4),
                invert_to_m=None if inverts.get(lower) is None else round(inverts[lower], 4), limit_units=limit, limit_source=source, notes=notes))
    loose = sorted((n for n in part if network.points[n].kind == 'end' and n not in fixtures and n != request.outlet), key=lambda n: int(n[1:]))
    hypotheses = ['O esgoto corre das pontas para o ponto de saída escolhido.',
                  'Trecho até a primeira caixa entra como ramal; depois dela, como subcoletor. O papel pode ser trocado trecho a trecho.',
                  'A caixa conta como um ponto, sem queda própria.']
    if any(r.slope_origin == 'valor geral informado' for r in rows):
        hypotheses.append(f'Nos trechos sem declividade no desenho usei {100 * request.default_slope:g}%, como informado.')
    if loose:
        hypotheses.append(f'{len(loose)} ponta(s) sem aparelho entraram com zero unidade.')
    if request.excluded:
        hypotheses.append('Tirados do cálculo por quem calculou: ' + ', '.join(request.excluded) + '.')
    sources = [tables.SEWER_FIXTURES_SOURCE, *dict.fromkeys(r.limit_source for r in rows if r.limit_source)]
    return SewerResult(
        system=network.name, outlet=request.outlet, stretches=rows, total_units=round(units[request.outlet], 3), hypotheses=hypotheses,
        formulas=['Unidades do trecho: soma das unidades de todos os aparelhos antes dele', 'Desnível: comprimento vezes declividade',
                  'Cota do fundo: cota da saída mais os desníveis até o ponto'],
        sources=sources, unassigned_points=loose, out_of_calculation=sorted((s.id for s in drawn.stretches.values() if s.a not in part or s.id in request.excluded), key=lambda i: int(i[1:])))
