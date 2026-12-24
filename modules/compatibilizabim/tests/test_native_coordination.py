import pytest
import numpy as np
from ifcopenshell.api import project, root, unit, context, geometry
from compatibilizabim.engine import ClashEngine
from compatibilizabim.ifc_backend import IfcOpenShellBackend
from compatibilizabim.models import ClashRequest
from compatibilizabim.quantities import extract_element_quantities, geometry_fallback_records


def wall_file(path, xyz):
    model = project.create_file(version="IFC4")
    root.create_entity(model, ifc_class="IfcProject")
    unit.assign_unit(model, units=[unit.add_si_unit(model, unit_type="LENGTHUNIT")])
    ctx = context.add_context(model, context_type="Model")
    body = context.add_context(model, context_type="Model", context_identifier="Body",
                               target_view="MODEL_VIEW", parent=ctx)
    wall = root.create_entity(model, ifc_class="IfcWall")
    rep = geometry.add_wall_representation(model, context=body, length=2, height=2, thickness=1)
    geometry.assign_representation(model, product=wall, representation=rep)
    matrix = np.eye(4)
    matrix[:3, 3] = xyz
    geometry.edit_object_placement(model, product=wall, matrix=matrix, is_si=True)
    model.write(str(path))
    return wall.GlobalId


@pytest.mark.parametrize("xyz,mode,expected", [
    ((1, 0, 0), "intersection", 1),
    ((1, 0, 0), "collision", 1),
    ((2, 0, 0), "collision", 0),
    ((1.999, 0, 0), "intersection", 0),
    ((1, .2, .2), "intersection", 1),
    ((1, .2, .2), "collision", 1),
    ((2.02, 0, 0), "clearance", 1),
    ((2.06, 0, 0), "clearance", 0),
    ((5, 0, 0), "intersection", 0),
])
def test_native_clash(tmp_path, xyz, mode, expected):
    a, b = tmp_path / "a.ifc", tmp_path / "b.ifc"
    ids = {wall_file(a, (0, 0, 0)), wall_file(b, xyz)}
    results = ClashEngine(IfcOpenShellBackend()).run(ClashRequest(a, b, mode=mode))
    assert len(results) == expected
    if expected:
        assert {results[0].a_global_id, results[0].b_global_id} == ids
        if mode == "clearance":
            assert results[0].depth_m == pytest.approx(.02)


def test_units():
    f = project.create_file(version="IFC4")
    root.create_entity(f, ifc_class="IfcProject")
    unit.assign_unit(f, units=[unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI"),
                               unit.add_si_unit(f, unit_type="AREAUNIT")])
    metre = unit.add_si_unit(f, unit_type="LENGTHUNIT")
    gram = unit.add_si_unit(f, unit_type="MASSUNIT")
    wall = root.create_entity(f, ifc_class="IfcWall")
    quantities = [f.create_entity("IfcQuantityLength", Name="L", Unit=metre, LengthValue=2.),
                  f.create_entity("IfcQuantityArea", Name="A", AreaValue=3.),
                  f.create_entity("IfcQuantityWeight", Name="W", Unit=gram, WeightValue=500.)]
    group = root.create_entity(f, ifc_class="IfcElementQuantity")
    group.Quantities = quantities
    rel = root.create_entity(f, ifc_class="IfcRelDefinesByProperties")
    rel.RelatedObjects = [wall]
    rel.RelatingPropertyDefinition = group
    rows = extract_element_quantities(wall, source_file="qa", discipline="architecture", unit_scale_m=.001)
    assert {r.kind: r.value for r in rows} == {"length": 2, "area": 3, "weight": .5}


def test_mesh_volume():
    faces = [0, 2, 1, 0, 1, 3, 1, 2, 3, 2, 0, 3]
    for z in (0, 3, 100000):
        def values(indices):
            mesh = dict(vertices=[0, 0, z, 1, 0, z, 0, 1, z, 0, 0, z+1], triangles=indices)
            return {r.kind: r.value for r in geometry_fallback_records(mesh)}
        assert values(faces)["volume"] == pytest.approx(1/6)
        assert values(faces[:3]) == {"area": .5}
        assert "volume" not in values(faces[3:])
        assert "volume" not in values([0, 1, 2] + faces[3:])


def test_fallback_only_for_physical_elements(tmp_path):
    from compatibilizabim.quantities import QuantityEngine
    path = tmp_path / "model.ifc"
    guid = wall_file(path, (0, 0, 0))

    class Backend(IfcOpenShellBackend):
        def extract_meshes(self, *args, **kwargs):
            wall = super().extract_meshes(*args, **kwargs)[0]
            return [wall, dict(wall, global_id="space", ifc_class="IfcSpace")]

    rows = QuantityEngine(Backend()).extract([path])
    assert {row.global_id for row in rows} == {guid}
    assert {row.kind: row.value for row in rows} == pytest.approx({"volume": 4, "area": 16})
