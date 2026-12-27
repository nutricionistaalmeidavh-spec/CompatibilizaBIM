from __future__ import annotations

import math
from pathlib import Path
from uuid import uuid4

import ezdxf
from ezdxf import path as ezpath, units
from ezdxf.math import Vec3

from .model import (
    CadArc, CadBlock, CadCircle, CadDimension, CadDocument, CadEntity, CadInsert, CadLeader, CadLine,
    CadPoint, CadPolyline, CadSpline, CadText,
)
from .text import decode_cad_text


_UP = (0.0, 0.0, 1.0)
_PLANAR_CURVES = {"ARC", "CIRCLE", "LWPOLYLINE"}


def _block_key(doc, name: str) -> str:
    """Bloco dinâmico vira "*U12|TEE_100": a geometria é da cópia, o nome lido é o do bloco original."""
    if not name.upper().startswith("*U") or name not in doc.blocks:
        return name
    record = doc.blocks.get(name).block_record
    if record.has_xdata("AcDbBlockRepBTag"):
        for tag in record.get_xdata("AcDbBlockRepBTag"):
            original = doc.entitydb.get(tag.value) if tag.code == 1005 else None
            if original is not None and original.dxf.hasattr("name"):
                return f"{name}|{original.dxf.name}"
    return name


def _entity_id(entity) -> str:
    handle = getattr(entity.dxf, "handle", None)
    return handle or f"generated-{uuid4().hex[:12]}"


