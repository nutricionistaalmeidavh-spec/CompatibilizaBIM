"""Água fria e quente: vazão, velocidade, perda de carga e pressão em cada ponto, com o EPANET.

A vazão provável não se soma de trecho em trecho. Para o EPANET resolver a rede com ela, cada derivação
recebe a diferença entre a vazão que chega e as que saem; assim todo trecho fica com a vazão do método.
"""
from __future__ import annotations

import contextlib
import math
import tempfile
from collections import defaultdict
from typing import Literal

from pydantic import Field

from . import tables
from .network import DIAMETER_ORIGIN, HydraulicInputError, HydraulicModel, PipeNetwork, Stretch, _plain

VISCOSITY = 1.022e-6  # m²/s, água a 20 °C, o mesmo valor do EPANET
GRAVITY = 9.81
STRAIGHT_DEG = 30


class WaterSource(HydraulicModel):
    point: str
    water_level_m: float
    # Descida do reservatório até o primeiro ponto desenhado, quando ela não está no desenho.
    extra_length_m: float = Field(default=0, ge=0, le=500)
    extra_diameter_mm: float | None = Field(default=None, gt=0, le=1000)


class WaterFixture(HydraulicModel):
    point: str
    kind: str
    name: str | None = None
    weight: float | None = Field(default=None, ge=0, le=1000)
    flow_lps: float | None = Field(default=None, ge=0, le=100)
    # Cota do ponto de uso. Se for diferente da do tubo desenhado, a diferença entra como tubo vertical.
    elevation_m: float | None = None
    min_pressure_mca: float | None = Field(default=None, ge=0, le=100)
    quantity: int = Field(default=1, ge=1, le=200)


class WaterRequest(HydraulicModel):
    system: Literal['cold_water', 'hot_water'] = 'cold_water'
    source: WaterSource
    fixtures: list[WaterFixture] = Field(min_length=1, max_length=2000)
    # probable: 0,3 x raiz da soma dos pesos. simultaneous: todos os pontos da lista abertos juntos.
    demand: Literal['probable', 'simultaneous'] = 'probable'
    formula: Literal['darcy', 'hazen'] = 'darcy'
    material: str = 'PVC'
    roughness_mm: float | None = Field(default=None, gt=0, le=10)
    hazen_c: float | None = Field(default=None, ge=40, le=170)
    internal_diameters_mm: dict[float, float] = Field(default_factory=dict)
    loss_coefficients: dict[str, float] = Field(default_factory=dict)
    diameters_mm: dict[str, float] = Field(default_factory=dict)
    # Trechos que a pessoa tirou do cálculo, como um desvio que fica fechado.
    excluded: list[str] = Field(default_factory=list, max_length=2000)
    max_velocity_ms: float = Field(default=3, gt=0, le=20)
    max_static_mca: float = Field(default=40, gt=0, le=500)


class WaterStretchResult(HydraulicModel):
    id: str
    from_point: str
    to_point: str
    length_m: float
    nominal_mm: float
    internal_mm: float
    diameter_origin: str
    weight: float
    flow_lps: float
    velocity_ms: float
    unit_loss: float
    friction_loss_mca: float
    local_loss_mca: float
    k_total: float
    fittings: list[str]
    notes: list[str] = Field(default_factory=list)


class WaterPointResult(HydraulicModel):
    point: str
    name: str
    elevation_m: float
    static_mca: float
    pressure_mca: float
    min_pressure_mca: float
    notes: list[str] = Field(default_factory=list)


class WaterResult(HydraulicModel):
    kind: Literal['water'] = 'water'
    system: str
    stretches: list[WaterStretchResult]
    points: list[WaterPointResult]
    worst_point: str
    total_weight: float
    total_flow_lps: float
    hypotheses: list[str]
    formulas: list[str]
    sources: list[str]
    engine: str
    # Maior diferença de pressão entre o EPANET e a conta direta, só em rede sem anel.
    check_difference_mca: float | None = None
    out_of_calculation: list[str] = Field(default_factory=list)


def _material(name: str) -> tuple[str, tuple[float, float]]:
    plain = _plain(name)
    for code, values in tables.MATERIALS.items():
        if code in plain:
            return code, values
    raise HydraulicInputError(f'Não conheço a rugosidade de "{name}". Informe a rugosidade ou o coeficiente C.')


