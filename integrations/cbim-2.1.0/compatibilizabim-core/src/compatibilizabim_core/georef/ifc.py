"""Georreferência de um IFC pronto e conferência do que o Revit e o Navisworks leem.

As regras vêm do leitor de IFC que a Autodesk publica (Autodesk/revit-ifc), usado pelos dois:
- lê IfcMapConversion e IfcProjectedCRS do contexto do modelo, em IFC4;
- quando o MapUnit existe, converte E e N por ele; sem MapUnit, supõe a unidade do projeto;
- lê latitude e longitude do IfcSite;
- não aceita bem geometria a mais de 16 km da origem.
"""
from __future__ import annotations

import math
import os
import uuid
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .utm import crs_name, to_geographic, zone_of

FAR_M = 16_000.
# Faixa de E e N possível num fuso UTM, com folga.
EASTING, NORTHING = (100_000., 900_000.), (0., 10_000_000.)


class GeorefError(ValueError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class MapPoint(_Strict):
    """O mesmo ponto no projeto (m) e no mapa (m)."""
    x: float
    y: float
    easting: float = Field(ge=EASTING[0], le=EASTING[1])
    northing: float = Field(ge=NORTHING[0], le=NORTHING[1])


class GeorefRequest(_Strict):
    crs: str
    mode: Literal['angle', 'two_points']
    first: MapPoint
    second: MapPoint | None = None
    angle_deg: float | None = Field(None, ge=-360, le=360)   # do Leste do mapa até o X do projeto, anti-horário
    height_m: float = Field(0, ge=-500, le=9000)             # altitude do nível zero do projeto
    vertical_datum: str = Field('', max_length=60)
    replace: bool = False
    recenter: bool = False

    @model_validator(mode='after')
    def _complete(self):
        zone_of(self.crs)
        if self.mode == 'angle' and self.angle_deg is None:
            raise ValueError('informe o ângulo')
        if self.mode == 'two_points' and self.second is None:
            raise ValueError('informe o segundo ponto')
        return self


class Transform(BaseModel):
    """E = easting + x·cos − y·sen; N = northing + x·sen + y·cos."""
    easting: float
    northing: float
    angle_deg: float

    def to_map(self, x: float, y: float) -> tuple[float, float]:
        c, s = math.cos(math.radians(self.angle_deg)), math.sin(math.radians(self.angle_deg))
        return self.easting + x * c - y * s, self.northing + x * s + y * c


class Check(BaseModel):
    name: str
    status: Literal['ok', 'attention', 'problem']
    text: str


class Inspection(BaseModel):
    schema_name: str
    length_unit: str
    crs: str | None
    crs_name: str | None
    easting: float | None
    northing: float | None
    height: float | None
    angle_deg: float | None
    latitude: float | None
    longitude: float | None
    farthest_m: float
    corner: tuple[float, float, float]
    products: int
    checks: list[Check]


def solve(request: GeorefRequest) -> tuple[Transform, float | None]:
    """A transformação e, com dois pontos, quanto a distância no projeto difere da do mapa."""
    p = request.first
    if request.mode == 'angle':
        angle, ratio = float(request.angle_deg), None
    else:
        q = request.second
        local, projected = math.hypot(q.x - p.x, q.y - p.y), math.hypot(q.easting - p.easting, q.northing - p.northing)
        if local < 1 or projected < 1:
            raise GeorefError('Os dois pontos estão perto demais. Use pontos a pelo menos 1 m um do outro, de preferência nos cantos do terreno.')
        ratio = projected / local
        # A projeção UTM muda a distância em até 0,1%. Mais que isso é ponto trocado ou unidade errada.
        if abs(ratio - 1) > .002 + .02 / local:
            number = lambda v: f'{v:,.2f}'.replace(',', ' ').replace('.', ',')
            hint = next((f' Parece que o projeto está em {name}.' for factor, name in ((.01, 'centímetros'), (.001, 'milímetros')) if abs(ratio / factor - 1) < .01), '')
            raise GeorefError(f'Os dois pontos ficam a {number(local)} m no projeto e a {number(projected)} m no mapa. Confira os pontos.{hint}')
        angle = math.degrees(math.atan2(q.northing - p.northing, q.easting - p.easting) - math.atan2(q.y - p.y, q.x - p.x))
    angle = (angle + 180) % 360 - 180
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return Transform(easting=p.easting - (p.x * c - p.y * s), northing=p.northing - (p.x * s + p.y * c), angle_deg=angle), ratio


def _model_context(model):
    return next((c for c in model.by_type('IfcGeometricRepresentationContext', include_subtypes=False) if (c.ContextType or 'Model') == 'Model' and c.CoordinateSpaceDimension == 3), None)


def _positions(model, scale: float) -> np.ndarray:
    """Onde cada peça começa, em metros. Não monta geometria: serve para arquivo de qualquer tamanho."""
    import ifcopenshell.util.placement as placement
    found = []
    for product in model.by_type('IfcElement'):
        if product.ObjectPlacement is None or product.Representation is None:
            continue
        matrix = placement.get_local_placement(product.ObjectPlacement)
        point = _first_point(product.Representation)
        found.append((matrix @ [*point, 1.])[:3] * scale)
    return np.array(found) if found else np.zeros((0, 3))


def _first_point(shape) -> tuple[float, float, float]:
    """Um ponto da própria forma: malha gravada em coordenada de mapa não aparece na posição da peça."""
    for representation in shape.Representations or ():
        for item in representation.Items or ():
            for _ in range(12):
                if item.is_a('IfcMappedItem'):
                    item = item.MappingSource.MappedRepresentation.Items[0]
                elif item.is_a('IfcBooleanResult'):
                    item = item.FirstOperand
                elif item.is_a('IfcExtrudedAreaSolid'):
                    location = item.Position.Location.Coordinates if item.Position else (0., 0., 0.)
                    return (*location, 0., 0.)[:3]
                elif item.is_a('IfcManifoldSolidBrep'):
                    item = item.Outer
                elif item.is_a('IfcConnectedFaceSet'):
                    item = item.CfsFaces[0].Bounds[0].Bound
                elif item.is_a('IfcFaceBasedSurfaceModel'):
                    item = item.FbsmFaces[0]
                elif item.is_a('IfcShellBasedSurfaceModel'):
                    item = item.SbsmBoundary[0]
                elif item.is_a('IfcPolyLoop'):
                    return tuple(item.Polygon[0].Coordinates)
                elif item.is_a('IfcTessellatedFaceSet'):
                    return tuple(item.Coordinates.CoordList[0])
                else:
                    return (0., 0., 0.)
    return (0., 0., 0.)


def _metres(unit) -> float:
    if unit.is_a('IfcSIUnit'):
        return {None: 1., 'MILLI': .001, 'CENTI': .01, 'DECI': .1, 'KILO': 1000.}.get(unit.Prefix, 1.)
    return float(unit.ConversionFactor.ValueComponent.wrappedValue) * _metres(unit.ConversionFactor.UnitComponent)


def _comma(value: float, digits: int = 3) -> str:
    return f'{value:.{digits}f}'.replace('.', ',')


def _read(model) -> dict:
    """E, N e altitude em metros, como o arquivo diz."""
    import ifcopenshell.util.element as element_util
    import ifcopenshell.util.unit as units
    project_scale = units.calculate_unit_scale(model)
    empty = dict(crs=None, crs_name=None, easting=None, northing=None, height=None, angle_deg=None, map_unit=False)
    if model.schema == 'IFC2X3':
        project = model.by_type('IfcProject')[0]
        conversion, target = element_util.get_pset(project, 'ePSet_MapConversion'), element_util.get_pset(project, 'ePSet_ProjectedCRS')
        if not conversion or not target:
            return empty
        get = conversion.get
        return dict(crs=target.get('Name'), crs_name=target.get('Description'), easting=float(get('Eastings') or 0) * project_scale, northing=float(get('Northings') or 0) * project_scale,
                    height=float(get('OrthogonalHeight') or 0) * project_scale, angle_deg=math.degrees(math.atan2(float(get('XAxisOrdinate') or 0), float(get('XAxisAbscissa') or 1))), map_unit=True)
    conversion = next(iter(model.by_type('IfcMapConversion')), None)
    if conversion is None:
        return empty
    target = conversion.TargetCRS
    unit = getattr(target, 'MapUnit', None)
    scale = project_scale if unit is None else _metres(unit)
    ordinate, abscissa = conversion.XAxisOrdinate, conversion.XAxisAbscissa
    return dict(crs=target.Name, crs_name=target.Description, easting=conversion.Eastings * scale, northing=conversion.Northings * scale, height=conversion.OrthogonalHeight * scale,
                angle_deg=math.degrees(math.atan2(ordinate or 0, abscissa if abscissa is not None else 1)), map_unit=unit is not None)


def _angle(parts) -> float | None:
    if not parts:
        return None
    degrees = sum(v / f for v, f in zip(parts, (1, 60, 3600, 3_600_000_000)))
    return float(degrees)


def inspect_model(model) -> Inspection:
    import ifcopenshell.util.unit as units
    scale = units.calculate_unit_scale(model)
    data = _read(model)
    unit = {1.: 'metro', .01: 'centímetro', .001: 'milímetro'}.get(round(scale, 6), f'{scale:g} m')
    spots = _positions(model, scale)
    reach = float(np.abs(spots).max()) if len(spots) else 0.
    corner = tuple(float(v) for v in spots.min(axis=0)) if len(spots) else (0., 0., 0.)
    site = next(iter(model.by_type('IfcSite')), None)
    latitude, longitude = (_angle(site.RefLatitude), _angle(site.RefLongitude)) if site else (None, None)
    checks: list[Check] = []
    say = lambda name, status, text: checks.append(Check(name=name, status=status, text=text))
    if model.schema.startswith('IFC4'):
        say('Versão do IFC', 'ok', f'{model.schema}: o Revit e o Navisworks leem a posição no mapa.')
    else:
        say('Versão do IFC', 'attention', f'{model.schema}: abre no Revit e no Navisworks, mas eles não leem a posição no mapa nesta versão. Prefira exportar em IFC4.')
    if data['crs'] is None:
        say('Posição no mapa', 'attention', 'O arquivo não diz onde fica. Ele abre na origem do projeto.')
    elif not data['map_unit']:
        say('Posição no mapa', 'problem' if abs(scale - 1) > 1e-9 else 'attention', f'O sistema {data["crs"]} está sem unidade. O Revit vai ler E e N em {unit}.')
    else:
        say('Posição no mapa', 'ok', f'{data["crs_name"] or data["crs"]}, E {_comma(data["easting"])} m, N {_comma(data["northing"])} m.')
    if reach > FAR_M:
        say('Distância da origem', 'problem', f'Há peças a {reach / 1000:.0f} km da origem. O Revit perde precisão a partir de 16 km e pode recusar o arquivo.')
    elif reach > 1000:
        say('Distância da origem', 'attention', f'Há peças a {_comma(reach / 1000, 1)} km da origem. Abre, mas trazer para perto evita erro de desenho.')
    else:
        say('Distância da origem', 'ok', f'A peça mais longe fica a {reach:.0f} m da origem.')
    say('Latitude e longitude', *(('ok', f'{_comma(latitude, 6)}°, {_comma(longitude, 6)}°.') if latitude is not None and longitude is not None else ('attention', 'Não estão no arquivo. O Revit usa esses valores para o sol e o clima.')))
    products = model.by_type('IfcElement')
    ids = [e.GlobalId for e in model.by_type('IfcRoot')]
    repeated = len(ids) - len(set(ids))
    say('Identificador das peças', *(('problem', f'{repeated} identificador(es) repetido(s). A pendência do BCF pode marcar a peça errada.') if repeated else ('ok', 'Nenhum repetido. As pendências do BCF encontram a peça certa.')))
    empty = sum(1 for e in products if e.Representation is None and not e.is_a('IfcOpeningElement') and not e.IsDecomposedBy)
    if empty:
        say('Peças sem desenho', 'attention', f'{empty} de {len(products)} peças não têm geometria e não aparecem.')
    if not products:
        say('Peças', 'problem', 'O arquivo não tem nenhuma peça.')
    return Inspection(schema_name=model.schema, length_unit=unit, farthest_m=reach, corner=corner, products=len(products), latitude=latitude, longitude=longitude, checks=checks,
                      **{k: v for k, v in data.items() if k != 'map_unit'})


def _compound(value: float) -> tuple[int, int, int, int]:
    """Graus, minutos, segundos e milionésimos. Arredonda antes de dividir, para nunca sobrar 1.000.000."""
    total = round(abs(value) * 3_600_000_000)
    sign = -1 if value < 0 else 1
    return tuple(int(sign * v) for v in (total // 3_600_000_000, total // 60_000_000 % 60, total // 1_000_000 % 60, total % 1_000_000))


def write_georeference(model, crs: str, transform: Transform, height_m: float, vertical_datum: str = '') -> None:
    """Grava a posição no mapa. A geometria não muda."""
    import ifcopenshell.api.georeference as georeference
    import ifcopenshell.api.pset as pset
    import ifcopenshell.util.element as element_util
    import ifcopenshell.util.unit as units
    context = _model_context(model)
    if context is None:
        raise GeorefError('O IFC não tem o contexto 3D do modelo, então não dá para gravar a posição.')
    project_scale = units.calculate_unit_scale(model)
    zone, half = zone_of(crs)
    angle = math.radians(transform.angle_deg)
    latitude, longitude, convergence = to_geographic(crs, transform.easting, transform.northing)
    target = {'Name': crs.upper(), 'Description': crs_name(crs), 'GeodeticDatum': 'SIRGAS 2000', 'MapProjection': 'UTM', 'MapZone': f'{zone}{half}', **({'VerticalDatum': vertical_datum} if vertical_datum else {})}
    if model.schema == 'IFC2X3':
        project = model.by_type('IfcProject')[0]
        length = lambda v: model.create_entity('IfcLengthMeasure', float(v) / project_scale)
        for name, values in (('ePSet_ProjectedCRS', {**target, 'MapUnit': 'METRE'}),
                             ('ePSet_MapConversion', {'Eastings': length(transform.easting), 'Northings': length(transform.northing), 'OrthogonalHeight': length(height_m),
                                                      'XAxisAbscissa': math.cos(angle), 'XAxisOrdinate': math.sin(angle), 'Scale': 1.})):
            old = element_util.get_pset(project, name)
            pset.edit_pset(model, pset=model.by_id(old['id']) if old else pset.add_pset(model, product=project, name=name), properties=values)
    else:
        if model.by_type('IfcCoordinateOperation') or model.by_type('IfcProjectedCRS'):
            georeference.remove_georeferencing(model)
        metre = model.create_entity('IfcSIUnit', None, 'LENGTHUNIT', None, 'METRE')
        projected = model.create_entity('IfcProjectedCRS', **target, MapUnit=metre)
        # O Scale leva da unidade do projeto para o metro do mapa, como manda o IFC4.
        model.create_entity('IfcMapConversion', context, projected, transform.easting, transform.northing, float(height_m), math.cos(angle), math.sin(angle), project_scale)
    north = math.radians(transform.angle_deg - convergence)
    context.TrueNorth = model.create_entity('IfcDirection', (math.sin(north), math.cos(north)))
    for site in model.by_type('IfcSite')[:1]:
        site.RefLatitude, site.RefLongitude = _compound(latitude), _compound(longitude)


def _recenter(model, corner_m, scale: float) -> tuple[float, float]:
    """Traz o modelo desenhado em coordenada de mapa para perto da origem, só mudando a posição de cima."""
    shift = [math.floor(corner_m[0] / 100) * 100, math.floor(corner_m[1] / 100) * 100]
    moved = set()
    for placement in model.by_type('IfcLocalPlacement'):
        if placement.PlacementRelTo is None and placement.RelativePlacement.id() not in moved:
            axis = placement.RelativePlacement
            old = axis.Location.Coordinates
            # Ponto novo: o antigo pode ser usado por outra coisa.
            axis.Location = model.create_entity('IfcCartesianPoint', (old[0] - shift[0] / scale, old[1] - shift[1] / scale, *old[2:]))
            moved.add(axis.id())
    return float(shift[0]), float(shift[1])


def open_model(source: Path):
    import ifcopenshell
    try:
        return ifcopenshell.open(str(source))
    except Exception as error:
        raise GeorefError('Não consegui abrir o arquivo como IFC.') from error


def georeference_copy(source: Path, output: Path, request: GeorefRequest) -> tuple[Inspection, float | None]:
    import ifcopenshell.util.unit as units
    source, output = Path(source), Path(output)
    if output.resolve() == source.resolve():
        raise GeorefError('Escolha outro nome: o arquivo original não é alterado.')
    model = open_model(source)
    before = inspect_model(model)
    if before.crs and not request.replace:
        raise GeorefError(f'O arquivo já tem posição no mapa ({before.crs_name or before.crs}). Marque que quer trocar.')
    transform, ratio = solve(request)
    if before.farthest_m > FAR_M:
        if not request.recenter:
            raise GeorefError(f'O modelo está desenhado a {before.farthest_m / 1000:.0f} km da origem. Marque para trazê-lo para perto, ou o Revit não abre direito.')
        dx, dy = _recenter(model, before.corner, units.calculate_unit_scale(model))
        easting, northing = transform.to_map(dx, dy)
        transform = Transform(easting=easting, northing=northing, angle_deg=transform.angle_deg)
    write_georeference(model, request.crs, transform, request.height_m, request.vertical_datum)
    temporary = output.with_name(f'.{uuid.uuid4().hex}.tmp.ifc')
    try:
        model.write(str(temporary))
        after = inspect_model(open_model(temporary))
        if after.products != before.products or after.crs != request.crs.upper() or abs(after.easting - transform.easting) > 1e-3 or abs(after.northing - transform.northing) > 1e-3:
            raise GeorefError('A cópia não conferiu com o original e foi descartada.')
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return after, ratio
