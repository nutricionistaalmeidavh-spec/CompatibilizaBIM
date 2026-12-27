"""Texto de CAD como a pessoa o vê no desenho.

O AutoCAD guarda símbolos como códigos (``%%C`` é Ø) e o MTEXT traz formatação no
meio do conteúdo. A leitura de bitola, altura e escala depende do texto já limpo.
"""
from __future__ import annotations

import re

from ezdxf.tools.text import fast_plain_mtext, plain_text

_UNICODE = re.compile(r'\\U\+([0-9A-Fa-f]{4})')
_CHAR_CODE = re.compile(r'%%(\d{3})')
_MTEXT_CODE = re.compile(r'\\P|\{\\|\\[ACHQTWfFp][^;\\{}]*;|\\[LOKlok]|\\S[^;]*;')
_DIAMETER_SIGNS = str.maketrans({'ø': 'Ø', '∅': 'Ø', '⌀': 'Ø'})


def decode_cad_text(raw: str | None, *, mtext: bool | None = None) -> str:
    """Remove códigos do CAD. Aplicar de novo num texto já limpo não o altera."""
    text = raw or ''
    if not text:
        return ''
    text = _UNICODE.sub(lambda m: chr(int(m.group(1), 16)), text)
    text = _CHAR_CODE.sub(lambda m: chr(int(m.group(1))) if 32 <= int(m.group(1)) <= 255 else m.group(0), text)
    if mtext or (mtext is None and _MTEXT_CODE.search(text)):
        text = fast_plain_mtext(text)
    # plain_text junta as linhas; aqui a quebra separa uma informação da outra.
    return '\n'.join(plain_text(line) for line in text.splitlines()).translate(_DIAMETER_SIGNS)
