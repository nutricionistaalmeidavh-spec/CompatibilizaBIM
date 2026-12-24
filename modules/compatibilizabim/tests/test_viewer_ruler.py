import pytest

from compatibilizabim.ifc_backend import IfcOpenShellBackend
from compatibilizabim.viewer import ViewerEngine, viewer_manifest
from compatibilizabim.viewer_html import write_viewer_html


def pipe_fixture(path):
    ifc = pytest.importorskip("ifcopenshell")
    model = ifc.file(schema="IFC4")
    point = model.createIfcCartesianPoint
    placement = lambda xyz: model.createIfcAxis2Placement3D(point(xyz))
    world = placement((0., 0., 0.))
    context = model.createIfcGeometricRepresentationContext(None, "Model", 3, 1e-6, world)
    unit = model.createIfcSIUnit(None, "LENGTHUNIT", "MILLI", "METRE")
    model.create_entity("IfcProject", GlobalId=ifc.guid.new(), RepresentationContexts=[context],
                        UnitsInContext=model.createIfcUnitAssignment([unit]))
    for x in (1000., 1150.):
        local = model.createIfcLocalPlacement(None, placement((x, 2000., 3000.)))
        circle = model.createIfcCircleProfileDef("AREA", None, None, 50.)
        solid = model.createIfcExtrudedAreaSolid(circle, world, model.createIfcDirection((0., 0., 1.)), 500.)
        rep = model.createIfcShapeRepresentation(context, "Body", "SweptSolid", [solid])
        model.create_entity("IfcPipeSegment", GlobalId=ifc.guid.new(), ObjectPlacement=local,
                            Representation=model.createIfcProductDefinitionShape(None, None, [rep]))
    model.write(str(path))


def test_pipe_axes_in_world_metres_and_local_viewer(tmp_path):
    path = tmp_path / "pipes.ifc"
    pipe_fixture(path)
    session = ViewerEngine(IfcOpenShellBackend()).build([path])
    a, b = sorted(session.elements, key=lambda e: e.axis[0][0])
    assert a.axis[0] == pytest.approx([1., 2., 3.])
    assert b.axis[1] == pytest.approx([1.15, 2., 3.5])
    scene = viewer_manifest(session)
    assert sorted(e['axis'][0][0] for e in scene['elements']) == pytest.approx([-.075, .075])
    write_viewer_html(tmp_path / "pipes.html", session)
