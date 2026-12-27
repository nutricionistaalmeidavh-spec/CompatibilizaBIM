"""Contorno em planta de um bloco inserido, sem contar os textos."""
from __future__ import annotations

from ..cad.model import CadDocument, CadInsert, CadPoint, CadText
from .blocks import _transform_point
from .convert import entity_geometry


class BlockFootprints:
    """Caixa envolvente de cada bloco, calculada uma vez por definição."""

    def __init__(self, document: CadDocument):
        self.blocks = document.blocks
        self.cache: dict[str, tuple[float, float, float, float] | None] = {}

    def _local(self, name: str, stack: tuple[str, ...] = ()):
        if name in self.cache:
            return self.cache[name]
        block = self.blocks.get(name)
        if block is None or name in stack:
            return None
        boxes = []
        for entity in block.entities:
            if isinstance(entity, CadText):
                continue
            if isinstance(entity, CadInsert):
                box = self._corners(entity, (*stack, name))
            else:
                geometry = entity_geometry(entity)
                box = geometry.bounds if geometry is not None and not geometry.is_empty else None
            if box:
                boxes.append(box)
        result = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else None
        self.cache[name] = result
        return result

    def _corners(self, insert: CadInsert, stack: tuple[str, ...] = ()):
        local, block = self._local(insert.block_name, stack), self.blocks.get(insert.block_name)
        if local is None or block is None:
            return None
        points = [_transform_point(CadPoint(x=x, y=y), insert, block.base_point) for x in (local[0], local[2]) for y in (local[1], local[3])]
        return min(p.x for p in points), min(p.y for p in points), max(p.x for p in points), max(p.y for p in points)

    def of(self, insert: CadInsert) -> tuple[float, float, float, float] | None:
        """(x mín., y mín., x máx., y máx.) no desenho, ou None quando o bloco não tem traço."""
        return self._corners(insert)
