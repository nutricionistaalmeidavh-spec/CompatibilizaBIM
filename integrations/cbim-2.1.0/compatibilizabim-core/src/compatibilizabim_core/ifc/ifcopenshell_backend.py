"""Gravador de IFC4 do CBIM, feito com o IfcOpenShell.

É o único caminho que grava IFC no projeto. As entidades são criadas direto no
modelo do IfcOpenShell, com GUIDs derivados dos IDs do CBIM, para que o mesmo
elemento mantenha o mesmo GlobalId de uma exportação para a outra.
"""
from __future__ import annotations

import base64
import math
import os
import tempfile
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

from cbim_sdk import CBIMProject
from cbim_sdk.models import (
    Beam, Column, Door, Equipment, Fitting, Furniture, Pipe, SanitaryTerminal, Slab, Stair, Wall, Window,
)

from .details import FITTING_TYPES, SYSTEM_TYPES, DetailWriter

IFCOPENSHELL_UNAVAILABLE_MESSAGE = (
    'O IfcOpenShell não está disponível, então nenhum IFC foi gravado. '
    'No aplicativo instalado, reinstale o CompatibilizaBIM Studio. '
    'Em desenvolvimento, execute: python -m pip install "ifcopenshell==0.8.5"'
)

CLASS_MAP = {
    Wall: 'IfcWall', Column: 'IfcColumn', Beam: 'IfcBeam', Slab: 'IfcSlab', Stair: 'IfcStair',
    Door: 'IfcDoor', Window: 'IfcWindow', Pipe: 'IfcPipeSegment', Fitting: 'IfcPipeFitting',
    SanitaryTerminal: 'IfcSanitaryTerminal', Furniture: 'IfcFurniture', Equipment: 'IfcBuildingElementProxy',
}
_TERMINAL_TYPES = {
    'sink': 'SINK', 'lavatory': 'SINK', 'toilet': 'TOILETPAN', 'urinal': 'URINAL', 'shower': 'SHOWER', 'tank': 'CISTERN',
}
_GUID_ALPHABET = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$'
_QUANTITY_FIELDS = {
    'length': ('IfcQuantityLength', 'LengthValue'), 'area': ('IfcQuantityArea', 'AreaValue'),
    'volume': ('IfcQuantityVolume', 'VolumeValue'), 'count': ('IfcQuantityCount', 'CountValue'),
}
_MIN_SIZE = 1e-6
# Espessura só de desenho para tubo e conexão sem bitola lida: aparecem finos, sem medida gravada.
PLACEHOLDER_DIAMETER_M = .01
_IFC_LABEL_MAX = 255


class IfcOpenShellUnavailable(RuntimeError):
    """O IfcOpenShell não pôde ser carregado; nada foi gravado."""


def available() -> bool:
    try:
        import ifcopenshell  # noqa: F401
        return True
    except Exception:
        return False


def require_available() -> None:
    try:
        import ifcopenshell  # noqa: F401
    except ImportError as exc:
        raise IfcOpenShellUnavailable(f'{IFCOPENSHELL_UNAVAILABLE_MESSAGE} (causa: {exc})') from exc


def _guid(seed: str) -> str:
    # Mesma derivação usada pelos IFCs antigos do CBIM: não altere, ou os GlobalIds mudam.
    number = uuid.uuid5(uuid.NAMESPACE_URL, seed).int
    chars = []
    for _ in range(22):
        chars.append(_GUID_ALPHABET[number % 64])
        number //= 64
    return ''.join(reversed(chars))


def _num(value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError('Valor IFC não finito')
    return value


def _size(value: float) -> float:
    return max(_num(value), _MIN_SIZE)


def _polygon(points) -> list[tuple[float, float]]:
    """Contorno sem pontos repetidos, no sentido anti-horário."""
    coords: list[tuple[float, float]] = []
    for p in points:
        xy = (_num(p.x), _num(p.y))
        if not coords or math.dist(coords[-1], xy) > 1e-9:
            coords.append(xy)
    if len(coords) > 1 and math.dist(coords[0], coords[-1]) <= 1e-9:
        coords.pop()
    return coords[::-1] if _signed_area(coords) < 0 else coords


def _signed_area(coords) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(coords, coords[1:] + coords[:1])) / 2


