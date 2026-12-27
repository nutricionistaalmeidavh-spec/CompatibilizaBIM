"""Prédio de concreto com medidas conhecidas, gravado como IFC, para os testes do pórtico."""
from __future__ import annotations

import math
import uuid
from pathlib import Path

import ifcopenshell
import ifcopenshell.guid
import numpy as np


class Building:
    def __init__(self, turn: float = 0., facets: bool = False):
        self.f = ifcopenshell.file(schema='IFC4')
        self.turn, self.facets = math.radians(turn), facets
        f = self.f
        units = [f.create_entity('IfcSIUnit', None, 'LENGTHUNIT', 'MILLI', 'METRE'), f.create_entity('IfcSIUnit', None, 'PLANEANGLEUNIT', None, 'RADIAN')]
        origin = f.create_entity('IfcAxis2Placement3D', self._p(0, 0, 0))
        self.context = f.create_entity('IfcGeometricRepresentationContext', None, 'Model', 3, 1e-5, origin)
        self.project = f.create_entity('IfcProject', self._id(), None, 'Prédio de teste', RepresentationContexts=[self.context], UnitsInContext=f.create_entity('IfcUnitAssignment', units))
        self.building = f.create_entity('IfcBuilding', self._id(), None, 'Prédio')
        site = f.create_entity('IfcSite', self._id(), None, 'Terreno', ObjectPlacement=f.create_entity('IfcLocalPlacement', None, f.create_entity('IfcAxis2Placement3D', self._p(0, 0, 0))), CompositionType='ELEMENT')
        f.create_entity('IfcRelAggregates', self._id(), None, None, None, self.project, [site])
        f.create_entity('IfcRelAggregates', self._id(), None, None, None, site, [self.building])
        self.inside: dict = {}
        self.of: dict = {}

    _id = staticmethod(lambda: ifcopenshell.guid.compress(uuid.uuid4().hex))

    def _p(self, *v):
        return self.f.create_entity('IfcCartesianPoint', [float(x) * 1000 for x in v])

    def _d(self, *v):
        return self.f.create_entity('IfcDirection', [float(x) for x in v])

    def storey(self, name: str, z: float):
        s = self.f.create_entity('IfcBuildingStorey', self._id(), None, name, Elevation=z * 1000)
        self.inside[name] = (s, [])
        return name

    def _turned(self, p):
        c, s = math.cos(self.turn), math.sin(self.turn)
        return np.array([p[0] * c - p[1] * s, p[0] * s + p[1] * c, p[2]])

    def prism(self, kind: str, name: str, storey: str, start, axis, side, outline, length: float, material: str = 'Concreto C30'):
        """Extrusão de um contorno (u, v); com ``facets`` a mesma peça sai como malha de faces."""
        f, start = self.f, self._turned(start)
        axis, side = self._turned(np.asarray(axis, float)), self._turned(np.asarray(side, float))
        if self.facets:
            third = np.cross(axis, side)
            low = [start + side * u + third * v for u, v in outline]
            high = [p + axis * length for p in low]
            n = len(outline)
            rings = [low[::-1], high] + [[low[i], low[(i + 1) % n], high[(i + 1) % n], high[i]] for i in range(n)]
            faces = [f.create_entity('IfcFace', [f.create_entity('IfcFaceOuterBound', f.create_entity('IfcPolyLoop', [self._p(*p) for p in ring]), True)]) for ring in rings]
            item, style = f.create_entity('IfcFacetedBrep', f.create_entity('IfcClosedShell', faces)), 'Brep'
            place = f.create_entity('IfcAxis2Placement3D', self._p(0, 0, 0))
        else:
            points = [f.create_entity('IfcCartesianPoint', [u * 1000, v * 1000]) for u, v in outline]
            profile = f.create_entity('IfcArbitraryClosedProfileDef', 'AREA', None, f.create_entity('IfcPolyline', points + points[:1]))
            item = f.create_entity('IfcExtrudedAreaSolid', profile, f.create_entity('IfcAxis2Placement3D', self._p(0, 0, 0)), self._d(0, 0, 1), length * 1000)
            style, place = 'SweptSolid', f.create_entity('IfcAxis2Placement3D', self._p(*start), self._d(*axis), self._d(*side))
        shape = f.create_entity('IfcProductDefinitionShape', None, None, [f.create_entity('IfcShapeRepresentation', self.context, 'Body', style, [item])])
        element = f.create_entity(kind, self._id(), None, name, ObjectPlacement=f.create_entity('IfcLocalPlacement', None, place), Representation=shape)
        self.inside[storey][1].append(element)
        self.of.setdefault(material, []).append(element)
        return element

    def column(self, name, storey, x, y, z0, z1, a, b, turn: float = 0.):
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        return self.prism('IfcColumn', name, storey, (x, y, z0), (0, 0, 1), (c, s, 0), _rect(a, b), z1 - z0)

    def beam(self, name, storey, p, q, top, width, height):
        p, q = np.array([*p, top - height / 2]), np.array([*q, top - height / 2])
        axis = (q - p) / np.linalg.norm(q - p)
        return self.prism('IfcBeam', name, storey, p, axis, (0, 0, 1), _rect(height, width), float(np.linalg.norm(q - p)))

    def slab(self, name, storey, x0, y0, x1, y1, top, thickness):
        return self.prism('IfcSlab', name, storey, ((x0 + x1) / 2, (y0 + y1) / 2, top - thickness), (0, 0, 1), (1, 0, 0), _rect(x1 - x0, y1 - y0), thickness)

    def write(self, path: str | Path) -> Path:
        f = self.f
        f.create_entity('IfcRelAggregates', self._id(), None, None, None, self.building, [s for s, _ in self.inside.values()])
        for s, items in self.inside.values():
            if items:
                f.create_entity('IfcRelContainedInSpatialStructure', self._id(), None, None, None, items, s)
        for material, items in self.of.items():
            f.create_entity('IfcRelAssociatesMaterial', self._id(), None, None, None, items, f.create_entity('IfcMaterial', material))
        f.write(str(path))
        return Path(path)


def _rect(a, b):
    return [(-a / 2, -b / 2), (a / 2, -b / 2), (a / 2, b / 2), (-a / 2, b / 2)]


def concrete_building(path, storeys: int = 3, turn: float = 0., facets: bool = False) -> Path:
    """Dois vãos de 5 m por um de 4 m; pilar 20×40 parando embaixo da viga 15×50; uma viga apoiada em viga."""
    b = Building(turn, facets)
    ground = b.storey('Térreo', 0)
    base = 0.
    for level in range(1, storeys + 1):
        top = 3. * level
        name = b.storey(f'Pavimento {level}', top)
        for i in range(3):
            for j in range(2):
                b.column(f'P{i * 2 + j + 1}', ground if level == 1 else name, i * 5, j * 4, base, top - .5, .4, .2)
        for j in range(2):
            for i in range(2):
                b.beam(f'VX{j * 2 + i + 1}', name, (i * 5 + .2, j * 4), (i * 5 + 4.8, j * 4), top, .15, .5)
        for i in range(3):
            b.beam(f'VY{i + 1}', name, (i * 5, .1), (i * 5, 3.9), top, .15, .5)
        b.beam('VS1', name, (2.5, .075), (2.5, 3.925), top, .12, .4)
        b.slab('L1', name, 0, 0, 10, 4, top, .12)
        base = top
    return b.write(path)


if __name__ == '__main__':
    import sys
    concrete_building(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 3)
