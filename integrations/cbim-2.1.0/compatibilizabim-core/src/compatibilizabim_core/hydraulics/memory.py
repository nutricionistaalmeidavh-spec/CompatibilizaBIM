"""Transforma o cálculo de água ou de esgoto na memória que vai para o PDF."""
from __future__ import annotations

from html import escape

from ..memory import MemoryDocument, MemorySection, MemoryTable
from ..memory.document import number
from . import tables
from .network import PipeNetwork
from .sewer import SewerRequest, SewerResult
from .water import WaterRequest, WaterResult


def network_svg(network: PipeNetwork, stretches: set[str] | None = None, highlight: str | None = None) -> str:
    """Planta da rede com os mesmos números das tabelas."""
    chosen = [s for s in network.stretches.values() if stretches is None or s.id in stretches]
    xs = [x for s in chosen for x, _ in s.path] or [0, 1]
    ys = [y for s in chosen for _, y in s.path] or [0, 1]
    size = max(max(xs) - min(xs), max(ys) - min(ys), .5)
    k, margin = 1000 / size, 40

    def at(x, y):
        return (x - min(xs)) * k + margin, (max(ys) - y) * k + margin
    width, height = (max(xs) - min(xs)) * k + 2 * margin, (max(ys) - min(ys)) * k + 2 * margin
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.1f} {height:.1f}" font-family="Libertinus Serif">']
    for s in chosen:
        out.append('<polyline fill="none" stroke="#1d5fa8" stroke-width="3" points="' + ' '.join('{:.1f},{:.1f}'.format(*at(*q)) for q in s.path) + '"/>')
    many = len(chosen) > 60
    for s in chosen:
        (ax, ay), (bx, by) = at(*s.path[(len(s.path) - 1) // 2]), at(*s.path[(len(s.path) - 1) // 2 + 1])
        if not many:
            out.append(f'<text x="{(ax + bx) / 2 + 5:.1f}" y="{(ay + by) / 2 - 5:.1f}" font-size="16" fill="#1d5fa8">{escape(s.id)}</text>')
    for n in {n for s in chosen for n in (s.a, s.b)}:
        x, y = at(network.points[n].x, network.points[n].y)
        color = '#b3261e' if n == highlight else '#222222'
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{5 if not many else 3}" fill="{color}"/>'
                   f'<text x="{x + 7:.1f}" y="{y + 16:.1f}" font-size="{16 if not many else 10}" fill="{color}">{escape(n)}</text>')
    return ''.join(out) + '</svg>'


def _by_note(rows) -> list[str]:
    """Um aviso por linha, com todos os trechos em que ele aparece."""
    grouped: dict[str, list[str]] = {}
    for name, notes in rows:
        for note in notes:
            grouped.setdefault(note, []).append(name)
    return [f'{note}: {", ".join(names)}.' for note, names in grouped.items()] or ['Nenhum limite informado foi ultrapassado.']


def _sections(result, extra) -> list[MemorySection]:
    return [MemorySection(title='Hipóteses', items=result.hypotheses), MemorySection(title='Fórmulas', items=result.formulas), *extra,
            MemorySection(title='Origem dos valores de tabela', items=result.sources)]


def _left_out(result) -> list[MemorySection]:
    if not result.out_of_calculation:
        return []
    return [MemorySection(title='O que ficou de fora', paragraphs=[f'{len(result.out_of_calculation)} trecho(s) do desenho não entraram na conta: '
                                                                   + ', '.join(result.out_of_calculation) + '.'])]


def water_memory(project_name: str, network: PipeNetwork, request: WaterRequest, result: WaterResult) -> MemoryDocument:
    notes = _by_note([*((p.point, p.notes) for p in result.points), *((r.id, r.notes) for r in result.stretches)])
    worst = result.points[0]
    summary = [f'O ponto com menos folga é {worst.point} ({worst.name}): {number(worst.pressure_mca)} mca, para um mínimo informado de {number(worst.min_pressure_mca)} mca.',
               f'Vazão na saída da alimentação: {number(result.total_flow_lps, 3)} L/s.']
    if result.check_difference_mca is not None:
        summary.append(f'Refiz a conta das pressões por fora do EPANET. A maior diferença foi de {number(result.check_difference_mca, 3)} mca.')
    source = request.source
    inputs = MemorySection(title='Entradas', tables=[
        MemoryTable(title='Alimentação e limites informados', columns=['Dado', 'Valor'], widths=[2, 3], rows=[
            ['Ponto de alimentação', source.point], ['Nível da água', f'{number(source.water_level_m)} m'],
            ['Material do tubo', request.material], ['Velocidade máxima', f'{number(request.max_velocity_ms)} m/s'],
            ['Pressão parada máxima', f'{number(request.max_static_mca)} mca']]),
        MemoryTable(title='Pontos de uso', columns=['Ponto', 'Aparelho', 'Quantidade', 'Cota (m)', 'Mínimo (mca)'], widths=[1, 3, 1, 1, 1], rows=[
            [p.point, p.name, str(next(f.quantity for f in request.fixtures if f.point == p.point)), number(p.elevation_m), number(p.min_pressure_mca)]
            for p in sorted(result.points, key=lambda p: int(p.point[1:]) if p.point[1:].isdigit() else 0)])])
    used = {r.id for r in result.stretches}
    results = MemorySection(title='Resultados', tables=[
        MemoryTable(title='Pressão em cada ponto', columns=['Ponto', 'Aparelho', 'Parada (mca)', 'Em uso (mca)', 'Mínimo (mca)'], widths=[1, 3, 1, 1, 1],
                    rows=[[p.point, p.name, number(p.static_mca), number(p.pressure_mca), number(p.min_pressure_mca)] for p in result.points]),
        MemoryTable(title='Trechos', columns=['Trecho', 'De', 'Para', 'L (m)', 'Ø nominal', 'Ø interno', 'Origem da bitola', 'ΣP', 'Q (L/s)', 'v (m/s)', 'h tubo (m)', 'ΣK', 'h peças (m)'],
                    widths=[1.1, .9, .9, 1, 1.1, 1.1, 2.1, .8, 1, 1, 1, .8, 1],
                    rows=[[r.id, r.from_point, r.to_point, number(r.length_m), f'{r.nominal_mm:g}', number(r.internal_mm, 1), r.diameter_origin, number(r.weight, 1),
                           number(r.flow_lps, 3), number(r.velocity_ms), number(r.friction_loss_mca, 3), number(r.k_total, 1), number(r.local_loss_mca, 3)] for r in result.stretches]),
        MemoryTable(title='Peças com perda localizada', columns=['Trecho', 'Peças'], widths=[1, 7], rows=[[r.id, ', '.join(r.fittings)] for r in result.stretches if r.fittings])])
    return MemoryDocument(title=f'Memória de cálculo: {result.system}', subtitle=project_name, facts=[('Projeto', project_name), ('Motor de cálculo', result.engine)], sections=[
        MemorySection(title='Resumo', items=summary), MemorySection(title='Pontos de atenção', items=notes),
        MemorySection(title='Planta da rede calculada', svg=network_svg(network, used, source.point)),
        inputs, *_sections(result, [results]), *_left_out(result)])


def sewer_memory(project_name: str, network: PipeNetwork, request: SewerRequest, result: SewerResult) -> MemoryDocument:
    notes = _by_note((r.id, r.notes) for r in result.stretches)
    percent = {r.id: 'vertical' if r.role == 'Tubo de queda' else 'não informada' if r.slope is None else f'{number(100 * r.slope)}%' for r in result.stretches}
    fixtures: dict[str, list[str]] = {}
    for f in request.fixtures:
        name = f.name or tables.SEWER_FIXTURES.get(f.kind, (f.kind,))[0]
        units = tables.SEWER_FIXTURES.get(f.kind, (None, 0))[1] if f.units is None else f.units
        fixtures.setdefault((name, f'{units:g}'), []).append(f'{f.quantity} x {f.point}' if f.quantity > 1 else f.point)
    inputs = MemorySection(title='Entradas', tables=[
        MemoryTable(title='Saída e limites informados', columns=['Dado', 'Valor'], widths=[2, 3], rows=[
            ['Ponto de saída', result.outlet], ['Cota do fundo na saída', 'não informada' if request.outlet_invert_m is None else f'{number(request.outlet_invert_m)} m'],
            ['Declividade onde o desenho não diz', 'não informada' if request.default_slope is None else f'{number(100 * request.default_slope)}%'],
            ['Declividade mínima por bitola', '; '.join(f'até Ø{d:g}: {number(100 * v)}%' for d, v in sorted(request.min_slopes.items()))]]),
        MemoryTable(title='Aparelhos', columns=['Aparelho', 'Unidades de cada', 'Pontos'], widths=[2, 1, 5], rows=[[*k, ', '.join(v)] for k, v in fixtures.items()])])
    results = MemorySection(title='Resultados', paragraphs=[f'Soma na saída: {result.total_units:g} unidades de Hunter.'], tables=[
        MemoryTable(title='Trechos', columns=['Trecho', 'De', 'Para', 'Tipo', 'L (m)', 'Unidades', 'Limite', 'Ø', 'Origem da bitola', 'Declividade', 'Origem da declividade', 'Desnível (m)', 'Fundo de (m)', 'Fundo até (m)'],
                    widths=[1, .9, .9, 1.4, .9, 1.2, .9, .7, 1.7, 1.4, 1.8, 1.2, 1, 1],
                    rows=[[r.id, r.from_point, r.to_point, r.role, number(r.length_m), f'{r.units:g}', '-' if r.limit_units is None else f'{r.limit_units:g}',
                           '-' if r.nominal_mm is None else f'{r.nominal_mm:g}', r.diameter_origin, percent[r.id], r.slope_origin,
                           '-' if r.drop_m is None else number(r.drop_m, 3), '-' if r.invert_from_m is None else number(r.invert_from_m),
                           '-' if r.invert_to_m is None else number(r.invert_to_m)] for r in result.stretches])])
    extra = [results]
    if result.unassigned_points:
        extra.append(MemorySection(title='Pontas sem aparelho', paragraphs=[', '.join(result.unassigned_points) + '.']))
    return MemoryDocument(title=f'Memória de cálculo: {result.system}', subtitle=project_name, facts=[('Projeto', project_name), ('Motor de cálculo', result.engine)], sections=[
        MemorySection(title='Pontos de atenção', items=notes),
        MemorySection(title='Planta da rede calculada', svg=network_svg(network, {r.id for r in result.stretches}, result.outlet)),
        inputs, *_sections(result, extra), *_left_out(result)])
