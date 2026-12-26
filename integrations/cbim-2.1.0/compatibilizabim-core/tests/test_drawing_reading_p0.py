"""P0 do roadmap: bitola lida do desenho, "sem bitola" e escala conferida por uma pessoa."""
import json

import ezdxf
import ifcopenshell
import ifcopenshell.util.element as element_util
import pytest
from cbim_sdk import CBIMProject
from cbim_sdk.models import Fitting, Pipe, Point3D, System

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.cad.model import CadBlock, CadDocument, CadInsert, CadLine, CadPoint, CadText
from compatibilizabim_core.cad.scale import (
    ScaleConfirmation, assess_scale, confirm_scale, parse_scale_confirmation, rescale)
from compatibilizabim_core.cad.text import decode_cad_text
from compatibilizabim_core.dwg.acadsharp import ACadSharpProvider
from compatibilizabim_core.dwg.models import BridgePayload, DWGImportDiagnostics
from compatibilizabim_core.ifc import IFCBridge
from compatibilizabim_core.mep.network_reconstruction import MEPNetworkReconstructor
from compatibilizabim_core.mep.text_intelligence import parse_text_facts
from compatibilizabim_core.pipeline import CADToCBIMPipeline
from compatibilizabim_core.quantities import QuantityCalculator
from compatibilizabim_core.validation import dxf_cli


@pytest.mark.parametrize('raw, clean', [
    ('%%C100', 'Ø100'), ('%%c50', 'Ø50'), ('%%216 25', 'Ø 25'), (r'\U+00D8 32', 'Ø 32'), (r'\U+2205 40', 'Ø 40'),
    ('45%%D', '45°'), (r'AP\P%%C100', 'AP\nØ100'), (r'{\fArial|b0|i0;Recalque}\P%%C89 CPVC', 'Recalque\nØ89 CPVC'),
    ('Ø100', 'Ø100'), ('', ''),
])
def test_cad_codes_become_the_text_people_see(raw, clean):
    assert decode_cad_text(raw) == clean
    assert decode_cad_text(clean) == clean


@pytest.mark.parametrize('text, millimetres', [
    ('%%C100', 100), (r'AP\P%%C100', 100), ('AF_DN25', 25), ('DN 32', 32), ('Diâmetro 50 mm', 50), ('Ø2,5 cm', 25),
    ('G%%C4"', 101.6), ('Ø6"', 152.4), ('Ø1 1/2"', 38.1), ('Ø1.1/4"', 31.75), ('3/4"', 19.05), ('Ø100 MANILHA', 100),
    ('Q = 25 m³/h', None), ('ESCALA 1:50', None), ('48.000 btu/h', None), ('i=0,010m/m', None), ('ENDN 50', None),
])
def test_reads_the_size_written_in_brazilian_drawings(text, millimetres):
    assert parse_text_facts(text).diameter_mm == (pytest.approx(millimetres) if millimetres else None)


@pytest.mark.parametrize('text', ['Tubo c/ cap', 'NÍVEL SUPERIOR', 'GRUPO GERADOR', 'ESPAÇO', 'CAPTAÇÃO', 'OFF'])
def test_short_codes_inside_words_are_not_evidence(text):
    facts = parse_text_facts(text)
    assert (facts.systems, facts.material, facts.vertical_directive) == ((), None, None)


def test_dwg_text_is_decoded_and_the_original_is_kept():
    text = {'id': 't', 'kind': 'text', 'text': r'AP\P%%C100', 'position': {'x': 0, 'y': 0}}
    document = {'source_id': 'x', 'entities': [text], 'blocks': {'B': {'name': 'B', 'entities': [text]}}}
    payload = BridgePayload(document=document, diagnostics=DWGImportDiagnostics(provider='x', source_path='x'))
    result = ACadSharpProvider.result_from_payload(payload, 'x.dwg').document
    for entity in (result.entities[0], result.blocks['B'].entities[0]):
        assert entity.text == 'AP\nØ100'
        assert entity.metadata['raw_text'] == r'AP\P%%C100'


def _network(text=None):
    entities = [CadLine(id='l1', layer='H-AF-TB', start=CadPoint(x=0, y=0), end=CadPoint(x=4, y=0))]
    if text:
        entities.append(CadText(id='t1', layer='TEXTO', text=text, position=CadPoint(x=2, y=.2), height=.1))
    return CADToCBIMPipeline().run(CadDocument(source_id='x', entities=entities), include_fire=False)[2]


