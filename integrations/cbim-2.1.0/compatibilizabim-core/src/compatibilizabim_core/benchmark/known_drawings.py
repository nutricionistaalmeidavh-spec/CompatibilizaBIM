"""Desenhos gerados com a resposta conhecida antes de converter.

Cada caso imita uma dificuldade vista em planta de verdade. Nenhum traz geometria de projeto de cliente.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import ezdxf

from ..layers import DrawingSetup
from .answer_key import AnswerFitting, AnswerKey, AnswerPipe

LAYERS = {'cold_water': 'H-AF-TB', 'hot_water': 'H-AQ-TB', 'sanitary': 'H-ES-TB', 'rainwater': 'H-AP-TB'}
FITTING_LAYERS = {system: layer.replace('-TB', '-CX') for system, layer in LAYERS.items()}


class Sheet:
    """Desenha e, ao mesmo tempo, anota a resposta. Medidas em metros; o arquivo sai na unidade pedida."""

    def __init__(self, name: str, *, units_per_m: float = 1, layers=None):
        self.name, self.k = name, units_per_m
        self.layers = {**LAYERS, **(layers or {})}
        self.doc = ezdxf.new('R2018')
        self.doc.units = {1: 6, 100: 5, 1000: 4}[units_per_m]
        self.space = self.doc.modelspace()
        self.key = AnswerKey(drawing=name, source='generated', pipes=[])
        self.setup: DrawingSetup | None = None
        k = self.k
        elbow = self.doc.blocks.new('JOELHO_90')
        elbow.add_circle((0, 0), .06 * k)
        tee = self.doc.blocks.new('TEE_100')
        tee.add_lwpolyline([(-.1 * k, -.06 * k), (.1 * k, -.06 * k), (.1 * k, .12 * k), (-.1 * k, .12 * k)], close=True)
        box = self.doc.blocks.new('CXI-60')
        box.add_lwpolyline([(-.3 * k, -.3 * k), (.3 * k, -.3 * k), (.3 * k, .3 * k), (-.3 * k, .3 * k)], close=True)

    def _p(self, x, y):
        return x * self.k, y * self.k

    def line(self, a, b, layer):
        self.space.add_line(self._p(*a), self._p(*b), dxfattribs={'layer': layer})

    def text(self, content, x, y, *, height=.1, layer='TEXTO', angle=0):
        self.space.add_text(content, height=height * self.k, dxfattribs={'layer': layer, 'insert': self._p(x, y), 'rotation': angle})

    def block(self, name, x, y, *, layer, angle=0):
        self.space.add_blockref(name, self._p(x, y), dxfattribs={'layer': layer, 'rotation': angle})

    def pipe(self, system, path, size=None, *, breaks=(), start_gap=0., end_gap=0., label=True, z=0.):
        """Um tubo reto ou com dobras. `breaks` são os pontos onde o desenhista partiu a linha para outro passar."""
        self.key.pipes.append(AnswerPipe(system=system, path=[(x, y, z) for x, y in path], diameter_mm=size))
        for i, (a, b) in enumerate(zip(path, path[1:])):
            length = math.dist(a, b)
            ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
            # Na conexão desenhada, a linha para na borda do bloco.
            stops = [start_gap if i == 0 else .06]
            for x, y in breaks:
                t = (x - a[0]) * ux + (y - a[1]) * uy
                if 0 < t < length and abs((x - a[0]) * uy - (y - a[1]) * ux) < 1e-6:
                    stops += [t - .1, t + .1]
            stops += [length - (end_gap if i == len(path) - 2 else .06)]
            stops.sort()
            for t0, t1 in zip(stops[::2], stops[1::2]):
                self.line((a[0] + ux * t0, a[1] + uy * t0), (a[0] + ux * t1, a[1] + uy * t1), self.layers[system])
            if i:
                self.elbow(system, *a, z=z)
        if size and label:
            a, b = max(zip(path, path[1:]), key=lambda leg: math.dist(*leg))
            angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            nx, ny = -math.sin(math.radians(angle)), math.cos(math.radians(angle))
            self.text(f'%%C{size:g}', a[0] + .4 * (b[0] - a[0]) + .06 * nx, a[1] + .4 * (b[1] - a[1]) + .06 * ny, angle=angle)

    def elbow(self, system, x, y, *, z=0., draw=True):
        self.key.fittings.append(AnswerFitting(system=system, kind='elbow', at=(x, y, z)))
        if draw:
            self.block('JOELHO_90', x, y, layer=FITTING_LAYERS[system])

    def tee(self, system, x, y, *, angle=0, z=0.):
        self.key.fittings.append(AnswerFitting(system=system, kind='tee', at=(x, y, z)))
        self.block('TEE_100', x, y, layer=FITTING_LAYERS[system], angle=angle)

    def box(self, x, y):
        self.block('CXI-60', x, y, layer='H-TC-CX')


def simple_branches() -> Sheet:
    s = Sheet('ramal com joelhos e tês')
    s.pipe('cold_water', [(0, 0), (6, 0), (6, 4), (9, 4)], 32)
    s.pipe('cold_water', [(2, 3), (2, 0)], 25, end_gap=.12)
    s.tee('cold_water', 2, 0)
    s.pipe('sanitary', [(0, -3), (9, -3)], 100)
    s.pipe('sanitary', [(4, -1), (4, -3)], 50, end_gap=.12)
    s.tee('sanitary', 4, -3)
    s.key.networks = {'cold_water': 1, 'sanitary': 1}
    return s


def crossings() -> Sheet:
    s = Sheet('tubos que se cruzam sem ligação')
    s.pipe('sanitary', [(0, 0), (10, 0)], 100, breaks=[(3, 0), (7, 0)])
    s.pipe('sanitary', [(3, -3), (3, 3)], 75)
    s.pipe('rainwater', [(7, -3), (7, 3)], 150)
    s.pipe('cold_water', [(0, 1), (10, 1)], 25, breaks=[(3, 1), (7, 1)])
    s.key.networks = {'sanitary': 2, 'rainwater': 1, 'cold_water': 1}
    return s


def inspection_boxes() -> Sheet:
    s = Sheet('caixas de inspeção em série')
    for i in range(4):
        s.box(5 * i, 0)
    for i in range(3):
        s.key.pipes.append(AnswerPipe(system='sanitary', path=[(5 * i + .3, 0, 0), (5 * i + 4.7, 0, 0)], diameter_mm=100))
        s.line((5 * i + .3, 0), (5 * i + 4.7, 0), 'H-ES-TB')
        s.text('%%C100 i=1%%%', 5 * i + 2, .06)
    s.key.pipes.append(AnswerPipe(system='sanitary', path=[(5, 4, 0), (5, .3, 0)], diameter_mm=100))
    s.line((5, 4), (5, .3), 'H-ES-TB')
    s.text('%%C100', 4.94, 2, angle=90)
    s.key.networks = {'sanitary': 1}
    return s


def millimetres() -> Sheet:
    s = Sheet('o mesmo ramal em milímetros', units_per_m=1000)
    s.pipe('cold_water', [(0, 0), (6, 0), (6, 4), (9, 4)], 32)
    s.pipe('cold_water', [(2, 3), (2, 0)], 25, end_gap=.12)
    s.tee('cold_water', 2, 0)
    s.key.networks = {'cold_water': 1}
    return s


def another_office() -> Sheet:
    s = Sheet('camadas de outro escritório', units_per_m=100, layers={'cold_water': 'Azul', 'sanitary': 'Marrom'})
    s.pipe('cold_water', [(0, 0), (8, 0)], 25)
    s.pipe('sanitary', [(0, 2), (8, 2)], 100)
    for i in range(12):
        s.line((0, 4 + i / 8), (8, 4 + i / 8), 'Cinza')
    s.setup = DrawingSetup(confirmed_by='Gabarito gerado', layers={'Azul': 'cold_water', 'Marrom': 'sanitary', 'Cinza': 'ignore'})
    s.key.networks = {'cold_water': 1, 'sanitary': 1}
    return s


def two_storeys() -> Sheet:
    s = Sheet('dois pavimentos lado a lado')
    for dx, z in ((0, 0.), (40, 3.)):
        for system, y, size in (('cold_water', 1, 25), ('sanitary', 3, 100)):
            s.pipe(system, [(dx + 1, y), (dx + 9, y)], size)
            # A resposta é a planta já empilhada: mesma posição, altura do pavimento.
            s.key.pipes[-1].path = [(1, y, z), (9, y, z)]
        for i in range(12):
            s.line((dx, 5 + i / 4), (dx + 10, 5 + i / 4), 'FOLHA')
        s.text(f'PLANTA BAIXA {"TÉRREO" if not z else "1º PAVIMENTO"}', dx, -1, height=.3)
    s.setup = DrawingSetup(confirmed_by='Gabarito gerado', storeys=[
        {'name': 'Térreo', 'elevation_m': 0, 'height_m': 3, 'area': (-2, -2, 12, 9), 'common_point': (0, 0)},
        {'name': '1º pavimento', 'elevation_m': 3, 'height_m': 3, 'area': (38, -2, 52, 9), 'common_point': (40, 0)}])
    return s


def decoys() -> Sheet:
    s = Sheet('hachura, parede e escada perto dos tubos')
    s.pipe('sanitary', [(0, 0), (10, 0)], 100)
    for i in range(20):
        s.line((12 + i * .28, 0), (12 + i * .28, 1.2), 'H-ES-TB')  # Escada desenhada na camada errada.
    for i in range(24):
        s.line((20 + i * .25, 0), (20 + i * .25 + i * .02, 6 - i * .03), 'H-AP-TB')  # Grelha hachurada, como no projeto real.
    for y in (-1, -1.15, 5, 5.15):
        s.line((0, y), (10, y), 'ALVENARIA')
    for i in range(30):
        s.line((i * .3, 6), (i * .3 + .3, 6.3), 'HACHURA')
    s.key.networks = {'sanitary': 1, 'rainwater': 0}
    return s


def arrows() -> Sheet:
    s = Sheet('bitola escrita longe, ligada por seta')
    for i, size in enumerate((40, 50, 75, 100)):
        y = 2 * i
        s.pipe('sanitary', [(0, y), (8, y)], size, label=False)
        s.space.add_leader([(3, y), (4, y + .9), (4.4, y + .9)], dxfattribs={'layer': 'SETAS'})
        s.text(f'%%C{size}', 4.45, y + .86)
    s.key.networks = {'sanitary': 4}
    return s


def arcs() -> Sheet:
    s = Sheet('tubo com trecho em curva')
    points = [(4 + 2 * math.sin(math.radians(a)), 2 - 2 * math.cos(math.radians(a)), 0.) for a in range(0, 91, 5)]
    s.key.pipes.append(AnswerPipe(system='rainwater', path=[(0, 0, 0), *points, (6, 6, 0)], diameter_mm=100))
    s.line((0, 0), (4, 0), 'H-AP-TB')
    s.space.add_arc((4, 2), 2, 270, 360, dxfattribs={'layer': 'H-AP-TB'})
    s.line((6, 2), (6, 6), 'H-AP-TB')
    s.text('%%C100', 1.5, .06)
    s.key.networks = {'rainwater': 1}
    return s


def double_line() -> Sheet:
    s = Sheet('tubo desenhado com duas linhas')
    s.key.pipes.append(AnswerPipe(system='rainwater', path=[(0, 0, 0), (10, 0, 0)], diameter_mm=200))
    for y in (-.1, .1):
        s.line((0, y), (10, y), 'H-AP-TB')
    s.text('%%C200', 4, .16)
    s.key.networks = {'rainwater': 1}
    return s


def legend() -> Sheet:
    s = Sheet('legenda com amostra de tubo')
    s.pipe('cold_water', [(0, 0), (12, 0)], 25)
    s.pipe('sanitary', [(0, 2), (12, 2)], 100)
    s.text('LEGENDA', 20, 3.2, height=.25)
    for i, (system, label) in enumerate((('cold_water', 'TUBULAÇÃO DE ÁGUA FRIA'), ('sanitary', 'TUBULAÇÃO DE ESGOTO'))):
        s.line((20, 2.5 - i * .5), (21, 2.5 - i * .5), LAYERS[system])
        s.text(label, 21.2, 2.45 - i * .5)
    s.key.networks = {'cold_water': 1, 'sanitary': 1}
    return s


def parallel_pipes() -> Sheet:
    s = Sheet('tubos paralelos, só um com bitola escrita')
    s.pipe('cold_water', [(0, 0), (8, 0)], 25)
    # A segunda linha não tem bitola no desenho: o certo é o programa dizer que não sabe.
    s.pipe('cold_water', [(0, -.4), (8, -.4)])
    s.pipe('sanitary', [(0, .5), (8, .5)], 100)
    s.key.networks = {'cold_water': 2, 'sanitary': 1}
    return s


def big_network(seed: int = 7) -> Sheet:
    """Tronco com 60 ramais sorteados e uma segunda rede cruzando por cima."""
    rng = random.Random(seed)
    s = Sheet('rede grande sorteada')
    xs = sorted(rng.sample(range(2, 238, 3), 60))
    crossing = [x + 1.5 for x in xs[::6]]
    s.pipe('sanitary', [(0, 0), (240, 0)], 150, breaks=[(x, 0) for x in crossing])
    for x in xs:
        side, length = rng.choice((1, -1)), rng.uniform(1, 6)
        s.pipe('sanitary', [(x, side * length), (x, 0)], rng.choice((40, 50, 75, 100)), end_gap=.12)
        s.tee('sanitary', x, 0, angle=0 if side > 0 else 180)
    for x in crossing:
        s.pipe('cold_water', [(x, -4), (x, 4)], 25)
    s.key.networks = {'sanitary': 1, 'cold_water': len(crossing)}
    return s


@dataclass(frozen=True)
class KnownDrawing:
    slug: str
    build: Callable[[], Sheet]


KNOWN_DRAWINGS = [KnownDrawing(f.__name__, f) for f in (simple_branches, crossings, inspection_boxes, millimetres, another_office, two_storeys,
                                                        decoys, arrows, arcs, double_line, legend, parallel_pipes, big_network)]


def write_known_drawings(folder: str | Path) -> list[tuple[str, Path, Sheet]]:
    """Grava o DXF, o gabarito e, quando existe, a confirmação de camadas de cada caso."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for item in KNOWN_DRAWINGS:
        sheet = item.build()
        path = folder / f'{item.slug}.dxf'
        sheet.doc.saveas(path)
        path.with_suffix('.gabarito.json').write_text(sheet.key.model_dump_json(indent=1), encoding='utf-8')
        if sheet.setup:
            path.with_suffix('.camadas.json').write_text(sheet.setup.model_dump_json(indent=1), encoding='utf-8')
        rows.append((item.slug, path, sheet))
    return rows
