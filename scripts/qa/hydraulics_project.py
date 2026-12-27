"""Projeto pequeno para o teste de tela do cálculo: sai de um DXF e passa pelo mesmo caminho do programa."""
import sys
from pathlib import Path

import ezdxf

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.commercial.workspace import WorkspaceStore
from compatibilizabim_core.pipeline import CADToCBIMPipeline
from compatibilizabim_core.product import ProjectConfiguration, build_import_plan

job = Path(sys.argv[1])
job.mkdir(parents=True)
doc = ezdxf.new('R2018')
doc.units = 6
space = doc.modelspace()
for a, b, layer, text in (
        ((0, 0), (6, 0), 'H-AF-TB', '%%C32'), ((6, 0), (10, 0), 'H-AF-TB', '%%C25'), ((6, 0), (6, 4), 'H-AF-TB', None),
        ((0, -6), (8, -6), 'H-ES-TB', '%%C100 i=1%'), ((8, -6), (16, -6), 'H-ES-TB', '%%C100')):
    space.add_line(a, b, dxfattribs={'layer': layer})
    if text:
        space.add_text(text, height=.1, dxfattribs={'layer': 'TEXTO', 'insert': ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + .05)})
doc.saveas(job / 'casa.dxf')
_, _, project = CADToCBIMPipeline().run(DXFImporter().read(job / 'casa.dxf'), include_fire=False)
store = WorkspaceStore.create(job / 'studio-workspace', project, build_import_plan(['casa.dxf'], ProjectConfiguration(project_name='Casa QA')))
print(store.root)
