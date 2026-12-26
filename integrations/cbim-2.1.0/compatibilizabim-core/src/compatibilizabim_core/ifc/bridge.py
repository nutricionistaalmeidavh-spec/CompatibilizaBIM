from __future__ import annotations

import base64
import re
from pathlib import Path

from cbim_sdk import CBIMProject

from .ifcopenshell_backend import IfcOpenShellBridge, require_available

_PAYLOAD_RE = re.compile(r'/\*CBIM_PAYLOAD_BASE64:([A-Za-z0-9+/=]+)\*/')


def check_backend(name: str) -> str:
    """Só o IfcOpenShell grava IFC. Os nomes antigos falham com explicação, sem troca silenciosa."""
    if name != 'ifcopenshell':
        raise ValueError(f"O gravador de IFC '{name}' foi desativado; o único gravador é o 'ifcopenshell'")
    return name


class IFCBridge:
    """Grava IFC4 com o IfcOpenShell e reabre IFCs gravados pelo CBIM, inclusive os antigos."""

    def __init__(self, backend: str = 'ifcopenshell'):
        self.backend = check_backend(backend)

    @staticmethod
    def require_available() -> None:
        """Lança IfcOpenShellUnavailable se não for possível gravar IFC neste ambiente."""
        require_available()

    def export(self, project: CBIMProject, path: str | Path) -> Path:
        return IfcOpenShellBridge().export(project, path)

    def import_file(self, path: str | Path) -> CBIMProject:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
        m = _PAYLOAD_RE.search(text)
        if not m:
            raise ValueError('O IFC não contém os dados CBIM que reabrem o projeto; ele não foi gravado pelo CompatibilizaBIM ou foi salvo de novo por outro programa')
        return CBIMProject.model_validate_json(base64.b64decode(m.group(1)).decode())

    @staticmethod
    def validate_with_ifcopenshell(path: str | Path, *, express_rules: bool = False):
        return IfcOpenShellBridge.validate(path, express_rules=express_rules)

    @staticmethod
    def sanity_check(path: str | Path) -> dict[str, int | bool]:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
        return {
            'has_step_header': text.startswith('ISO-10303-21;'),
            'has_ifc4_schema': "FILE_SCHEMA(('IFC4'))" in text,
            'has_end_marker': text.rstrip().endswith('END-ISO-10303-21;'),
            'entity_count': len(re.findall(r'^#\d+=IFC', text, re.MULTILINE)),
        }