def _direction(a, b) -> tuple[float, float, float] | None:
    vector = tuple(_num(v) - _num(u) for u, v in zip(a, b))
    length = math.sqrt(sum(v * v for v in vector))
    return None if length <= 1e-9 else tuple(v / length for v in vector)


def _xyz(p) -> tuple[float, float, float]:
    return (_num(p.x), _num(p.y), _num(p.z))


def _fitting_directions(fitting: Fitting, pipes_by_id: dict[str, Pipe]) -> list[tuple[float, float, float]]:
    """Direções dos tubos ligados à conexão, sem repetir."""
    centre = _xyz(fitting.position)
    tolerance = max(.05, (fitting.nominal_diameter or .05) * 2)
    found: list[tuple[float, float, float]] = []
    for pipe_id in str(fitting.properties.get('connected_pipe_ids', '') or '').split(','):
        pipe = pipes_by_id.get(pipe_id.strip())
        if pipe is None:
            continue
        path = [_xyz(p) for p in pipe.path]
        for a, b in zip(path, path[1:]):
            for node, other in ((a, b), (b, a)):
                direction = _direction(node, other) if math.dist(node, centre) <= tolerance else None
                if direction and all(sum(x * y for x, y in zip(direction, seen)) <= .999 for seen in found):
                    found.append(direction)
    # Sem tubo conhecido, a conexão continua visível como um trecho circular curto.
    return found or [(1., 0., 0.), (-1., 0., 0.)]


def _diameter_properties(diameter: float | None) -> dict[str, Any]:
    if diameter is None:
        return {'NominalDiameterStatus': 'Sem bitola', 'GeometryDiameterIsPlaceholder': True}
    return {'NominalDiameter': diameter}


def _properties(e) -> dict[str, Any]:
    props = {'CBIMId': e.id, 'CBIMType': e.type, 'Confidence': float(e.confidence), **e.properties}
    if isinstance(e, Wall):
        props |= {'Length': e.length, 'Thickness': e.thickness, 'Height': e.height}
    elif isinstance(e, Slab):
        props |= {'Thickness': e.thickness}
    elif isinstance(e, Pipe):
        props |= {'SystemId': e.system_id or '', 'Slope': e.slope, **_diameter_properties(e.diameter)}
    elif isinstance(e, Fitting):
        props |= {'FittingType': e.fitting_type, 'SystemId': e.system_id or '', **_diameter_properties(e.nominal_diameter)}
    elif isinstance(e, Stair):
        props |= {'RiserCount': e.riser_count, 'TreadDepth': e.tread_depth, 'Width': e.width, 'Height': e.height}
    elif isinstance(e, SanitaryTerminal):
        props |= {'TerminalType': e.terminal_type, 'Width': e.width, 'Depth': e.depth, 'Height': e.height}
    elif isinstance(e, Furniture):
        props |= {'FurnitureType': e.furniture_type, 'Width': e.width, 'Depth': e.depth, 'Height': e.height}
    return props


