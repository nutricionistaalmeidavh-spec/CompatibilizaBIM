"""Projeto pequeno com todos os tipos que viram IFC, usado para comparar gravações."""
from datetime import datetime, timezone

from cbim_sdk import CBIMProject
from cbim_sdk.models import (
    Beam, Building, Column, Door, Equipment, Fitting, Furniture, Opening, Pipe, Point3D as P,
    SanitaryTerminal, Site, Slab, Space, Stair, Storey, System, Wall, Window,
)


def sample_project() -> CBIMProject:
    level = {'storey_id': 's1'}
    return CBIMProject(
        id='proj', name='Edifício d\'água', created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        sites=[Site(id='site', name='Terreno')], buildings=[Building(id='bldg', name='Prédio')],
        storeys=[Storey(id='s0', name='Térreo', elevation=0, height=3), Storey(id='s1', name='1º Pavimento', elevation=3, height=3)],
        systems=[System(id='af', name='Água fria', discipline='plumbing', classification='cold_water')],
        elements=[
            Wall(id='wall', name='Parede \\ 1', start=P(x=1, y=1, z=3), end=P(x=4, y=5, z=3), thickness=.15, height=2.8, **level),
            Column(id='column', center=P(x=0, y=0, z=3), width=.2, depth=.5, height=3, rotation_deg=30, **level),
            Beam(id='beam', start=P(x=0, y=0, z=5.5), end=P(x=0, y=4, z=5.5), width=.14, height=.4, **level),
            Slab(id='slab', boundary=[P(x=0, y=0, z=3), P(x=0, y=4, z=3), P(x=5, y=4, z=3), P(x=5, y=0, z=3)], thickness=.12, **level),
            Door(id='door', position=P(x=1.6, y=1.8, z=3), width=.8, height=2.1, host_id='wall', **level),
            Window(id='window', position=P(x=2.8, y=3.4, z=4), width=1.2, height=1, host_id='wall', **level),
            Stair(id='stair', boundary=[P(x=6, y=0, z=3), P(x=7, y=1, z=3), P(x=5, y=3, z=3), P(x=4, y=2, z=3)],
                  width=1.4, riser_count=16, tread_depth=.28, height=3, direction_deg=135, **level),
            Pipe(id='pipe', path=[P(x=-900, y=-200, z=4), P(x=-898, y=-200, z=4), P(x=-898, y=-198, z=4.02), P(x=-898, y=-198, z=5)],
                 diameter=.05, system_id='af', slope=.01, properties={'service': 'cold_water', 'review': None}, **level),
            Fitting(id='fitting', position=P(x=-898, y=-200, z=4), fitting_type='elbow', nominal_diameter=.05, system_id='af',
                    properties={'connected_pipe_ids': 'pipe'}, **level),
            Equipment(id='valve', position=P(x=1, y=0, z=4), equipment_type='REGISTRO_GAVETA', system_id='af', **level),
            Equipment(id='pump', position=P(x=1, y=3, z=4), equipment_type='BOMBA', system_id='af', **level),
            SanitaryTerminal(id='toilet', position=P(x=3, y=1, z=3), terminal_type='toilet', width=.4, depth=.7, height=.4, system_id='af', **level),
            Furniture(id='counter', position=P(x=4, y=1, z=3), furniture_type='counter', width=2, depth=.6, rotation_deg=45, **level),
            Space(id='space', boundary=[P(x=0, y=0), P(x=1, y=0), P(x=1, y=1)], height=3, **level),
            Opening(id='opening', position=P(x=1, y=1), width=.1, height=.1, **level),
        ])
