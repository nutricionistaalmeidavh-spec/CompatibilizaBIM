"""P2 do roadmap: IFC com tipo, material e ligações, conferido contra requisitos IDS."""
import ifcopenshell
import ifcopenshell.util.element as element
import ifcopenshell.util.placement as placement
import ifcopenshell.util.system as system
import pytest

from compatibilizabim_core.benchmark.cli import convert_known
from compatibilizabim_core.benchmark.known_drawings import inspection_boxes, simple_branches, two_storeys
from compatibilizabim_core.ifc import IFCBridge
from compatibilizabim_core.ifc.requirements import check_requirements
from compatibilizabim_core.layers import DrawingSetup, apply_materials


def export(sheet, tmp_path, materials=None):
    sheet.doc.saveas(tmp_path / 'a.dxf')
    project = convert_known(tmp_path / 'a.dxf', sheet)
    if materials:
        project = apply_materials(project, DrawingSetup(confirmed_by='Teste', materials=materials))
    IFCBridge().export(project, tmp_path / 'a.ifc')
    return project, ifcopenshell.open(str(tmp_path / 'a.ifc'))


def test_every_piece_has_a_type_shared_by_equal_pieces(tmp_path):
    _, model = export(simple_branches(), tmp_path)
    pipes = model.by_type('IfcPipeSegment')
    assert all(element.get_type(p) for p in pipes)
    assert {t.Name for t in model.by_type('IfcPipeSegmentType')} == {'Tubo Ø25', 'Tubo Ø32', 'Tubo Ø50', 'Tubo Ø100'}
    assert {(t.Name.split(' Ø')[0], t.PredefinedType) for t in model.by_type('IfcPipeFittingType')} == {('Joelho', 'BEND'), ('Tê', 'JUNCTION')}
    assert {s.PredefinedType for s in model.by_type('IfcDistributionSystem')} == {'DOMESTICCOLDWATER', 'SEWAGE'}


def test_the_network_can_be_walked_through_the_ports(tmp_path):
    _, model = export(simple_branches(), tmp_path)
    for tee in (f for f in model.by_type('IfcPipeFitting') if f.PredefinedType == 'JUNCTION'):
        assert len(system.get_connected_to(tee) + system.get_connected_from(tee)) == 3
    cold = next(s for s in model.by_type('IfcDistributionSystem') if s.PredefinedType == 'DOMESTICCOLDWATER')
    members = {m for m in element.get_grouped_by(cold)}
    seen, stack = set(), [next(iter(members))]
    while stack:
        item = stack.pop()
        if item not in seen:
            seen.add(item)
            stack += system.get_connected_to(item) + system.get_connected_from(item)
    assert seen == members


@pytest.mark.parametrize('build', [simple_branches, inspection_boxes, two_storeys])
def test_connected_ports_are_in_the_same_place_and_the_file_is_valid(build, tmp_path):
    _, model = export(build(), tmp_path)
    links = model.by_type('IfcRelConnectsPorts')
    if build is not two_storeys:
        assert links
    for link in links:
        a, b = (placement.get_local_placement(p.ObjectPlacement)[:3, 3] for p in (link.RelatingPort, link.RelatedPort))
        assert abs(a - b).max() <= .03
    used = [p.id() for link in links for p in (link.RelatingPort, link.RelatedPort)]
    assert len(used) == len(set(used))
    checked = IFCBridge.validate_with_ifcopenshell(tmp_path / 'a.ifc', express_rules=True)
    assert checked['issues'] == []


def test_pipe_end_port_sits_on_the_drawn_end(tmp_path):
    project, model = export(two_storeys(), tmp_path)
    drawn = {tuple(round(v, 3) for v in (q.x, q.y, q.z)) for e in project.elements if e.type == 'pipe' for q in e.path}
    ports = {tuple(round(float(v), 3) for v in placement.get_local_placement(p.ObjectPlacement)[:3, 3]) for p in model.by_type('IfcDistributionPort')}
    assert ports == drawn


def test_inspection_boxes_are_chambers_joined_to_the_pipes(tmp_path):
    _, model = export(inspection_boxes(), tmp_path)
    boxes = model.by_type('IfcDistributionChamberElement')
    assert len(boxes) == 4
    assert sorted(len(system.get_connected_to(b) + system.get_connected_from(b)) for b in boxes) == [1, 1, 2, 3]


def test_material_is_written_only_when_somebody_said_it(tmp_path):
    _, model = export(simple_branches(), tmp_path)
    assert model.by_type('IfcMaterial') == []
    _, model = export(simple_branches(), tmp_path, {'cold_water': 'PVC soldável'})
    with_material = {p for p in model.by_type('IfcPipeSegment') + model.by_type('IfcPipeFitting') if element.get_material(p)}
    cold = next(s for s in model.by_type('IfcDistributionSystem') if s.PredefinedType == 'DOMESTICCOLDWATER')
    assert with_material == set(element.get_grouped_by(cold))


def test_minimum_requirements_pass_or_list_the_pieces(tmp_path):
    export(simple_branches(), tmp_path)
    report = check_requirements(tmp_path / 'a.ifc')
    results = {r.name: r for r in report.results}
    assert results['Tubos com bitola'].status == 'passed'
    missing = results['Tubos e conexões com material']
    assert (missing.status, missing.passed, missing.failure_count) == ('failed', 0, missing.applicable)
    assert missing.failures[0].reason == 'Sem material informado' and len(missing.failures[0].global_id) == 22
    assert results['Paredes, pilares, vigas e lajes com material'].status == 'not_applicable'
    assert not report.passed
    export(simple_branches(), tmp_path, {'cold_water': 'PVC', 'sanitary': 'PVC'})
    assert check_requirements(tmp_path / 'a.ifc').passed


def test_broken_client_file_is_explained_and_does_not_stop_the_export(tmp_path):
    export(simple_branches(), tmp_path)
    (tmp_path / 'x.ids').write_text('<ids>', encoding='utf-8')
    report = check_requirements(tmp_path / 'a.ifc', tmp_path / 'x.ids')
    assert report.source == 'x.ids' and 'não pôde ser lido' in report.error and not report.passed
