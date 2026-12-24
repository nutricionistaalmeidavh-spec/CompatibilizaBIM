from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from .preflight import BoundingBox



def _straight_axis(product: Any, scale: float) -> list[list[float]] | None:
    """World-space endpoints in metres. Never infer a centreline from mesh bounds."""
    if not scale or not getattr(product, "Representation", None):
        return None
    import math
    from ifcopenshell.util.placement import get_axis2placement, get_local_placement

    try:
        if product.ObjectPlacement and not product.ObjectPlacement.is_a("IfcLocalPlacement"):
            return None
        transform = get_local_placement(product.ObjectPlacement)
        reps = product.Representation.Representations
        axes = [r for r in reps if (r.RepresentationIdentifier or "").lower() == "axis"]
        if axes:
            if len(axes) != 1 or len(axes[0].Items) != 1:
                return None
            line = axes[0].Items[0]
            if line.is_a("IfcPolyline"):
                points = [p.Coordinates for p in line.Points]
            elif line.is_a("IfcIndexedPolyCurve") and not line.Segments:
                points = line.Points.CoordList
            else:
                return None
            if len(points) != 2:
                return None
            local = [(*p, 0.) if len(p) == 2 else p for p in points]
        else:
            bodies = [r for r in reps if r.RepresentationIdentifier == "Body"]
            if len(bodies) != 1 or len(bodies[0].Items) != 1:
                return None
            solid = bodies[0].Items[0]
            if not solid.is_a("IfcExtrudedAreaSolid") or not solid.SweptArea.is_a("IfcCircleProfileDef"):
                return None
            if solid.Position:
                transform = transform @ get_axis2placement(solid.Position)
            profile = solid.SweptArea.Position
            start = (*profile.Location.Coordinates, 0.) if profile else (0., 0., 0.)
            direction = solid.ExtrudedDirection.DirectionRatios
            factor = solid.Depth / math.hypot(*direction)
            local = [start, tuple(x + d * factor for x, d in zip(start, direction, strict=True))]
        ends = [((transform @ [*p, 1.])[:3] * scale).tolist() for p in local]
        if all(math.isfinite(x) for p in ends for x in p) and math.dist(*ends) > 1e-8:
            return ends
    except (ValueError, TypeError, AttributeError, ArithmeticError, RuntimeError):
        return None
    return None


class IfcOpenShellUnavailable(RuntimeError):
    """Raised when the optional native IFC dependency is not installed."""