def test_pipe_without_written_size_stays_without_size_everywhere(tmp_path):
    project = _network()
    pipe = next(e for e in project.elements if isinstance(e, Pipe))
    assert pipe.diameter is None
    assert pipe.properties['review_reason'] == 'diameter_missing'
    row = next(r for r in QuantityCalculator().calculate(project).rows if r.element_id == pipe.id)
    assert (row.length_m, row.volume_m3) == (4, 0)

    path = IFCBridge().export(project, tmp_path / 'x.ifc')
    segment = ifcopenshell.open(str(path)).by_type('IfcPipeSegment')[0]
    psets = element_util.get_psets(segment)
    assert 'NominalDiameter' not in psets['CompatibilizaBIM']
    assert psets['CompatibilizaBIM']['NominalDiameterStatus'] == 'Sem bitola'
    assert set(psets['BaseQuantities']) - {'id'} == {'Length'}
    assert next(e for e in IFCBridge().import_file(path).elements if e.type == 'pipe').diameter is None


def test_written_size_reaches_the_pipe():
    pipe = next(e for e in _network(r'AF\P%%C32').elements if isinstance(e, Pipe))
    assert pipe.diameter == pytest.approx(.032)
    assert pipe.properties['diameter_source'] == 'nearby_text'


def test_unknown_size_next_to_a_known_one_is_not_a_reducer():
    def fittings(second):
        pipes = [Pipe(path=[Point3D(x=0, y=0), Point3D(x=1, y=0)], diameter=.05, system_id='s'),
                 Pipe(path=[Point3D(x=1, y=0), Point3D(x=2, y=0)], diameter=second, system_id='s')]
        project = CBIMProject(name='x', systems=[System(id='s', name='AF', discipline='plumbing')], elements=pipes)
        return [e.fitting_type for e in MEPNetworkReconstructor().reconstruct(project)[0].elements if isinstance(e, Fitting)]
    assert fittings(.025) == ['reducer']
    assert fittings(None) == []


# -- escala -----------------------------------------------------------------

UNITS = {'m': (6, 1.), 'cm': (5, 100.), 'mm': (4, 1000.)}


def _plan(path, unit='m', declared=None, text_height_m=.12):
    """Planta de 8 × 5 m com tubo, bitola escrita e uma cota; desenhada em ``unit``."""
    code, factor = UNITS[unit]
    doc = ezdxf.new('R2018', setup=True)
    doc.units = UNITS[declared][0] if declared else code
    space = doc.modelspace()
    for a, b in (((0, 0), (8, 0)), ((8, 0), (8, 5)), ((8, 5), (0, 5)), ((0, 5), (0, 0))):
        space.add_line([v * factor for v in a], [v * factor for v in b], dxfattribs={'layer': 'A-WALL'})
    space.add_line((1 * factor, 1 * factor), (5 * factor, 1 * factor), dxfattribs={'layer': 'H-AF-TB'})
    space.add_text('%%C50', height=text_height_m * factor, dxfattribs={'layer': 'TEXTO', 'insert': (3 * factor, 1.1 * factor)})
    space.add_aligned_dim(p1=(0, 0), p2=(8 * factor, 0), distance=.5 * factor).render()
    doc.saveas(path)
    return path


def _run(source, out, *extra):
    code = dxf_cli.main(['--source', str(source), '--discipline', 'hydraulic', '--output', str(out), *extra])
    return code, json.loads((out / 'validation-batch.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('unit, declared', [
    ('m', None), ('cm', None), ('mm', None), ('cm', 'mm'), ('mm', 'm'), ('cm', 'm'), ('m', 'mm')])
def test_nothing_is_converted_until_someone_confirms_a_measure(tmp_path, unit, declared, capsys):
    source = _plan(tmp_path / 'p.dxf', unit, declared)
    code, batch = _run(source, tmp_path / 'out')
    assert code == 5
    assert batch['reports'] == []
    assert not list((tmp_path / 'out').glob('*.ifc')) and not list((tmp_path / 'out').glob('*.cbim.json'))
    assessment = json.loads((tmp_path / 'out' / 'hydraulic-p.scale.json').read_text(encoding='utf-8'))
    assert assessment['status'] == ('suspect' if declared else 'unconfirmed')

    # Quem usa o CAD mede a parede de 8 m com o comando DIST e informa os dois números.
    units = 8 * UNITS[unit][1]
    code, batch = _run(source, tmp_path / 'ok', '--confirm-scale', f'{units:g}:8', '--scale-confirmed-by', 'Victor')
    assert code in (0, 1)
    report = batch['reports'][0]
    assert 'scale_unconfirmed' not in report['failed_criteria']
    assert (report['scale']['status'], report['scale']['confirmed_by']) == ('confirmed', 'Victor')
    pipe = next(e for e in json.loads((tmp_path / 'ok' / 'hydraulic-p.cbim.json').read_text(encoding='utf-8'))['elements'] if e['type'] == 'pipe')
    assert pipe['path'][1]['x'] - pipe['path'][0]['x'] == pytest.approx(4)
    assert pipe['diameter'] == pytest.approx(.05)


