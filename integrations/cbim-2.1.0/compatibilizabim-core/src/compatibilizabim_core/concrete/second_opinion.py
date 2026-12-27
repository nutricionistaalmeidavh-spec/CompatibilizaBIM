"""Refaz a armadura de uma seção com o structuralcodes, da fib, para comparar com a calculadora.

O structuralcodes segue o Eurocode 2 e integra o diagrama parábola-retângulo do concreto. A calculadora
usa o bloco retangular da NBR 6118. Os coeficientes são os mesmos, então a diferença mostra só a conta.

O pacote pede o MeshPy, que embute o Triangle (proíbe uso comercial sem acordo) e o TetGen (AGPL).
Ele só serve ao integrador por fibras, que não é usado aqui: por isso o structuralcodes entra sem as
dependências, e um módulo vazio ocupa o lugar do MeshPy.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import types
import warnings
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

GAMMA_C, GAMMA_S, ALPHA_CC = 1.4, 1.15, .85
MAX_STEEL = .08          # parte da seção
AGREE, WATCH = 2., 5.    # diferença, em %


class SectionCase(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(max_length=60)
    label: str = Field('', max_length=160)
    kind: Literal['flexure', 'axial']
    width_cm: float = Field(gt=0, le=1000)
    height_cm: float = Field(gt=0, le=1000)
    depth_cm: float | None = Field(None, gt=0, le=1000)          # altura útil
    web_cm: float | None = Field(None, gt=0, le=1000)            # nervura da seção T
    flange_cm: float | None = Field(None, gt=0, le=1000)
    fck: float = Field(ge=12, le=90)
    fyk: float = Field(ge=250, le=700)
    action: float = Field(ge=0, le=1e6)                          # kN·m ou kN, já majorado
    steel_cm2: float | None = Field(None, ge=0, le=1e5)          # o que a calculadora achou

    @model_validator(mode='after')
    def _shape(self):
        if self.kind == 'flexure' and (self.depth_cm is None or self.depth_cm >= self.height_cm):
            raise ValueError('a altura útil precisa ser menor que a altura')
        if (self.web_cm is None) != (self.flange_cm is None) or self.flange_cm and self.flange_cm >= self.height_cm:
            raise ValueError('seção T incompleta')
        return self


class SectionAnswer(BaseModel):
    id: str
    label: str
    kind: str
    calculator_cm2: float | None
    second_cm2: float | None
    difference_percent: float | None
    status: Literal['agree', 'watch', 'differ', 'both_refuse']
    text: str


def _library():
    """Importa o structuralcodes sem MeshPy. Se alguém chamar a malha de fibras, a conta para."""
    if 'meshpy' not in sys.modules:
        def refused(*_args, **_kwargs):
            raise RuntimeError('o integrador por fibras não faz parte deste programa')
        empty, triangle = types.ModuleType('meshpy'), types.ModuleType('meshpy.triangle')
        triangle.MeshInfo = triangle.build = refused
        empty.triangle = triangle
        sys.modules['meshpy'], sys.modules['meshpy.triangle'] = empty, triangle
    from structuralcodes import geometry, sections, set_design_code
    from structuralcodes.materials.concrete import create_concrete
    from structuralcodes.materials.reinforcement import create_reinforcement
    set_design_code('ec2_2004')
    return geometry, sections, create_concrete, create_reinforcement


def _outline(case: SectionCase):
    from shapely.geometry import box
    b, h = case.width_cm * 10, case.height_cm * 10
    if case.web_cm is None:
        return box(-b / 2, -h / 2, b / 2, h / 2)
    web, flange = case.web_cm * 10, case.flange_cm * 10
    return box(-b / 2, h / 2 - flange, b / 2, h / 2).union(box(-web / 2, -h / 2, web / 2, h / 2))


def _resistance(case: SectionCase, steel_cm2: float) -> float:
    """Momento (kN·m) ou normal (kN) que a seção aguenta com essa armadura."""
    geometry, sections, create_concrete, create_reinforcement = _library()
    concrete = create_concrete(fck=case.fck, gamma_c=GAMMA_C, alpha_cc=ALPHA_CC)
    steel = create_reinforcement(fyk=case.fyk, Es=200000, ftk=case.fyk, epsuk=.05, gamma_s=GAMMA_S)
    shape = geometry.SurfaceGeometry(_outline(case), concrete)
    side = (case.web_cm or case.width_cm) * 10 / 4
    if case.kind == 'flexure':
        spots = [(x, case.height_cm * 5 - case.depth_cm * 10) for x in (-side, side)]
    else:
        spots = [(x, y) for x in (-side, side) for y in (-case.height_cm * 2.5, case.height_cm * 2.5)]
    if steel_cm2 > 0:
        diameter = math.sqrt(4 * steel_cm2 * 100 / len(spots) / math.pi)
        for spot in spots:
            shape = geometry.add_reinforcement(shape, spot, diameter, steel)
    calculator = sections.GenericSection(shape).section_calculator
    if case.kind == 'flexure':
        return abs(calculator.calculate_bending_strength().m_y) / 1e6
    # Encurtamento igual em toda a seção, no limite do concreto; o concreto que a barra ocupa sai da conta.
    limit = (2 if case.fck <= 50 else 2 + .085 * (case.fck - 50) ** .53) / 1000
    force = calculator.integrate_strain_profile([-limit, 0, 0]).n
    return abs(float(force)) / 1e3 - steel_cm2 * case.fck / GAMMA_C * ALPHA_CC / 10


def required_steel(case: SectionCase) -> float | None:
    """Menor armadura que resiste, ou nada se nem 8% da seção bastar."""
    from scipy.optimize import brentq
    if case.kind == 'axial' and _resistance(case, 0) >= case.action:
        return 0.
    if case.action == 0:
        return 0.
    area = _outline(case).area / 100
    low, high = 1e-4 * area, MAX_STEEL * area
    gap = lambda steel: _resistance(case, steel) - case.action
    if gap(low) >= 0:
        # Momento muito pequeno: abaixo disso a armadura mínima manda de qualquer jeito.
        return low * case.action / _resistance(case, low)
    # Com muito aço a seção rompe pelo concreto e o ganho some: procura o primeiro ponto que resiste.
    step, previous = low, low
    while step < high:
        step = min(step * 1.6, high)
        if gap(step) >= 0:
            return float(brentq(gap, previous, step, xtol=1e-3 * step, rtol=1e-5))
        previous = step
    return None


def compare(case: SectionCase) -> SectionAnswer:
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        second = required_steel(case)
    own = case.steel_cm2
    base = dict(id=case.id, label=case.label, kind=case.kind, calculator_cm2=own, second_cm2=second)
    number = lambda v: f'{v:.2f}'.replace('.', ',')
    if own is None or second is None:
        if own is None and second is None:
            return SectionAnswer(**base, difference_percent=None, status='both_refuse', text='As duas contas pedem uma seção maior.')
        text = ('A calculadora recusou a seção, e a segunda conta resolveu com ' + number(second) + ' cm², já com o aço perto de não escoar.' if own is None
                else 'A segunda conta não fecha nem com 8% de aço. Não use a armadura da calculadora.')
        return SectionAnswer(**base, difference_percent=None, status='watch' if own is None else 'differ', text=text)
    if max(own, second) < 1e-6:
        return SectionAnswer(**base, difference_percent=0, status='agree', text='As duas contas dizem que o concreto resiste sozinho.')
    difference = (second - own) / max(own, 1e-9) * 100 if own > 1e-9 else 100.
    size = abs(difference)
    status = 'agree' if size <= AGREE else 'watch' if size <= WATCH else 'differ'
    text = {'agree': 'As duas contas batem.', 'watch': 'Diferença pequena, comum entre os dois métodos.',
            'differ': 'As contas divergem. Entenda o motivo antes de usar.'}[status]
    if status != 'agree' and case.kind == 'axial':
        text += ' Na compressão centrada, o concreto rompe com 2‰ e o aço CA-50 não chega ao escoamento; a calculadora usa o escoamento.'
    return SectionAnswer(**base, difference_percent=round(difference, 2), status=status, text=text)


SOURCES = {
    'method': 'structuralcodes 0.8, da fib, com o Eurocode 2 (EN 1992-1-1:2004): diagrama parábola-retângulo integrado na seção.',
    'coefficients': f'γc = {GAMMA_C:g}, γs = {GAMMA_S:g} e αcc = {ALPHA_CC:g}, os mesmos da calculadora.'.replace('.', ','),
    'scope': 'Compara só a armadura pedida pelo esforço. Armadura mínima, cortante, flecha, fissura e segunda ordem não entram.',
}


def self_test() -> dict:
    """Viga 20×50, d = 46 cm, C30, 80 kN·m: à mão, As = Md/(fyd·z)."""
    case = SectionCase(id='teste', kind='flexure', width_cm=20, height_cm=50, depth_cm=46, fck=30, fyk=500, action=80)
    fcd, fyd = 30 / 1.4 * .85, 500 / 1.15
    x = (1 - math.sqrt(1 - 2 * 80e6 / (200 * 460 ** 2 * fcd))) * 460 / .8
    hand = 80e6 / (fyd * (460 - .4 * x)) / 100
    found = compare(case.model_copy(update={'steel_cm2': hand}))
    if found.status != 'agree':
        raise RuntimeError(f'seção de teste deu {found.second_cm2} cm² e a conta à mão dá {hand:.3f} cm²')
    return {'second_cm2': found.second_cm2, 'hand_cm2': hand}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='concrete')
    parser.add_argument('--request')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)
    if not args.self_test and not args.request:
        parser.error('informe --request')
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    if args.self_test:
        print(json.dumps({'ok': True, **self_test()}, ensure_ascii=False))
        return 0
    try:
        body = json.loads(Path(args.request).read_text(encoding='utf-8'))
        cases = [SectionCase.model_validate(c) for c in body.get('cases', [])]
        if not 0 < len(cases) <= 20:
            raise ValueError('envie de 1 a 20 seções')
        answer = {'ok': True, 'answers': [compare(c).model_dump() for c in cases], 'sources': SOURCES}
    except ValidationError as error:
        first = error.errors()[0]
        answer = {'ok': False, 'error': f'Seção fora do que a segunda conta aceita: {".".join(str(p) for p in first["loc"])}, {first["msg"]}'}
    except ValueError as error:
        answer = {'ok': False, 'error': str(error)}
    print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
