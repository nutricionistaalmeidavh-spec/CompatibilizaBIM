"""Formas de desenhar tubo que não são uma linha reta: curva, linha dupla e bitola que segue pelo joelho."""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from cbim_sdk import CBIMProject
from cbim_sdk.models import Fitting, Pipe, Point3D
from shapely.geometry import LineString
from shapely.strtree import STRtree

from ..cad.model import CadArc, CadDocument, CadPoint, CadPolyline, CadSpline
from .callouts import angle_between
from .common import MISSING_DIAMETER
from .semantics import classify_mep_entity

MIN_CURVE_RADIUS_M = .05
CURVE_STEP_DEG = 5
JOINT_M = .03


def curves_to_paths(document: CadDocument) -> CadDocument:
    """Arco e spline em camada de tubo viram caminho de segmentos, como o resto da rede."""
    entities, changed = [], 0
    for entity in document.entities:
        points = None
        if isinstance(entity, CadArc) and entity.radius >= MIN_CURVE_RADIUS_M:
            sweep = (entity.end_angle_deg - entity.start_angle_deg) % 360 or 360
            count = max(2, math.ceil(sweep / CURVE_STEP_DEG))
            angles = [math.radians(entity.start_angle_deg + sweep * i / count) for i in range(count + 1)]
            points = [CadPoint(x=entity.center.x + entity.radius * math.cos(a), y=entity.center.y + entity.radius * math.sin(a), z=entity.center.z) for a in angles]
        elif isinstance(entity, CadSpline) and not entity.closed:
            points = entity.points
        if points:
            path = CadPolyline(id=entity.id, layer=entity.layer, points=points, metadata={**entity.metadata, 'drawn_as': entity.kind})
            semantic = classify_mep_entity(path)
            if semantic and semantic.target == 'pipe':
                entities.append(path)
                changed += 1
                continue
        entities.append(entity)
    return document.model_copy(update={'entities': entities}) if changed else document


def merge_double_lines(project: CBIMProject) -> CBIMProject:
    """Tubo grande desenhado pelas duas bordas vira um tubo no eixo.

    Só quando a distância entre as linhas é a própria bitola escrita: dois tubos de verdade
    encostados um no outro, com o centro a uma bitola de distância, não cabem na obra.
    """
    straight = [e for e in project.elements if isinstance(e, Pipe) and len(e.path) == 2]
    shapes = [LineString([(q.x, q.y) for q in e.path]) for e in straight]
    if len(shapes) < 2:
        return project
    tree, used, merged = STRtree(shapes), set(), {}
    for i, (pipe, shape) in enumerate(zip(straight, shapes)):
        if i in used or pipe.diameter is None or shape.length < .5:
            continue
        for j in map(int, tree.query(shape.buffer(1.1 * pipe.diameter))):
            other = straight[j]
            if j == i or j in used or other.system_id != pipe.system_id or (other.diameter is not None and abs(other.diameter - pipe.diameter) > 1e-6):
                continue
            gap = shapes[j].distance(shape)
            if abs(gap - pipe.diameter) > .1 * pipe.diameter or angle_between(shape, shapes[j]) > math.radians(1):
                continue
            a, b = pipe.path
            c, d = other.path
            if math.dist((a.x, a.y), (c.x, c.y)) > math.dist((a.x, a.y), (d.x, d.y)):
                c, d = d, c
            # As duas bordas começam e acabam juntas.
            if max(math.dist((a.x, a.y), (c.x, c.y)), math.dist((b.x, b.y), (d.x, d.y))) > 1.5 * pipe.diameter:
                continue
            axis = [Point3D(x=(p.x + q.x) / 2, y=(p.y + q.y) / 2, z=(p.z + q.z) / 2) for p, q in ((a, c), (b, d))]
            merged[pipe.id] = pipe.model_copy(update={'path': axis, 'source_refs': pipe.source_refs + other.source_refs,
                                                      'properties': {**pipe.properties, 'drawn_as': 'double_line'}})
            merged[other.id] = None
            used.update((i, j))
            break
    if not merged:
        return project
    elements = [merged.get(e.id, e) for e in project.elements]
    data = project.model_copy(update={'elements': [e for e in elements if e is not None]})
    data.metadata['double_line_pipe_count'] = sum(v is not None for v in merged.values())
    return CBIMProject.model_validate(data.model_dump(exclude_computed_fields=True))


def carry_diameters(project: CBIMProject) -> CBIMProject:
    """A bitola escrita num trecho vale até a próxima derivação: joelho não muda bitola, tê e redução podem mudar."""
    p = project.model_copy(deep=True)
    pipes = {e.id: e for e in p.elements if isinstance(e, Pipe)}
    ends, inner = defaultdict(list), Counter()

    def key(system, q):
        return system, round(q.x / JOINT_M), round(q.y / JOINT_M), round(q.z / JOINT_M)
    for pipe in pipes.values():
        for q in (pipe.path[0], pipe.path[-1]):
            ends[key(pipe.system_id, q)].append(pipe.id)
        for q in pipe.path[1:-1]:
            inner[key(pipe.system_id, q)] += 1
    # Redução, tê, registro ou peça desconhecida no encontro: a partir dali a bitola pode ser outra.
    stops = {key(e.system_id, e.position) for e in p.elements if isinstance(e, Fitting) and e.fitting_type not in {'elbow', 'coupling'}}
    neighbours = defaultdict(set)
    for where, ids in ends.items():
        if len(ids) == 2 and ids[0] != ids[1] and not inner[where] and where not in stops:
            neighbours[ids[0]].add(ids[1])
            neighbours[ids[1]].add(ids[0])
    seen, carried = set(), 0
    for start in pipes:
        if start in seen:
            continue
        run, stack = [], [start]
        seen.add(start)
        while stack:
            current = stack.pop()
            run.append(pipes[current])
            for other in neighbours[current] - seen:
                seen.add(other)
                stack.append(other)
        written = {round(e.diameter, 5) for e in run if e.diameter is not None}
        if len(written) != 1:
            continue
        for pipe in run:
            if pipe.diameter is None:
                pipe.diameter = next(iter(written))
                properties = {**pipe.properties, 'diameter_source': 'same_run', 'requires_review': True}
                if properties.get('review_reason') == 'diameter_missing':
                    properties['review_reason'] = 'diameter_from_run'
                pipe.properties = properties
                carried += 1
    p.metadata['diameter_same_run_count'] = carried
    return CBIMProject.model_validate(p.model_dump(exclude_computed_fields=True))
