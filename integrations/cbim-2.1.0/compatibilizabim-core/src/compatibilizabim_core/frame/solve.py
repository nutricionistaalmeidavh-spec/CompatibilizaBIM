"""Pórtico em primeira e segunda ordem, com as cargas e os apoios que a pessoa confirmou.

Unidades: kN, m. O IFC tem Z para cima; o PyNite e o módulo de pórtico do programa usam Y para cima,
então (x, y, z) do IFC vira (x, z, -y).
"""
from __future__ import annotations

import contextlib
import math
import sys
from collections import defaultdict
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .model import Frame, FrameInputError

MAX_NODES = 3000


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class MaterialChoice(_Strict):
    kind: Literal['concrete', 'steel', 'custom'] = 'concrete'
    fck: float | None = Field(None, ge=20, le=90)
    aggregate: float = Field(1.0, ge=.7, le=1.2)
    E: float | None = Field(None, gt=1e5, lt=1e9)          # kN/m²
    density: float | None = Field(None, gt=0, lt=100)      # kN/m³

    @model_validator(mode='after')
    def _complete(self):
        if self.kind == 'concrete' and self.fck is None:
            raise ValueError('informe o fck')
        if self.kind == 'custom' and (self.E is None or self.density is None):
            raise ValueError('informe o módulo de elasticidade e o peso específico')
        return self

    def values(self) -> tuple[float, float, float]:
        """Módulo, coeficiente de Poisson e peso específico."""
        if self.kind == 'steel':
            return self.E or 200e6, .3, self.density or 77.
        if self.kind == 'custom':
            return self.E, .2, self.density
        return self.E or initial_modulus(self.fck, self.aggregate) * 1000, .2, self.density or 25.


def initial_modulus(fck: float, aggregate: float = 1.) -> float:
    """Módulo inicial do concreto, em MPa, pelas expressões da NBR 6118, 8.2.8."""
    return aggregate * 5600 * math.sqrt(fck) if fck <= 50 else 21500 * aggregate * (fck / 10 + 1.25) ** (1 / 3)


class LevelLoad(_Strict):
    permanent: float = Field(0, ge=0, le=100)     # kN/m² na laje
    variable: float = Field(0, ge=0, le=100)
    side_x: float = Field(0, ge=-1e5, le=1e5)     # kN no pavimento inteiro
    side_y: float = Field(0, ge=-1e5, le=1e5)


class LineLoad(_Strict):
    permanent: float = Field(0, ge=0, le=1000)    # kN/m
    variable: float = Field(0, ge=0, le=1000)


class FrameRequest(_Strict):
    supports: dict[str, Literal['fixed', 'pinned']]
    supports_confirmed: bool = False
    loads_confirmed: bool = False
    confirmed_by: str = Field('', max_length=120)
    columns: MaterialChoice
    beams: MaterialChoice
    column_stiffness: float = Field(.8, gt=0, le=1)
    beam_stiffness: float = Field(.4, gt=0, le=1)
    self_weight: bool = True
    levels: dict[str, LevelLoad] = {}
    lines: dict[str, LineLoad] = {}
    voids: list[str] = []
    excluded: list[str] = []
    gamma_g: float = Field(1.4, ge=1, le=2)
    gamma_q: float = Field(1.4, ge=0, le=2)
    gamma_h: float = Field(1.4, ge=0, le=2)


class Balance(BaseModel):
    loads: tuple[float, float, float]          # soma das cargas, eixos do IFC, kN
    reactions: tuple[float, float, float]
    loads_moment: tuple[float, float, float]   # em volta da origem, kN·m
    reactions_moment: tuple[float, float, float]
    difference: float                          # maior diferença de força, kN


class CombinationResult(BaseModel):
    name: str
    formula: str
    balance: Balance
    second_order_balance: Balance
    top_displacement_mm: float
    second_order_mm: float
    growth: float | None
    stability_factor: float | None
    reactions: dict[str, tuple[float, ...]]    # Fx, Fy, Fz, Mx, My, Mz com segunda ordem
    displacements: dict[str, tuple[float, float, float]]   # primeira ordem, mm


