import json
import math

import ifcopenshell
import ifcopenshell.util.geolocation as geolocation
import ifcopenshell.util.placement as placement
import ifcopenshell.validate
import numpy as np
import pytest
from cbim_sdk import CBIMProject
from cbim_sdk.models import Column, Point3D, Site
from frame_building import concrete_building

from compatibilizabim_core.georef import GeoreferencingManager, ProjectedReference
from compatibilizabim_core.georef.cli import execute
from compatibilizabim_core.georef.ifc import GeorefError, GeorefRequest, georeference_copy, inspect_model, open_model
from compatibilizabim_core.georef.utm import to_geographic, to_projected

# Ribeirão Preto, conferido com o PROJ (EPSG:4674 -> EPSG:31983).
LAT, LON, E, N, CONVERGENCE = -21.1775, -47.8103, 208188.492942, 7655620.949344, 1.015966


def asked(**changes):
    return GeorefRequest.model_validate({'crs': 'EPSG:31983', 'mode': 'angle', 'first': {'x': 0, 'y': 0, 'easting': E, 'northing': N}, 'angle_deg': 30, 'height_m': 546.8, **changes})


def revit_position(model):
    """As mesmas contas do leitor de IFC que a Autodesk publica (IFCProject.cs), em metros."""
    conversion = model.by_type('IfcGeometricRepresentationContext', include_subtypes=False)[0].HasCoordinateOperation[0]
    project_m = ifcopenshell.util.unit.calculate_unit_scale(model)
    values = [v * project_m for v in (conversion.Eastings, conversion.Northings, conversion.OrthogonalHeight)]
    unit = conversion.TargetCRS.MapUnit
    if unit is None:
        values = [v * (conversion.Scale or 1) for v in values]
    else:
        assert unit.is_a('IfcSIUnit') and unit.Name == 'METRE' and unit.Prefix is None
        values = [v * (1 / project_m) for v in values]
    return (*values, math.degrees(math.atan2(conversion.XAxisOrdinate, conversion.XAxisAbscissa)))


@pytest.fixture(scope='module')
def source(tmp_path_factory):
    return concrete_building(tmp_path_factory.mktemp('ifc') / 'prédio.ifc', storeys=2)


def test_utm_matches_the_reference_library():
    assert to_projected('EPSG:31983', LAT, LON) == pytest.approx((E, N), abs=1e-5)
    latitude, longitude, convergence = to_geographic('EPSG:31983', E, N)
    assert (latitude, longitude) == pytest.approx((LAT, LON), abs=1e-10) and convergence == pytest.approx(CONVERGENCE, abs=1e-4)
    # No meridiano central o Norte da quadrícula é o verdadeiro.
    assert to_geographic('EPSG:31982', 500000, 7_000_000)[2] == pytest.approx(0, abs=1e-12)


def test_copy_lands_where_the_survey_says_in_revit(source, tmp_path):
    before = source.read_bytes()
    output = tmp_path / 'no mapa.ifc'
    inspection, _ = georeference_copy(source, output, asked())
    assert source.read_bytes() == before
    model = ifcopenshell.open(str(output))
    # O arquivo de teste está em milímetros e o mapa em metros: é o caso em que o MapUnit decide.
    assert inspection.length_unit == 'milímetro'
    assert revit_position(model) == pytest.approx((E, N, 546.8, 30), abs=1e-6)
    # O IfcOpenShell lê o mesmo ponto: 10 m em X no projeto.
    helmert = geolocation.auto_xyz2enh(model, 10_000, 0, 0)
    assert helmert[0] == pytest.approx(E + 10 * math.cos(math.radians(30)), abs=1e-3) and helmert[1] == pytest.approx(N + 5, abs=1e-3)
    assert (inspection.latitude, inspection.longitude) == pytest.approx((LAT, LON), abs=1e-6)
    north = model.by_type('IfcGeometricRepresentationContext', include_subtypes=False)[0].TrueNorth.DirectionRatios
    assert math.degrees(math.atan2(north[0], north[1])) == pytest.approx(30 - CONVERGENCE, abs=1e-3)
    assert {c.name: c.status for c in inspection.checks} == {'Versão do IFC': 'ok', 'Posição no mapa': 'ok', 'Distância da origem': 'ok', 'Latitude e longitude': 'ok', 'Identificador das peças': 'ok'}
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(model, log, express_rules=True)
    assert log.statements == []


