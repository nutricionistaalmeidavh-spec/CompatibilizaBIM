"""Memória de cálculo em PDF, com as entradas, as fórmulas, as hipóteses e a versão do programa que calculou."""
from .build import build_identity
from .document import CONFORMITY_NOTICE, MemoryDocument, MemorySection, MemoryTable, render_pdf

__all__ = ['CONFORMITY_NOTICE', 'MemoryDocument', 'MemorySection', 'MemoryTable', 'build_identity', 'render_pdf']
