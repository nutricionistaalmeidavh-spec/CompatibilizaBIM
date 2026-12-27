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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='georef')
    parser.add_argument('--ifc', required=True)
    parser.add_argument('--request', required=True)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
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
