import json
import math

import numpy as np
import pytest
from frame_building import Building, concrete_building

from compatibilizabim_core.frame.cli import execute, self_test
from compatibilizabim_core.frame.model import FrameInputError, build_frame
from compatibilizabim_core.frame.solve import FrameRequest, calculate_frame, initial_modulus

OK = dict(supports_confirmed=True, loads_confirmed=True, confirmed_by='Engenheira de teste', columns={'fck': 30}, beams={'fck': 30})


def asked(frame, **changes):
    data = {**OK, 'supports': {n: 'fixed' for n in frame.suggested_supports},
            'levels': {k: {'permanent': 4, 'variable': 2, 'side_x': 20, 'side_y': 12} for k in frame.levels}, **changes}
    return FrameRequest.model_validate(data)


@pytest.fixture(scope='module')
def building(tmp_path_factory):
    return concrete_building(tmp_path_factory.mktemp('ifc') / 'prédio.ifc')


@pytest.fixture(scope='module')
def frame(building):
    return build_frame(building)


def test_columns_and_beams_become_one_connected_frame(frame):
    # 6 pilares por andar; 4 vigas em X, 3 em Y e a secundária, que divide duas vigas de X.
    assert len(frame.bars) == 3 * (6 + 8)
    assert len(frame.nodes) == 6 + 3 * (6 + 2)
    assert [v.z for v in frame.levels.values()] == [3, 6, 9]
    assert frame.suggested_supports == ['N1', 'N2', 'N3', 'N4', 'N5', 'N6']
    assert not frame.loose_bars and not frame.free_ends and not frame.notices
    # O pilar para embaixo da viga no IFC e chega ao plano de cálculo no modelo.
    column = frame.bars['P1']
    assert column.a[2] == 0 and column.b[2] == pytest.approx(3)
    assert column.section == '20×40 cm' and column.iz == pytest.approx(.2 * .4 ** 3 / 12) and column.iy == pytest.approx(.4 * .2 ** 3 / 12)
    assert np.allclose(column.up, (1, 0, 0))
    beam = frame.bars['V1']
    assert beam.section == '15×50 cm' and beam.iz == pytest.approx(.15 * .5 ** 3 / 12) and np.allclose(beam.up, (0, 0, 1))
    assert beam.material == 'Concreto C30'


@pytest.mark.parametrize('turn,facets', [(0, True), (30, False), (-73, True)])
def test_rotated_or_faceted_building_gives_the_same_result(tmp_path, frame, turn, facets):
    other = build_frame(concrete_building(tmp_path / 'a.ifc', turn=turn, facets=facets))
    assert len(other.bars) == len(frame.bars) and len(other.nodes) == len(frame.nodes)
    vertical = {'levels': {k: {'permanent': 4, 'variable': 2} for k in frame.levels}}
    a, b = (calculate_frame(f, asked(f, **vertical)) for f in (frame, other))
    pick = lambda r: sorted(round(v[2], 3) for v in r.combinations[1].reactions.values())
    assert pick(a) == pytest.approx(pick(b), abs=.01)
    assert sorted(f.moment for f in a.forces) == pytest.approx(sorted(f.moment for f in b.forces), rel=1e-3)


def test_slab_load_follows_the_45_degree_rule(frame):
    panel = next(p for p in frame.panels.values() if p.level == 'L1' and p.area == pytest.approx(20))
    assert panel.slab_cover == pytest.approx(1) and panel.slab_thickness_m == pytest.approx(.12)
    assert sorted(panel.shares.values()) == pytest.approx([4, 4, 6, 6], rel=.005)
    assert sum(panel.shares.values()) == pytest.approx(20)


def test_reactions_close_with_the_loads_in_every_direction(frame):
    result = calculate_frame(frame, asked(frame))
    # Peso próprio à mão: pilares 18 × 0,08 × 3 × 25; vigas 3 × (32 × 0,075 + 4 × 0,048) × 25.
    dead = 18 * .08 * 3 * 25 + 3 * (32 * .075 + 4 * .048) * 25
    assert result.load_summary[0]['total'] == pytest.approx(dead)
    total = dead + 3 * 40 * (4 + 2)
    service = result.combinations[0]
    assert service.balance.loads == pytest.approx((60, 36, -total))
    assert [c.name for c in result.combinations] == ['Serviço', 'ELU vertical', 'ELU X+', 'ELU X-', 'ELU Y+', 'ELU Y-']
    for combination in result.combinations:
        first, second = combination.balance, combination.second_order_balance
        assert np.add(first.loads, first.reactions) == pytest.approx([0, 0, 0], abs=1e-3)
        assert np.add(first.loads_moment, first.reactions_moment) == pytest.approx([0, 0, 0], abs=.01)
        assert np.add(second.loads, second.reactions) == pytest.approx([0, 0, 0], abs=.01)
        if combination.growth:
            assert 1 < combination.growth < 1.1


