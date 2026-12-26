"""P1 do roadmap: cotas, atributos e curvas do DWG chegam ao motor; a ponte antiga fica de reserva."""
import json
import math
import sys

import ezdxf
import pytest
from ezdxf.math import OCS, Vec3

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.cad.model import CadPoint
from compatibilizabim_core.dwg import ACadSharpProvider
from compatibilizabim_core.geometry.blocks import expand_blocks


def _drawing():
    doc = ezdxf.new('R2018', setup=True)
    doc.units = 6
    block = doc.blocks.new('TE_ESGOTO')
    block.add_line((0, 0), (.1, 0))
    block.add_attdef('BITOLA', (0, .05), dxfattribs={'height': .05})
    space = doc.modelspace()
    space.add_line((0, 0), (8, 0), dxfattribs={'layer': 'H-ES-TB'})
    space.add_blockref('TE_ESGOTO', (4, 0), dxfattribs={'layer': 'H-ES-CX'}).add_auto_attribs({'BITOLA': '%%c100'})
    space.add_linear_dim(base=(0, 1), p1=(0, 0), p2=(8, 0)).render()
    space.add_spline([(0, 3), (1, 4), (2, 3), (3, 4)])
    space.add_ellipse((6, 3), major_axis=(1, 0), ratio=.5)
    space.add_mtext('%%C100', dxfattribs={'insert': (5, 2), 'char_height': .12})
    space.add_leader([(4.5, 0), (4.8, 1.9)])
    return doc


def _payload(source, entities=None, scale=1.):
    entities = entities if entities is not None else [
        {'id': 'dwg:1', 'kind': 'line', 'layer': 'H-ES-TB', 'start': {'x': 0, 'y': 0}, 'end': {'x': 8, 'y': 0}},
        {'id': 'dwg:2', 'kind': 'insert', 'layer': 'H-ES-CX', 'block_name': 'TE_ESGOTO', 'position': {'x': 4, 'y': 0}},
        {'id': 'dwg:3', 'kind': 'spline', 'points': [{'x': 0, 'y': 3}, {'x': 3, 'y': 4}]}]
    return {'document': {'source_id': 'dwg:x', 'source_format': 'dwg', 'entities': entities},
            'diagnostics': {'provider': 'acadsharp', 'source_path': str(source), 'unit_name': 'Meters', 'unit_scale_to_m': scale,
                            'total_entities': len(entities), 'converted_entities': len(entities)}, 'xrefs': []}


def _read(tmp_path, dxf_bytes, payload=None, old_bridge=False):
    """Ponte de mentira com o mesmo contrato de arquivos da ACadSharp."""
    source = tmp_path / 'planta.dwg'
    source.write_bytes(b'AC1032')
    (tmp_path / 'payload.json').write_text(json.dumps(payload or _payload(source)), encoding='utf-8')
    if dxf_bytes is not None:
        (tmp_path / 'copy.dxf').write_bytes(dxf_bytes)
    script = tmp_path / 'bridge.py'
    script.write_text(f'''
import shutil, sys, pathlib
here = pathlib.Path({str(tmp_path)!r})
if {old_bridge!r} and len(sys.argv) != 3: sys.exit(2)
shutil.copy(here / 'payload.json', sys.argv[2])
if len(sys.argv) == 5 and (here / 'copy.dxf').exists(): shutil.copy(here / 'copy.dxf', sys.argv[4])
''', encoding='utf-8')
    provider = ACadSharpProvider(command=[sys.executable, str(script), '{source}', '{target}', '--dxf', '{dxf}'])
    return provider.read_result(source)


def _bytes(doc, tmp_path):
    path = tmp_path / 'drawing.dxf'
    doc.saveas(path)
    return path.read_bytes()


def test_dimensions_attributes_curves_and_leaders_reach_the_engine(tmp_path):
    result = _read(tmp_path, _bytes(_drawing(), tmp_path))
    document = result.document
    assert document.metadata['converted_via_dxf'] and document.metadata['native_dwg']
    assert (document.source_format, document.source_path) == ('dwg', str(tmp_path / 'planta.dwg'))
    assert [(d.text, d.measured_m) for d in document.dimensions] == [('800', pytest.approx(8))]  # estilo da cota em cm
    insert = next(e for e in document.entities if e.kind == 'insert')
    assert insert.attributes == {'BITOLA': 'Ø100'}
    tag = next(e for e in document.entities if e.kind == 'text' and e.metadata.get('attribute_tag') == 'BITOLA')
    assert (tag.text, tag.metadata['insert_id']) == ('Ø100', insert.id)
    spline = next(e for e in document.entities if e.kind == 'spline')
    # A curva passa pelos pontos clicados; antes chegava como a poligonal dos pontos de controle.
    assert min(math.dist((p.x, p.y), (1, 4)) for p in spline.points) < .02
    ellipse = next(e for e in document.entities if e.kind == 'polyline')
    assert max(p.x for p in ellipse.points) == pytest.approx(7, abs=.01)
    assert [(p.x, p.y) for p in document.leaders[0].points] == [(4.5, 0), (4.8, 1.9)]
    assert result.diagnostics.coverage == 1


