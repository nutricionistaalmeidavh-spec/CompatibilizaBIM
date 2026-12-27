"""Conferência de um desenho real por uma pessoa.

O programa entrega a lista do que criou e um DXF para sobrepor no CAD. Quem confere marca cada tubo
e acrescenta os que faltaram. O gabarito é a resposta da pessoa; sem resposta, nada é contado.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

import ezdxf
from cbim_sdk import CBIMProject
from cbim_sdk.models import Pipe
from pydantic import BaseModel, ConfigDict, Field

COLUMNS = ['numero', 'sistema', 'bitola_mm', 'comprimento_m', 'x1', 'y1', 'x2', 'y2', 'resposta', 'bitola_certa_mm', 'id']
ANSWERS = {'certo': 'correct', 'inventado': 'invented', 'sistema errado': 'wrong_system', 'faltou': 'missing'}


class ReviewScore(BaseModel):
    model_config = ConfigDict(extra='forbid')
    checked_by: str
    listed_pipes: int
    answered_pipes: int
    listed_m: float
    answered_m: float
    pipes: dict[str, int] = Field(default_factory=dict)
    metres: dict[str, float] = Field(default_factory=dict)
    diameter_correct_m: float = 0
    diameter_wrong_m: float = 0
    diameter_missing_m: float = 0

    @property
    def complete(self) -> bool:
        return self.answered_pipes == self.listed_pipes


def _number(value: float) -> str:
    return f'{value:.3f}'.rstrip('0').rstrip('.').replace('.', ',')


def _parse(text: str | None) -> float | None:
    text = (text or '').strip().replace(',', '.')
    return float(text) if text else None


def _length(path) -> float:
    return sum(math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)) for a, b in zip(path, path[1:]))


def write_review_sheet(project: CBIMProject, folder: str | Path, *, scale_to_m: float = 1.0) -> tuple[Path, Path]:
    """Planilha para o Excel e DXF com o número de cada tubo, os dois nas unidades do desenho original."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    systems = {s.id: s.name for s in project.systems}
    pipes = sorted((e for e in project.elements if isinstance(e, Pipe)), key=lambda e: (systems.get(e.system_id, ''), -_length(e.path), e.id))
    sheet, overlay = folder / 'conferencia.csv', folder / 'conferencia.dxf'
    doc = ezdxf.new('R2018')
    space = doc.modelspace()
    colors = {}
    # utf-8-sig e ponto e vírgula: abre certo no Excel em português com dois cliques.
    with sheet.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream, delimiter=';')
        writer.writerow(COLUMNS)
        for number, pipe in enumerate(pipes, 1):
            name = systems.get(pipe.system_id, 'Sem sistema')
            layer = f'CONFERENCIA - {name}'
            if layer not in colors:
                colors[layer] = 1 + len(colors) % 6
                doc.layers.add(layer, color=colors[layer])
            points = [(q.x / scale_to_m, q.y / scale_to_m) for q in pipe.path]
            space.add_lwpolyline(points, dxfattribs={'layer': layer})
            (x1, y1), (x2, y2) = max(zip(points, points[1:]), key=lambda leg: math.dist(*leg))
            space.add_text(str(number), height=.12 / scale_to_m, dxfattribs={'layer': layer, 'insert': ((x1 + x2) / 2, (y1 + y2) / 2)})
            writer.writerow([number, name, '' if pipe.diameter is None else _number(1000 * pipe.diameter), _number(_length(pipe.path)),
                             *(_number(v) for v in (*points[0], *points[-1])), '', '', pipe.id])
    doc.saveas(overlay)
    return sheet, overlay


def score_review_sheet(path: str | Path, checked_by: str) -> ReviewScore:
    if not checked_by.strip():
        raise ValueError('Informe quem conferiu')
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter=';'))
    if not rows or 'resposta' not in rows[0]:
        raise ValueError('A planilha não tem a coluna resposta')
    score = ReviewScore(checked_by=checked_by.strip(), listed_pipes=0, answered_pipes=0, listed_m=0, answered_m=0,
                        pipes=dict.fromkeys(ANSWERS.values(), 0), metres=dict.fromkeys(ANSWERS.values(), 0.))
    for line, row in enumerate(rows, 2):
        answer = (row.get('resposta') or '').strip().lower()
        length = _parse(row.get('comprimento_m'))
        ours = bool((row.get('id') or '').strip())
        if not ours and not answer and length is None:
            continue
        if answer and answer not in ANSWERS:
            raise ValueError(f'Linha {line}: resposta "{answer}" não existe. Use {", ".join(ANSWERS)}.')
        if ours == (answer == 'faltou'):
            raise ValueError(f'Linha {line}: "faltou" vale só para tubo acrescentado por quem conferiu, e todo tubo acrescentado leva "faltou"')
        if length is None or length <= 0:
            raise ValueError(f'Linha {line}: informe o comprimento em metros')
        if ours:
            score.listed_pipes += 1
            score.listed_m += length
        if not answer:
            continue
        if ours:
            score.answered_pipes += 1
            score.answered_m += length
        kind = ANSWERS[answer]
        score.pipes[kind] += 1
        score.metres[kind] += length
        if kind == 'correct':
            # Bitola certa em branco quer dizer que a da lista está certa.
            found, right = _parse(row.get('bitola_mm')), _parse(row.get('bitola_certa_mm'))
            if found is None:
                score.diameter_missing_m += length
            elif right is None or abs(right - found) <= max(1, .05 * right):
                score.diameter_correct_m += length
            else:
                score.diameter_wrong_m += length
    for name in ('listed_m', 'answered_m', 'diameter_correct_m', 'diameter_wrong_m', 'diameter_missing_m'):
        setattr(score, name, round(getattr(score, name), 3))
    score.metres = {k: round(v, 3) for k, v in score.metres.items()}
    return score