class BarForces(BaseModel):
    bar: str
    combination: str
    axial: float            # compressão positiva
    shear: float
    moment: float
    moment_side: float


class FrameResult(BaseModel):
    combinations: list[CombinationResult]
    forces: list[BarForces]
    load_summary: list[dict]
    linear_model: dict       # mesmo modelo, para o pórtico do próprio programa conferir
    hypotheses: list[str]
    formulas: list[str]
    sources: list[str]
    confirmed_by: str


def _ask_confirmation(frame: Frame, request: FrameRequest) -> tuple[dict, dict]:
    members = {k: m for k, m in frame.members.items() if m.bar not in set(request.excluded)}
    if not members:
        raise FrameInputError('Todas as barras foram tiradas da conta.')
    unknown = [b for b in (*request.excluded, *request.lines) if b not in frame.bars] + [n for n in request.supports if n not in frame.nodes] + \
              [p for p in request.voids if p not in frame.panels] + [v for v in request.levels if v not in frame.levels]
    if unknown:
        raise FrameInputError('O pedido fala de peças que não existem neste modelo.', unknown)
    nodes = {n for m in members.values() for n in (m.i, m.j)}
    supports = {n: k for n, k in request.supports.items() if n in nodes}
    if not supports:
        raise FrameInputError('Escolha pelo menos um apoio.', frame.suggested_supports[:40])
    if not request.supports_confirmed:
        raise FrameInputError('Confira os apoios e marque que estão certos. O desenho só sugere onde eles ficam.')
    if not request.loads_confirmed:
        raise FrameInputError('Confira as cargas e marque que estão certas. O IFC não traz carga nenhuma.')
    if not request.confirmed_by.strip():
        raise FrameInputError('Escreva quem conferiu os apoios e as cargas.')
    if len(nodes) > MAX_NODES:
        raise FrameInputError(f'O pórtico tem {len(nodes)} nós e o limite é {MAX_NODES}. Tire da conta a parte que não interessa.')
    # Cada pedaço precisa chegar a um apoio.
    near = defaultdict(set)
    for m in members.values():
        near[m.i].add(m.j)
        near[m.j].add(m.i)
    reached, queue = set(supports), list(supports)
    while queue:
        for other in near[queue.pop()] - reached:
            reached.add(other)
            queue.append(other)
    loose = sorted({m.bar for m in members.values() if m.i not in reached}, key=lambda b: (b[0], int(b[1:])))
    if loose:
        raise FrameInputError(f'{len(loose)} barra(s) não chegam a nenhum apoio. Ligue no modelo de origem ou tire da conta.', loose)
    return members, supports


def _to_frame(p):
    return (p[0], p[2], -p[1])


