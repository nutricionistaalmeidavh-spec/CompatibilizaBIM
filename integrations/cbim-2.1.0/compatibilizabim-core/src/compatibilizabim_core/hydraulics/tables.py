"""Valores de partida do cálculo. Todos podem ser trocados na tela, e a memória mostra o valor usado.

As tabelas de norma foram transcritas para dar um ponto de partida: quem calcula confere com a edição que usa.
"""
from __future__ import annotations

WATER_FIXTURES = {
    # código: (nome, peso relativo, vazão em L/s, pressão mínima sugerida em mca)
    'lavatory': ('Lavatório', .3, .15, 1.0),
    'toilet_tank': ('Bacia com caixa de descarga', .3, .15, 1.0),
    'toilet_valve': ('Bacia com válvula de descarga', 32, 1.70, 1.5),
    'shower': ('Chuveiro ou ducha', .4, .20, 1.0),
    'shower_electric': ('Chuveiro elétrico', .1, .10, 1.0),
    'kitchen_sink': ('Pia de cozinha', .7, .25, 1.0),
    'laundry_tank': ('Tanque', .7, .25, 1.0),
    'washing_machine': ('Máquina de lavar', 1.0, .30, 1.0),
    'garden_tap': ('Torneira de jardim', .4, .20, 1.0),
    'bidet': ('Bidê', .1, .10, 1.0),
}
WATER_FIXTURES_SOURCE = 'Pesos e vazões da NBR 5626:1998, tabela A.1. A edição de 2020 deixou o método a cargo do projetista. Confira com a sua edição.'

SEWER_FIXTURES = {
    # código: (nome, unidades de Hunter, diâmetro nominal mínimo do ramal de descarga)
    'toilet': ('Bacia sanitária', 6, 100),
    'lavatory': ('Lavatório de residência', 1, 40),
    'lavatory_public': ('Lavatório de uso geral', 2, 40),
    'shower': ('Chuveiro de residência', 2, 40),
    'shower_public': ('Chuveiro coletivo', 4, 40),
    'bathtub': ('Banheira', 2, 40),
    'bidet': ('Bidê', 1, 40),
    'kitchen_sink': ('Pia de cozinha', 3, 50),
    'laundry_tank': ('Tanque', 3, 40),
    'washing_machine': ('Máquina de lavar roupas', 3, 50),
    'dishwasher': ('Máquina de lavar louças', 2, 50),
    'urinal_valve': ('Mictório com válvula', 6, 75),
    'urinal_tank': ('Mictório com caixa', 5, 50),
    'floor_drain': ('Ralo sem aparelho', 0, 40),
}
SEWER_FIXTURES_SOURCE = 'Unidades de Hunter da NBR 8160:1999, tabela 3. Confira com a sua edição.'

# Soma máxima de unidades por diâmetro nominal.
BRANCH_LIMITS = {40: 3, 50: 6, 75: 20, 100: 160}
BRANCH_LIMITS_SOURCE = 'Ramal de esgoto: NBR 8160:1999, tabela 5'
STACK_LIMITS_LOW = {40: 4, 50: 10, 75: 30, 100: 240, 150: 960, 200: 2200, 250: 3800, 300: 6000}
STACK_LIMITS_HIGH = {40: 8, 50: 24, 75: 70, 100: 500, 150: 1900, 200: 3600, 250: 5600, 300: 8400}
STACK_LIMITS_SOURCE = 'Tubo de queda: NBR 8160:1999, tabela 6'
COLLECTOR_LIMITS = {
    100: {1: 180, 2: 216, 4: 250}, 150: {1: 700, 2: 840, 4: 1000}, 200: {.5: 1400, 1: 1600, 2: 1920, 4: 2300},
    250: {.5: 2500, 1: 2900, 2: 3500, 4: 4200}, 300: {.5: 3900, 1: 4600, 2: 5600, 4: 6700}, 400: {.5: 7000, 1: 8300, 2: 10000, 4: 12000},
}
COLLECTOR_LIMITS_SOURCE = 'Subcoletor e coletor: NBR 8160:1999, tabela 7'

# Rugosidade absoluta em mm e coeficiente C de Hazen-Williams.
MATERIALS = {
    'PVC': (.01, 150), 'CPVC': (.01, 150), 'PPR': (.01, 150), 'PEX': (.01, 150), 'PEAD': (.01, 150), 'COBRE': (.0015, 140),
    'ACO': (.15, 120), 'FERRO': (.25, 110),
}
MATERIALS_SOURCE = 'Rugosidades e coeficientes usuais de manuais de hidráulica. Use o do fabricante quando tiver.'
# Diâmetro interno do PVC soldável, em mm.
INTERNAL_DIAMETERS = {20: 17.0, 25: 21.6, 32: 27.8, 40: 35.2, 50: 44.0, 60: 53.4, 75: 66.6, 85: 75.6, 110: 97.8}
INTERNAL_DIAMETERS_SOURCE = 'Diâmetros internos usuais do PVC soldável (NBR 5648)'

LOSS_COEFFICIENTS = {
    'elbow_90': ('Joelho 90°', .9), 'elbow_45': ('Joelho 45°', .4), 'tee_run': ('Tê, passagem direta', .6), 'tee_branch': ('Tê, saída lateral', 1.8),
    'reducer': ('Redução', .15), 'coupling': ('Luva', 0.), 'valve_gate': ('Registro de gaveta aberto', .2), 'valve_globe': ('Registro de pressão aberto', 10.),
}
LOSS_COEFFICIENTS_SOURCE = 'Coeficientes K usuais (Azevedo Netto, Manual de Hidráulica)'
