import builtins
import collections
import json
import math
from pathlib import Path

import pytest

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.unit

from cbim_sdk import CBIMProject
from cbim_sdk.models import Column, Pipe, Point3D
from compatibilizabim_core.dwg import DWGToCBIMPipeline
from compatibilizabim_core.ifc import IFCBridge, IfcOpenShellUnavailable
from compatibilizabim_core.validation import cli, dxf_cli
from ifc_sample import sample_project

# Gravado pelo antigo gravador próprio (Core 2.1.0, main 499b5def) a partir do mesmo sample_project().
LEGACY_IFC = Path(__file__).parent / 'fixtures' / 'legacy-v1.47.ifc'


@pytest.fixture
def without_ifcopenshell(monkeypatch):
    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name.partition('.')[0] == 'ifcopenshell':
            raise ImportError('biblioteca ausente')
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', blocked)


@pytest.fixture(scope='module')
def exported(tmp_path_factory):
    return IFCBridge().export(sample_project(), tmp_path_factory.mktemp('ifc') / 'novo.ifc')


def _meshes(model):
    settings = ifcopenshell.geom.settings()
    settings.set('use-world-coords', True)
    iterator = ifcopenshell.geom.iterator(settings, model, 1)
    assert iterator.initialize()
    found = {}
    while True:
        shape = iterator.get()
        v = shape.geometry.verts
        f = shape.geometry.faces
        points = [v[i:i + 3] for i in range(0, len(v), 3)]
        found[model.by_guid(shape.guid).is_a()] = points, [f[i:i + 3] for i in range(0, len(f), 3)]
        if not iterator.next():
            return found


def _volume(points, faces):
    ox, oy, oz = points[0]
    total = 0.
    for a, b, c in faces:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = [(p[0] - ox, p[1] - oy, p[2] - oz) for p in (points[a], points[b], points[c])]
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return total / 6


def _described(model):
    """(elemento, conjunto, nome) -> valor, para todas as propriedades e quantidades."""
    rows = {}
    for rel in model.by_type('IfcRelDefinesByProperties'):
        definition = rel.RelatingPropertyDefinition
        for item in definition.HasProperties if definition.is_a('IfcPropertySet') else definition.Quantities:
            value = item.NominalValue if definition.is_a('IfcPropertySet') else item[3]
            rows[rel.RelatedObjects[0].GlobalId, definition.Name, item.Name] = getattr(value, 'wrappedValue', value)
    return rows


def test_new_and_legacy_files_reopen_the_same_project(exported):
    assert IFCBridge().import_file(exported) == sample_project()
    assert IFCBridge().import_file(LEGACY_IFC) == sample_project()


def test_nothing_the_legacy_writer_recorded_is_lost(exported):
    new, old = ifcopenshell.open(str(exported)), ifcopenshell.open(str(LEGACY_IFC))
    for kind in ('IfcElement', 'IfcSpatialStructureElement', 'IfcSystem', 'IfcProject'):
        assert {(e.is_a(), e.GlobalId, e.Name) for e in new.by_type(kind)} == {(e.is_a(), e.GlobalId, e.Name) for e in old.by_type(kind)}
    before, after = _described(old), _described(new)
    assert before.keys() <= after.keys()
    for key, value in before.items():
        assert after[key] == (pytest.approx(value) if isinstance(value, float) else value), key
    members = lambda m: {e.GlobalId for rel in m.by_type('IfcRelAssignsToGroup') for e in rel.RelatedObjects}
    assert members(new) == members(old) and len(members(new)) == 7


def test_new_file_has_no_schema_or_rule_issue(exported):
    result = IFCBridge.validate_with_ifcopenshell(exported, express_rules=True)
    assert result['valid'], result['issues']


def test_units_levels_and_world_coordinates(exported):
    model = ifcopenshell.open(str(exported))
    assert ifcopenshell.util.unit.calculate_unit_scale(model) == 1
    assert [s.Elevation for s in model.by_type('IfcBuildingStorey')] == [0, 3]
    boxes = {kind: [(min(axis), max(axis)) for axis in zip(*points)] for kind, (points, _) in _meshes(model).items()}
    assert boxes['IfcSlab'] == [pytest.approx(v) for v in ((0, 5), (0, 4), (3, 3.12))]
    # Coluna gira em torno do próprio centro.
    assert sum(boxes['IfcColumn'][0]) == pytest.approx(0) and sum(boxes['IfcColumn'][1]) == pytest.approx(0)
    # A escada ocupa o contorno reconhecido no CAD.
    assert boxes['IfcStair'] == [pytest.approx(v) for v in ((4, 7), (0, 3), (3, 6))]
    # Trecho longe da origem continua no lugar.
    assert boxes['IfcPipeFitting'][0][0] < -897.9 < -200.1 < boxes['IfcPipeFitting'][1][0]