def friction_factor(reynolds: float, relative_roughness: float) -> float:
    """Colebrook-White no regime turbulento, 64/Re no laminar, reta entre os dois."""
    if reynolds <= 0:
        return 0
    if reynolds < 2000:
        return 64 / reynolds
    if reynolds < 4000:
        low, high = 64 / 2000, friction_factor(4000, relative_roughness)
        return low + (high - low) * (reynolds - 2000) / 2000
    root = 8.
    for _ in range(30):
        root = -2 * math.log10(relative_roughness / 3.7 + 2.51 * root / reynolds)
    return 1 / root ** 2


def _unit_loss(flow_m3s: float, diameter_m: float, request: WaterRequest, roughness_mm: float, hazen_c: float) -> float:
    if request.formula == 'hazen':
        return 10.667 * flow_m3s ** 1.852 / (hazen_c ** 1.852 * diameter_m ** 4.871)
    velocity = 4 * flow_m3s / (math.pi * diameter_m ** 2)
    return friction_factor(velocity * diameter_m / VISCOSITY, roughness_mm / 1000 / diameter_m) * velocity ** 2 / (2 * GRAVITY * diameter_m)


class _Pipe:
    def __init__(self, id, a, b, length, internal_m, k, stretch: Stretch | None, notes=()):
        self.id, self.a, self.b, self.length, self.internal_m, self.k, self.stretch, self.notes = id, a, b, length, internal_m, k, stretch, list(notes)
        self.used: list[str] = []


def _tree(pipes: list[_Pipe], root: str) -> tuple[dict[str, tuple[str, _Pipe]], list[str], list[str]]:
    """Pai de cada ponto a partir da origem, a ordem de visita e os trechos que fecham anel."""
    neighbours = defaultdict(list)
    for p in pipes:
        neighbours[p.a].append((p.b, p))
        neighbours[p.b].append((p.a, p))
    parent, order, looped, stack = {}, [root], [], [root]
    used = set()
    while stack:
        n = stack.pop()
        for other, p in neighbours[n]:
            if p.id in used:
                continue
            used.add(p.id)
            if other == root or other in parent:
                looped.append(p.id)
                continue
            parent[other] = (n, p)
            order.append(other)
            stack.append(other)
    return parent, order, looped


def _solve_epanet(pipes, demands_lps, elevations, root, level, request, roughness_mm, hazen_c):
    import wntr
    wn = wntr.network.WaterNetworkModel()
    # O WNTR guarda a rugosidade de Darcy-Weisbach em metros.
    rough = hazen_c if request.formula == 'hazen' else roughness_mm / 1000
    wn.options.hydraulic.headloss = 'H-W' if request.formula == 'hazen' else 'D-W'
    wn.options.hydraulic.accuracy = 1e-6
    wn.options.hydraulic.trials = 200
    wn.options.hydraulic.inpfile_units = 'LPS'
    wn.options.time.duration = 0
    wn.add_reservoir(root, base_head=level)
    for n, z in elevations.items():
        if n != root:
            wn.add_junction(n, base_demand=demands_lps.get(n, 0) / 1000, elevation=z)
    for p in pipes:
        wn.add_pipe(p.id, p.a, p.b, length=max(p.length, .01), diameter=p.internal_m, roughness=rough, minor_loss=p.k)
    # O EPANET não abre caminho com acento no Windows. Dentro da pasta, só o nome do arquivo chega a ele.
    with tempfile.TemporaryDirectory(prefix='cbim-agua-') as folder, contextlib.chdir(folder):
        results = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix='rede')
    head = results.node['head'].iloc[0]
    flow = results.link['flowrate'].iloc[0]
    return {n: float(head[n]) for n in elevations}, {p.id: float(flow[p.id]) for p in pipes}


def _direction(network: PipeNetwork, stretch: Stretch, point: str) -> tuple[float, float]:
    """Direção em que o trecho sai do ponto, em planta."""
    path = stretch.path if stretch.a == point else stretch.path[::-1]
    (x0, y0) = path[0]
    x1, y1 = next(((x, y) for x, y in path[1:] if math.dist((x, y), (x0, y0)) > .02), path[-1])
    size = math.dist((x0, y0), (x1, y1)) or 1
    return (x1 - x0) / size, (y1 - y0) / size