def _loads(frame: Frame, request: FrameRequest, members: dict) -> tuple[dict, dict, list[dict]]:
    """Carga vertical por trecho (kN/m para baixo) e horizontal por nó, em cada caso."""
    line = {'G': defaultdict(float), 'Q': defaultdict(float)}
    side = {'HX': defaultdict(lambda: np.zeros(3)), 'HY': defaultdict(lambda: np.zeros(3))}
    summary: list[dict] = []
    if request.self_weight:
        total = 0.
        for m in members.values():
            bar = frame.bars[m.bar]
            weight = (request.columns if bar.kind == 'column' else request.beams).values()[2] * bar.area
            line['G'][m.id] += weight
            total += weight * m.length
        summary.append({'name': 'Peso próprio de pilares e vigas', 'case': 'G', 'total': total})
    lost = []
    for level_id, load in request.levels.items():
        level = frame.levels[level_id]
        title = level.name or f'nível {level.z:.2f} m'
        panels = [p for p in frame.panels.values() if p.level == level_id and p.id not in request.voids]
        for case, value in (('G', load.permanent), ('Q', load.variable)):
            if not value:
                continue
            if not panels:
                raise FrameInputError(f'Há carga de laje em "{title}", mas as vigas não fecham nenhum painel ali. Use carga por metro nas vigas.', [level_id])
            for panel in panels:
                missing = [k for k in panel.shares if k not in members]
                if missing:
                    lost.append(panel.id)
                    continue
                for ident, area in panel.shares.items():
                    line[case][ident] += value * area / members[ident].length
            summary.append({'name': f'Laje, {title}: {value:g} kN/m² em {sum(p.area for p in panels):.1f} m²', 'case': case, 'total': value * sum(p.area for p in panels)})
        heads = sorted({n for m in members.values() if frame.bars[m.bar].kind == 'column' for n in (m.i, m.j) if abs(frame.nodes[n].z - level.z) < 1e-3 and n not in request.supports})
        for case, axis, value in (('HX', 0, load.side_x), ('HY', 1, load.side_y)):
            if not value:
                continue
            if not heads:
                raise FrameInputError(f'Não há cabeça de pilar em "{title}" para receber a força horizontal.', [level_id])
            for node in heads:
                side[case][node][axis] += value / len(heads)
            summary.append({'name': f'Força horizontal em {"XY"[axis]}, {title}, dividida por {len(heads)} pilares', 'case': case, 'total': value})
    if lost:
        raise FrameInputError('Há painel de laje apoiado em viga tirada da conta. Marque o painel como vazio ou devolva a viga.', sorted(set(lost)))
    for bar, load in request.lines.items():
        own = [m for m in members.values() if m.bar == bar]
        for case, value in (('G', load.permanent), ('Q', load.variable)):
            if value and own:
                for m in own:
                    line[case][m.id] += value
                summary.append({'name': f'Carga por metro em {bar}: {value:g} kN/m', 'case': case, 'total': value * sum(m.length for m in own)})
    return line, side, summary


def _combinations(request: FrameRequest, line, side) -> list[tuple[str, dict[str, float]]]:
    has = lambda case: bool(side[case])
    variable = any(line['Q'].values())
    base = {'G': 1., **({'Q': 1.} if variable else {})}
    found = [('Serviço', {**base, **{c: 1. for c in ('HX', 'HY') if has(c)}})]
    ultimate = {'G': request.gamma_g, **({'Q': request.gamma_q} if variable else {})}
    found.append(('ELU vertical', ultimate))
    for case, axis in (('HX', 'X'), ('HY', 'Y')):
        if has(case):
            for sign, text in ((1, '+'), (-1, '-')):
                found.append((f'ELU {axis}{text}', {**ultimate, case: sign * request.gamma_h}))
    return found


def _turn(bar, start, end) -> tuple[float, np.ndarray]:
    """Giro, em graus, que leva o eixo local y do PyNite para a direção da altura da seção."""
    x = np.subtract(end, start) / np.linalg.norm(np.subtract(end, start))
    up = np.array(_to_frame(bar.up), float)
    up -= x * (up @ x)
    up /= np.linalg.norm(up)
    if math.isclose(start[0], end[0]) and math.isclose(start[2], end[2]):
        y = np.array([-1., 0, 0]) if end[1] > start[1] else np.array([1., 0, 0])
    elif math.isclose(start[1], end[1]):
        y = np.array([0, 1., 0])
    else:
        flat = np.array([x[0], 0, x[2]])
        z = np.cross(flat, x) if end[1] > start[1] else np.cross(x, flat)
        y = np.cross(z / np.linalg.norm(z), x)
        y /= np.linalg.norm(y)
    return math.degrees(math.atan2(np.cross(y, up) @ x, y @ up)), up


