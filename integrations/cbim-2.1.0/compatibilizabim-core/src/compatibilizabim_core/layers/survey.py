"""Levantamento do desenho para a tela: camadas com sugestão de uso e plantas separadas."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from rapidfuzz import fuzz, process

from ..cad.model import CadDocument, CadInsert, CadLine, CadPoint
from ..mep.semantics import _plain, classify_layer_role, classify_mep_entity
from ..profiles import CadProfile
from .setup import LayerUse

MIN_SIMILARITY = 86
MAX_AREAS = 12
MAX_PREVIEW_LINES = 2500


class SurveyModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class LayerRow(SurveyModel):
    name: str
    lines: int = 0
    length_m: float = 0
    blocks: int = 0
    texts: int = 0
    others: int = 0
    samples: list[str] = Field(default_factory=list)
    # O que o programa já faz sozinho com esta camada, e o que ele sugere. Sugestão só vale confirmada.
    current: LayerUse | None = None
    suggested: LayerUse | None = None
    origin: Literal['program', 'office', 'similar', 'word', 'none'] = 'none'
    reason: str = ''


class PlanArea(SurveyModel):
    """Um conjunto separado do resto do desenho, nas unidades do CAD."""
    id: str
    title: str | None = None
    area: tuple[float, float, float, float]
    entities: int
    looks_like_plan: bool = True


class DrawingSurvey(SurveyModel):
    layers: list[LayerRow] = Field(default_factory=list)
    areas: list[PlanArea] = Field(default_factory=list)
    preview: list[tuple[float, float, float, float]] = Field(default_factory=list)
    offices: list[str] = Field(default_factory=list)


# Palavra inteira no nome da camada. Texto e cota vêm antes: "AF-TEXTO" é texto, não tubo.
_WORDS: list[tuple[LayerUse, set[str]]] = [
    ('annotation', {'TEXTO', 'TEXTOS', 'TXT', 'TEXT', 'COTA', 'COTAS', 'COT', 'DIM', 'NOTA', 'NOTAS', 'LEGENDA', 'IDEN', 'IDENTIFICACAO',
                    'ANOTACAO', 'ANOTACOES', 'SETA', 'SETAS', 'CHAMADA', 'CHAMADAS', 'SIMBOLOGIA'}),
    ('cold_water', {'AF', 'AGF', 'AFR', 'AGUAFRIA', 'FRIA', 'COLD'}),
    ('hot_water', {'AQ', 'AGQ', 'AQU', 'AGUAQUENTE', 'QUENTE', 'HOT'}),
    ('rainwater', {'AP', 'PLU', 'PLUV', 'PLUVIAL', 'PLUVIAIS', 'AGP', 'DRENAGEM', 'CALHA', 'CALHAS'}),
    ('sanitary', {'ESG', 'ESGOTO', 'ESGOTOS', 'SANITARIO', 'SEWER', 'VENTILACAO', 'GORDURA'}),
    ('fire_protection', {'INC', 'INCENDIO', 'HIDRANTE', 'HIDRANTES', 'SPK', 'SPRINKLER', 'SPRINKLERS', 'FIRE'}),
    ('wall', {'PAREDE', 'PAREDES', 'PAR', 'ALVENARIA', 'ALV', 'WALL', 'WALLS'}),
    ('column', {'PILAR', 'PILARES', 'PIL', 'COLUMN', 'COLUMNS'}),
    ('beam', {'VIGA', 'VIGAS', 'VIG', 'BEAM', 'BEAMS'}),
    ('slab', {'LAJE', 'LAJES', 'SLAB'}),
    ('door', {'PORTA', 'PORTAS', 'DOOR', 'DOORS'}),
    ('window', {'JANELA', 'JANELAS', 'ESQUADRIA', 'ESQUADRIAS', 'WINDOW', 'WINDOWS'}),
    ('stair', {'ESCADA', 'ESCADAS', 'STAIR', 'STAIRS'}),
]
USE_NAMES = {'cold_water': 'água fria', 'hot_water': 'água quente', 'sanitary': 'esgoto', 'rainwater': 'água pluvial',
             'fire_protection': 'incêndio', 'wall': 'paredes', 'column': 'pilares', 'beam': 'vigas', 'slab': 'lajes', 'door': 'portas',
             'window': 'janelas', 'stair': 'escadas', 'annotation': 'textos e cotas', 'ignore': 'não usar'}
_ARCHITECTURE = [('wall', ('WALL', 'PAREDE', 'ALV')), ('column', ('COLUMN', 'PILAR')), ('beam', ('BEAM', 'VIGA')),
                 ('slab', ('PISO', 'FLOOR', 'LAJE', 'SLAB')), ('door', ('DOOR', 'PORTA')), ('window', ('WINDOW', 'JANELA')),
                 ('stair', ('ESCADA', 'STAIR'))]
_TITLE = re.compile(r'\b(PLANTA|PAVIMENTO|PAVTO|PAV|TERREO|SUBSOLO|COBERTURA|BARRILETE|MEZANINO|TIPO|ISOMETRIC[OA]S?|DETALHES?|CORTES?|'
                    r'ESQUEMAS?|LEGENDA|QUADRO|VISTAS?|FACHADA|IMPLANTACAO|SITUACAO|LOCACAO)\b')
_NOT_A_PLAN = re.compile(r'\b(ISOMETRIC[OA]S?|DETALHES?|CORTES?|ESQUEMAS?|LEGENDA|QUADRO|VISTAS?|FACHADA)\b')


def _own_name(layer: str) -> str:
    """Nome sem o prefixo que o CAD põe em camada vinda de referência externa."""
    return re.split(r'\||\$\d+\$', layer)[-1]


def _key(layer: str) -> str:
    return ' '.join(re.findall(r'[A-Z]+|\d+', _plain(_own_name(layer))))


def _words(layer: str) -> list[str]:
    return [w for w in re.split(r'[^A-Z]+', _plain(_own_name(layer))) if w]


def _current(layer: str) -> LayerUse | None:
    zero = CadPoint(x=0, y=0)
    semantic = (classify_mep_entity(CadLine(id='_', layer=layer, start=zero, end=CadPoint(x=1, y=0)))
                or classify_mep_entity(CadInsert(id='_', layer=layer, block_name='_', position=zero)))
    if semantic:
        return semantic.system  # type: ignore[return-value]
    if classify_layer_role(layer) == 'annotation':
        return 'annotation'
    name = layer.upper()
    use = next((use for use, tokens in _ARCHITECTURE if any(t in name for t in tokens)), None)
    return use or ('ignore' if classify_layer_role(layer) == 'context' else None)  # type: ignore[return-value]


def _office_layers(profiles: list[CadProfile]) -> dict[str, tuple[LayerUse, str, str]]:
    known = {}
    for profile in profiles:
        for rule in profile.rules:
            if rule.layer and rule.match == 'exact':
                use = rule.system if rule.target == 'mep' else rule.target
                if use in USE_NAMES:
                    known[_key(rule.layer)] = (use, profile.name, rule.layer)
    return known


def _suggest(layer: str, known) -> tuple[LayerUse | None, str, str]:
    name = _key(layer)
    if name in known:
        use, office, _ = known[name]
        return use, 'office', f'Confirmada antes no padrão {office}'
    best = process.extractOne(name, known.keys(), scorer=fuzz.token_sort_ratio, score_cutoff=MIN_SIMILARITY) if known else None
    if best:
        use, office, original = known[best[0]]
        # Números são o que distingue "TUBO-01" de "TUBO-02": parecido aqui não é igual.
        if re.findall(r'\d+', best[0]) == re.findall(r'\d+', name):
            return use, 'similar', f'Parecida com {original}, do padrão {office}'
    words = _words(layer)
    for use, vocabulary in _WORDS:
        hit = next((w for w in words if w in vocabulary), None)
        if hit:
            return use, 'word', f'O nome tem “{hit}”'
    for use, vocabulary in _WORDS:
        for word in words:
            if len(word) >= 5:
                near = process.extractOne(word, [v for v in vocabulary if len(v) >= 5], scorer=fuzz.ratio, score_cutoff=MIN_SIMILARITY)
                if near:
                    return use, 'word', f'“{word}” parece “{near[0]}”'
    return None, 'none', ''


def _layer_rows(document: CadDocument, known) -> list[LayerRow]:
    groups = defaultdict(list)
    for entity in document.entities:
        groups[entity.layer].append(entity)
    rows = []
    for layer, entities in groups.items():
        lengths, kinds, samples = 0., Counter(e.kind for e in entities), Counter()
        for e in entities:
            if e.kind == 'line':
                lengths += math.hypot(e.end.x - e.start.x, e.end.y - e.start.y)
            elif e.kind == 'polyline':
                lengths += sum(math.hypot(b.x - a.x, b.y - a.y) for a, b in zip(e.points, e.points[1:]))
            elif e.kind == 'insert':
                samples[e.block_name.split('|')[-1][:60]] += 1
            elif e.kind == 'text' and e.text.strip():
                samples[' '.join(e.text.split())[:60]] += 1
        current = _current(layer)
        suggested, origin, reason = _suggest(layer, known)
        if suggested is None and current:
            suggested, origin = current, 'program'
            reason = 'O programa já deixa de fora' if current == 'ignore' else 'Nome que o programa já conhece'
        elif suggested == current and origin == 'word':
            origin, reason = 'program', 'Nome que o programa já conhece'
        drawn = kinds['line'] + kinds['polyline']
        if suggested is None and kinds['text'] and kinds['text'] == len(entities):
            suggested, origin, reason = 'annotation', 'word', 'Só tem textos'
        rows.append(LayerRow(name=layer, lines=drawn, length_m=round(lengths, 1), blocks=kinds['insert'], texts=kinds['text'],
                             others=len(entities) - drawn - kinds['insert'] - kinds['text'],
                             samples=[name for name, _ in samples.most_common(3)],
                             current=current, suggested=suggested, origin=origin, reason=reason))
    # Primeiro o que pede decisão: camada que o programa não usaria do jeito sugerido, com mais desenho.
    return sorted(rows, key=lambda r: (r.suggested == r.current and r.current is not None, -(r.length_m + r.blocks), r.name))


def _sampled_points(entity, step: float):
    if entity.kind == 'line':
        legs = [(entity.start, entity.end)]
    elif entity.kind in {'polyline', 'spline'}:
        points = entity.points + ([entity.points[0]] if entity.closed else [])
        legs = list(zip(points, points[1:]))
    else:
        point = entity.position if entity.kind in {'insert', 'text'} else entity.center
        yield point.x, point.y
        return
    for a, b in legs:
        count = min(400, max(1, math.ceil(math.hypot(b.x - a.x, b.y - a.y) / step)))
        for i in range(count + 1):
            yield a.x + (b.x - a.x) * i / count, a.y + (b.y - a.y) * i / count


def _bounds(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _areas(document: CadDocument, scale: float) -> list[PlanArea]:
    """Separa as plantas pelo espaço vazio entre elas, numa grade grossa."""
    anchors = [next(_sampled_points(e, 1e9)) for e in document.entities]
    if len(anchors) < 2:
        return []
    xs, ys = sorted(p[0] for p in anchors), sorted(p[1] for p in anchors)
    cut = len(anchors) // 200  # Um objeto perdido longe não pode encolher a grade do resto.
    extent = max(xs[-1 - cut] - xs[cut], ys[-1 - cut] - ys[cut])
    if extent <= 0:
        return []
    # Vazio de uns 4% do desenho separa duas plantas; menos que isso é espaço dentro da planta.
    cell = extent / 60
    cells, owners = defaultdict(int), []
    for entity in document.entities:
        mine = {(math.floor(x / cell), math.floor(y / cell)) for x, y in _sampled_points(entity, cell)}
        owners.append(mine)
        for key in mine:
            cells[key] += 1
    group, groups = {}, 0
    for start in cells:
        if start in group:
            continue
        stack = [start]
        group[start] = groups
        while stack:
            cx, cy = stack.pop()
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    key = (cx + dx, cy + dy)
                    if key in cells and key not in group:
                        group[key] = groups
                        stack.append(key)
        groups += 1
    members = defaultdict(list)
    for entity, mine in zip(document.entities, owners):
        members[group[next(iter(mine))]].append(entity)
    boxes = {g: _bounds([p for e in items for p in _sampled_points(e, 1e9)]) for g, items in members.items()}

    def contains(a, b):
        return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]
    # Folha ou margem em volta das plantas: poucos objetos e outros conjuntos dentro.
    frames = {g for g, box in boxes.items() if len(members[g]) < 40 and any(o != g and len(members[o]) > len(members[g]) and contains(box, boxes[o]) for o in boxes)}
    smallest = max(20, len(document.entities) // 200)
    kept = sorted((g for g in boxes if g not in frames and len(members[g]) >= smallest), key=lambda g: -len(members[g]))[:MAX_AREAS]
    # Conjunto dentro de outro é parte dele, como a legenda no meio da planta.
    kept = [g for g in kept if not any(o != g and contains(boxes[o], boxes[g]) and boxes[o] != boxes[g] for o in kept)]
    titles = [(e, _plain(e.text)) for e in document.entities if e.kind == 'text' and len(e.text) <= 120 and _TITLE.search(_plain(e.text))]
    areas = []
    for g in kept:
        x0, y0, x1, y1 = boxes[g]
        margin = .12 * max(x1 - x0, y1 - y0)
        near = [(e, text) for e, text in titles if x0 - margin <= e.position.x <= x1 + margin and y0 - margin <= e.position.y <= y1 + margin]
        # Título começa pela palavra ("Planta baixa térreo"); no meio da frase é observação.
        title = max(near, key=lambda item: (_TITLE.match(item[1]) is not None, item[0].height or 0, item[1]), default=None)
        pad = cell / 2
        areas.append(PlanArea(id=f'area-{len(areas) + 1}', title=' '.join(title[0].text.split()) if title else None,
                              area=tuple(round(v / scale, 3) for v in (x0 - pad, y0 - pad, x1 + pad, y1 + pad)),
                              entities=len(members[g]), looks_like_plan=not (title and _NOT_A_PLAN.search(title[1]))))
    return areas


def survey_drawing(document: CadDocument, *, scale_to_m: float | None = None, profiles: list[CadProfile] | None = None) -> DrawingSurvey:
    scale = float(scale_to_m or document.metadata.get('scale_to_m') or 1)
    profiles = profiles or []
    segments = []
    for e in document.entities:
        legs = [(e.start, e.end)] if e.kind == 'line' else zip(e.points, e.points[1:]) if e.kind == 'polyline' else []
        segments += [(math.hypot(b.x - a.x, b.y - a.y), a, b) for a, b in legs]
    segments.sort(key=lambda s: -s[0])
    return DrawingSurvey(
        layers=_layer_rows(document, _office_layers(profiles)), areas=_areas(document, scale), offices=[p.name for p in profiles],
        preview=[tuple(round(v / scale, 2) for v in (a.x, a.y, b.x, b.y)) for _, a, b in segments[:MAX_PREVIEW_LINES]])