def test_geometry_and_identifiers_do_not_change(source, tmp_path):
    georeference_copy(source, tmp_path / 'a.ifc', asked())
    old, new = ifcopenshell.open(str(source)), ifcopenshell.open(str(tmp_path / 'a.ifc'))
    where = lambda m: {e.GlobalId: placement.get_local_placement(e.ObjectPlacement).round(6).tolist() for e in m.by_type('IfcElement')}
    assert where(old) == where(new)


def test_two_points_find_the_angle_and_refuse_swapped_or_wrong_units(source, tmp_path):
    c, s = math.cos(math.radians(-12)), math.sin(math.radians(-12))
    on_map = lambda x, y: {'x': x, 'y': y, 'easting': E + x * c - y * s, 'northing': N + x * s + y * c}
    request = asked(mode='two_points', angle_deg=None, first=on_map(2, 1), second=on_map(32, 21))
    inspection, ratio = georeference_copy(source, tmp_path / 'a.ifc', request)
    assert inspection.angle_deg == pytest.approx(-12) and (inspection.easting, inspection.northing) == pytest.approx((E, N), abs=1e-3) and ratio == pytest.approx(1)
    wrong = {**on_map(32, 21), 'x': 3200, 'y': 2100}
    with pytest.raises(GeorefError, match='centímetros'):
        georeference_copy(source, tmp_path / 'b.ifc', asked(mode='two_points', first={**on_map(2, 1), 'x': 200, 'y': 100}, second=wrong))
    with pytest.raises(GeorefError, match='perto demais'):
        georeference_copy(source, tmp_path / 'b.ifc', asked(mode='two_points', second=on_map(.1, 0)))
    assert not (tmp_path / 'b.ifc').exists()


def test_model_drawn_in_map_coordinates_comes_back_near_the_origin(source, tmp_path):
    model = ifcopenshell.open(str(source))
    for p in model.by_type('IfcLocalPlacement'):
        old = p.RelativePlacement.Location.Coordinates
        p.RelativePlacement.Location = model.create_entity('IfcCartesianPoint', (old[0] + E * 1000, old[1] + N * 1000, old[2]))
    far = tmp_path / 'longe.ifc'
    model.write(str(far))
    # Quem desenhou no mapa já está com X = E e Y = N.
    same = asked(angle_deg=0, first={'x': 500000, 'y': 7_000_000, 'easting': 500000, 'northing': 7_000_000}, height_m=0)
    assert next(c for c in inspect_model(model).checks if c.name == 'Distância da origem').status == 'problem'
    with pytest.raises(GeorefError, match='longe|km da origem'):
        georeference_copy(far, tmp_path / 'perto.ifc', same)
    inspection, _ = georeference_copy(far, tmp_path / 'perto.ifc', same.model_copy(update={'recenter': True}))
    assert inspection.farthest_m < 200
    moved = ifcopenshell.open(str(tmp_path / 'perto.ifc'))
    first = moved.by_guid(model.by_type('IfcColumn')[0].GlobalId)
    local = placement.get_local_placement(first.ObjectPlacement)[:3, 3]
    assert geolocation.auto_xyz2enh(moved, *local)[:2] == pytest.approx(tuple(placement.get_local_placement(model.by_type('IfcColumn')[0].ObjectPlacement)[:2, 3] / 1000), abs=1e-3)


def test_existing_position_is_only_replaced_when_asked(source, tmp_path):
    first = tmp_path / 'a.ifc'
    georeference_copy(source, first, asked())
    with pytest.raises(GeorefError, match='já tem posição'):
        georeference_copy(first, tmp_path / 'b.ifc', asked(angle_deg=0))
    with pytest.raises(GeorefError, match='original não é alterado'):
        georeference_copy(first, first, asked(replace=True))
    inspection, _ = georeference_copy(first, tmp_path / 'b.ifc', asked(angle_deg=0, replace=True))
    model = ifcopenshell.open(str(tmp_path / 'b.ifc'))
    assert inspection.angle_deg == pytest.approx(0) and len(model.by_type('IfcMapConversion')) == 1 and len(model.by_type('IfcProjectedCRS')) == 1


