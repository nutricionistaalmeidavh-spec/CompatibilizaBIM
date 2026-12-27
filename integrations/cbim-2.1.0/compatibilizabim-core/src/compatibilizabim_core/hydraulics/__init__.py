"""Cálculo de água e de esgoto sobre a rede reconhecida no desenho.

Os resultados trazem hipóteses, fórmulas e origem de cada dado. Nenhum deles declara conformidade com norma.
"""
from .network import HydraulicInputError, PipeNetwork, build_network
from .sewer import SewerRequest, calculate_sewer
from .water import WaterRequest, calculate_water

__all__ = ['HydraulicInputError', 'PipeNetwork', 'SewerRequest', 'WaterRequest', 'build_network', 'calculate_sewer', 'calculate_water']