class IfcOpenShellBackend:
    def __init__(self) -> None:
        self._ifcopenshell = None
        self._geom = None
        self._unit = None
        # Pares com caixas sobrepostas cuja malha não fecha: o volume não pôde ser medido.
        self.unverified_pairs: list[tuple[str, str]] = []

    def _load(self) -> tuple[Any, Any]:
        if self._ifcopenshell is not None and self._geom is not None:
            return self._ifcopenshell, self._geom
        try:
            import ifcopenshell  # type: ignore[import-not-found]
            import ifcopenshell.geom as geom  # type: ignore[import-not-found]
        except ImportError as exc:
            raise IfcOpenShellUnavailable(
                "IfcOpenShell não está instalado. Execute: pip install ifcopenshell==0.8.5"
            ) from exc
        self._ifcopenshell = ifcopenshell
        self._geom = geom
        return ifcopenshell, geom


    def _load_unit(self) -> Any:
        if self._unit is not None:
            return self._unit
        try:
            import ifcopenshell.util.unit as unit  # type: ignore[import-not-found]
        except ImportError as exc:
            raise IfcOpenShellUnavailable(
                "IfcOpenShell não está instalado. Execute: pip install ifcopenshell==0.8.5"
            ) from exc
        self._unit = unit
        return unit

    def inspect_model(self, model: Any, path: Path) -> dict[str, Any]:
        _, geom = self._load()
        unit = self._load_unit()

        class_names = (
            "IfcWall",
            "IfcDoor",
            "IfcWindow",
            "IfcRoof",
            "IfcStair",
            "IfcBeam",
            "IfcColumn",
            "IfcFooting",
            "IfcMember",
            "IfcPipeSegment",
            "IfcPipeFitting",
            "IfcDuctSegment",
            "IfcDuctFitting",
            "IfcCableCarrierSegment",
            "IfcCableSegment",
        )
        class_counts = {name: len(model.by_type(name)) for name in class_names}
        storeys = tuple(
            str(getattr(storey, "Name", None) or f"Storey #{storey.id()}")
            for storey in model.by_type("IfcBuildingStorey")
        )

        settings = geom.settings()
        settings.set("use-world-coords", True)
        iterator = geom.iterator(settings, model, num_threads=1)
        minimum = [float("inf"), float("inf"), float("inf")]
        maximum = [float("-inf"), float("-inf"), float("-inf")]
        geometry_count = 0

        if iterator.initialize():
            while True:
                shape = iterator.get()
                verts = tuple(float(value) for value in shape.geometry.verts)
                for index in range(0, len(verts) - 2, 3):
                    for axis in range(3):
                        value = verts[index + axis]
                        minimum[axis] = min(minimum[axis], value)
                        maximum[axis] = max(maximum[axis], value)
                geometry_count += 1
                if not iterator.next():
                    break

        bbox = None
        if geometry_count > 0 and all(value != float("inf") for value in minimum):
            bbox = BoundingBox(tuple(minimum), tuple(maximum))

        return {
            "schema": str(getattr(model, "schema", "Unknown")),
            "unit_scale_m": float(unit.calculate_unit_scale(model)),
            "element_count": len(model.by_type("IfcElement")),
            "geometry_count": geometry_count,
            "storeys": storeys,
            "bbox": bbox,
            "class_counts": class_counts,
            "path": path,
        }


    def extract_meshes(
        self,
        model: Any,
        path: Path,
        discipline: str,
        *,
        max_elements: int | None = None,
    ) -> list[dict[str, Any]]:
        _, geom = self._load()
        settings = geom.settings()
        settings.set("use-world-coords", True)
        iterator = geom.iterator(settings, model, num_threads=1)
        meshes: list[dict[str, Any]] = []
        scale = self._load_unit().calculate_unit_scale(model) if hasattr(model, "schema") else 0

        if not iterator.initialize():
            return meshes

        while True:
            shape = iterator.get()
            geometry = shape.geometry
            verts = tuple(float(value) for value in getattr(geometry, "verts", ()))
            faces = tuple(int(value) for value in getattr(geometry, "faces", ()))
            if verts and faces:
                product = None
                guid = str(getattr(shape, "guid", "") or "")
                if guid and hasattr(model, "by_guid"):
                    try:
                        product = model.by_guid(guid)
                    except Exception:
                        product = None
                if product is None and hasattr(shape, "id") and hasattr(model, "by_id"):
                    try:
                        product = model.by_id(int(shape.id))
                    except Exception:
                        product = None

                if product is not None:
                    global_id = str(getattr(product, "GlobalId", None) or guid)
                    ifc_class = str(product.is_a())
                    name = getattr(product, "Name", None)
                else:
                    global_id = guid
                    ifc_class = "IfcProduct"
                    name = None

                meshes.append(
                    {
                        "global_id": global_id,
                        "ifc_class": ifc_class,
                        "name": name,
                        "discipline": discipline,
                        "source_file": path.name,
                        "storey": next((rel.RelatingStructure.Name for rel in getattr(product, "ContainedInStructure", ()) if rel.RelatingStructure and rel.RelatingStructure.is_a("IfcBuildingStorey")), None),
                        "axis": _straight_axis(product, scale),
                        "vertices": verts,
                        "triangles": faces,
                    }
                )
                if max_elements is not None and len(meshes) >= max_elements:
                    break
            if not iterator.next():
                break

        return meshes


    def iter_elements(self, model: Any) -> Sequence[Any]:
        return model.by_type("IfcElement")

    def quantity_unit_scale(self, model: Any) -> float:
        return float(self._load_unit().calculate_unit_scale(model))

    def open_model(self, path: Path) -> Any:
        ifcopenshell, _ = self._load()
        return ifcopenshell.open(str(path))

    def select_elements(self, model: Any, ifc_class: str) -> Sequence[Any]:
        return model.by_type(ifc_class)

    def build_tree(self, models: Sequence[Any]) -> Any:
        _, geom = self._load()
        settings = geom.settings()
        tree = geom.tree()
        tree.meshes = {}
        tree.solids = {}
        settings.set("use-world-coords", True)
        for model in models:
            # Clash queries need triangulations in the spatial index.
            iterator = geom.iterator(settings, model, num_threads=1)
            if not iterator.initialize():
                raise ValueError("Modelo IFC sem geometria processável para compatibilização.")
            count = 0
            while True:
                shape = iterator.get()
                if shape.geometry.faces:
                    tree.add_element(shape)
                    tree.meshes[model.by_id(shape.id)] = (shape.geometry.verts, shape.geometry.faces)
                    count += 1
                if not iterator.next():
                    break
            if not count:
                raise ValueError("Nenhuma malha IFC disponível para compatibilização.")
        return tree

    def find_clashes(
        self,
        tree: Any,
        group_a: Sequence[Any],
        group_b: Sequence[Any],
        mode: str,
        tolerance: float,
        clearance: float,
        check_all: bool,
    ) -> list[dict[str, Any]]:
        if mode == "intersection":
            clashes = tree.clash_intersection_many(
                group_a, group_b, tolerance=tolerance, check_all=check_all
            )
        elif mode == "collision":
            clashes = tree.clash_collision_many(group_a, group_b, allow_touching=False)
        elif mode == "clearance":
            clashes = tree.clash_clearance_many(
                group_a, group_b, clearance=clearance, check_all=check_all
            )
        else:
            raise ValueError(f"Unsupported clash mode: {mode}")
        rows = [self.normalize_native_clash(clash) for clash in clashes]
        # O motor nativo pode devolver o par trocado; o primeiro elemento é sempre do grupo A.
        ids_a = {getattr(e, "GlobalId", None) for e in group_a}
        for row in rows:
            if row["a_global_id"] not in ids_a and row["b_global_id"] in ids_a:
                for field in ("global_id", "ifc_class", "name"):
                    row[f"a_{field}"], row[f"b_{field}"] = row[f"b_{field}"], row[f"a_{field}"]
                row["p1"], row["p2"] = row["p2"], row["p1"]
        # O teste nativo procura faces que se cruzam. Uma peça inteira dentro da outra,
        # ou faces coplanares, passam por ele; por isso o volume em comum também é medido.
        from .solids import overlapping_pairs, solid_overlap

        known = {frozenset((row["a_global_id"], row["b_global_id"])) for row in rows}
        by_group = [
            {e.GlobalId: e for e in group if hasattr(e, "GlobalId") and tree.meshes.get(e)}
            for group in (group_a, group_b)
        ]
        meshes = [{guid: tree.meshes[e] for guid, e in elements.items()} for elements in by_group]
        minimum_depth = tolerance if mode == "intersection" else 0.0
        unverified = dict.fromkeys(self.unverified_pairs)
        seen: set[frozenset[str]] = set()
        for key in overlapping_pairs(*meshes):
            pair = frozenset(key)
            if key[0] == key[1] or pair in known or pair in seen:
                continue
            seen.add(pair)
            solids = [self._solid(tree, elements[guid]) for elements, guid in zip(by_group, key)]
            if not all(solids):
                unverified[key] = None
                continue
            overlap = solid_overlap(*solids)
            if overlap is None or overlap.depth <= minimum_depth:
                continue
            first, second = (elements[guid] for elements, guid in zip(by_group, key))
            rows.append({
                "a_global_id": key[0],
                "b_global_id": key[1],
                "a_ifc_class": str(first.is_a()),
                "b_ifc_class": str(second.is_a()),
                "a_name": getattr(first, "Name", None),
                "b_name": getattr(second, "Name", None),
                "clash_type": mode,
                "p1": overlap.p1,
                "p2": overlap.p2,
                # No modo de afastamento a distância é a folga, e peças sobrepostas não têm folga.
                "distance": 0.0 if mode == "clearance" else overlap.depth,
            })
        self.unverified_pairs = list(unverified)
        return rows

    @staticmethod
    def _solid(tree: Any, element: Any) -> Any:
        from .solids import closed_solid

        if element not in tree.solids:
            tree.solids[element] = closed_solid(*tree.meshes[element])
        return tree.solids[element]

    @staticmethod
    def normalize_native_clash(clash: Any) -> dict[str, Any]:
        names = ("protrusion", "pierce", "collision", "clearance")
        clash_type_index = int(getattr(clash, "clash_type", 2))
        clash_type = (
            names[clash_type_index]
            if 0 <= clash_type_index < len(names)
            else f"type_{clash_type_index}"
        )
        a = clash.a
        b = clash.b
        return {
            "a_global_id": str(a.get_argument(0) or ""),
            "b_global_id": str(b.get_argument(0) or ""),
            "a_ifc_class": str(a.is_a()),
            "b_ifc_class": str(b.is_a()),
            "a_name": a.get_argument(2),
            "b_name": b.get_argument(2),
            "clash_type": clash_type,
            "p1": [float(v) for v in clash.p1],
            "p2": [float(v) for v in clash.p2],
            "distance": float(getattr(clash, "distance", 0.0) or 0.0),
        }