def calculate_water(network: PipeNetwork, request: WaterRequest) -> WaterResult:
    drawn, network = network, network.without(request.excluded)
    source = request.source
    if source.point not in network.points:
        raise HydraulicInputError('O ponto de alimentação não existe na rede.')
    seen = set()
    for f in request.fixtures:
        if f.point not in network.points:
            raise HydraulicInputError(f'O ponto {f.point} não existe na rede.')
        if f.point == source.point:
            raise HydraulicInputError('O ponto de alimentação não pode ser também ponto de uso.')
        if f.point in seen:
            raise HydraulicInputError(f'O ponto {f.point} aparece duas vezes. Use a quantidade.')
        if f.kind not in tables.WATER_FIXTURES and (f.weight is None or f.flow_lps is None):
            raise HydraulicInputError(f'Informe o peso e a vazão do aparelho em {f.point}.')
        seen.add(f.point)
    reached = network.reached_from(source.point)
    apart = [f.point for f in request.fixtures if f.point not in reached]
    if apart:
        raise HydraulicInputError('Há pontos de uso que não estão ligados à alimentação. Ligue os trechos no desenho ou na revisão.', apart)

    material, (roughness_mm, hazen_c) = _material(request.material) if request.roughness_mm is None or request.hazen_c is None else (request.material, (0, 0))
    roughness_mm, hazen_c = request.roughness_mm or roughness_mm, request.hazen_c or hazen_c
    coefficients = {k: v for k, (_, v) in tables.LOSS_COEFFICIENTS.items()} | request.loss_coefficients
    hypotheses, sources = [], [tables.LOSS_COEFFICIENTS_SOURCE, tables.MATERIALS_SOURCE]
    nominal_as_internal: set[float] = set()

    def internal(nominal):
        if nominal in request.internal_diameters_mm:
            return request.internal_diameters_mm[nominal]
        if material == 'PVC' and nominal in tables.INTERNAL_DIAMETERS:
            return tables.INTERNAL_DIAMETERS[nominal]
        nominal_as_internal.add(nominal)
        return nominal

    # Só os trechos no caminho até algum ponto de uso transportam água.
    stretches = [s for s in network.stretches.values() if s.a in reached]
    skeleton = [_Pipe(s.id, s.a, s.b, s.length_m, 1, 0, s) for s in stretches]
    parent, order, looped = _tree(skeleton, source.point)
    if looped:
        needed = {s.id for s in stretches}
        if request.demand == 'probable':
            raise HydraulicInputError('A rede tem anel, e a vazão provável por trecho só vale em rede ramificada. Tire do cálculo o trecho que fica fechado, ou use os pontos abertos ao mesmo tempo.', looped)
    else:
        needed = set()
        for f in request.fixtures:
            n = f.point
            while n in parent:
                n, p = parent[n]
                needed.add(p.id)
    missing = [s.id for s in stretches if s.id in needed and s.nominal_mm is None and s.id not in request.diameters_mm]
    if missing:
        raise HydraulicInputError('Há trechos sem bitola no caminho da água. Informe a bitola deles para calcular.', missing)

    elevations = {n: network.points[n].z for n in reached}
    pipes: list[_Pipe] = []
    origins = {}
    for s in stretches:
        if s.id not in needed:
            continue
        nominal = request.diameters_mm.get(s.id) or s.nominal_mm
        origins[s.id] = 'informed' if s.id in request.diameters_mm else s.diameter_origin
        pipe = _Pipe(s.id, s.a, s.b, s.length_m, internal(nominal) / 1000, sum(coefficients.get(k, 0) for k in s.fittings), s)
        pipe.nominal, pipe.used = nominal, list(s.fittings)
        pipes.append(pipe)
    touching = {n for p in pipes for n in (p.a, p.b)}
    root = source.point
    if source.extra_length_m:
        if source.extra_diameter_mm is None:
            raise HydraulicInputError('Informe a bitola da descida do reservatório.')
        root = 'RES'
        elevations[root] = source.water_level_m
        pipe = _Pipe('DESCIDA', root, source.point, source.extra_length_m, internal(source.extra_diameter_mm) / 1000, 0, None)
        pipe.nominal = source.extra_diameter_mm
        origins[pipe.id] = 'informed'
        pipes.append(pipe)
        hypotheses.append(f'A descida do reservatório até {source.point} não está no desenho: usei {source.extra_length_m:g} m, como informado.')
    uses = {}
    for f in request.fixtures:
        name, weight, flow, minimum = tables.WATER_FIXTURES.get(f.kind, (f.name or f.kind, 0, 0, 0))
        weight = (weight if f.weight is None else f.weight) * f.quantity
        flow = (flow if f.flow_lps is None else f.flow_lps) * f.quantity
        point = f.point
        z = network.points[point].z
        if f.elevation_m is not None and abs(f.elevation_m - z) > .005:
            # O aparelho fica acima ou abaixo do tubo desenhado: o trecho vertical não aparece em planta.
            feeder = next(p for p in pipes if point in (p.a, p.b))
            drop = _Pipe(f'V-{point}', point, f'{point}-uso', abs(f.elevation_m - z), feeder.internal_m, coefficients.get('elbow_90', 0), None)
            drop.nominal, drop.used = feeder.nominal, ['elbow_90']
            origins[drop.id] = origins.get(feeder.id, 'missing')
            pipes.append(drop)
            point, z = drop.b, f.elevation_m
            elevations[point] = z
        uses[point] = (f, f.name or name, weight, flow, minimum if f.min_pressure_mca is None else f.min_pressure_mca, z)
    if any(p.id.startswith('V-') for p in pipes):
        hypotheses.append('Onde a cota do aparelho é diferente da do tubo, somei um trecho vertical com a mesma bitola e um joelho.')
    elevations = {n: z for n, z in elevations.items() if n in touching or n == root or any(n in (p.a, p.b) for p in pipes)}

    parent, order, looped = _tree(pipes, root)
    weights, demands = defaultdict(float), {}
    if request.demand == 'probable':
        for n in reversed(order):
            if n in uses:
                weights[n] += uses[n][2]
            if n in parent:
                weights[parent[n][0]] += weights[n]
        flow_into = {n: .3 * math.sqrt(weights[n]) for n in order}
        for n in order:
            if n != root:
                demands[n] = flow_into[n] - sum(flow_into[c] for c, (up, _) in parent.items() if up == n)
        total_flow = flow_into[root]
    else:
        demands = {n: use[3] for n, use in uses.items()}
        total_flow = sum(demands.values())

    level = source.water_level_m
    heads, flows = _solve_epanet(pipes, demands, elevations, root, level, request, roughness_mm, hazen_c)
    # O tê perde mais na saída lateral. O sentido só se conhece depois da primeira solução.
    incoming = {}
    for p in pipes:
        if abs(flows[p.id]) > 1e-9:
            incoming.setdefault(p.b if flows[p.id] > 0 else p.a, p)
    for p in pipes:
        up = p.a if flows[p.id] >= 0 else p.b
        kind = network.junction_fittings.get(up)
        came = incoming.get(up)
        if p.stretch is None or came is None or came.stretch is None or kind is None:
            continue
        if kind == 'tee':
            ax, ay = _direction(network, came.stretch, up)
            bx, by = _direction(network, p.stretch, up)
            kind = 'tee_run' if -(ax * bx + ay * by) >= math.cos(math.radians(STRAIGHT_DEG)) else 'tee_branch'
        p.k += coefficients.get(kind, 0)
        p.used.append(kind)
    heads, flows = _solve_epanet(pipes, demands, elevations, root, level, request, roughness_mm, hazen_c)

    rows, friction_total = [], {}
    names = {k: n for k, (n, _) in tables.LOSS_COEFFICIENTS.items()}
    order_of = {n: i for i, n in enumerate(order)}
    for p in sorted(pipes, key=lambda p: min(order_of.get(p.a, 0), order_of.get(p.b, 0))):
        flow = abs(flows[p.id])
        up, down = (p.a, p.b) if flows[p.id] >= 0 else (p.b, p.a)
        velocity = 4 * flow / (math.pi * p.internal_m ** 2)
        local = p.k * velocity ** 2 / (2 * GRAVITY)
        friction = max(0., abs(heads[p.a] - heads[p.b]) - local)
        friction_total[p.id] = friction
        notes = [f'Velocidade acima de {request.max_velocity_ms:g} m/s, o limite informado'] if velocity > request.max_velocity_ms else []
        rows.append(WaterStretchResult(
            id=p.id, from_point=up, to_point=down, length_m=round(p.length, 3), nominal_mm=p.nominal, internal_mm=round(1000 * p.internal_m, 1),
            diameter_origin=DIAMETER_ORIGIN.get(origins[p.id], origins[p.id]), weight=round(weights[down], 3), flow_lps=round(1000 * flow, 4),
            velocity_ms=round(velocity, 3), unit_loss=round(friction / p.length if p.length else 0, 5), friction_loss_mca=round(friction, 4),
            local_loss_mca=round(local, 4), k_total=round(p.k, 3), fittings=[names.get(k, k) for k in p.used], notes=notes))
    points = []
    for n, (f, name, weight, flow, minimum, z) in uses.items():
        static, pressure = level - z, heads[n] - z
        notes = []
        if pressure < minimum:
            notes.append(f'Pressão abaixo de {minimum:g} mca, o mínimo informado para este ponto')
        if static > request.max_static_mca:
            notes.append(f'Pressão parada acima de {request.max_static_mca:g} mca, o limite informado')
        points.append(WaterPointResult(point=f.point, name=name, elevation_m=round(z, 3), static_mca=round(static, 3), pressure_mca=round(pressure, 3),
                                       min_pressure_mca=minimum, notes=notes))
    points.sort(key=lambda p: p.pressure_mca - p.min_pressure_mca)

    difference = None
    if not looped:
        direct = {root: level}
        for n in order[1:]:
            up, p = parent[n]
            q = abs(flows[p.id])
            v = 4 * q / (math.pi * p.internal_m ** 2)
            direct[n] = direct[up] - _unit_loss(q, p.internal_m, request, roughness_mm, hazen_c) * max(p.length, .01) - p.k * v ** 2 / (2 * GRAVITY)
        difference = round(max(abs(direct[n] - heads[n]) for n in uses), 4)

    if request.demand == 'probable':
        hypotheses.insert(0, 'A vazão de cada trecho é a provável, pela soma dos pesos dos aparelhos que ele atende.')
        sources.append(tables.WATER_FIXTURES_SOURCE)
        formulas = ['Vazão provável: Q = 0,3 · √ΣP, em L/s']
    else:
        hypotheses.insert(0, 'Todos os pontos da lista estão abertos ao mesmo tempo, com a vazão informada.')
        formulas = ['Vazão do trecho: soma das vazões dos pontos abertos depois dele']
    formulas += (['Perda distribuída (Darcy-Weisbach): h = f · (L/D) · v²/2g, com f de Colebrook-White na conferência e de Swamee-Jain no EPANET']
                 if request.formula == 'darcy' else ['Perda distribuída (Hazen-Williams): h = 10,667 · L · Q^1,852 / (C^1,852 · D^4,871)'])
    formulas += ['Perda localizada: h = K · v²/2g', 'Pressão no ponto: nível da água menos a cota do ponto menos as perdas até ele']
    hypotheses += [f'O nível da água no reservatório está na cota {level:g} m.',
                   f'Tubo de {request.material}, com ' + (f'rugosidade de {roughness_mm:g} mm.' if request.formula == 'darcy' else f'C = {hazen_c:g}.'),
                   'Água a 20 °C, regime permanente, tubo cheio.']
    if material == 'PVC' and any(p.nominal in tables.INTERNAL_DIAMETERS and p.nominal not in request.internal_diameters_mm for p in pipes):
        sources.append(tables.INTERNAL_DIAMETERS_SOURCE)
    if nominal_as_internal:
        hypotheses.append('Usei o diâmetro nominal como interno em ' + ', '.join(f'Ø{d:g}' for d in sorted(nominal_as_internal)) + ', porque o interno não foi informado.')
    if network.unknown_fittings:
        hypotheses.append(f'{network.unknown_fittings} peça(s) não identificada(s) no desenho entraram sem perda localizada.')
    if request.excluded:
        hypotheses.append('Tirados do cálculo por quem calculou: ' + ', '.join(request.excluded) + '.')
    outside = sorted((s.id for s in drawn.stretches.values() if s.id not in needed), key=lambda i: int(i[1:]))
    return WaterResult(
        system=network.name, stretches=rows, points=points, worst_point=points[0].point, total_weight=round(sum(u[2] for u in uses.values()), 3),
        total_flow_lps=round(total_flow, 4), hypotheses=hypotheses, formulas=formulas, sources=list(dict.fromkeys(sources)),
        engine='EPANET 2.2, pelo WNTR 1.5', check_difference_mca=difference, out_of_calculation=outside)
