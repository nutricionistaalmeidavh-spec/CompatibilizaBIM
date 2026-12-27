"""O que o leitor de DXF trouxe e o que ele deixou para trás, por tipo de entidade."""
from __future__ import annotations

from collections import Counter

from .model import CadDocument


def dxf_coverage(drawing, document: CadDocument) -> dict:
    """Contagem honesta: só é convertida a entidade que gerou algo no documento canônico."""
    produced = {row.id.split(':')[0] for rows in (document.entities, document.dimensions, document.leaders) for row in rows}
    raw, missing = Counter(), Counter()
    for entity in drawing.modelspace():
        kind = entity.dxftype()
        raw[kind] += 1
        if entity.dxf.handle not in produced:
            missing[kind] += 1
    # Bloco citado sem definição, ou definido em outro arquivo (XREF), não pode sumir sem aviso.
    external = {str(block.name) for block in drawing.blocks if block.block_record.is_block_layout and block.block.dxf.get('flags', 0) & 4}
    undefined = {e.block_name for e in document.entities if e.kind == 'insert' and e.block_name not in document.blocks}
    return {
        'total_entities': sum(raw.values()), 'converted_entities': sum(raw.values()) - sum(missing.values()),
        'unsupported_entities': sum(missing.values()), 'unsupported_types': dict(missing),
        'blocks': len(document.blocks), 'by_source_type': dict(raw),
        'by_canonical_kind': dict(Counter(e.kind for e in document.entities)),
        'missing_blocks': sorted(external | undefined),
    }


def coverage_notes(coverage: dict) -> list[str]:
    notes = [f'Bloco/XREF externo não resolvido: {name}; vincule e importe a fonte separadamente' for name in coverage['missing_blocks']]
    if coverage['unsupported_types']:
        notes.append('Entidades DXF não convertidas: ' + ', '.join(
            f'{kind} ({count})' for kind, count in sorted(coverage['unsupported_types'].items())))
    return notes
