"""Os 14 casos do estudo de 24/12/2026, com malhas certas e com faces viradas para dentro."""
import json
import math

import pytest
from ifcopenshell.api import context, geometry, project, root, unit

from compatibilizabim import bridge_cli
from compatibilizabim.engine import ClashEngine
from compatibilizabim.ifc_backend import IfcOpenShellBackend
from compatibilizabim.models import ClashRequest
from compatibilizabim.solids import closed_solid, solid_overlap


def box(x0, y0, z0, x1, y1, z1):
    vertices = [(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    return vertices, [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def tube(start, axis, length, diameter=.05, sides=24):
    """Cilindro fechado ao longo de x (0) ou z (2)."""
    u, v = [i for i in range(3) if i != axis]
    if axis == 0:
        u, v = 1, 2
    vertices = []
    for offset in (0, length):
        for i in range(sides):
            angle = 2 * math.pi * i / sides
            point = list(start)
            point[axis] += offset
            point[u] += diameter / 2 * math.cos(angle)
            point[v] += diameter / 2 * math.sin(angle)
            vertices.append(tuple(point))
    faces = [tuple(range(sides - 1, -1, -1)), tuple(range(sides, 2 * sides))]
    faces += [(i, (i + 1) % sides, (i + 1) % sides + sides, i + sides) for i in range(sides)]
    return vertices, faces


HOSTS = {
    "pilar": ("IfcColumn", box(-.2, -.2, 0, .2, .2, 3), tube((0, 0, .5), 2, 1.5)),
    "parede": ("IfcWall", box(-2, -.1, 0, 2, .1, 3), tube((0, 0, .5), 2, 1.5)),
    "viga": ("IfcBeam", box(-2, -.1, 2.5, 2, .1, 3), tube((-1, 0, 2.75), 0, 2)),
    "laje": ("IfcSlab", box(-2, -2, 0, 2, 2, .15), tube((-1, 0, .075), 0, 2)),
}
CASES = [(f"contido-{name}", ifc_class, host, pipe, True) for name, (ifc_class, host, pipe) in HOSTS.items()] + [
    ("atravessa-pilar", "IfcColumn", HOSTS["pilar"][1], tube((-1, 0, 1), 0, 2), True),
    ("encosta-pilar", "IfcColumn", HOSTS["pilar"][1], tube((.225, 0, .5), 2, 1.5), False),
    ("livre-pilar", "IfcColumn", HOSTS["pilar"][1], tube((1, 0, .5), 2, 1.5), False),
]


def write(path, products, *, inverted=False):
    model = project.create_file(version="IFC4")
    root.create_entity(model, ifc_class="IfcProject")
    unit.assign_unit(model, units=[unit.add_si_unit(model, unit_type="LENGTHUNIT")])
    parent = context.add_context(model, context_type="Model")
    body = context.add_context(model, context_type="Model", context_identifier="Body",
                               target_view="MODEL_VIEW", parent=parent)
    ids = []
    for ifc_class, (vertices, faces) in products:
        if inverted:
            faces = [tuple(reversed(face)) for face in faces]
        product = root.create_entity(model, ifc_class=ifc_class, name=ifc_class)
        shape = geometry.add_mesh_representation(model, context=body, vertices=[vertices], faces=[faces])
        geometry.assign_representation(model, product=product, representation=shape)
        geometry.edit_object_placement(model, product=product)
        ids.append(product.GlobalId)
    model.write(str(path))
    return ids


@pytest.mark.parametrize("inverted", [False, True], ids=["faces-certas", "faces-viradas"])
@pytest.mark.parametrize("mode", ["intersection", "collision"])
@pytest.mark.parametrize("name,ifc_class,host,pipe,expected", CASES, ids=[case[0] for case in CASES])
def test_study_cases(tmp_path, name, ifc_class, host, pipe, expected, mode, inverted):
    a, b = tmp_path / "a.ifc", tmp_path / "b.ifc"
    host_id, = write(a, [(ifc_class, host)], inverted=inverted)
    pipe_id, = write(b, [("IfcPipeSegment", pipe)], inverted=inverted)
    backend = IfcOpenShellBackend()
    results = ClashEngine(backend).run(ClashRequest(a, b, mode=mode))
    assert [(r.a_global_id, r.b_global_id) for r in results] == ([(host_id, pipe_id)] if expected else [])
    assert backend.unverified_pairs == []
    if name.startswith("contido"):
        # O motor nativo mede a saída da peça; o volume mede a espessura comum (Ø 50 mm).
        assert results[0].depth_m >= .049


def test_contained_pipe_has_no_clearance(tmp_path):
    a, b = tmp_path / "a.ifc", tmp_path / "b.ifc"
    write(a, [("IfcColumn", HOSTS["pilar"][1])])
    write(b, [("IfcPipeSegment", HOSTS["pilar"][2])])
    result, = ClashEngine(IfcOpenShellBackend()).run(ClashRequest(a, b, mode="clearance", clearance=.03))
    assert result.depth_m == 0


def test_open_mesh_is_reported_and_never_counted_as_clear(tmp_path, capsys):
    a, b = tmp_path / "a.ifc", tmp_path / "b.ifc"
    vertices, faces = HOSTS["pilar"][2]
    host_id, = write(a, [("IfcColumn", HOSTS["pilar"][1])])
    pipe_id, = write(b, [("IfcPipeSegment", (vertices, faces[1:]))])
    bridge_cli.main([str(a), str(b), "--mode", "collision"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["conflitos"] == []
    assert payload["paresNaoConferidos"] == [{"aGlobalId": host_id, "bGlobalId": pipe_id}]


def triangles(mesh):
    vertices, faces = mesh
    return vertices, [(face[0], face[i], face[i + 1]) for face in faces for i in range(1, len(face) - 1)]


def test_hollow_box_keeps_its_void():
    outer, inner = triangles(box(-1, -1, -1, 1, 1, 1)), triangles(box(-.8, -.8, -.8, .8, .8, .8))
    faces = outer[1] + [tuple(i + 8 for i in reversed(face)) for face in inner[1]]
    hollow = closed_solid(outer[0] + inner[0], faces)
    assert hollow.volume() == pytest.approx(8 - 1.6 ** 3)
    inside = closed_solid(*triangles(tube((-.5, 0, 0), 0, 1)))
    assert solid_overlap(hollow, inside) is None


def test_separate_bodies_with_mixed_orientation_are_all_solid():
    first, second = triangles(box(0, 0, 0, 1, 1, 1)), triangles(box(3, 0, 0, 4, 1, 1))
    faces = first[1] + [tuple(i + 8 for i in reversed(face)) for face in second[1]]
    assert closed_solid(first[0] + second[0], faces).volume() == pytest.approx(2)


def test_georeferenced_coordinates_keep_the_result():
    east, north = 210_000.0, 7_654_000.0
    host = [(x + east, y + north, z) for x, y, z in HOSTS["pilar"][1][0]]
    pipe = [(x + east, y + north, z) for x, y, z in HOSTS["pilar"][2][0]]
    column = closed_solid(*triangles((host, HOSTS["pilar"][1][1])))
    contained = closed_solid(*triangles((pipe, HOSTS["pilar"][2][1])))
    assert solid_overlap(column, contained).depth == pytest.approx(.05, abs=.001)
