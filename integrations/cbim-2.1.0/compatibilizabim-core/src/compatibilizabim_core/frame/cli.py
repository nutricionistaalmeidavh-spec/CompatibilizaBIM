"""Porta de entrada do aplicativo: abre o IFC, mostra o pórtico e calcula o que a pessoa confirmou.

O pedido chega num arquivo JSON e a resposta sai como JSON na saída padrão. O IFC só é lido.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

from pydantic import ValidationError

from .model import Bar, Frame, FrameInputError, FrameNode, Member, build_frame
from .solve import FrameRequest, calculate_frame


def _saved(folder: Path, digest: str) -> Path:
    return folder / f'portico-{digest[:32]}.json'


def execute(source: Path, folder: Path, body: dict) -> dict:
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    saved = _saved(folder, digest)
    action = body.get('action')
    if action not in {'open', 'calculate'}:
        raise FrameInputError('Pedido de cálculo desconhecido.')
    # A pessoa volta ao mesmo arquivo várias vezes: a leitura fica guardada pelo conteúdo dele.
    cache = folder / f'leitura-{digest[:32]}.json'
    frame = None
    if action == 'calculate' and cache.is_file():
        try:
            frame = Frame.model_validate_json(cache.read_text(encoding='utf-8'))
        except ValidationError:
            frame = None
    if frame is None:
        frame = build_frame(source)
        folder.mkdir(parents=True, exist_ok=True)
        cache.write_text(frame.model_dump_json(), encoding='utf-8')
    if action == 'open':
        previous = None
        if saved.is_file():
            try:
                previous = json.loads(saved.read_text(encoding='utf-8'))
            except json.JSONDecodeError:
                previous = None
        return {'frame': frame.model_dump(mode='json'), 'previous': previous}
    request = FrameRequest.model_validate(body.get('request') or {})
    result = calculate_frame(frame, request)
    record = {'ifc_sha256': digest, 'request': request.model_dump(mode='json'), 'result': result.model_dump(mode='json')}
    saved.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
    return {'result': record['result']}


def self_test() -> dict:
    """Pilar engastado de 3 m com força no topo: FL³/3EI, feito à mão, contra o PyNite."""
    side = .3
    inertia, height = side ** 4 / 12, 3.
    bar = dict(kind='column', a=(0, 0, 0), b=(0, 0, height), section='30×30 cm', area=side ** 2, iy=inertia, iz=inertia, j=2 * inertia, height=side, width=side, up=(1, 0, 0))
    frame = Frame(bars={'P1': Bar(id='P1', guid='', name='P1', **bar)}, nodes={'N1': FrameNode(id='N1', x=0, y=0, z=0), 'N2': FrameNode(id='N2', x=0, y=0, z=height)},
                  members={'P1.1': Member(id='P1.1', bar='P1', i='N1', j='N2', length=height)}, levels={'L1': {'id': 'L1', 'z': height}}, panels={},
                  suggested_supports=['N1'], free_ends=[], loose_bars=[], ignored={}, notices=[])
    material = {'kind': 'custom', 'E': 25e6, 'density': 25}
    result = calculate_frame(frame, FrameRequest(supports={'N1': 'fixed'}, supports_confirmed=True, loads_confirmed=True, confirmed_by='autoteste', columns=material, beams=material,
                                                 column_stiffness=1, beam_stiffness=1, levels={'L1': {'side_x': 10}}))
    found, hand = result.combinations[0].top_displacement_mm, 10 * height ** 3 / (3 * 25e6 * inertia) * 1000
    if not math.isclose(found, hand, rel_tol=1e-4):
        raise RuntimeError(f'pórtico de teste deu {found:.4f} mm e a conta à mão dá {hand:.4f} mm')
    return {'displacement_mm': found, 'hand_mm': hand}


def _explain(error: ValidationError) -> str:
    first = error.errors()[0]
    where = '.'.join(str(p) for p in first['loc'])
    return f'Entrada fora do que o cálculo aceita em "{where}": {first["msg"]}'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='frame')
    parser.add_argument('--ifc')
    parser.add_argument('--folder')
    parser.add_argument('--request')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)
    if not args.self_test and not (args.ifc and args.folder and args.request):
        parser.error('informe --ifc, --folder e --request')
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    if args.self_test:
        print(json.dumps({'ok': True, **self_test()}, ensure_ascii=False))
        return 0
    try:
        answer = {'ok': True, **execute(Path(args.ifc), Path(args.folder), json.loads(Path(args.request).read_text(encoding='utf-8')))}
    except FrameInputError as error:
        answer = {'ok': False, 'error': str(error), 'items': error.items}
    except ValidationError as error:
        answer = {'ok': False, 'error': _explain(error), 'items': []}
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