def test_every_solid_is_closed_and_faces_outwards(exported):
    for kind, (points, faces) in _meshes(ifcopenshell.open(str(exported))).items():
        assert _volume(points, faces) > 0, kind
        edges = collections.Counter((a, b) for f in faces for a, b in zip(f, f[1:] + f[:1]))
        assert all(edges[b, a] == n for (a, b), n in edges.items()), kind


def test_long_text_and_empty_properties_are_kept(tmp_path):
    column = Column(id='c', center=Point3D(x=0, y=0), width=.2, depth=.2, height=3, properties={'ids': 'x' * 400, 'vazio': None, 'ok': True})
    path = IFCBridge().export(CBIMProject(name='P', elements=[column]), tmp_path / 'c.ifc')
    values = {name: value for (_, _, name), value in _described(ifcopenshell.open(str(path))).items()}
    assert values['ids'] == 'x' * 400 and values['vazio'] is None and values['ok'] is True
    assert IFCBridge.validate_with_ifcopenshell(path, express_rules=True)['valid']


@pytest.mark.parametrize('name', ['legacy', 'auto'])
def test_disabled_writers_are_refused_with_an_explanation(name, capsys):
    with pytest.raises(ValueError, match='desativado'):
        IFCBridge(name)
    with pytest.raises(SystemExit):
        cli.parser().parse_args(['--ifc-backend', name])
    assert 'desativado' in capsys.readouterr().err


def test_failed_export_keeps_the_previous_file_and_leaves_no_partial(tmp_path):
    target = tmp_path / 'x.ifc'
    target.write_text('anterior')
    broken = Pipe(path=[Point3D(x=0, y=0), Point3D(x=math.nan, y=0)], diameter=.02)
    with pytest.raises(ValueError, match='não finito'):
        IFCBridge().export(CBIMProject(name='P', elements=[broken]), target)
    assert target.read_text() == 'anterior' and list(tmp_path.iterdir()) == [target]


def test_without_the_library_nothing_is_written_and_old_files_still_open(tmp_path, without_ifcopenshell):
    with pytest.raises(IfcOpenShellUnavailable, match='nenhum IFC foi gravado'):
        IFCBridge().export(sample_project(), tmp_path / 'x.ifc')
    assert not list(tmp_path.iterdir())
    assert IFCBridge().import_file(LEGACY_IFC) == sample_project()


def test_pipeline_checks_the_library_before_reading_the_drawing(tmp_path, without_ifcopenshell):
    class Importer:
        def read_result(self, source):
            raise AssertionError('não deveria ler o desenho')
    with pytest.raises(IfcOpenShellUnavailable):
        DWGToCBIMPipeline(Importer()).run(tmp_path / 'a.dwg', export_ifc=tmp_path / 'a.ifc')


def test_command_lines_report_the_missing_library(tmp_path, without_ifcopenshell, capsys):
    source, output = tmp_path / 'a.dxf', tmp_path / 'saida'
    source.write_text('')
    assert dxf_cli.main(['--source', str(source), '--discipline', 'hydraulic', '--output', str(output)]) == cli.EXIT_IFC_WRITER_UNAVAILABLE == 4
    assert 'nenhum IFC foi gravado' in capsys.readouterr().err
    assert cli.main(['--hydraulic', str(source), '--output', str(output)]) == 4
    assert 'nenhum IFC foi gravado' in capsys.readouterr().err
    assert not output.exists()


def test_dxf_conversion_writes_the_ifc_with_ifcopenshell(tmp_path):
    import ezdxf
    drawing = ezdxf.new()
    drawing.header['$INSUNITS'] = 6
    drawing.layers.add('H-AF-TB')
    drawing.modelspace().add_line((0, 0), (3, 0), dxfattribs={'layer': 'H-AF-TB'})
    source = tmp_path / 'rede.dxf'
    drawing.saveas(source)
    dxf_cli.main(['--source', str(source), '--discipline', 'hydraulic', '--output', str(tmp_path / 'out'),
                  '--confirm-scale', '3:3', '--scale-confirmed-by', 'teste'])
    ifc = tmp_path / 'out' / 'hydraulic-rede.ifc'
    assert ifcopenshell.open(str(ifc)).header.file_name.preprocessor_version.startswith('IfcOpenShell')
    assert json.loads((tmp_path / 'out' / 'validation-batch.json').read_text())['reports'][0]['ifc_exported']
    assert IFCBridge().import_file(ifc).element_counts()['pipe'] == 1