@pytest.mark.parametrize('case', ['sem copia', 'corrompida', 'com menos pecas', 'outra unidade', 'ponte antiga'])
def test_simple_reading_takes_over_and_says_so(tmp_path, case):
    drawing = _drawing()
    data = _bytes(drawing, tmp_path)
    if case == 'sem copia':
        result = _read(tmp_path, None)
    elif case == 'corrompida':
        result = _read(tmp_path, data[:len(data) // 3])
    elif case == 'com menos pecas':
        line = {'kind': 'line', 'start': {'x': 0, 'y': 0}, 'end': {'x': 1, 'y': 0}}
        result = _read(tmp_path, data, _payload('x', [{'id': f'dwg:{i}', **line} for i in range(5)]))
    elif case == 'outra unidade':
        drawing.units = 4
        result = _read(tmp_path, _bytes(drawing, tmp_path))
    else:
        result = _read(tmp_path, data, old_bridge=True)
    assert result.document.dimensions == []
    assert result.document.entities[0].id.startswith('dwg:')
    assert 'leitura simplificada' in result.diagnostics.warnings[-1]


def test_inserts_drawn_on_other_planes_land_where_they_appear(tmp_path):
    doc = ezdxf.new('R2018')
    doc.units = 6
    doc.blocks.new('J').add_line((0, 0), (1, 0))
    space = doc.modelspace()
    isometric = Vec3(1, -1, 1).normalize()
    expected = Vec3(3, 2, 1)
    space.add_blockref('J', OCS(isometric).from_wcs(expected), dxfattribs={'extrusion': isometric})
    mirrored = space.add_blockref('J', OCS((0, 0, -1)).from_wcs((5, 0, 0)), dxfattribs={'extrusion': (0, 0, -1), 'rotation': 30})
    doc.saveas(tmp_path / 'i.dxf')
    document = DXFImporter().read(tmp_path / 'i.dxf')
    tilted, flipped = [e for e in document.entities if e.kind == 'insert']
    assert (tilted.position.x, tilted.position.y, tilted.position.z) == pytest.approx(tuple(expected))
    assert tilted.metadata['tilted_insert'] is True
    # Referência independente: a própria ezdxf explode o bloco espelhado.
    true_end = next(iter(mirrored.virtual_entities())).dxf.end
    line = [e for e in expand_blocks(document).entities if e.id.startswith(flipped.id + '/')][0]
    assert (line.end.x, line.end.y) == pytest.approx((true_end.x, true_end.y))


def test_dynamic_block_keeps_its_own_geometry_and_the_original_name(tmp_path):
    doc = ezdxf.new('R2018')
    original = doc.blocks.new('TE_100')
    copy = doc.blocks.new_anonymous_block(type_char='U')
    copy.add_line((0, 0), (2, 0))
    doc.appids.add('AcDbBlockRepBTag')
    copy.block_record.set_xdata('AcDbBlockRepBTag', [(1070, 1), (1005, original.block_record.dxf.handle)])
    doc.modelspace().add_blockref(copy.name, (0, 0))
    doc.saveas(tmp_path / 'd.dxf')
    document = DXFImporter().read(tmp_path / 'd.dxf')
    name = document.entities[0].block_name
    assert name.endswith('|TE_100')
    assert document.blocks[name].entities[0].end == CadPoint(x=2, y=0)


def test_repeated_insert_and_bulged_polyline_are_not_simplified(tmp_path):
    doc = ezdxf.new('R2018')
    doc.units = 6
    doc.blocks.new('R').add_line((0, 0), (1, 0))
    space = doc.modelspace()
    space.add_blockref('R', (0, 0), dxfattribs={'row_count': 2, 'column_count': 3, 'row_spacing': 1, 'column_spacing': 2})
    space.add_polyline2d([(0, 0, 0, 0, 1), (2, 0, 0, 0, 0)], format='xyseb')
    doc.saveas(tmp_path / 'r.dxf')
    document = DXFImporter().read(tmp_path / 'r.dxf')
    inserts = [e for e in document.entities if e.kind == 'insert']
    assert len(inserts) == 6 and len({e.id for e in inserts}) == 6
    arc = next(e for e in document.entities if e.kind == 'polyline')
    assert min(p.y for p in arc.points) == pytest.approx(-1, abs=.01)
