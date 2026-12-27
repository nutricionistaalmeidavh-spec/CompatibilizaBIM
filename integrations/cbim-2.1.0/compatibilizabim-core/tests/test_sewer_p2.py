"""P2 do roadmap: cada trecho do esgoto mostra a soma de unidades, a declividade e a origem do dado."""
import pytest

from compatibilizabim_core.hydraulics import HydraulicInputError, SewerRequest, build_network, calculate_sewer
from compatibilizabim_core.hydraulics.network import slope_from_text
from test_pipe_network_p1 import Drawing


@pytest.mark.parametrize('text, value', [('i=1%', .01), ('Ø100 i = 2,5 %', .025), ('I=0,010 m/m', .01), ('i min. 1%', .01), ('Ø100', None),
                                         ('NÍVEL 1%', None), ('i=90%', None)])
def test_slope_written_in_the_drawing(text, value):
    assert slope_from_text(text) == (None if value is None else pytest.approx(value))


@pytest.fixture
def sewer(tmp_path):
    """Dois ramais até uma caixa e um subcoletor dela até a saída."""
    d = Drawing()
    d.pipe((0, 0), (5, 0), size='%%C100 i=1%')
    d.pipe((5, 0), (9.6, 0), size='%%C100 i=1%')
    d.pipe((5, 3), (5, 0), size='%%C50')
    d.block('CXI-60', (10, 0))
    d.pipe((10.4, 0), (20, 0), size='%%C100')
    d.convert(tmp_path / 'esgoto.dxf')
    return build_network(d.project, 'sanitary')


def at(net, x, y):
    return min(net.points.values(), key=lambda p: (p.x - x) ** 2 + (p.y - y) ** 2).id


def test_units_slope_and_origin_of_every_stretch(sewer):
    outlet, toilet, basin = at(sewer, 20, 0), at(sewer, 0, 0), at(sewer, 5, 3)
    result = calculate_sewer(sewer, SewerRequest(outlet=outlet, outlet_invert_m=-1, default_slope=.02, fixtures=[
        {'point': toilet, 'kind': 'toilet'}, {'point': basin, 'kind': 'lavatory', 'quantity': 2}, {'point': basin, 'kind': 'shower'}]))
    rows = {r.from_point: r for r in result.stretches}
    junction, box = at(sewer, 5, 0), at(sewer, 10, 0)
    assert {n: r.units for n, r in rows.items()} == {toilet: 6, basin: 4, junction: 10, box: 10}
    assert result.total_units == 10
    assert rows[toilet].slope == pytest.approx(.01) and rows[toilet].slope_origin == 'texto do desenho'
    assert rows[box].slope == pytest.approx(.02) and rows[box].slope_origin == 'valor geral informado'
    assert all(r.diameter_origin == 'texto ao lado do tubo' for r in result.stretches)
    assert (rows[toilet].role, rows[box].role) == ('Ramal', 'Subcoletor')
    assert rows[junction].fixtures and len(rows[junction].fixtures) == 3
    # Cota do fundo: sobe da saída para as pontas pela declividade de cada trecho.
    assert rows[box].invert_from_m == pytest.approx(-1 + .02 * rows[box].length_m, abs=1e-3)
    assert rows[toilet].invert_from_m > rows[toilet].invert_to_m > rows[box].invert_from_m
    assert result.sources


def test_table_limit_and_missing_data_are_said(sewer):
    outlet, basin = at(sewer, 20, 0), at(sewer, 5, 3)
    result = calculate_sewer(sewer, SewerRequest(outlet=outlet, fixtures=[{'point': basin, 'kind': 'kitchen_sink', 'quantity': 3}]))
    rows = {r.from_point: r for r in result.stretches}
    assert any('acima do limite de 6' in n for n in rows[basin].notes)
    assert 'Sem declividade' in rows[at(sewer, 10, 0)].notes and rows[at(sewer, 10, 0)].slope_origin == 'não informada'
    assert at(sewer, 0, 0) in result.unassigned_points


def test_closed_path_is_refused_until_a_stretch_is_taken_out(tmp_path):
    d = Drawing()
    for a, b in (((0, 0), (5, 0)), ((5, 0), (10, 0)), ((5, 0), (5, 3)), ((5, 3), (10, 3)), ((10, 3), (10, 0)), ((10, 0), (15, 0))):
        d.pipe(a, b)
    d.convert(tmp_path / 'anel.dxf')
    net = build_network(d.project, 'sanitary')
    request = {'outlet': at(net, 15, 0), 'fixtures': [{'point': at(net, 0, 0), 'kind': 'toilet'}], 'default_slope': .01}
    with pytest.raises(HydraulicInputError, match='caminho fechado') as error:
        calculate_sewer(net, SewerRequest(**request))
    assert error.value.items
    longest = max(net.stretches.values(), key=lambda s: s.length_m if len(s.path) > 2 else 0).id
    result = calculate_sewer(net, SewerRequest(**request, excluded=[longest]))
    assert result.total_units == 6 and longest in result.out_of_calculation