class DXFImporter:
    """Import DXF into a format-neutral canonical CAD document in meters."""

    def __init__(self, *, unitless_scale_to_m: float = 1.0, curve_flattening_tolerance_m: float = 0.002):
        if unitless_scale_to_m <= 0:
            raise ValueError("unitless_scale_to_m must be positive")
        if curve_flattening_tolerance_m <= 0:
            raise ValueError("curve_flattening_tolerance_m must be positive")
        self.unitless_scale_to_m = unitless_scale_to_m
        self.curve_flattening_tolerance_m = curve_flattening_tolerance_m

    def read(self, path: str | Path) -> CadDocument:
        source = Path(path)
        return self.convert(ezdxf.readfile(source), source)

    def convert(self, doc, source: Path) -> CadDocument:
        scale = self._scale_to_m(doc)
        entities = self._read_entities(doc.modelspace(), scale)
        leaders = self._leaders(doc.modelspace(), scale)
        blocks: dict[str, CadBlock] = {}
        for block in doc.blocks:
            # Folhas e desenhos de cota não são peças; blocos dinâmicos (*U12) são.
            if block.block_record.is_any_layout or str(block.name).upper().startswith("*D"):
                continue
            name = _block_key(doc, str(block.name))
            base = getattr(block.block.dxf, "base_point", None)
            base_point = self._point(base, scale) if base is not None else CadPoint(x=0, y=0, z=0)
            blocks[name] = CadBlock(name=name, base_point=base_point, entities=self._read_entities(block, scale))

        layers = sorted({e.layer for e in entities} | {e.layer for b in blocks.values() for e in b.entities})
        return CadDocument(
            source_id=f"dxf:{source.name}:{uuid4().hex[:8]}",
            source_format="dxf",
            source_path=str(source),
            units="m",
            entities=entities,
            blocks=blocks,
            layers=layers,
            dimensions=self._dimensions(doc.modelspace(), scale),
            leaders=leaders,
            metadata={
                "dxf_version": str(doc.dxfversion),
                "original_insunits": int(doc.units),
                "unit_name": units.unit_name(int(doc.units)) if int(doc.units) else "Unitless",
                "scale_to_m": scale,
            },
        )

    def _read_entities(self, space, scale: float) -> list[CadEntity]:
        result: list[CadEntity] = []
        for entity in space:
            kind = entity.dxftype()
            layer = str(getattr(entity.dxf, "layer", "0"))
            eid = _entity_id(entity)
            if kind == "LINE":
                result.append(CadLine(id=eid, layer=layer, start=self._point(entity.dxf.start, scale), end=self._point(entity.dxf.end, scale)))
            elif kind in _PLANAR_CURVES and tuple(getattr(entity.dxf, "extrusion", _UP)) != _UP:
                # Peça desenhada em outro plano (isométrico ou espelhada): os pontos só valem depois de girados.
                result.extend(self._flatten_curve(entity, eid, layer, scale))
            elif kind == "ELLIPSE":
                result.extend(self._flatten_curve(entity, eid, layer, scale))
            elif kind in {"LWPOLYLINE", "POLYLINE"}:
                result.extend(self._polyline(entity, eid, layer, scale))
            elif kind == "ARC":
                result.append(CadArc(id=eid, layer=layer, center=self._point(entity.dxf.center, scale), radius=float(entity.dxf.radius) * scale, start_angle_deg=float(entity.dxf.start_angle), end_angle_deg=float(entity.dxf.end_angle)))
            elif kind == "CIRCLE":
                result.append(CadCircle(id=eid, layer=layer, center=self._point(entity.dxf.center, scale), radius=float(entity.dxf.radius) * scale))
            elif kind == "SPLINE":
                # Pontos de controle ficam fora da curva; o que vale é o traçado que aparece no desenho.
                result.extend(
                    CadSpline(id=e.id, layer=e.layer, points=e.points, closed=e.closed, metadata=e.metadata)
                    for e in self._flatten_curve(entity, eid, layer, scale))
            elif kind == "INSERT":
                result.extend(self._insert(entity, eid, layer, scale))
            elif kind == "TEXT":
                result.append(CadText(id=eid, layer=layer, text=decode_cad_text(str(entity.dxf.text), mtext=False), position=self._point(entity.ocs().to_wcs(entity.dxf.insert), scale), height=float(getattr(entity.dxf, "height", 0.0) or 0.0) * scale or None, rotation_deg=float(getattr(entity.dxf, "rotation", 0.0) or 0.0)))
            elif kind == "MTEXT":
                result.append(CadText(id=eid, layer=layer, text=decode_cad_text(entity.text, mtext=True), position=self._point(entity.dxf.insert, scale), height=float(getattr(entity.dxf, "char_height", 0.0) or 0.0) * scale or None, rotation_deg=float(entity.get_rotation())))
            elif kind in {"MULTILEADER", "MLEADER"}:
                result.extend(self._multileader_text(entity, eid, layer, scale))
        return result

    def _insert(self, entity, eid: str, layer: str, scale: float) -> list[CadEntity]:
        attributes = {str(a.dxf.tag): decode_cad_text(str(a.dxf.text or "")).strip() for a in entity.attribs}
        attributes = {tag: value for tag, value in attributes.items() if value}
        name = _block_key(entity.doc, str(entity.dxf.name))
        rows: list[CadEntity] = []
        # Um INSERT pode repetir o bloco em linhas e colunas.
        copies = list(entity.multi_insert()) if entity.mcount > 1 else [entity]
        for index, item in enumerate(copies):
            rotation = float(item.dxf.get("rotation", 0.0) or 0.0)
            scales = [float(item.dxf.get(key, 1.0) or 1.0) for key in ("xscale", "yscale", "zscale")]
            metadata: dict[str, str | bool] = {}
            normal = item.dxf.get("extrusion", _UP)
            if tuple(normal) != _UP:
                axis = item.ocs().to_wcs(Vec3.from_deg_angle(rotation))
                if abs(normal[2] + 1) < 1e-6:
                    # Bloco espelhado: girar 180° em torno de Y equivale a inverter X e Z.
                    rotation, scales = -rotation, [-scales[0], scales[1], -scales[2]]
                else:
                    # Em isométrico a posição é exata; o giro em planta é só a projeção do bloco.
                    rotation = axis.angle_deg if axis.vec2.magnitude > 1e-6 else 0.0
                    metadata["tilted_insert"] = True
            rows.append(CadInsert(
                id=eid if index == 0 else f"{eid}:{index}", layer=layer, block_name=name,
                position=self._point(item.ocs().to_wcs(item.dxf.insert), scale), rotation_deg=rotation,
                xscale=scales[0], yscale=scales[1], zscale=scales[2], attributes=attributes, metadata=metadata))
        for attribute in entity.attribs:
            text = decode_cad_text(str(attribute.dxf.text or "")).strip()
            if text and not attribute.is_invisible:
                rows.append(CadText(
                    id=_entity_id(attribute), layer=str(attribute.dxf.layer), text=text,
                    position=self._point(attribute.ocs().to_wcs(attribute.dxf.insert), scale),
                    height=float(attribute.dxf.get("height", 0.0) or 0.0) * scale or None,
                    rotation_deg=float(attribute.dxf.get("rotation", 0.0) or 0.0),
                    metadata={"attribute_tag": str(attribute.dxf.tag), "insert_id": eid}))
        return rows

    def _multileader_text(self, entity, eid: str, layer: str, scale: float) -> list[CadEntity]:
        content = getattr(entity.context, "mtext", None)
        text = decode_cad_text(str(content.default_content or ""), mtext=True).strip() if content else ""
        if not text:
            return []
        return [CadText(id=eid, layer=layer, text=text, position=self._point(content.insert, scale),
                        height=float(entity.context.char_height or 0.0) * scale or None)]

    def _leaders(self, space, scale: float) -> list[CadLeader]:
        rows = []
        for entity in space.query("LEADER"):
            points = [self._point(v, scale) for v in entity.vertices]
            if len(points) >= 2:
                rows.append(CadLeader(id=_entity_id(entity), layer=str(entity.dxf.layer), points=points))
        for entity in space.query("MULTILEADER MLEADER"):
            for leader in entity.context.leaders:
                for index, line in enumerate(leader.lines):
                    vertices = [*line.vertices, leader.last_leader_point]
                    points = [self._point(v, scale) for v in vertices if v is not None]
                    if len(points) >= 2:
                        rows.append(CadLeader(id=f"{_entity_id(entity)}:{leader.index}:{index}", layer=str(entity.dxf.layer), points=points))
        return rows

    def _dimensions(self, space, scale: float) -> list[CadDimension]:
        rows = []
        for entity in space.query("DIMENSION"):
            # Só cotas lineares e alinhadas medem uma distância entre dois pontos.
            if entity.dimtype not in (0, 1):
                continue
            try:
                measured = float(entity.get_measurement())
                factor = float(entity.override().get("dimlfac", 1.0) or 1.0)
            except (TypeError, ValueError, AttributeError):
                continue
            if not math.isfinite(measured) or measured <= 0:
                continue
            written = decode_cad_text(str(entity.dxf.get("text", "") or ""), mtext=True).strip()
            automatic = f"{measured * abs(factor):.4g}"
            text = written.replace("<>", automatic) if written else automatic
            rows.append(CadDimension(
                id=_entity_id(entity), layer=str(entity.dxf.layer), text=text, measured_m=measured * scale,
                start=self._point(entity.dxf.defpoint2, scale), end=self._point(entity.dxf.defpoint3, scale),
            ))
        return rows

    def _polyline(self, entity, eid: str, layer: str, scale: float) -> list[CadEntity]:
        # Bulged LWPOLYLINE segments are flattened so curved geometry is not silently lost.
        if entity.dxftype() == "LWPOLYLINE":
            raw = list(entity.get_points("xyb"))
            has_bulge = any(abs(float(b)) > 1e-12 for _, _, b in raw)
            if has_bulge:
                return self._flatten_curve(entity, eid, layer, scale)
            elevation = float(entity.dxf.get("elevation", 0.0) or 0.0) * scale
            points = [CadPoint(x=float(x) * scale, y=float(y) * scale, z=elevation) for x, y, _ in raw]
            closed = bool(entity.closed)
        else:
            if entity.is_2d_polyline and any(abs(float(v.dxf.get("bulge", 0.0) or 0.0)) > 1e-12 for v in entity.vertices):
                return self._flatten_curve(entity, eid, layer, scale)
            points = [self._point(v.dxf.location, scale) for v in entity.vertices]
            closed = bool(entity.is_closed)
        return [CadPolyline(id=eid, layer=layer, points=points, closed=closed)] if len(points) >= 2 else []

    def _flatten_curve(self, entity, eid: str, layer: str, scale: float) -> list[CadEntity]:
        try:
            path = ezpath.make_path(entity)
            # ezdxf tolerance is in source drawing units.
            distance = self.curve_flattening_tolerance_m / scale
            vertices = list(path.flattening(distance=max(distance, 1e-9)))
            points = [self._point(v, scale) for v in vertices]
            if len(points) >= 2:
                return [CadPolyline(id=eid, layer=layer, points=points, closed=bool(getattr(entity, "closed", False)), metadata={"flattened_from": entity.dxftype()})]
        except Exception:
            pass
        return []

    def _scale_to_m(self, doc) -> float:
        source_units = int(doc.units)
        if source_units == 0:
            return self.unitless_scale_to_m
        try:
            return float(units.conversion_factor(source_units, units.M))
        except (ValueError, TypeError, ZeroDivisionError):
            return self.unitless_scale_to_m

    @staticmethod
    def _point(vector, scale: float) -> CadPoint:
        # A ezdxf devolve Vec3, Vec2, tupla ou numpy, conforme a entidade.
        x, y, z = Vec3(vector)
        return CadPoint(x=x * scale, y=y * scale, z=z * scale)
