"""Medidas de uma barra a partir da malha dela: eixo, seção e inércias.

A malha serve para qualquer origem (extrusão, faces, recortes), então Revit, TQS e o próprio
programa passam pelo mesmo caminho.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import polygonize, unary_union


@dataclass
class Section:
    label: str
    area: float
    iy: float          # inércia para flexão na direção da largura
    iz: float          # inércia para flexão na direção da altura
    j: float
    height: float
    width: float
    up: tuple[float, float, float]  # direção da altura da seção, no IFC
    notices: list[str] = field(default_factory=list)


def slice_mesh(vertices: np.ndarray, faces: np.ndarray, origin, axis, right, up) -> Polygon | MultiPolygon | None:
    """Corte plano da malha, em coordenadas (largura, altura) da seção."""
    origin, axis = np.asarray(origin, float), np.asarray(axis, float)
    distance = (vertices - origin) @ axis
    distance = np.where(np.abs(distance) < 1e-9, 1e-9, distance)
    tri = distance[faces]
    crossing = faces[(tri.min(axis=1) < 0) & (tri.max(axis=1) > 0)]
    if not len(crossing):
        return None
    lines = []
    for face in crossing:
        ends = []
        for a, b in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            da, db = distance[a], distance[b]
            if da * db < 0:
                p = vertices[a] + (vertices[b] - vertices[a]) * (da / (da - db)) - origin
                ends.append((round(float(p @ right), 6), round(float(p @ up), 6)))
        if len(ends) == 2 and ends[0] != ends[1]:
            lines.append(LineString(ends))
    rings = sorted(polygonize(unary_union(lines)), key=lambda p: -Polygon(p.exterior).area)
    if not rings:
        return None
    # Anéis dentro de anéis alternam cheio e vazio.
    shape = Polygon()
    for ring in rings:
        shape = shape.symmetric_difference(Polygon(ring.exterior))
    return shape.buffer(0)


def inertia(shape) -> tuple[float, float, float, float, float, float]:
    """Área, centro e inércias (∫y², ∫x², ∫xy) em volta do centro, pela fórmula do polígono."""
    area = sx = sy = ixx = iyy = ixy = 0.0
    for polygon in getattr(shape, 'geoms', [shape]):
        polygon = orient(polygon)
        for ring in (polygon.exterior, *polygon.interiors):
            p = np.asarray(ring.coords)
            x0, y0, x1, y1 = p[:-1, 0], p[:-1, 1], p[1:, 0], p[1:, 1]
            c = x0 * y1 - x1 * y0
            area += c.sum() / 2
            sx += ((x0 + x1) * c).sum() / 6
            sy += ((y0 + y1) * c).sum() / 6
            ixx += ((y0 * y0 + y0 * y1 + y1 * y1) * c).sum() / 12
            iyy += ((x0 * x0 + x0 * x1 + x1 * x1) * c).sum() / 12
            ixy += ((x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * c).sum() / 24
    cx, cy = sx / area, sy / area
    return area, cx, cy, ixx - area * cy * cy, iyy - area * cx * cx, ixy - area * cx * cy


def _torsion(shape, kind: str, a: float, b: float, area: float, ixx: float, iyy: float) -> float:
    if kind == 'circle':
        return math.pi * a ** 4 / 32
    if kind == 'rectangle':
        long, short = max(a, b), min(a, b)
        return long * short ** 3 * (1 / 3 - .21 * short / long * (1 - short ** 4 / (12 * long ** 4)))
    parts = list(getattr(shape, 'geoms', [shape]))
    if any(p.interiors for p in parts):
        # Tubo fechado, fórmula de Bredt com a espessura média.
        total = 0.
        for p in parts:
            outer = Polygon(p.exterior)
            hollow = sum(Polygon(r).area for r in p.interiors)
            perimeter = (p.exterior.length + sum(r.length for r in p.interiors)) / 2
            total += 4 * ((outer.area + hollow) / 2) ** 2 * (p.area / perimeter) / perimeter
        return total
    perimeter = sum(p.exterior.length for p in parts)
    thickness = 2 * area / perimeter
    if thickness < .25 * min(a, b):
        return area * thickness ** 2 / 3
    return area ** 4 / (40 * (ixx + iyy))


def describe(shape, right, up, *, column: bool) -> tuple[Section, float, float]:
    """Seção no eixo principal, e o centro dela no sistema do corte."""
    right, up = np.asarray(right, float), np.asarray(up, float)
    area, cx, cy, ixx, iyy, ixy = inertia(shape)
    notices: list[str] = []
    turn = 0.
    if column:
        if abs(ixx - iyy) > .02 * max(ixx, iyy) or abs(ixy) > .02 * max(ixx, iyy):
            # Giro que leva a maior inércia para a direção da altura.
            turn = .5 * math.atan2(2 * ixy, ixx - iyy)
        else:
            box = np.asarray(shape.minimum_rotated_rectangle.exterior.coords)
            edge = box[1] - box[0]
            turn = math.remainder(math.atan2(edge[1], edge[0]), math.pi / 2)
    elif abs(ixy) > .05 * max(ixx, iyy):
        notices.append('seção assimétrica: a flexão fora do eixo principal não entra na conta')
    c, s = math.cos(turn), math.sin(turn)
    # Novo eixo da altura: gira o "up" no sentido que diagonaliza as inércias.
    new_right, new_up = c * right - s * up, s * right + c * up
    if turn:
        points = [((x - cx) * c - (y - cy) * s, (x - cx) * s + (y - cy) * c) for p in getattr(shape, 'geoms', [shape]) for x, y in p.exterior.coords]
        ixx, iyy = (ixx * c * c + iyy * s * s + 2 * ixy * s * c, iyy * c * c + ixx * s * s - 2 * ixy * s * c)
    else:
        points = [(x - cx, y - cy) for p in getattr(shape, 'geoms', [shape]) for x, y in p.exterior.coords]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    cm = lambda v: f'{v * 100:.1f}'.rstrip('0').rstrip('.').replace('.', ',')
    if abs(area - width * height) < .005 * area:
        kind, label = 'rectangle', f'{cm(width)}×{cm(height)} cm'
    elif abs(width - height) < .02 * width and abs(area - math.pi * width * height / 4) < .03 * area:
        # A malha do círculo é um polígono; a conta usa o círculo do mesmo diâmetro.
        width = height = 2 * max(math.hypot(x, y) for x, y in points)
        kind, label = 'circle', f'Ø{cm(width)} cm'
        area, ixx = math.pi * width ** 2 / 4, math.pi * width ** 4 / 64
        iyy = ixx
    else:
        kind, label = 'other', f'perfil {cm(width)}×{cm(height)} cm'
        notices.append('torção aproximada, porque a seção não é retângulo nem círculo')
    section = Section(label, float(area), float(iyy), float(ixx), float(_torsion(shape, kind, width, height, area, ixx, iyy)),
                      float(height), float(width), tuple(float(v) for v in new_up / np.linalg.norm(new_up)), notices)
    return section, cx, cy
