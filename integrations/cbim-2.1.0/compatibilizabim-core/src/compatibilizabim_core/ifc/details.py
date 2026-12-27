"""Tipo, material e ligação entre peças do IFC.

O material só é gravado quando está escrito no desenho ou foi informado por uma pessoa. Sem isso o
IFC sai sem material, e a conferência de requisitos lista as peças, em vez de receber um valor inventado.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from cbim_sdk.models import Beam, Column, Door, Equipment, Fitting, Furniture, Pipe, SanitaryTerminal, Slab, Wall, Window

SYSTEM_TYPES = {'cold_water': 'DOMESTICCOLDWATER', 'hot_water': 'DOMESTICHOTWATER', 'sanitary': 'SEWAGE',
                'rainwater': 'RAINWATER', 'fire_protection': 'FIREPROTECTION'}
FITTING_TYPES = {'elbow': 'BEND', 'tee': 'JUNCTION', 'cross': 'JUNCTION', 'reducer': 'TRANSITION', 'coupling': 'CONNECTOR', 'cap': 'OBSTRUCTION'}
FITTING_NAMES = {'elbow': 'Joelho', 'tee': 'Tê', 'cross': 'Cruzeta', 'reducer': 'Redução', 'coupling': 'Luva', 'cap': 'Tampa'}
JOINT_M = .03


def _mm(value: float) -> str:
    return f'{1000 * value:.0f}'


def _type_of(e) -> tuple[str, str, str] | None:
    """Classe do tipo, nome legível e enumeração. Peças iguais dividem o mesmo tipo."""
    if isinstance(e, Pipe):
        return 'IfcPipeSegmentType', f'Tubo Ø{_mm(e.diameter)}' if e.diameter else 'Tubo sem bitola', 'RIGIDSEGMENT'
    if isinstance(e, Fitting):
        name = FITTING_NAMES.get(e.fitting_type, 'Conexão não identificada')
        return 'IfcPipeFittingType', f'{name} Ø{_mm(e.nominal_diameter)}' if e.nominal_diameter else f'{name} sem bitola', FITTING_TYPES.get(e.fitting_type, 'NOTDEFINED')
    if isinstance(e, Wall):
        return 'IfcWallType', f'Parede {_mm(e.thickness)} mm', 'STANDARD'
    if isinstance(e, Column):
        return 'IfcColumnType', f'Pilar {_mm(e.width)}x{_mm(e.depth)} mm', 'COLUMN'
    if isinstance(e, Beam):
        return 'IfcBeamType', f'Viga {_mm(e.width)}x{_mm(e.height)} mm', 'BEAM'
    if isinstance(e, Slab):
        return 'IfcSlabType', f'Laje {_mm(e.thickness)} mm', 'FLOOR'
    if isinstance(e, Door):
        return 'IfcDoorType', f'Porta {_mm(e.width)}x{_mm(e.height)} mm', 'DOOR'
    if isinstance(e, Window):
        return 'IfcWindowType', f'Janela {_mm(e.width)}x{_mm(e.height)} mm', 'WINDOW'
    if isinstance(e, SanitaryTerminal):
        return 'IfcSanitaryTerminalType', e.terminal_type, 'NOTDEFINED'
    if isinstance(e, Furniture):
        return 'IfcFurnitureType', e.furniture_type, 'USERDEFINED'
    if isinstance(e, Equipment) and e.properties.get('network_box'):
        return 'IfcDistributionChamberElementType', e.equipment_type, 'INSPECTIONCHAMBER'
    return None


def material_of(e) -> tuple[str, str] | None:
    """Material e de onde ele veio."""
    if e.properties.get('material_hint'):
        return str(e.properties['material_hint']), 'texto do desenho'
    if e.properties.get('confirmed_material'):
        return str(e.properties['confirmed_material']), 'informado por pessoa'
    return None


class DetailWriter:
    def __init__(self, writer):
        self.w, self.model, self.new, self.owner = writer, writer.model, writer.model.create_entity, writer.owner
        from .ifcopenshell_backend import _guid
        self.guid = _guid
        self.system_code = {s.id: s.classification or '' for s in writer.project.systems}

    def write(self) -> dict[str, int]:
        self._types()
        self._materials()
        return self._connections()

    # -- tipos e materiais -----------------------------------------------
    def _types(self):
        groups: dict[tuple, list] = defaultdict(list)
        for e, product, _ in self.w.records:
            described = _type_of(e)
            if described:
                groups[described].append(product)
        for (cls, name, predefined), products in sorted(groups.items()):
            seed = f'{self.w.project.id}:type:{cls}:{name}'
            attributes: dict[str, Any] = {'PredefinedType': predefined}
            if cls == 'IfcDoorType':
                attributes['OperationType'] = 'NOTDEFINED'
            elif cls == 'IfcWindowType':
                attributes['PartitioningType'] = 'NOTDEFINED'
            elif cls == 'IfcFurnitureType':
                attributes |= {'AssemblyPlace': 'NOTDEFINED', 'ElementType': name}
            entity = self.new(cls, self.guid(seed), self.owner, name, **attributes)
            self.new('IfcRelDefinesByType', self.guid(seed + ':rel'), self.owner, None, None, products, entity)

    def _materials(self):
        groups: dict[str, list] = defaultdict(list)
        for e, product, _ in self.w.records:
            found = material_of(e)
            if found:
                groups[found[0]].append(product)
        for name, products in sorted(groups.items()):
            self.new('IfcRelAssociatesMaterial', self.guid(f'{self.w.project.id}:material:{name}'), self.owner, None, None,
                     products, self.new('IfcMaterial', name))

    # -- ligações --------------------------------------------------------
    def _port(self, product, seed: str, name: str, at, system_id):
        placement = self.new('IfcLocalPlacement', product.ObjectPlacement, self.w._axis(self._local(product, at)))
        code = self.system_code.get(system_id, '')
        port = self.new('IfcDistributionPort', self.guid(seed), self.owner, name, ObjectPlacement=placement,
                        FlowDirection='NOTDEFINED', PredefinedType='PIPE', SystemType=SYSTEM_TYPES.get(code, 'NOTDEFINED'))
        self.nested[product.id()].append(port)
        return port

    def _local(self, product, at):
        """Ponto do projeto no eixo local da peça, que só gira em torno de Z."""
        x, y, z = self.origins[product.id()]
        ref = product.ObjectPlacement.RelativePlacement.RefDirection
        c, s = ref.DirectionRatios[:2] if ref else (1., 0.)
        dx, dy = at[0] - x, at[1] - y
        return dx * c + dy * s, -dx * s + dy * c, at[2] - z

    def _connections(self) -> dict[str, int]:
        self.nested: dict[int, list] = defaultdict(list)
        self.origins = {product.id(): origin for _, product, (origin, _) in self.w.records}
        products = {p.id(): p for _, p, _ in self.w.records}
        ends = defaultdict(list)

        def cell(system_id, q):
            return system_id, *(round(v / JOINT_M) for v in q)
        for e, product, (origin, end) in self.w.records:
            if isinstance(e, Pipe):
                for label, at in (('A', origin), ('B', end)):
                    ends[cell(e.system_id, at)].append((e, product, label, at))

        def near(system_id, q):
            _, cx, cy, cz = cell(system_id, q)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        yield from (item for item in ends.get((system_id, cx + dx, cy + dy, cz + dz), []) if math.dist(item[3], q) <= JOINT_M)
        ports: dict[tuple[int, str], Any] = {}
        joined: set[tuple[int, str]] = set()
        links = 0

        def pipe_port(e, product, label, at):
            key = (product.id(), label)
            if key not in ports:
                ports[key] = self._port(product, f'{product.GlobalId}:port:{label}', f'Ponta {label}', at, e.system_id)
            return ports[key]

        def connect(a, b, through=None):
            nonlocal links
            links += 1
            self.new('IfcRelConnectsPorts', self.guid(f'{a.GlobalId}:{b.GlobalId}'), self.owner, None, None, a, b, through)
        for e, product, (origin, _) in self.w.records:
            if isinstance(e, Fitting):
                reached = [(item, origin) for item in near(e.system_id, origin)]
            elif isinstance(e, Equipment) and e.properties.get('connected_pipe_ids'):
                reached = [(item, item[3]) for item in self._box_ends(e, ends)]
            else:
                continue
            reached = [r for r in reached if (r[0][1].id(), r[0][2]) not in joined]
            for number, (item, at) in enumerate(reached, 1):
                joined.add((item[1].id(), item[2]))
                own = self._port(product, f'{product.GlobalId}:port:{number}', f'Boca {number}', at, item[0].system_id)
                connect(pipe_port(*item), own)
        # Dois trechos que se encontram sem peça desenhada ligam direto; três ou mais precisam de uma peça.
        loose = 0
        for items in list(ends.values()):
            for item in items:
                key = (item[1].id(), item[2])
                if key in joined:
                    continue
                others = [o for o in near(item[0].system_id, item[3]) if o[1].id() != item[1].id() and (o[1].id(), o[2]) not in joined]
                if len(others) == 1:
                    other = others[0]
                    joined |= {key, (other[1].id(), other[2])}
                    connect(pipe_port(*item), pipe_port(*other))
                elif others:
                    loose += 1
        for items in ends.values():
            for item in items:
                pipe_port(*item)
        for product_id, rows in self.nested.items():
            product = products[product_id]
            self.new('IfcRelNests', self.guid(product.GlobalId + ':ports'), self.owner, None, None, product, rows)
        open_ends = sum((item[1].id(), item[2]) not in joined for items in ends.values() for item in items)
        return {'port_connections': links, 'open_ports': open_ends, 'joints_without_fitting': loose}

    @staticmethod
    def _box_ends(e, ends):
        ids = set(str(e.properties['connected_pipe_ids']).split(','))
        half_x = float(e.properties.get('footprint_x_m') or .2) / 2 + JOINT_M
        half_y = float(e.properties.get('footprint_y_m') or .2) / 2 + JOINT_M
        return [item for items in ends.values() for item in items if item[0].id in ids
                and abs(item[3][0] - e.position.x) <= half_x and abs(item[3][1] - e.position.y) <= half_y]