def _build(frame: Frame, request: FrameRequest, members, supports, line, side, combos):
    from Pynite import FEModel3D
    model = FEModel3D()
    place = {}
    for m in members.values():
        for n in (m.i, m.j):
            if n not in place:
                node = frame.nodes[n]
                place[n] = _to_frame((node.x, node.y, node.z))
                model.add_node(n, *place[n])
    for n, kind in supports.items():
        model.def_support(n, True, True, True, *([kind == 'fixed'] * 3))
    for group, choice, factor in (('column', request.columns, request.column_stiffness), ('beam', request.beams, request.beam_stiffness)):
        E, nu, density = choice.values()
        model.add_material(group, E * factor, E * factor / (2 * (1 + nu)), nu, density)
    elements = []
    for m in members.values():
        bar = frame.bars[m.bar]
        if m.bar not in model.sections:
            model.add_section(m.bar, bar.area, bar.iy, bar.iz, bar.j)
        turn, up = _turn(bar, place[m.i], place[m.j])
        model.add_member(m.id, m.i, m.j, bar.kind, m.bar, rotation=turn)
        for case, values in line.items():
            if values.get(m.id):
                model.add_member_dist_load(m.id, 'FY', -values[m.id], -values[m.id], case=case)
        choice, factor = (request.columns, request.column_stiffness) if bar.kind == 'column' else (request.beams, request.beam_stiffness)
        E, nu, _ = choice.values()
        elements.append({'id': m.id, 'nodeI': m.i, 'nodeJ': m.j, 'E': E * factor, 'G': E * factor / (2 * (1 + nu)), 'A': bar.area, 'Iy': bar.iy, 'Iz': bar.iz, 'J': bar.j, 'referencia': [float(v) for v in up]})
    for case, values in side.items():
        for n, force in values.items():
            for direction, value in zip(('FX', 'FY', 'FZ'), _to_frame(force)):
                if value:
                    model.add_node_load(n, direction, value, case=case)
    for name, factors in combos:
        model.add_load_combo(name, factors)
    linear = {
        'nodes': [{'id': n, 'x': p[0], 'y': p[1], 'z': p[2], 'support': supports.get(n)} for n, p in place.items()],
        'elements': elements,
        'combinations': {name: {'members': {m: -sum(f * line[c].get(m, 0) for c, f in factors.items() if c in line) for m in members},
                                'nodes': {n: list(_to_frame(sum(f * side[c][n] for c, f in factors.items() if c in side and n in side[c]))) for c2 in factors if c2 in side for n in side[c2]}}
                         for name, factors in combos},
    }
    return model, place, linear


def _balance(frame: Frame, members, supports, line, side, factors, reactions, moved=None) -> Balance:
    """Soma das cargas contra soma das reações, em força e em momento na origem."""
    force, moment = np.zeros(3), np.zeros(3)
    where = lambda n: np.array([frame.nodes[n].x, frame.nodes[n].y, frame.nodes[n].z]) + (moved[n] if moved else 0)

    def push(point, f):
        nonlocal force, moment
        force = force + f
        moment = moment + np.cross(point, f)
    for m in members.values():
        w = sum(factors.get(c, 0) * line[c].get(m.id, 0) for c in line)
        push((where(m.i) + where(m.j)) / 2, np.array([0, 0, -w * m.length]))
    for case, values in side.items():
        for n, f in values.items():
            push(where(n), factors.get(case, 0) * f)
    back, back_moment = np.zeros(3), np.zeros(3)
    for n in supports:
        r = np.array(reactions[n])
        back += r[:3]
        back_moment += np.cross([frame.nodes[n].x, frame.nodes[n].y, frame.nodes[n].z], r[:3]) + r[3:]
    return Balance(loads=tuple(force), reactions=tuple(back), loads_moment=tuple(moment), reactions_moment=tuple(back_moment), difference=float(np.abs(force + back).max()))


def _back(x, y, z):
    """Do eixo do cálculo para o do IFC."""
    return float(x), float(-z), float(y)