def test_second_order_matches_the_column_formula(tmp_path):
    # Pilar em balanço: a flecha cresce perto de 1/(1 - P/Pcr), com Pcr = π²EI/4L².
    b = Building()
    b.storey('Térreo', 0)
    b.column('P1', 'Térreo', 0, 0, 0, 4, .3, .3)
    b.column('P2', 'Térreo', 6, 0, 0, 4, .3, .3)
    b.beam('V1', 'Térreo', (.15, 0), (5.85, 0), 4.0, .3, .3)
    frame = build_frame(b.write(tmp_path / 'a.ifc'))
    material = {'kind': 'custom', 'E': 25e6, 'density': 25}
    # Viga quase sem rigidez: cada pilar trabalha como balanço na direção Y.
    request = asked(frame, columns=material, beams=material, column_stiffness=1, beam_stiffness=1e-6, self_weight=False,
                    lines={'V1': {'permanent': 600}}, levels={'L1': {'side_y': 10}}, gamma_g=1, gamma_h=1)
    found = next(c for c in calculate_frame(frame, request).combinations if c.name == 'ELU Y+')
    critical = math.pi ** 2 * 25e6 * (.3 ** 4 / 12) / (4 * 4 ** 2)
    load = 600 * 6 / 2
    assert found.stability_factor == pytest.approx(critical / load, rel=.02)
    assert found.growth == pytest.approx(1 / (1 - load / critical), rel=.02)


def test_nothing_is_calculated_before_a_person_confirms(frame):
    with pytest.raises(FrameInputError, match='pelo menos um apoio') as error:
        calculate_frame(frame, asked(frame, supports={}))
    assert error.value.items == frame.suggested_supports
    for change, message in (({'supports_confirmed': False}, 'Confira os apoios'), ({'loads_confirmed': False}, 'Confira as cargas'), ({'confirmed_by': '  '}, 'quem conferiu')):
        with pytest.raises(FrameInputError, match=message):
            calculate_frame(frame, asked(frame, **change))


def test_unstable_and_overloaded_frames_are_refused(tmp_path, frame):
    with pytest.raises(FrameInputError, match='perde a estabilidade'):
        calculate_frame(frame, asked(frame, levels={k: {'permanent': 100, 'variable': 100} for k in frame.levels}, columns={'fck': 20}, column_stiffness=.05))
    b = Building()
    b.storey('Térreo', 0)
    b.column('P1', 'Térreo', 0, 0, 0, 3, .3, .3)
    b.beam('Solta', 'Térreo', (4, 0), (8, 0), 3, .2, .4)
    loose = build_frame(b.write(tmp_path / 'a.ifc'))
    assert loose.loose_bars == ['V1']
    with pytest.raises(FrameInputError, match='não chegam a nenhum apoio') as error:
        calculate_frame(loose, asked(loose, levels={}))
    assert error.value.items == ['V1']
    assert calculate_frame(loose, asked(loose, levels={}, excluded=['V1'])).combinations[0].balance.loads[2] == pytest.approx(-.09 * 3 * 25)
    with pytest.raises(FrameInputError, match='não fica em pé|perde a estabilidade'):
        calculate_frame(loose, asked(loose, levels={}, excluded=['V1'], supports={'N1': 'pinned'}))


def test_offsets_and_gaps_are_told_to_the_person(tmp_path):
    b = Building()
    b.storey('Térreo', 0)
    b.storey('Superior', 3)
    b.column('P1', 'Térreo', 0, 0, 0, 2.5, .2, .4)
    b.column('P1', 'Superior', .05, 0, 3, 6, .2, .3)
    b.column('P2', 'Térreo', 4, 0, 0, 2.5, .2, .4)
    b.beam('V1', 'Superior', (0, .1), (5.5, .1), 3, .2, .5)
    frame = build_frame(b.write(tmp_path / 'a.ifc'))
    notices = ' '.join(n for bar in frame.bars.values() for n in bar.notices)
    assert 'eixo levado 5 cm até o lance de baixo' in notices and 'eixo a 10 cm do eixo do pilar P2' in notices
    assert len(frame.free_ends) == 1 and len(frame.suggested_supports) == 2 and not frame.loose_bars


def test_columns_without_beams_or_wrong_file_are_explained(tmp_path):
    (tmp_path / 'x.ifc').write_text('não é IFC', encoding='utf-8')
    with pytest.raises(FrameInputError, match='abrir o arquivo'):
        build_frame(tmp_path / 'x.ifc')
    b = Building()
    b.storey('Térreo', 0)
    b.slab('L1', 'Térreo', 0, 0, 4, 4, 0, .1)
    with pytest.raises(FrameInputError, match='não tem pilares nem vigas'):
        build_frame(b.write(tmp_path / 'y.ifc'))


def test_answer_is_remembered_for_the_same_file_and_the_ifc_is_untouched(building, tmp_path):
    before = building.read_bytes()
    opened = execute(building, tmp_path / 'porticos', {'action': 'open'})
    assert opened['previous'] is None
    supports = {n: 'fixed' for n in opened['frame']['suggested_supports']}
    answer = execute(building, tmp_path / 'porticos', {'action': 'calculate', 'request': {**OK, 'supports': supports}})
    again = execute(building, tmp_path / 'porticos', {'action': 'open'})
    assert again['previous']['result'] == json.loads(json.dumps(answer['result']))
    assert building.read_bytes() == before


def test_self_test_and_concrete_modulus():
    assert self_test()['displacement_mm'] == pytest.approx(5.3333, rel=1e-3)
    assert initial_modulus(30) == pytest.approx(30672, abs=1)
    assert initial_modulus(50) == pytest.approx(39598, abs=1)
    assert initial_modulus(80) == pytest.approx(45140, rel=.01)