class _ModelWriter:
    def __init__(self, project: CBIMProject):
        import ifcopenshell
        self.project = project
        self.model = ifcopenshell.file(schema='IFC4')
        self.new = self.model.create_entity
        # (elemento, produto, (início, fim)) na ordem em que saem, para tipos, materiais e portas.
        self.records: list[tuple[Any, Any, tuple]] = []
        self.pipes_by_id = {e.id: e for e in project.elements if isinstance(e, Pipe)}

    # -- blocos básicos -------------------------------------------------
    def _point(self, *coords):
        return self.new('IfcCartesianPoint', tuple(_num(c) for c in coords))

    def _axis(self, origin=(0., 0., 0.), axis=None, ref=None):
        return self.new(
            'IfcAxis2Placement3D', self._point(*origin),
            self.new('IfcDirection', axis) if axis else None, self.new('IfcDirection', ref) if ref else None,
        )

    def _placement(self, origin, angle: float = 0., relative_to=None):
        ref = (math.cos(angle), math.sin(angle), 0.) if angle else None
        return self.new('IfcLocalPlacement', relative_to, self._axis(origin, (0., 0., 1.) if ref else None, ref))

    def _extrude(self, profile, depth: float, position=None):
        return self.new('IfcExtrudedAreaSolid', profile, position or self.origin, self.up, _size(depth))

    def _box(self, x: float, y: float, z: float, centre=(0., 0.)):
        position = self.new('IfcAxis2Placement2D', self._point(*centre), None)
        return [self._extrude(self.new('IfcRectangleProfileDef', 'AREA', None, position, _size(x), _size(y)), z)]

    def _prism(self, coords, height: float):
        """Prisma sobre um contorno com o primeiro ponto como origem local."""
        x0, y0 = coords[0]
        points = [self._point(x - x0, y - y0) for x, y in coords]
        curve = self.new('IfcPolyline', points + points[:1])
        return [self._extrude(self.new('IfcArbitraryClosedProfileDef', 'AREA', None, curve), height)]

    def _cylinder(self, direction, length: float, diameter: float):
        """Trecho circular reto a partir da origem local.

        Um único círculo extrudado é sólido fechado para o cálculo de conflitos e
        deixa o eixo do tubo legível para as medições do Studio.
        """
        if direction == (0., 0., 1.):
            position = None
        else:
            helper = (0., 0., 1.) if abs(direction[2]) < .9 else (1., 0., 0.)
            dot = sum(a * b for a, b in zip(helper, direction))
            ref = tuple(h - dot * d for h, d in zip(helper, direction))
            norm = math.sqrt(sum(v * v for v in ref))
            position = self._axis(axis=direction, ref=tuple(v / norm for v in ref))
        centre = self.new('IfcAxis2Placement2D', self._point(0., 0.), None)
        return self._extrude(self.new('IfcCircleProfileDef', 'AREA', None, centre, _size(diameter / 2)), length, position)

    # -- propriedades e quantidades --------------------------------------
    def _value(self, value):
        if value is None:
            return None
        if isinstance(value, bool):
            return self.new('IfcBoolean', value)
        if isinstance(value, int):
            return self.new('IfcInteger', value)
        if isinstance(value, float):
            return self.new('IfcReal', _num(value))
        text = str(value)
        return self.new('IfcLabel' if len(text) <= _IFC_LABEL_MAX else 'IfcText', text)

    def _attach_properties(self, product, seed: str, props: dict[str, Any], name='CompatibilizaBIM'):
        rows = [
            self.new('IfcPropertySingleValue', str(key), None, self._value(value), None)
            for key, value in sorted(props.items()) if value is None or isinstance(value, (str, int, float, bool))
        ]
        if rows:
            pset = self.new('IfcPropertySet', _guid(f'{seed}:pset:{name}'), self.owner, name, None, rows)
            self.new('IfcRelDefinesByProperties', _guid(f'{seed}:pset-rel:{name}'), self.owner, None, None, [product], pset)

    def _attach_quantities(self, product, seed: str, quantities: dict[str, tuple[str, float]]):
        rows = []
        for name, (kind, value) in quantities.items():
            entity, field = _QUANTITY_FIELDS[kind]
            rows.append(self.new(entity, Name=name, **{field: _num(value)}))
        if rows:
            qto = self.new('IfcElementQuantity', _guid(f'{seed}:qto'), self.owner, 'BaseQuantities', None, None, rows)
            self.new('IfcRelDefinesByProperties', _guid(f'{seed}:qto-rel'), self.owner, None, None, [product], qto)

    # -- estrutura do projeto --------------------------------------------
    def _write_header(self):
        header = self.model.header
        header.file_description.description = ('ViewDefinition [ReferenceView]',)
        header.file_name.author = ('CompatibilizaBIM',)
        header.file_name.organization = ('CompatibilizaBIM',)
        header.file_name.originating_system = 'CompatibilizaBIM'

    def _write_owner(self):
        from .. import __version__
        organization = self.new('IfcOrganization', None, 'CompatibilizaBIM')
        person = self.new('IfcPerson', None, 'CompatibilizaBIM')
        user = self.new('IfcPersonAndOrganization', person, organization)
        application = self.new('IfcApplication', organization, __version__, 'CompatibilizaBIM', 'CBIM')
        now = int(time.time())
        self.owner = self.new('IfcOwnerHistory', user, application, None, 'ADDED', now, None, None, now)

    def _map_position(self):
        """Posição no mapa, quando o projeto foi amarrado a um fuso do SIRGAS 2000."""
        from ..georef.ifc import Transform
        from ..georef.utm import zone_of
        data, crs = self.project.metadata, self.project.coordinate_reference
        crs = data.get('projected_crs') or crs
        if data.get('coordinate_mode') != 'local' or data.get('survey_origin_easting') is None:
            return None
        try:
            zone_of(str(crs))
        except ValueError:
            return None
        position = Transform(easting=data['survey_origin_easting'], northing=data['survey_origin_northing'], angle_deg=data.get('survey_rotation_deg') or 0.)
        return str(crs), position, float(data.get('survey_origin_elevation') or 0.)

    def _write_structure(self):
        project = self.project
        site = project.sites[0] if project.sites else None
        building = project.buildings[0] if project.buildings else None
        self.up = self.new('IfcDirection', (0., 0., 1.))
        self.origin = self._axis()
        context = self.new('IfcGeometricRepresentationContext', None, 'Model', 3, 1e-5, self.origin, None)
        self.body = self.new(
            'IfcGeometricRepresentationSubContext', 'Body', 'Model', ParentContext=context, TargetView='MODEL_VIEW')
        units = [
            self.new('IfcSIUnit', UnitType=kind, Name=name) for kind, name in (
                ('LENGTHUNIT', 'METRE'), ('AREAUNIT', 'SQUARE_METRE'), ('VOLUMEUNIT', 'CUBIC_METRE'), ('PLANEANGLEUNIT', 'RADIAN'))
        ]
        ifc_project = self.new(
            'IfcProject', _guid(project.id), self.owner, project.name,
            RepresentationContexts=[context], UnitsInContext=self.new('IfcUnitAssignment', units))
        on_map = self._map_position()
        # As peças já saem na cota do projeto. Com a altitude na posição do mapa, o terreno fica no zero para não somar duas vezes.
        site_z = _num(site.elevation) if site and not on_map else 0.
        site_place = self._placement((0., 0., site_z))
        ifc_site = self.new(
            'IfcSite', _guid(site.id if site else project.id + 'site'), self.owner, site.name if site else 'Site',
            ObjectPlacement=site_place, CompositionType='ELEMENT')
        self.new('IfcRelAggregates', _guid(project.id + 'site-rel'), self.owner, None, None, ifc_project, [ifc_site])
        building_place = self._placement((0., 0., 0.), relative_to=site_place)
        ifc_building = self.new(
            'IfcBuilding', _guid(building.id if building else project.id + 'building'), self.owner,
            building.name if building else 'Building', ObjectPlacement=building_place, CompositionType='ELEMENT')
        self.new('IfcRelAggregates', _guid(project.id + 'building-rel'), self.owner, None, None, ifc_site, [ifc_building])

        if on_map:
            from ..georef.ifc import write_georeference
            write_georeference(self.model, *on_map)

        self.storeys: dict[str | None, tuple[Any, float]] = {}
        levels = [(s.id, s.id, s.name, _num(s.elevation)) for s in project.storeys] or [(None, project.id + 'storey', 'Storey', 0.)]
        for key, seed, name, elevation in levels:
            storey = self.new(
                'IfcBuildingStorey', _guid(seed), self.owner, name,
                ObjectPlacement=self._placement((0., 0., elevation), relative_to=building_place),
                CompositionType='ELEMENT', Elevation=elevation)
            self.storeys[key] = (storey, site_z + elevation)
        self.first_storey = next(iter(self.storeys))
        self.new('IfcRelAggregates', _guid(project.id + 'storeys-rel'), self.owner, None, None,
                 ifc_building, [storey for storey, _ in self.storeys.values()])

        self.systems = {}
        for system in project.systems:
            entity = self.new(
                'IfcDistributionSystem', _guid(system.id), self.owner, system.name,
                system.classification or system.discipline, PredefinedType=SYSTEM_TYPES.get(system.classification or '', 'NOTDEFINED'))
            self.systems[system.id] = entity
            self._attach_properties(
                entity, system.id, {'Discipline': system.discipline, 'Classification': system.classification or ''},
                name='CompatibilizaBIM_System')

    # -- elementos -------------------------------------------------------
    def _add_product(self, e, seed: str, name: str, origin, solids, *, angle=0., props=None, quantities=None, end=None, **attributes):
        """Cria o produto no pavimento dele, preservando as coordenadas do CBIM."""
        key = e.storey_id if e.storey_id in self.storeys else self.first_storey
        storey, storey_z = self.storeys[key]
        x, y, z = origin
        shape = None
        if solids:
            representation = self.new('IfcShapeRepresentation', self.body, 'Body', 'SweptSolid', solids)
            shape = self.new('IfcProductDefinitionShape', None, None, [representation])
        product = self.new(
            IfcOpenShellBridge.class_for(e), _guid(seed), self.owner, name,
            ObjectPlacement=self._placement((x, y, z - storey_z), angle, storey.ObjectPlacement),
            Representation=shape, **attributes)
        self._attach_properties(product, seed, _properties(e) | (props or {}))
        self._attach_quantities(product, seed, quantities or {})
        self.contained[key].append(product)
        self.records.append((e, product, (origin, end)))
        if getattr(e, 'system_id', None) in self.systems:
            self.members[e.system_id].append(product)

    def _add_pipe(self, e: Pipe):
        path = [_xyz(p) for p in e.path]
        # Sem bitola, o tubo aparece como um fio e não leva medida de seção nem volume.
        area = math.pi * (e.diameter / 2) ** 2 if e.diameter else 0.
        for index, (a, b) in enumerate(zip(path, path[1:]), 1):
            direction = _direction(a, b)
            if direction is None:
                continue
            length = math.dist(a, b)
            self._add_product(
                e, f'{e.id}:{index}', f'{e.name or e.id}:{index}', a, [self._cylinder(direction, length, e.diameter or PLACEHOLDER_DIAMETER_M)],
                props={'SegmentIndex': index, 'SegmentLength': length}, end=b, PredefinedType='RIGIDSEGMENT',
                quantities={'Length': ('length', length)} | ({
                    'OuterDiameter': ('length', e.diameter), 'CrossSectionArea': ('area', area),
                    'NetVolume': ('volume', area * length)} if e.diameter else {}))

    def _add_element(self, e):
        name = e.name or e.id
        if isinstance(e, Pipe):
            self._add_pipe(e)
        elif isinstance(e, (Wall, Beam)):
            thickness = e.thickness if isinstance(e, Wall) else e.width
            dx, dy = e.end.x - e.start.x, e.end.y - e.start.y
            length = math.hypot(dx, dy)
            quantities = {'Length': ('length', length), 'Width': ('length', thickness), 'Height': ('length', e.height),
                          'NetVolume': ('volume', length * thickness * e.height)}
            if isinstance(e, Wall):
                quantities['NetSideArea'] = ('area', length * e.height)
            self._add_product(
                e, e.id, name, _xyz(e.start), self._box(length, thickness, e.height, (length / 2, 0.)),
                angle=math.atan2(dy, dx), quantities=quantities, PredefinedType='STANDARD' if isinstance(e, Wall) else 'BEAM')
        elif isinstance(e, Column):
            self._add_product(
                e, e.id, name, _xyz(e.center), self._box(e.width, e.depth, e.height), angle=math.radians(e.rotation_deg),
                quantities={'Width': ('length', e.width), 'Depth': ('length', e.depth), 'Height': ('length', e.height),
                            'NetVolume': ('volume', e.width * e.depth * e.height)}, PredefinedType='COLUMN')
        elif isinstance(e, (Slab, Stair)):
            coords = _polygon(e.boundary)
            area = abs(_signed_area(coords)) if len(coords) > 2 else 0.
            z = min(_num(p.z) for p in e.boundary)
            height = e.thickness if isinstance(e, Slab) else e.height
            if isinstance(e, Slab):
                predefined = 'FLOOR'
                quantities = {'NetArea': ('area', area), 'Thickness': ('length', e.thickness), 'NetVolume': ('volume', area * e.thickness)}
            else:
                predefined = 'STRAIGHT_RUN_STAIR'
                quantities = {'Width': ('length', e.width), 'Height': ('length', e.height), 'RiserCount': ('count', e.riser_count)}
            self._add_product(
                e, e.id, name, (*coords[0], z), self._prism(coords, height) if area > 1e-9 else None,
                quantities=quantities, PredefinedType=predefined)
        elif isinstance(e, (Door, Window)):
            depth = float(e.properties.get('depth') or .12)
            self._add_product(
                e, e.id, name, _xyz(e.position), self._box(e.width, depth, e.height, (e.width / 2, 0.)),
                angle=math.radians(e.rotation_deg), quantities={'Width': ('length', e.width), 'Height': ('length', e.height)},
                OverallHeight=_num(e.height), OverallWidth=_num(e.width),
                PredefinedType='DOOR' if isinstance(e, Door) else 'WINDOW',
                **{'OperationType' if isinstance(e, Door) else 'PartitioningType': 'NOTDEFINED'})
        elif isinstance(e, Fitting):
            diameter = e.nominal_diameter or PLACEHOLDER_DIAMETER_M
            arm = max(.03, diameter * 1.5)
            self._add_product(
                e, e.id, name, _xyz(e.position),
                [self._cylinder(direction, arm, diameter) for direction in _fitting_directions(e, self.pipes_by_id)],
                quantities=({'OuterDiameter': ('length', diameter)} if e.nominal_diameter else {}) | {'Count': ('count', 1)},
                PredefinedType=FITTING_TYPES.get(e.fitting_type, 'NOTDEFINED'))
        elif isinstance(e, (SanitaryTerminal, Furniture)):
            attributes = (
                {'PredefinedType': _TERMINAL_TYPES.get(e.terminal_type, 'NOTDEFINED')} if isinstance(e, SanitaryTerminal)
                else {'PredefinedType': 'USERDEFINED', 'ObjectType': e.furniture_type})
            self._add_product(
                e, e.id, e.name or (e.furniture_type if isinstance(e, Furniture) else e.id), _xyz(e.position),
                self._box(e.width, e.depth, e.height), angle=math.radians(e.rotation_deg),
                quantities={'Width': ('length', e.width), 'Depth': ('length', e.depth), 'Height': ('length', e.height)}, **attributes)
        elif isinstance(e, Equipment):
            if e.properties.get('network_box'):
                # Largura e comprimento vêm do bloco; a profundidade não está no desenho.
                self._add_product(
                    e, e.id, e.name or e.equipment_type, _xyz(e.position),
                    self._box(float(e.properties.get('footprint_x_m') or .2), float(e.properties.get('footprint_y_m') or .2), .2),
                    props={'HeightIsPlaceholder': True}, PredefinedType='INSPECTIONCHAMBER')
                return
            attributes = (
                {'PredefinedType': 'NOTDEFINED'} if IfcOpenShellBridge.class_for(e) == 'IfcValve'
                else {'PredefinedType': 'USERDEFINED', 'ObjectType': e.equipment_type})
            self._add_product(
                e, e.id, e.name or e.equipment_type, _xyz(e.position), self._box(.2, .2, .2),
                angle=math.radians(e.rotation_deg), **attributes)
        # Ambientes (Space) e vãos (Opening) seguem só nos dados CBIM embutidos no arquivo.

    def build(self):
        self._write_header()
        self._write_owner()
        self._write_structure()
        self.contained: dict[Any, list] = defaultdict(list)
        self.members: dict[str, list] = defaultdict(list)
        for element in self.project.elements:
            self._add_element(element)
        for key, products in self.contained.items():
            seed = f'{key or self.project.id}:contains'
            self.new('IfcRelContainedInSpatialStructure', _guid(seed), self.owner, None, None, products, self.storeys[key][0])
        for system_id, products in self.members.items():
            self.new('IfcRelAssignsToGroup', _guid(system_id + ':members'), self.owner, None, None, products, None, self.systems[system_id])
        self.details = DetailWriter(self).write()
        return self.model