def _collect(model, combo):
    reactions = {k: (*_back(n.RxnFX[combo], n.RxnFY[combo], n.RxnFZ[combo]), *_back(n.RxnMX[combo], n.RxnMY[combo], n.RxnMZ[combo]))
                 for k, n in model.nodes.items() if n.support_DX}
    moves = {k: np.array(_back(n.DX[combo], n.DY[combo], n.DZ[combo])) for k, n in model.nodes.items()}
    return reactions, moves


def _stability(model, combo) -> float | None:
    """Quantas vezes a carga ainda cresce até o pórtico elástico perder a estabilidade."""
    from scipy.sparse import csc_matrix
    from scipy.sparse.linalg import eigsh
    free = []
    for node in model.nodes.values():
        free += [node.ID * 6 + i for i, held in enumerate((node.support_DX, node.support_DY, node.support_DZ, node.support_RX, node.support_RY, node.support_RZ)) if not held]
    free = np.array(sorted(free))
    cut = lambda matrix: csc_matrix(matrix.tocsc()[free][:, free])
    elastic, geometric = cut(model.Ke(combo, False, False, True)), cut(model.Kg(combo, False, True, False))
    elastic, geometric = (elastic + elastic.T) / 2, (geometric + geometric.T) / 2
    if abs(geometric).max() < 1e-9 or len(free) < 3:
        return None
    try:
        largest = float(eigsh(-geometric, k=1, M=elastic, which='LA', return_eigenvectors=False, tol=1e-4)[0])
    except Exception:
        return None
    return 1 / largest if largest > 1e-9 else None


