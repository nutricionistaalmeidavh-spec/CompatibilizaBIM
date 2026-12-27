"""O que a pessoa confirmou na tela sobre um desenho: o papel de cada camada e os pavimentos.

Serve no lugar de regra no código: cada escritório nomeia camadas de um jeito, e a confirmação
de um desenho vira o perfil que sugere as camadas do próximo.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Literal

from cbim_sdk import CBIMProject
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..cad.model import CadDocument
from ..levels import LevelDefinition
from ..profiles import CadProfile, CadProfileEngine, CadRule

LayerUse = Literal['cold_water', 'hot_water', 'sanitary', 'rainwater', 'fire_protection', 'wall', 'column', 'beam',
                   'slab', 'door', 'window', 'stair', 'annotation', 'ignore']
MEP_USES = {'cold_water', 'hot_water', 'sanitary', 'rainwater', 'fire_protection'}


class SetupModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SetupArea(SetupModel):
    """Um pavimento. Área e ponto comum usam as unidades do desenho, como o CAD mostra."""
    name: str = Field(min_length=1, max_length=80)
    elevation_m: float
    height_m: float = Field(gt=0, le=100)
    area: tuple[float, float, float, float] | None = None
    common_point: tuple[float, float] | None = None

    @model_validator(mode='after')
    def _area_has_size(self):
        if self.area and not (self.area[0] < self.area[2] and self.area[1] < self.area[3]):
            raise ValueError(f'A área de {self.name} está vazia')
        return self


class DrawingSetup(SetupModel):
    confirmed_by: str = Field(min_length=1, max_length=120)
    office: str | None = Field(default=None, max_length=80)
    layers: dict[str, LayerUse] = Field(default_factory=dict)
    storeys: list[SetupArea] = Field(default_factory=list)
    # Material por sistema ou por tipo de elemento. O que está escrito no desenho vale mais.
    materials: dict[LayerUse, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def _storeys_are_distinct(self):
        names = [s.name.strip().casefold() for s in self.storeys]
        if len(set(names)) != len(names):
            raise ValueError('Dois pavimentos têm o mesmo nome')
        if len({s.elevation_m for s in self.storeys}) != len(self.storeys):
            raise ValueError('Dois pavimentos têm a mesma cota')
        if len(self.storeys) > 1 and any(s.area is None for s in self.storeys):
            raise ValueError('Com mais de um pavimento, cada um precisa da sua área no desenho')
        areas = [s.area for s in self.storeys if s.area]
        for i, a in enumerate(areas):
            if any(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3] for b in areas[i + 1:]):
                raise ValueError('As áreas de dois pavimentos se sobrepõem')
        return self

    @classmethod
    def load(cls, path: str | Path) -> 'DrawingSetup':
        return cls.model_validate_json(Path(path).read_text(encoding='utf-8-sig'))

    def levels(self, scale_to_m: float) -> list[LevelDefinition] | None:
        def metres(values):
            return tuple(v * scale_to_m for v in values) if values else None
        return [LevelDefinition(s.name, s.elevation_m, s.height_m, area=metres(s.area), origin=metres(s.common_point))
                for s in self.storeys] or None

    def warnings(self) -> list[str]:
        missing = [s.name for s in self.storeys if s.common_point is None] if len(self.storeys) > 1 else []
        return [f'Sem ponto comum em {", ".join(missing)}: esses pavimentos ficaram lado a lado, como no desenho'] if missing else []


def apply_materials(project: CBIMProject, setup: DrawingSetup) -> CBIMProject:
    chosen = {use: name.strip()[:120] for use, name in setup.materials.items() if name.strip()}
    if not chosen:
        return project
    result = project.model_copy(deep=True)
    systems = {s.id: s.classification for s in result.systems}
    for element in result.elements:
        name = chosen.get(systems.get(getattr(element, 'system_id', None)) if element.type in {'pipe', 'fitting'} else element.type)
        if name:
            element.properties = {**element.properties, 'confirmed_material': name, 'confirmed_material_by': setup.confirmed_by}
    return result


def _rule(layer: str, use: LayerUse) -> CadRule:
    values = {'target': 'mep', 'system': use} if use in MEP_USES else {'target': use}
    return CadRule(id=f'camada:{layer}', layer=layer, match='exact', priority=1000, **values)


def office_profile(setup: DrawingSetup, *, base: CadProfile | None = None) -> CadProfile:
    """Perfil do escritório: o que já estava salvo mais o que foi confirmado agora."""
    rules = {r.id: r for r in (base.rules if base else [])}
    rules.update({f'camada:{layer}': _rule(layer, use) for layer, use in sorted(setup.layers.items())})
    name = setup.office or (base.name if base else 'Desenho')
    return CadProfile(name=name, organization=name, rules=list(rules.values()))


def save_office_profile(folder: str | Path, setup: DrawingSetup) -> Path | None:
    """Guarda o que foi confirmado para sugerir no próximo desenho do mesmo escritório."""
    if not setup.office or not setup.layers:
        return None
    plain = unicodedata.normalize('NFKD', setup.office).encode('ascii', 'ignore').decode().lower()
    path = Path(folder) / f"{re.sub(r'[^a-z0-9]+', '-', plain).strip('-') or 'padrao'}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        base = CadProfile.load(path)
    except (ValueError, OSError):
        base = None
    temporary = path.with_suffix('.tmp')
    office_profile(setup, base=base).save(temporary)
    temporary.replace(path)
    return path


def load_office_profiles(folder: str | Path | None) -> list[CadProfile]:
    if not folder or not Path(folder).is_dir():
        return []
    profiles = []
    for path in sorted(Path(folder).glob('*.json')):
        try:
            profiles.append(CadProfile.load(path))
        except (ValueError, OSError):
            continue  # Um perfil estragado não impede a conversão; ele só deixa de sugerir.
    return profiles


def _inside(entity, areas) -> bool:
    if entity.kind == 'line':
        points = (entity.start, entity.end)
    elif entity.kind in {'polyline', 'spline'}:
        points = entity.points
    else:
        points = (entity.position,) if entity.kind in {'insert', 'text'} else (entity.center,)
    return any(a[0] <= p.x <= a[2] and a[1] <= p.y <= a[3] for p in points for a in areas)


def apply_setup(document: CadDocument, setup: DrawingSetup) -> CadDocument:
    """Tira o que a pessoa mandou ignorar e marca o papel das outras camadas."""
    scale = float(document.metadata.get('scale_to_m') or 1)
    areas = [tuple(v * scale for v in s.area) for s in setup.storeys if s.area]
    dropped = {layer for layer, use in setup.layers.items() if use == 'ignore'}
    kept = [e for e in document.entities if e.layer not in dropped]
    inside = [e for e in kept if _inside(e, areas)] if areas else kept
    metadata = {**document.metadata, 'setup_confirmed_by': setup.confirmed_by,
                'setup_ignored_entities': len(document.entities) - len(kept), 'setup_outside_storeys': len(kept) - len(inside)}
    result = document.model_copy(update={'entities': inside, 'metadata': metadata})
    rules = [_rule(layer, use) for layer, use in setup.layers.items() if use != 'ignore']
    if not rules:
        return result
    return CadProfileEngine().apply(result, CadProfile(name=setup.office or 'Confirmado na tela', rules=rules))