def test_technical_run_without_measure_fails_the_report(tmp_path):
    code, batch = _run(_plan(tmp_path / 'p.dxf'), tmp_path / 'out', '--allow-unconfirmed-scale')
    assert code == 1
    assert 'scale_unconfirmed' in batch['reports'][0]['failed_criteria']


@pytest.mark.parametrize('arguments', [
    ['--confirm-scale', '8:8'], ['--confirm-scale', '8', '--scale-confirmed-by', 'x'],
    ['--confirm-scale', '0:8', '--scale-confirmed-by', 'x'], ['--confirm-scale', 'a:b', '--scale-confirmed-by', 'x']])
def test_measure_without_name_or_with_invalid_numbers_is_refused(tmp_path, arguments):
    with pytest.raises(SystemExit):
        _run(_plan(tmp_path / 'p.dxf'), tmp_path / 'out', *arguments)


def test_plotted_detail_is_suspected_and_the_quoted_scale_is_suggested():
    entities = [CadLine(id='a', start=CadPoint(x=0, y=0), end=CadPoint(x=.2, y=0)),
                *(CadText(id=f't{i}', text='Ø50', position=CadPoint(x=.01 * i, y=0), height=.002) for i in range(4)),
                CadText(id='s', text='ESCALA 1:25', position=CadPoint(x=0, y=0), height=.002)]
    assessment = assess_scale(CadDocument(source_id='x', entities=entities), unit_name='Millimeters', unit_scale=.001)
    assert assessment.status == 'suspect'
    assert assessment.scale_notes == [25]
    assert assessment.suggested_scale_to_m == pytest.approx(.025)


def test_dimensions_written_by_hand_reveal_the_real_scale(tmp_path):
    doc = ezdxf.new('R2018', setup=True)
    doc.units = 4
    for i, length in enumerate((200, 300, 450)):
        dimension = doc.modelspace().add_aligned_dim(p1=(0, i * 50), p2=(length, i * 50), distance=5, text=f'{length / 40:.2f}'.replace('.', ','))
        dimension.render()
    doc.saveas(tmp_path / 'd.dxf')
    document = DXFImporter().read(tmp_path / 'd.dxf')
    assessment = assess_scale(document, unit_name='Millimeters')
    assert assessment.status == 'suspect'
    assert assessment.suggested_scale_to_m == pytest.approx(.025, rel=.01)
    assert assessment.references[0].drawing_units == pytest.approx(450)


def test_confirmed_measure_rescales_geometry_blocks_and_texts():
    document = CadDocument(source_id='x', entities=[
        CadLine(id='a', start=CadPoint(x=0, y=0), end=CadPoint(x=.2, y=0, z=.1)),
        CadInsert(id='i', block_name='B', position=CadPoint(x=.1, y=0), xscale=2, rotation_deg=30),
        CadText(id='t', text='Ø50', position=CadPoint(x=.1, y=0), height=.002),
    ], blocks={'B': CadBlock(name='B', base_point=CadPoint(x=.01, y=0), entities=[
        CadLine(id='b', start=CadPoint(x=0, y=0), end=CadPoint(x=.01, y=0))])}, metadata={'scale_to_m': .001})
    result, assessment = confirm_scale(document, assess_scale(document), ScaleConfirmation(drawing_units=200, real_m=5, confirmed_by='Ana'))
    assert result.entities[0].end.x == pytest.approx(5) and result.entities[0].end.z == pytest.approx(2.5)
    insert = result.entities[1]
    assert (insert.position.x, insert.xscale, insert.rotation_deg) == (pytest.approx(2.5), 2, 30)
    assert result.entities[2].height == pytest.approx(.05)
    assert result.blocks['B'].entities[0].end.x == pytest.approx(.25)
    assert assessment.scale_to_m == pytest.approx(.025)
    assert result.metadata['scale_confirmed_by'] == 'Ana'
    assert document.entities[0].end.x == .2


def test_measure_read_with_rounding_keeps_the_declared_unit():
    document = CadDocument(source_id='x', entities=[CadLine(id='a', start=CadPoint(x=0, y=0), end=CadPoint(x=8, y=0))], metadata={'scale_to_m': 1.})
    _, assessment = confirm_scale(document, assess_scale(document), parse_scale_confirmation('8,03:8', 'Ana'))
    assert assessment.scale_to_m == 1.


def test_rescale_refuses_invalid_factor():
    with pytest.raises(ValueError):
        rescale(CadDocument(source_id='x'), 0)
