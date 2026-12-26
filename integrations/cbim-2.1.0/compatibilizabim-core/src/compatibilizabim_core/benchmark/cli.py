"""cbim-gabarito: mede quantos tubos saem certos, inventados e perdidos."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cbim_sdk import CBIMProject

from ..cad.dxf import DXFImporter
from ..layers import apply_setup
from ..pipeline import CADToCBIMPipeline
from .answer_key import AnswerScore, score_project
from .known_drawings import Sheet, write_known_drawings
from .review_sheet import score_review_sheet, write_review_sheet


def convert_known(path: Path, sheet: Sheet) -> CBIMProject:
    document, levels = DXFImporter().read(path), None
    if sheet.setup:
        document, levels = apply_setup(document, sheet.setup), sheet.setup.levels(document.metadata['scale_to_m'])
    return CADToCBIMPipeline().run(document, levels=levels, include_fire=False)[2]


def measure_known(folder: Path) -> list[AnswerScore]:
    return [score_project(sheet.key, convert_known(path, sheet)) for _, path, sheet in write_known_drawings(folder)]


def _table(scores: list[AnswerScore]) -> str:
    rows = [('Desenho', 'Esperado', 'Certo', 'Perdido', 'Inventado', 'Outro sist.', 'Bitola errada', 'Sem bitola', 'Tubos certos', 'Conexões', 'Redes')]
    for s in scores:
        t = s.total
        rows.append((s.drawing, *(f'{v:.1f} m'.replace('.', ',') for v in (t.expected_m, t.correct_m, t.missing_m, t.invented_m, t.wrong_system_m,
                                                                          t.diameter_wrong_m + t.diameter_invented_m, t.diameter_missing_m)),
                     f'{t.correct_pipes} de {t.expected_pipes}', f'{t.correct_fittings} de {t.expected_fittings}' if t.expected_fittings else '',
                     f'{t.networks} de {t.expected_networks}' if t.expected_networks else ''))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return '\n'.join('  '.join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='cbim-gabarito', description='Conta tubos certos, inventados e perdidos')
    commands = parser.add_subparsers(dest='command', required=True)
    known = commands.add_parser('conhecidos', help='gera os desenhos de resposta conhecida, converte e mede')
    known.add_argument('--output', type=Path, required=True)
    sheet = commands.add_parser('planilha', help='prepara a conferência de um desenho real por uma pessoa')
    sheet.add_argument('--project', type=Path, required=True, help='arquivo .cbim.json da conversão')
    sheet.add_argument('--report', type=Path, help='arquivo .validation.json, para usar as unidades do desenho')
    sheet.add_argument('--output', type=Path, required=True)
    score = commands.add_parser('contar', help='conta as respostas de quem conferiu')
    score.add_argument('--sheet', type=Path, required=True)
    score.add_argument('--checked-by', required=True)
    args = parser.parse_args(argv)
    if args.command == 'conhecidos':
        scores = measure_known(args.output)
        (args.output / 'resultado.json').write_text(json.dumps([s.model_dump() for s in scores], ensure_ascii=False, indent=1), encoding='utf-8')
        print(_table(scores))
        return 0
    if args.command == 'planilha':
        scale = 1.
        if args.report:
            scale = float((json.loads(args.report.read_text(encoding='utf-8')).get('scale') or {}).get('scale_to_m') or 1)
        project = CBIMProject.model_validate_json(args.project.read_text(encoding='utf-8'))
        print('\n'.join(str(p) for p in write_review_sheet(project, args.output, scale_to_m=scale)))
        return 0
    try:
        result = score_review_sheet(args.sheet, args.checked_by)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(result.model_dump_json(indent=1))
    if not result.complete:
        print(f'Conferidos {result.answered_pipes} de {result.listed_pipes} tubos: o resultado vale só para os conferidos.', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
