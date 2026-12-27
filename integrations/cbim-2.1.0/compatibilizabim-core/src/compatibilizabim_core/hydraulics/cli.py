"""Porta de entrada do aplicativo: rede, cálculo e memória de um projeto já convertido.

O pedido chega num arquivo JSON e a resposta sai como JSON na saída padrão.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from ..commercial.workspace import WorkspaceStore
from . import tables
from .memory import sewer_memory, water_memory
from .network import HydraulicInputError, build_network
from .sewer import SewerRequest, calculate_sewer
from .water import WaterRequest, calculate_water

SYSTEMS = {'cold_water': 'Água fria', 'hot_water': 'Água quente', 'sanitary': 'Esgoto sanitário'}


def _options() -> dict:
    return {
        'water': [{'id': k, 'name': n, 'weight': w, 'flow_lps': q, 'min_pressure_mca': p} for k, (n, w, q, p) in tables.WATER_FIXTURES.items()],
        'sewer': [{'id': k, 'name': n, 'units': u, 'min_diameter_mm': d} for k, (n, u, d) in tables.SEWER_FIXTURES.items()],
        'materials': [{'id': k, 'roughness_mm': e, 'hazen_c': c} for k, (e, c) in tables.MATERIALS.items()],
        'sources': [tables.WATER_FIXTURES_SOURCE, tables.SEWER_FIXTURES_SOURCE],
    }


def execute(workspace: str | Path, body: dict) -> dict:
    store = WorkspaceStore(workspace)
    system = body.get('system')
    if system not in SYSTEMS:
        raise HydraulicInputError('Escolha água fria, água quente ou esgoto.')
    project = store.load_project()
    digest = hashlib.sha256(store.project_path().read_bytes()).hexdigest()
    network = build_network(project, system)
    saved = store.root / 'reports' / f'calculo-{system}.json'
    action = body.get('action')
    if action == 'network':
        previous = None
        if saved.is_file():
            stored = json.loads(saved.read_text(encoding='utf-8'))
            # Os números dos pontos só valem para o mesmo modelo.
            previous = stored if stored.get('project_sha256') == digest else None
        return {'network': network.model_dump(), 'options': _options(), 'previous': previous}
    if action not in {'calculate', 'memory'}:
        raise HydraulicInputError('Pedido de cálculo desconhecido.')
    data = {**(body.get('request') or {})}
    if system == 'sanitary':
        request = SewerRequest.model_validate(data)
        result = calculate_sewer(network, request)
        build = sewer_memory
    else:
        request = WaterRequest.model_validate({**data, 'system': system})
        result = calculate_water(network, request)
        build = water_memory
    record = {'project_sha256': digest, 'request': request.model_dump(mode='json'), 'result': result.model_dump(mode='json')}
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
    if action == 'calculate':
        return {'result': record['result']}
    from ..memory import render_pdf
    pdf = render_pdf(build(project.name, network, request, result), store.root / 'reports' / f'memoria-{system}.pdf')
    return {'result': record['result'], 'pdf': str(pdf)}


def self_test() -> dict:
    """Uma rede pequena do começo ao PDF: mostra que o EPANET e o Typst funcionam neste computador."""
    import tempfile

    from ..memory import build_identity, render_pdf
    from .network import NetworkPoint, PipeNetwork, Stretch
    points = {'P1': (0., 0.), 'P2': (10., 0.), 'P3': (10., 5.)}
    network = PipeNetwork(system='cold_water', name='Água fria', points={k: NetworkPoint(id=k, x=x, y=y, z=0) for k, (x, y) in points.items()}, stretches={
        'T1': Stretch(id='T1', a='P1', b='P2', length_m=10, nominal_mm=32, path=[points['P1'], points['P2']]),
        'T2': Stretch(id='T2', a='P2', b='P3', length_m=5, nominal_mm=25, path=[points['P2'], points['P3']])})
    request = WaterRequest(source={'point': 'P1', 'water_level_m': 5}, fixtures=[{'point': 'P3', 'kind': 'shower'}])
    result = calculate_water(network, request)
    with tempfile.TemporaryDirectory(prefix='cbim-teste-') as folder:
        size = render_pdf(water_memory('Autoteste', network, request, result), Path(folder, 'memória.pdf')).stat().st_size
    return {'pressure_mca': result.points[0].pressure_mca, 'check_difference_mca': result.check_difference_mca, 'pdf_bytes': size, **build_identity()}


def _explain(error: ValidationError) -> str:
    first = error.errors()[0]
    where = '.'.join(str(p) for p in first['loc'])
    return f'Entrada fora do que o cálculo aceita em "{where}": {first["msg"]}'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='hydraulics')
    parser.add_argument('--workspace')
    parser.add_argument('--request')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)
    if not args.self_test and not (args.workspace and args.request):
        parser.error('informe --workspace e --request')
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    if args.self_test:
        print(json.dumps({'ok': True, **self_test()}, ensure_ascii=False))
        return 0
    try:
        answer = {'ok': True, **execute(args.workspace, json.loads(Path(args.request).read_text(encoding='utf-8')))}
    except HydraulicInputError as error:
        answer = {'ok': False, 'error': str(error), 'items': error.items}
    except ValidationError as error:
        answer = {'ok': False, 'error': _explain(error), 'items': []}
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
