"""Leva o structuralcodes inteiro, menos o MeshPy, que não pode entrar no programa.

O collect_submodules importa os pacotes, e aqui isso falharia sem o MeshPy: a lista sai dos arquivos.
"""
import importlib.util
from pathlib import Path

root = Path(importlib.util.find_spec('structuralcodes').origin).parent
hiddenimports = sorted('.'.join(('structuralcodes', *f.relative_to(root).with_suffix('').parts)).removesuffix('.__init__') for f in root.rglob('*.py'))
excludedimports = ['meshpy']
