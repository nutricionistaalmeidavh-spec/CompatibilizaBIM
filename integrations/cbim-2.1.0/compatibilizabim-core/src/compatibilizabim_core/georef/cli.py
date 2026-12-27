"""Porta de entrada do aplicativo: confere um IFC para troca e grava uma cópia com a posição no mapa."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from .ifc import GeorefError, GeorefRequest, georeference_copy, inspect_model, open_model
from .utm import ZONES, central_meridian, crs_name


def options() -> list[dict]:
    order = sorted(ZONES, key=lambda c: (ZONES[c][1] == 'N', ZONES[c][0]))
    return [{'id': f'EPSG:{c}', 'name': crs_name(f'EPSG:{c}'), 'meridian': central_meridian(f'EPSG:{c}')} for c in order]


def execute(source: Path, body: dict) -> dict:
    if body.get('action') == 'inspect':
        return {'inspection': inspect_model(open_model(source)).model_dump(mode='json'), 'options': options()}
    if body.get('action') == 'write':
        request = GeorefRequest.model_validate(body.get('request') or {})
        inspection, ratio = georeference_copy(source, Path(body['output']), request)
        return {'inspection': inspection.model_dump(mode='json'), 'distance_ratio': ratio}
    raise GeorefError('Pedido desconhecido.')


def self_test() -> dict:
    """Grava um terreno num IFC, amarra ao mapa e lê de volta: prova que o motor instalado está inteiro."""
    import tempfile

    from cbim_sdk import CBIMProject
    from cbim_sdk.models import Column, Point3D, Site

    from ..ifc import IFCBridge
    project = CBIMProject(name='Teste', sites=[Site(name='Terreno')], elements=[Column(name='P1', center=Point3D(x=1, y=1, z=0), width=.2, depth=.4, height=3)])
    with tempfile.TemporaryDirectory() as folder:
        source = IFCBridge().export(project, Path(folder) / 'a.ifc')
        body = {'action': 'write', 'output': str(Path(folder) / 'b.ifc'), 'request': {'crs': 'EPSG:31983', 'mode': 'angle', 'angle_deg': 30, 'first': {'x': 0, 'y': 0, 'easting': 208188.493, 'northing': 7655620.949}}}
        found = execute(source, body)['inspection']
    if abs(found['easting'] - 208188.493) > .001 or abs(found['latitude'] + 21.1775) > 1e-6:
        raise SystemExit('A posição lida de volta não é a gravada.')
    return {'latitude': found['latitude'], 'longitude': found['longitude']}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='georef')
    parser.add_argument('--ifc')
    parser.add_argument('--request')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)
    if not args.self_test and not (args.ifc and args.request):
        parser.error('informe --ifc e --request')
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    if args.self_test:
        print(json.dumps({'ok': True, **self_test()}, ensure_ascii=False))
        return 0
    try:
        answer = {'ok': True, **execute(Path(args.ifc), json.loads(Path(args.request).read_text(encoding='utf-8')))}
    except GeorefError as error:
        answer = {'ok': False, 'error': str(error)}
    except ValidationError as error:
        first = error.errors()[0]
        answer = {'ok': False, 'error': f'Valor fora do aceito em "{".".join(str(p) for p in first["loc"])}": {first["msg"]}'}
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