class IfcOpenShellBridge:
    """Converte um projeto CBIM em IFC4 com o IfcOpenShell."""

    def __init__(self):
        require_available()

    @staticmethod
    def class_for(element) -> str:
        if isinstance(element, Equipment):
            if element.properties.get('network_box'):
                return 'IfcDistributionChamberElement'
            label = f'{element.name or ""} {element.equipment_type}'.upper()
            if any(token in label for token in ('REGISTRO', 'VALVE', 'VALVULA', 'VÁLVULA')):
                return 'IfcValve'
        for cls, name in CLASS_MAP.items():
            if isinstance(element, cls):
                return name
        return 'IfcBuildingElementProxy'

    def export(self, project: CBIMProject, path: str | Path) -> Path:
        """Grava o IFC com os dados CBIM que reabrem o projeto.

        O arquivo só aparece no destino depois de completo: uma falha no meio não
        deixa IFC parcial nem estraga o que já estava lá.
        """
        target = Path(path)
        model = _ModelWriter(project).build()
        model.header.file_name.name = target.name
        payload = base64.b64encode(project.model_dump_json(exclude_computed_fields=True).encode())
        with tempfile.TemporaryDirectory(prefix='.cbim-ifc-', dir=target.parent) as folder:
            plain, complete = Path(folder, 'modelo.ifc'), Path(folder, 'completo.ifc')
            model.write(str(plain))
            _embed_payload(plain, complete, payload)
            os.replace(complete, target)
        return target

    @staticmethod
    def validate(path: str | Path, *, express_rules: bool = False) -> dict[str, Any]:
        if not available():
            return {'available': False, 'valid': None, 'issues': [IFCOPENSHELL_UNAVAILABLE_MESSAGE]}
        import ifcopenshell
        import ifcopenshell.validate as validate
        model = ifcopenshell.open(str(path))
        logger = validate.json_logger()
        validate.validate(model, logger, express_rules=express_rules)
        issues = list(getattr(logger, 'statements', []) or [])
        return {'available': True, 'valid': len(issues) == 0, 'issues': issues, 'schema': model.schema, 'entity_count': len(list(model))}


def _embed_payload(source: Path, target: Path, payload: bytes) -> None:
    """Copia o IFC com o projeto CBIM num comentário STEP, logo depois de DATA;.

    É o mesmo lugar e formato dos IFCs antigos, então qualquer versão do CBIM abre os dois.
    """
    embedded = False
    with source.open('rb') as reader, target.open('wb') as writer:
        for line in reader:
            writer.write(line)
            if not embedded and line.strip() == b'DATA;':
                writer.write(b'/*CBIM_PAYLOAD_BASE64:' + payload + b'*/\n')
                embedded = True
    if not embedded:
        raise RuntimeError('O IFC gerado não tem a seção DATA; nada foi gravado')
