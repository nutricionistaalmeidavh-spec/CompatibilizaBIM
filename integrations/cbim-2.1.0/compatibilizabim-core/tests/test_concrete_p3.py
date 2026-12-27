import json
import math
import subprocess
import sys

import pytest

from compatibilizabim_core.concrete.second_opinion import SectionCase, compare, main, required_steel, self_test


def flexure(**changes):
    return SectionCase(**{'id': 'viga', 'kind': 'flexure', 'width_cm': 20, 'height_cm': 50, 'depth_cm': 46, 'fck': 30, 'fyk': 500, 'action': 80, **changes})


def by_hand(case):
    """Bloco retangular da NBR 6118, com λ = 0,8 e αc = 0,85."""
    fcd, fyd, b, d = case.fck / 1.4 * .85, case.fyk / 1.15, case.width_cm * 10, case.depth_cm * 10
    x = (1 - math.sqrt(1 - 2 * case.action * 1e6 / (b * d ** 2 * fcd))) * d / .8
    return case.action * 1e6 / (fyd * (d - .4 * x)) / 100


@pytest.mark.parametrize('changes', [{}, {'action': 10}, {'action': 150}, {'fck': 25, 'width_cm': 100, 'height_cm': 10, 'depth_cm': 7.5, 'action': 6.3}, {'fck': 45, 'action': 200}])
def test_two_methods_agree_for_ordinary_sections(changes):
    case = flexure(**changes)
    answer = compare(case.model_copy(update={'steel_cm2': by_hand(case)}))
    assert answer.status == 'agree' and abs(answer.difference_percent) < 1.5


def test_t_section_uses_the_real_shape():
    case = flexure(width_cm=40, height_cm=20, depth_cm=17, web_cm=10, flange_cm=4, fck=25, action=8)
    assert required_steel(case) == pytest.approx(by_hand(case), rel=.01)
    # Com a linha neutra fora da mesa, supor retângulo de 40 cm erra para menos.
    deep = case.model_copy(update={'flange_cm': 2., 'action': 30.})
    assert required_steel(deep) > 1.02 * by_hand(deep)


def test_wrong_result_is_flagged_next_to_the_number():
    answer = compare(flexure(steel_cm2=3.))
    assert answer.status == 'differ' and answer.difference_percent == pytest.approx(41, abs=1) and 'divergem' in answer.text
    assert compare(flexure(action=900, steel_cm2=20)).status == 'differ'
    assert compare(flexure(action=900)).status == 'both_refuse'


def test_centred_compression_uses_the_strain_limit():
    case = SectionCase(id='pilar', kind='axial', width_cm=20, height_cm=40, fck=25, fyk=500, action=2800)
    fcd = 2.5 / 1.4 * .85
    assert required_steel(case) == pytest.approx((2800 - fcd * 800) / (40 - fcd), rel=.002)
    calculator = (2800 - fcd * 800) / (50 / 1.15 - fcd)
    answer = compare(case.model_copy(update={'steel_cm2': calculator}))
    assert answer.status == 'differ' and '2‰' in answer.text
    small = compare(case.model_copy(update={'action': 800., 'steel_cm2': 0.}))
    assert small.status == 'agree' and small.second_cm2 == 0


def test_mesh_package_with_forbidden_licenses_is_never_loaded(tmp_path):
    code = ("import sys\nfrom compatibilizabim_core.concrete.second_opinion import self_test\nself_test()\n"
            "m = sys.modules['meshpy']\nassert not hasattr(m, '__file__')\nassert not [n for n in sys.modules if n.startswith('meshpy.') and n != 'meshpy.triangle']\n")
    subprocess.run([sys.executable, '-c', code], check=True, cwd=tmp_path)


def test_command_answers_in_json_and_explains_bad_input(tmp_path, capsys):
    request = tmp_path / 'pedido.json'
    request.write_text(json.dumps({'cases': [flexure(steel_cm2=4.23).model_dump()]}), encoding='utf-8')
    main(['--request', str(request)])
    answer = json.loads(capsys.readouterr().out)
    assert answer['ok'] and answer['answers'][0]['status'] == 'agree' and 'Eurocode 2' in answer['sources']['method']
    request.write_text(json.dumps({'cases': [{**flexure().model_dump(), 'depth_cm': 60}]}), encoding='utf-8')
    main(['--request', str(request)])
    answer = json.loads(capsys.readouterr().out)
    assert not answer['ok'] and 'altura útil' in answer['error']
    assert self_test()['hand_cm2'] == pytest.approx(4.232, abs=.01)
