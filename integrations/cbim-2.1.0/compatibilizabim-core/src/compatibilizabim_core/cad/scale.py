"""Trava de escala: um desenho só vira modelo depois que uma pessoa confere uma medida.

A unidade gravada no arquivo não prova nada: um DXF em centímetros pode dizer
milímetros, e um isométrico em 1:25 pode dizer milímetros também. Altura de texto,
extensão e cotas ajudam a desconfiar e a sugerir, mas nunca liberam o desenho.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .model import CadArc, CadCircle, CadDocument, CadInsert, CadLine, CadPolyline, CadSpline, CadText

# Texto impresso tem de 1,8 a 5 mm. Entre 1:20 e 1:200 isso dá de 0,036 a 1,0 m no modelo.
MIN_TEXT_HEIGHT_M = .03
MAX_TEXT_HEIGHT_M = 1.2
MIN_EXTENT_M = 2.0
MAX_EXTENT_M = 5000.0
_SCALE_NOTE = re.compile(r'\b1\s*[:/]\s*(\d{1,4})\b')
_SCALE_WORD = re.compile(r'\bESC(?:ALA)?\b', re.IGNORECASE)
_NUMBER = re.compile(r'^\s*[~±]?\s*(\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\s*$', re.IGNORECASE)


class ScaleModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ScaleConfirmation(ScaleModel):
    """Uma distância conhecida: quanto mede no CAD e quanto mede na obra."""
    drawing_units: float = Field(gt=0, allow_inf_nan=False)
    real_m: float = Field(gt=0, allow_inf_nan=False)
    confirmed_by: str = Field(min_length=1, max_length=120)

    @property
    def scale_to_m(self) -> float:
        return self.real_m / self.drawing_units


def parse_scale_confirmation(value: str, confirmed_by: str) -> ScaleConfirmation:
    """Lê "UNIDADES:METROS", por exemplo "205:5,125"."""
    units, separator, metres = value.partition(':')
    try:
        if not separator:
            raise ValueError
        return ScaleConfirmation(drawing_units=float(units.replace(',', '.')), real_m=float(metres.replace(',', '.')),
                                 confirmed_by=confirmed_by)
    except ValueError:
        raise ValueError('Informe a medida como UNIDADES:METROS, com dois números positivos. Exemplo: 205:5,125') from None


class ScaleReference(ScaleModel):
    """Cota do desenho que pode servir de medida conhecida."""
    entity_id: str
    layer: str
    text: str
    drawing_units: float
    suggested_real_m: float | None = None


class ScaleAssessment(ScaleModel):
    status: Literal['confirmed', 'unconfirmed', 'suspect']
    declared_unit: str | None = None
    scale_to_m: float
    declared_scale_to_m: float
    confirmed_by: str | None = None
    median_text_height_m: float | None = None
    extent_m: float | None = None
    scale_notes: list[int] = Field(default_factory=list)
    suggested_scale_to_m: float | None = None
    reasons: list[str] = Field(default_factory=list)
    references: list[ScaleReference] = Field(default_factory=list)


class ScaleNotConfirmed(RuntimeError):
    """O desenho foi lido, mas ninguém conferiu a escala; nada foi reconhecido."""

    def __init__(self, assessment: ScaleAssessment, survey=None):
        self.survey = survey
        self.assessment = assessment
        super().__init__('Escala ainda não confirmada. Informe uma medida conhecida do desenho para continuar.')


def _number(value: float) -> str:
    return f'{value:.4g}'.replace('.', ',')


def _points(entity):
    if isinstance(entity, CadLine):
        return (entity.start, entity.end)
    if isinstance(entity, (CadPolyline, CadSpline)):
        return entity.points
    if isinstance(entity, (CadArc, CadCircle)):
        return (entity.center,)
    if isinstance(entity, (CadInsert, CadText)):
        return (entity.position,)
    return ()


def _extent(document: CadDocument) -> float | None:
    """Maior lado do desenho sem os 2% mais distantes, que costumam ser sobras."""
    points = [p for e in document.entities for p in _points(e)]
    if len(points) < 2:
        return None
    sides = []
    for values in (sorted(p.x for p in points), sorted(p.y for p in points)):
        cut = int(len(values) * .02)
        sides.append(values[len(values) - 1 - cut] - values[cut])
    return max(sides)


def _isometric_share(document: CadDocument) -> float:
    """Parte do comprimento desenhado em 30° e 150°, típica de isométrico."""
    total = tilted = 0.
    for entity in document.entities:
        if not isinstance(entity, CadLine):
            continue
        dx, dy = entity.end.x - entity.start.x, entity.end.y - entity.start.y
        length = math.hypot(dx, dy)
        angle = math.degrees(math.atan2(dy, dx)) % 180
        total += length
        if min(abs(angle - 30), abs(angle - 150)) <= 1:
            tilted += length
    return tilted / total if total else 0.


def _written_metres(text: str) -> list[float]:
    match = _NUMBER.match(text)
    if not match:
        return []
    value, unit = float(match.group(1).replace(',', '.')), (match.group(2) or '').lower()
    if value <= 0:
        return []
    if unit:
        return [value * {'mm': .001, 'cm': .01, 'm': 1.}[unit]]
    # "5,00" com duas casas é metro; "500" pode ser cm ou mm.
    decimals = len(re.split(r'[.,]', match.group(1))[-1]) if re.search(r'[.,]', match.group(1)) else 0
    return [value] if decimals >= 2 else [value, value / 100, value / 1000]


def _references(document: CadDocument, unit_scale: float, notes: list[int], limit: int = 12) -> list[ScaleReference]:
    rows = []
    for dimension in document.dimensions:
        units = dimension.measured_m / unit_scale
        if units <= 0 or not math.isfinite(units):
            continue
        # "205" pode ser m, cm ou mm. Vale a leitura que combina com a escala atual ou com
        # uma escala citada no desenho; sem nenhuma, a mais próxima da medida atual.
        options = _written_metres(dimension.text)
        expected = [math.log(n) for n in (1, *notes)]
        real = min(options, default=None, key=lambda v: min(
            (abs(math.log(v / dimension.measured_m) - e) for e in expected)))
        rows.append(ScaleReference(entity_id=dimension.id, layer=dimension.layer, text=dimension.text,
                                   drawing_units=round(units, 6), suggested_real_m=real))
    rows.sort(key=lambda r: (r.suggested_real_m is None, -r.drawing_units))
    seen, unique = set(), []
    for row in rows:
        key = (row.text, round(row.drawing_units, 3))
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique[:limit]


def assess_scale(document: CadDocument, *, unit_name: str | None = None, unit_scale: float | None = None) -> ScaleAssessment:
    """Descreve a escala do desenho como veio. O resultado nunca é ``confirmed``."""
    scale = float(unit_scale or document.metadata.get('scale_to_m') or 1.)
    declared = (unit_name or '').strip()
    known = declared and declared.lower() not in {'unitless', 'none', 'unspecified', '0'}
    reasons, suspect = [], False
    if known:
        reasons.append(f'O arquivo declara a unidade "{declared}", mas ninguém conferiu uma medida.')
    else:
        reasons.append('O arquivo não declara unidade.')

    heights = [e.height for e in document.entities if isinstance(e, CadText) and e.height]
    height = median(heights) if heights else None
    if height is not None and not MIN_TEXT_HEIGHT_M <= height <= MAX_TEXT_HEIGHT_M:
        suspect = True
        reasons.append(f'Os textos teriam {_number(height * 1000)} mm de altura em tamanho real. '
                       'Numa planta, o normal fica entre 36 mm e 1 m.')
    extent = _extent(document)
    if extent is not None and not MIN_EXTENT_M <= extent <= MAX_EXTENT_M:
        suspect = True
        reasons.append(f'O desenho inteiro teria {_number(extent)} m de ponta a ponta.')

    notes = sorted({
        int(m.group(1)) for e in document.entities if isinstance(e, CadText) and _SCALE_WORD.search(e.text)
        for m in _SCALE_NOTE.finditer(e.text) if int(m.group(1)) > 1
    })
    if len(notes) > 1:
        reasons.append('O desenho cita mais de uma escala (' + ', '.join(f'1:{n}' for n in notes) +
                       '). A medida confirmada vale só para a parte em que foi tirada.')
    if _isometric_share(document) > .25:
        reasons.append('Parece um isométrico. A escala corrige os comprimentos, mas a posição em planta não é real.')

    references = _references(document, scale, notes)
    ratios = [r.suggested_real_m / (r.drawing_units * scale) for r in references if r.suggested_real_m]
    suggested = None
    if len(ratios) >= 2:
        middle = median(ratios)
        if abs(middle - 1) > .02 and sum(abs(r / middle - 1) <= .02 for r in ratios) >= .6 * len(ratios):
            suspect, suggested = True, scale * middle
            reasons.append(f'As cotas escritas são {_number(middle)} vezes o tamanho medido no desenho.')
    if suggested is None and suspect and height is not None and height < MIN_TEXT_HEIGHT_M and len(notes) == 1:
        suggested = scale * notes[0]
    return ScaleAssessment(
        status='suspect' if suspect else 'unconfirmed', declared_unit=declared if known else None,
        scale_to_m=scale, declared_scale_to_m=scale, median_text_height_m=height, extent_m=extent,
        scale_notes=notes, suggested_scale_to_m=suggested, reasons=reasons, references=references)


def rescale(document: CadDocument, factor: float) -> CadDocument:
    """Multiplica a geometria por ``factor``. Escala de bloco e rotação não mudam."""
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('O fator de escala precisa ser positivo')
    if abs(factor - 1) <= 1e-12:
        return document
    data = document.model_dump()

    def point(p):
        return {axis: p[axis] * factor for axis in 'xyz'}

    def entity(e):
        for key in ('start', 'end', 'center', 'position'):
            if e.get(key) is not None:
                e[key] = point(e[key])
        if 'points' in e:
            e['points'] = [point(p) for p in e['points']]
        for key in ('radius', 'height', 'measured_m'):
            if e.get(key) is not None:
                e[key] *= factor
        return e

    data['entities'] = [entity(e) for e in data['entities']]
    data['dimensions'] = [entity(e) for e in data['dimensions']]
    data['leaders'] = [entity(e) for e in data['leaders']]
    for block in data['blocks'].values():
        block['base_point'] = point(block['base_point'])
        block['entities'] = [entity(e) for e in block['entities']]
    return CadDocument.model_validate(data)


def confirm_scale(document: CadDocument, assessment: ScaleAssessment, confirmation: ScaleConfirmation) -> tuple[CadDocument, ScaleAssessment]:
    """Aplica a medida informada pela pessoa e registra quem confirmou."""
    factor = confirmation.scale_to_m / assessment.scale_to_m
    # Uma medida tirada no CAD tem arredondamento; diferença menor que 1% mantém a unidade declarada.
    scale = assessment.scale_to_m if abs(factor - 1) <= .01 else confirmation.scale_to_m
    result = rescale(document, scale / assessment.scale_to_m)
    reasons = [f'{_number(confirmation.drawing_units)} unidades do desenho medem {_number(confirmation.real_m)} m, '
               f'confirmado por {confirmation.confirmed_by}.',
               *(r for r in assessment.reasons if r.startswith(('O desenho cita', 'Parece um isométrico')))]
    confirmed = assessment.model_copy(update={
        'status': 'confirmed', 'scale_to_m': scale, 'confirmed_by': confirmation.confirmed_by, 'reasons': reasons})
    result = result.model_copy(update={'metadata': {
        **result.metadata, 'scale_to_m': scale, 'scale_status': 'confirmed', 'scale_confirmed_by': confirmation.confirmed_by}})
    return result, confirmed