def test_ifc2x3_keeps_the_position_and_warns_about_revit(tmp_path):
    model = ifcopenshell.file(schema='IFC2X3')
    person = model.create_entity('IfcPersonAndOrganization', model.create_entity('IfcPerson', FamilyName='qa'), model.create_entity('IfcOrganization', Name='qa'))
    owner = model.create_entity('IfcOwnerHistory', person, model.create_entity('IfcApplication', person.TheOrganization, '1', 'qa', 'qa'), None, 'ADDED', None, None, None, 0)
    axis = lambda: model.create_entity('IfcAxis2Placement3D', model.create_entity('IfcCartesianPoint', (0., 0., 0.)))
    context = model.create_entity('IfcGeometricRepresentationContext', None, 'Model', 3, 1e-5, axis())
    units = model.create_entity('IfcUnitAssignment', [model.create_entity('IfcSIUnit', None, 'LENGTHUNIT', 'MILLI', 'METRE')])
    model.create_entity('IfcProject', ifcopenshell.guid.new(), owner, 'p', RepresentationContexts=[context], UnitsInContext=units)
    model.create_entity('IfcSite', ifcopenshell.guid.new(), owner, 's', CompositionType='ELEMENT', ObjectPlacement=model.create_entity('IfcLocalPlacement', None, axis()))
    model.create_entity('IfcWall', ifcopenshell.guid.new(), owner, 'w', ObjectPlacement=model.create_entity('IfcLocalPlacement', None, axis()))
    model.write(str(tmp_path / 'a.ifc'))
    inspection, _ = georeference_copy(tmp_path / 'a.ifc', tmp_path / 'b.ifc', asked())
    assert (inspection.easting, inspection.northing, inspection.height) == pytest.approx((E, N, 546.8), abs=1e-3)
    assert inspection.checks[0].status == 'attention' and 'IFC4' in inspection.checks[0].text


def test_converted_project_carries_its_survey_reference(tmp_path):
    from compatibilizabim_core.ifc import IFCBridge
    project = CBIMProject(name='Obra', sites=[Site(name='Terreno')], elements=[Column(name='P1', center=Point3D(x=1, y=2, z=0), width=.2, depth=.4, height=3)])
    tied = GeoreferencingManager().attach_cbim_reference(project, ProjectedReference(crs='EPSG:31983', origin_easting=E, origin_northing=N, origin_elevation=546.8, rotation_deg=30))
    IFCBridge().export(tied, tmp_path / 'a.ifc')
    model = open_model(tmp_path / 'a.ifc')
    easting, northing, height, angle = revit_position(model)
    assert (easting, northing, angle) == pytest.approx((E, N, 30), abs=1e-6)
    # A altitude aparece uma vez só, e o terreno e os pavimentos ficam junto das peças.
    assert placement.get_local_placement(model.by_type('IfcSite')[0].ObjectPlacement)[2, 3] == 0
    base = placement.get_local_placement(model.by_type('IfcColumn')[0].ObjectPlacement)[2, 3]
    assert height + base == pytest.approx(546.8)
    IFCBridge().export(project, tmp_path / 'b.ifc')
    assert not open_model(tmp_path / 'b.ifc').by_type('IfcMapConversion')


def test_angle_never_rounds_to_a_full_second():
    from compatibilizabim_core.georef.ifc import _angle, _compound
    for value in (LAT, LON, -21.99999999999, .5, 0., -47.8103):
        parts = _compound(value)
        assert abs(parts[3]) < 1_000_000 and abs(parts[2]) < 60 and abs(parts[1]) < 60 and _angle(parts) == pytest.approx(value, abs=1e-9)


def test_command_inspects_and_writes(source, tmp_path):
    answer = execute(source, {'action': 'inspect'})
    assert answer['inspection']['crs'] is None and answer['options'][0]['name'] == 'SIRGAS 2000 / UTM 18S'
    body = {'action': 'write', 'output': str(tmp_path / 'a.ifc'), 'request': asked().model_dump()}
    assert json.dumps(execute(source, body)) and np.isfinite(execute(source, {**body, 'output': str(tmp_path / 'b.ifc')})['inspection']['easting'])
    with pytest.raises(ValueError):
        asked(crs='EPSG:4326')
