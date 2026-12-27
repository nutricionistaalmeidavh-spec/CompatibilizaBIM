"""P1 do roadmap: cada sistema vira uma rede só, ou o relatório lista onde ela quebra."""
import math

import ezdxf
import pytest

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.connectivity import MEPConnectivityEngine
from compatibilizabim_core.pipeline import CADToCBIMPipeline


class Drawing:
    """Desenha como nas plantas reais: tubo parado na borda da conexão e partido nos cruzamentos."""

    def __init__(self):
        self.doc = ezdxf.new('R2018')
        self.doc.units = 6
        self.space = self.doc.modelspace()
        elbow = self.doc.blocks.new('H-U-ES-TB_COR0900_100')
        elbow.add_circle((0, 0), .06)
        tee = self.doc.blocks.new('TEE_100')
        tee.add_lwpolyline([(-.1, -.06), (.1, -.06), (.1, .12), (-.1, .12)], close=True)
        box = self.doc.blocks.new('CXI-60')
        box.add_lwpolyline([(-.4, -.4), (.4, -.4), (.4, .4), (-.4, .4)], close=True)
        self.text = 0

    def pipe(self, a, b, layer='H-ES-TB', size='%%C100'):
        self.space.add_line(a, b, dxfattribs={'layer': layer})
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + .05)
        self.space.add_text(size, height=.1, dxfattribs={'layer': 'TEXTO', 'insert': middle})

    def block(self, name, at, rotation=0, layer='H-ES-CX'):
        self.space.add_blockref(name, at, dxfattribs={'layer': layer, 'rotation': rotation})

    def convert(self, path):
        self.doc.saveas(path)
        cad, _, project = CADToCBIMPipeline().run(DXFImporter().read(path), include_fire=False)
        self.project = project
        return {n.name: n for n in MEPConnectivityEngine().summarize(project)}

    def length(self):
        return sum(math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)) for e in self.project.elements if e.type == 'pipe' for a, b in zip(e.path, e.path[1:]))

    def fittings(self):
        return sorted(e.fitting_type for e in self.project.elements if e.type == 'fitting')


def test_whole_branch_becomes_one_network(tmp_path):
    d = Drawing()
    d.pipe((0, 0), (4.94, 0)); d.block('H-U-ES-TB_COR0900_100', (5, 0)); d.pipe((5, .06), (5, 3))
    d.pipe((2, 1), (2, .12)); d.block('TEE_100', (2, 0))
    networks = d.convert(tmp_path / 'a.dxf')
    assert (networks['Esgoto sanitário'].pieces, networks['Esgoto sanitário'].breaks) == (1, [])
    assert d.fittings() == ['elbow', 'tee']
    # O comprimento passa a ir até o eixo da conexão: 5 + 3 + 1 m.
    assert d.length() == pytest.approx(9)


def test_pipe_broken_at_a_crossing_is_one_pipe_and_does_not_join_the_other(tmp_path):
    d = Drawing()
    d.pipe((0, 0), (2.9, 0)); d.pipe((3.1, 0), (6, 0), size='')
    d.pipe((3, -2), (3, 2))
    networks = d.convert(tmp_path / 'a.dxf')
    pipes = [e for e in d.project.elements if e.type == 'pipe']
    assert len(pipes) == 2
    # A bitola escrita num pedaço vale para o tubo inteiro.
    assert all(p.diameter == pytest.approx(.1) for p in pipes)
    assert d.length() == pytest.approx(10)
    only = networks['Esgoto sanitário']
    assert only.pieces == 2
    assert (only.breaks[0].reason, only.breaks[0].x, only.breaks[0].y) == ('crossing', 3, 0)


def test_gap_without_anything_crossing_is_reported_and_not_invented(tmp_path):
    d = Drawing()
    d.pipe((0, 0), (3, 0)); d.pipe((3.5, 0), (5, 0))
    network = d.convert(tmp_path / 'a.dxf')['Esgoto sanitário']
    assert network.pieces == 2
    assert (network.breaks[0].reason, network.breaks[0].gap_m, network.breaks[0].length_m) == ('gap', pytest.approx(.5), pytest.approx(1.5))
    assert d.length() == pytest.approx(4.5)


def test_pipes_meet_at_the_inspection_box_even_when_aligned(tmp_path):
    d = Drawing()
    d.block('CXI-60', (5, 0), layer='H-TC-CX')
    d.pipe((0, 0), (4.6, 0)); d.pipe((5.4, 0), (9, 0)); d.pipe((5, 3), (5, .4))
    network = d.convert(tmp_path / 'a.dxf')['Esgoto sanitário']
    assert network.pieces == 1
    box = next(e for e in d.project.elements if e.type == 'equipment')
    assert (box.equipment_type, len(box.properties['connected_pipe_ids'].split(','))) == ('CXI-60', 3)
    assert len([e for e in d.project.elements if e.type == 'pipe']) == 3


def test_box_without_pipes_and_name_that_only_looks_like_one_stay_out(tmp_path):
    d = Drawing()
    d.pipe((0, 0), (4, 0)); d.block('CXI-60', (8, 8), layer='H-TC-CX')
    d.convert(tmp_path / 'a.dxf')
    assert not [e for e in d.project.elements if e.type == 'equipment']


def test_different_systems_never_connect(tmp_path):
    d = Drawing()
    d.pipe((0, 0), (3, 0)); d.pipe((3, 0), (6, 0), layer='H-AP-TB')
    networks = d.convert(tmp_path / 'a.dxf')
    assert {name: n.pieces for name, n in networks.items()} == {'Esgoto sanitário': 1, 'Água pluvial': 1}


def test_branch_inherits_the_height_of_the_pipe_it_reaches(tmp_path):
    d = Drawing()
    d.pipe((0, 0), (6, 0), size='%%C100 h=30cm'); d.pipe((3, 3), (3, .12)); d.block('TEE_100', (3, 0))
    network = d.convert(tmp_path / 'a.dxf')['Esgoto sanitário']
    assert network.pieces == 1
    assert {round(p.z, 3) for e in d.project.elements if e.type == 'pipe' for p in e.path} == {.3}
