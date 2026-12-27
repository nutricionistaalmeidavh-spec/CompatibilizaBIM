"""Documento simples de memória. O conteúdo entra no Typst como dado, nunca como código."""
from __future__ import annotations

import json
import tempfile
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .build import build_identity

CONFORMITY_NOTICE = ('Este documento mostra uma conta e os dados que entraram nela. Ele não declara conformidade com norma. '
                     'O responsável técnico confere as entradas, as hipóteses e o resultado antes de usar.')
TEMPLATE = Path(__file__).with_name('memory.typ')


class _Model(BaseModel):
    model_config = ConfigDict(extra='forbid')


class MemoryTable(_Model):
    title: str
    columns: list[str] = Field(min_length=1)
    rows: list[list[str]] = Field(default_factory=list)
    # Peso da largura de cada coluna; sem isso todas ficam com o tamanho do texto.
    widths: list[float] | None = None


class MemorySection(_Model):
    title: str
    paragraphs: list[str] = Field(default_factory=list)
    items: list[str] = Field(default_factory=list)
    tables: list[MemoryTable] = Field(default_factory=list)
    svg: str | None = None


class MemoryDocument(_Model):
    title: str
    subtitle: str = ''
    facts: list[tuple[str, str]] = Field(default_factory=list)
    sections: list[MemorySection] = Field(default_factory=list)


def number(value: float | None, digits: int = 2) -> str:
    if value is None:
        return 'não informado'
    return f'{round(value, digits) + 0.:.{digits}f}'.replace('.', ',')


def render_pdf(document: MemoryDocument, output: str | Path, *, when: datetime | None = None) -> Path:
    import typst
    output = Path(output)
    identity = build_identity()
    commit = identity['commit'] or 'não identificado'
    if identity['modified']:
        commit += ' (com alterações ainda não gravadas)'
    data = document.model_dump()
    with tempfile.TemporaryDirectory(prefix='cbim-memoria-') as folder:
        root = Path(folder)
        for index, section in enumerate(data['sections']):
            svg = section.pop('svg')
            section['image'] = f'imagem-{index}.svg' if svg else None
            if svg:
                (root / section['image']).write_text(svg, encoding='utf-8')
        when = when or datetime.now().astimezone()
        data |= {'notice': CONFORMITY_NOTICE, 'commit': commit, 'version': identity['version'], 'when': when.strftime('%d/%m/%Y às %H:%M')}
        (root / 'dados.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        (root / 'memoria.typ').write_bytes(TEMPLATE.read_bytes())
        # Só as fontes que vêm no Typst: o PDF sai igual em qualquer computador.
        pdf = typst.compile(str(root / 'memoria.typ'), root=str(root), ignore_system_fonts=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name('.' + output.name + '.tmp')
    temporary.write_bytes(pdf)
    temporary.replace(output)
    return output