def calculate_frame(frame: Frame, request: FrameRequest) -> FrameResult:
    members, supports = _ask_confirmation(frame, request)
    line, side, summary = _loads(frame, request, members)
    if not any(any(v.values()) for v in line.values()) and not any(side.values()):
        raise FrameInputError('Não há carga nenhuma para calcular.')
    combos = _combinations(request, line, side)
    results, forces = [], []
    with contextlib.redirect_stdout(sys.stderr):
        model, _, linear = _build(frame, request, members, supports, line, side, combos)
        unstable = 'O pórtico não fica em pé com esses apoios e ligações. Procure pilar sem viga em cima, viga solta ou apoio rotulado demais.'
        try:
            model.analyze_linear(check_stability=False, sparse=True)
        except Exception as error:
            raise FrameInputError(unstable) from error
        first = {name: _collect(model, name) for name, _ in combos}
        span = max(max(getattr(n, a) for n in frame.nodes.values()) - min(getattr(n, a) for n in frame.nodes.values()) for a in 'xyz')
        for _, moves in first.values():
            if not all(np.isfinite(v).all() for v in moves.values()) or max(np.abs(v).max() for v in moves.values()) > span:
                raise FrameInputError(unstable)
        factors_left = {name: _stability(model, name) for name, _ in combos}
        weak = [n for n, v in factors_left.items() if v is not None and v <= 1.0]
        if weak:
            raise FrameInputError(f'O pórtico perde a estabilidade antes de chegar à carga de "{weak[0]}": ele só aguenta {factors_left[weak[0]] * 100:.0f}% dela. Confira apoios, seções e cargas.')
        try:
            model.analyze_PDelta(check_stability=False, sparse=True)
        except Exception as error:
            raise FrameInputError('A conta de segunda ordem não fechou, sinal de pórtico perto da instabilidade. Confira apoios, seções e cargas.') from error
        for name, factors in combos:
            reactions1, moves1 = first[name]
            reactions2, moves2 = _collect(model, name)
            balance = _balance(frame, members, supports, line, side, factors, reactions1)
            second = _balance(frame, members, supports, line, side, factors, reactions2)
            size = max(np.abs(balance.loads).max(), 1e-6)
            if balance.difference > 1e-3 * size or second.difference > 1e-3 * size:
                raise FrameInputError(f'A soma das reações não fechou com a das cargas em "{name}" (diferença de {max(balance.difference, second.difference):.3f} kN). O resultado não é confiável e não foi mostrado.')
            sway = lambda moves: max(float(np.hypot(v[0], v[1])) for v in moves.values()) * 1000
            a, b = sway(moves1), sway(moves2)
            has_side = any(c in factors for c in ('HX', 'HY'))
            results.append(CombinationResult(
                name=name, formula=' + '.join(f'{v:g}·{c}' for c, v in factors.items()).replace('+ -', '− ').replace('.', ','), balance=balance, second_order_balance=second,
                top_displacement_mm=a, second_order_mm=b, growth=b / a if has_side and a > .01 else None, stability_factor=factors_left[name],
                reactions={k: reactions2[k] for k in sorted(reactions2, key=lambda n: int(n[1:]))}, displacements={k: tuple(float(x) * 1000 for x in v) for k, v in moves1.items()}))
        ultimate = [n for n, _ in combos if n != 'Serviço']
        by_bar = defaultdict(list)
        for m in members.values():
            by_bar[m.bar].append(model.members[m.id])
        for bar, parts in by_bar.items():
            worst = None
            for name in ultimate:
                axial = max((abs(v), v) for p in parts for v in (p.max_axial(name), p.min_axial(name)))[1]
                top = lambda what, direction: max(abs(v) for p in parts for v in (getattr(p, 'max_' + what)(direction, name), getattr(p, 'min_' + what)(direction, name)))
                row = BarForces(bar=bar, combination=name, axial=float(axial), shear=float(top('shear', 'Fy')), moment=float(top('moment', 'Mz')), moment_side=float(top('moment', 'My')))
                if worst is None or max(row.moment, row.moment_side) > max(worst.moment, worst.moment_side):
                    worst = row
            forces.append(worst)
    concrete = request.columns.kind == 'concrete' or request.beams.kind == 'concrete'
    describe = lambda c: f'E = {c.values()[0] / 1e6:.1f} GPa' + (f' (concreto, fck {c.fck:g} MPa)' if c.kind == 'concrete' else ' (aço)' if c.kind == 'steel' else ' (informado)')
    return FrameResult(
        combinations=results, forces=forces, load_summary=summary, linear_model=linear, confirmed_by=request.confirmed_by.strip(),
        hypotheses=[
            'Barras elásticas e ligações rígidas entre pilares e vigas. O plano de cálculo é o topo das vigas.',
            'O eixo da viga vai até o eixo do pilar. Excentricidades e trechos rígidos não entram na conta.',
            'Paredes, lajes e escadas do IFC não dão rigidez. A laje só entra como carga.',
            'A carga da laje vai para a viga mais próxima (45° num painel retangular) e é espalhada por igual no trecho. O momento no meio dessas vigas pode ser até um terço maior com a forma real da carga.',
            f'Rigidez reduzida: {request.column_stiffness:g} nos pilares e {request.beam_stiffness:g} nas vigas, para representar a fissuração.',
            f'Pilares com {describe(request.columns)}; vigas com {describe(request.beams)}.',
            'A segunda ordem é a global (P-Δ). A curvatura de cada pilar entre os andares (P-δ) não entra.',
            'As forças horizontais são as que a pessoa informou. O programa não calcula vento, desaprumo nem sismo.',
        ],
        formulas=['K·u = F, com 6 deslocamentos por nó', '(K + Kg)·u = F, em que Kg vem da força normal da primeira ordem', 'Conferência: soma das cargas + soma das reações = 0 em X, Y e Z',
                  *(['Eci = αE · 5600 · √fck até 50 MPa; Eci = 21500 · αE · (fck/10 + 1,25)^(1/3) acima'] if concrete else [])],
        sources=[f'Apoios e cargas conferidos por {request.confirmed_by.strip()}.', 'Seções e posições medidas na geometria do IFC.',
                 *(['Módulo do concreto e reduções de rigidez: NBR 6118, itens 8.2.8 e 15.7.3, transcritos para conferir.'] if concrete else [])])
