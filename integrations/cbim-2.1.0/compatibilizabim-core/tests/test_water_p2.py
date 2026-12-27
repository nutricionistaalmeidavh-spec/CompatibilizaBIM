"""P2 do roadmap: água fria. Três redes calculadas à mão batem dentro de 0,1 m de coluna d'água."""
import math

import ezdxf
import pytest

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.hydraulics import HydraulicInputError, WaterRequest, build_network, calculate_water
from compatibilizabim_core.hydraulics.network import NetworkPoint, PipeNetwork, Stretch
from compatibilizabim_core.pipeline import CADToCBIMPipeline

TOLERANCE = .1


def network(points, stretches, fittings=None):
    """points: {nome: (x, y, z)}; stretches: (id, a, b, comprimento, bitola, peças do meio)."""
    return PipeNetwork(
        system='cold_water', name='Água fria', points={k: NetworkPoint(id=k, x=x, y=y, z=z) for k, (x, y, z) in points.items()},
        stretches={i: Stretch(id=i, a=a, b=b, length_m=length, nominal_mm=d, diameter_origin='nearby_text', fittings=list(pieces),
                              path=[points[a][:2], points[b][:2]]) for i, a, b, length, d, pieces in stretches},
        junction_fittings=fittings or {})


def pressures(result):
    return {p.point: p.pressure_mca for p in result.points}


def test_hand_network_1_single_pipe_hazen_williams():
    """Um tubo de 20 m, Ø25 (21,6 mm por dentro), C = 150, 0,30 L/s, dois joelhos de 90° (K = 0,9 cada).

    J = 10,667 x 0,0003^1,852 / (150^1,852 x 0,0216^4,871)
      0,0003^1,852 = 2,990e-7; 150^1,852 = 10719; 0,0216^4,871 = 7,712e-9; J = 0,03858 m/m
    Perda no tubo: 20 x 0,03858 = 0,772 m
    v = 4 x 0,0003 / (pi x 0,0216²) = 0,819 m/s; v²/2g = 0,0342 m; nos joelhos: 1,8 x 0,0342 = 0,062 m
    Pressão: 6,00 - 1,00 - 0,772 - 0,062 = 4,17 mca
    """
    net = network({'P1': (0, 0, 3), 'P2': (20, 0, 1)}, [('T1', 'P1', 'P2', 20, 25, ('elbow_90', 'elbow_90'))])
    result = calculate_water(net, WaterRequest(formula='hazen', source={'point': 'P1', 'water_level_m': 6},
                                               fixtures=[{'point': 'P2', 'kind': 'x', 'weight': 1, 'flow_lps': .3}]))
    assert pressures(result)['P2'] == pytest.approx(4.17, abs=TOLERANCE)
    row = result.stretches[0]
    assert row.velocity_ms == pytest.approx(.819, abs=.005)
    assert row.friction_loss_mca == pytest.approx(.772, abs=.01)
    assert row.local_loss_mca == pytest.approx(.062, abs=.002)


def test_hand_network_2_branched_with_probable_flow_and_tee():
    """Barrilete Ø32 até um tê; chuveiro em frente e pia na lateral, com Darcy-Weisbach.

    Pesos: chuveiro 0,4; pia 0,7. Q1 = 0,3 x raiz(1,1) = 0,3146; Q2 = 0,3 x raiz(0,4) = 0,1897; Q3 = 0,3 x raiz(0,7) = 0,2510 L/s
    T1: 10 m, D = 27,8 mm: v = 0,518 m/s; Re = 14100; f = 0,0290; v²/2g = 0,01369; h = 0,0290 x 10/0,0278 x 0,01369 = 0,143
    T2:  4 m, D = 21,6 mm: v = 0,518 m/s; Re = 10940; f = 0,0309; h = 0,0309 x 4/0,0216 x 0,01366 = 0,078; tê direto 0,6 x 0,01366 = 0,008
    T3:  6 m, D = 21,6 mm: v = 0,685 m/s; Re = 14480; f = 0,0291; v²/2g = 0,02392; h = 0,0291 x 6/0,0216 x 0,02392 = 0,193; tê lateral 1,8 x 0,02392 = 0,043
    Chuveiro, cota 2,10: 5,00 - 2,10 - 0,143 - 0,078 - 0,008 = 2,67 mca
    Pia, cota 1,10: 5,00 - 1,10 - 0,143 - 0,193 - 0,043 = 3,52 mca
    """
    net = network({'P1': (0, 0, 2.7), 'P2': (10, 0, 2.7), 'P3': (14, 0, 2.1), 'P4': (10, 6, 1.1)},
                  [('T1', 'P1', 'P2', 10, 32, ()), ('T2', 'P2', 'P3', 4, 25, ()), ('T3', 'P4', 'P2', 6, 25, ())], {'P2': 'tee'})
    result = calculate_water(net, WaterRequest(source={'point': 'P1', 'water_level_m': 5},
                                               fixtures=[{'point': 'P3', 'kind': 'shower'}, {'point': 'P4', 'kind': 'kitchen_sink'}]))
    assert pressures(result)['P3'] == pytest.approx(2.67, abs=TOLERANCE)
    assert pressures(result)['P4'] == pytest.approx(3.52, abs=TOLERANCE)
    rows = {r.id: r for r in result.stretches}
    # A vazão provável do tronco não é a soma das dos ramais.
    assert [round(rows[i].flow_lps, 3) for i in ('T1', 'T2', 'T3')] == [.315, .190, .251]
    assert rows['T2'].fittings == ['Tê, passagem direta'] and rows['T3'].fittings == ['Tê, saída lateral']
    assert (rows['T3'].from_point, rows['T3'].to_point) == ('P2', 'P4'), 'o sentido vem da água, não do desenho'
    assert result.check_difference_mca < .01
    assert result.worst_point == 'P3'


def test_hand_network_3_loop_splits_by_symmetry():
    """Anel quadrado de 10 m de lado, Ø25, alimentado por 5 m de Ø32; 0,40 L/s no canto oposto, Hazen-Williams com C = 150.

    Pela simetria cada lado do anel leva 0,20 L/s por 20 m.
    T1: 0,40 L/s, D = 27,8 mm: J = 10,667 x 0,0004^1,852 / (10719 x 0,0278^4,871) = 0,01922; h = 5 x 0,01922 = 0,096 m
    Anel: 0,20 L/s, D = 21,6 mm: J = 0,01821; h = 20 x 0,01821 = 0,364 m
    Pressão, cota 0: 8,00 - 0,096 - 0,364 = 7,54 mca
    """
    net = network({'P1': (-5, 0, 0), 'P2': (0, 0, 0), 'P3': (10, 0, 0), 'P4': (10, 10, 0), 'P5': (0, 10, 0)},
                  [('T1', 'P1', 'P2', 5, 32, ()), ('T2', 'P2', 'P3', 10, 25, ()), ('T3', 'P3', 'P4', 10, 25, ()),
                   ('T4', 'P2', 'P5', 10, 25, ()), ('T5', 'P5', 'P4', 10, 25, ())])
    fixtures = [{'point': 'P4', 'kind': 'x', 'weight': 1, 'flow_lps': .4}]
    result = calculate_water(net, WaterRequest(formula='hazen', demand='simultaneous', source={'point': 'P1', 'water_level_m': 8}, fixtures=fixtures))
    assert pressures(result)['P4'] == pytest.approx(7.54, abs=TOLERANCE)
    assert [r.flow_lps for r in sorted(result.stretches, key=lambda r: r.id)] == pytest.approx([.4, .2, .2, .2, .2], abs=1e-3)
    assert result.check_difference_mca is None
    with pytest.raises(HydraulicInputError, match='anel'):
        calculate_water(net, WaterRequest(source={'point': 'P1', 'water_level_m': 8}, fixtures=fixtures))
    # Com um lado do anel fora do cálculo, toda a água vai pelo outro.
    open_loop = calculate_water(net, WaterRequest(source={'point': 'P1', 'water_level_m': 8}, fixtures=fixtures, excluded=['T4']))
    assert 'T4' in open_loop.out_of_calculation and any('T4' in h for h in open_loop.hypotheses)


@pytest.mark.parametrize('formula', ['darcy', 'hazen'])
def test_epanet_matches_the_direct_calculation(formula):
    points = {f'P{i}': (float(i), 0., 3 - .1 * i) for i in range(1, 9)}
    pipes = [(f'T{i}', f'P{i}', f'P{i + 1}', 3 + i, d, ('elbow_90',)) for i, d in zip(range(1, 8), (50, 50, 40, 32, 32, 25, 20))]
    result = calculate_water(network(points, pipes), WaterRequest(
        formula=formula, source={'point': 'P1', 'water_level_m': 12, 'extra_length_m': 4, 'extra_diameter_mm': 50},
        fixtures=[{'point': f'P{i}', 'kind': 'shower', 'quantity': i} for i in range(2, 9)]))
    assert result.check_difference_mca < .02


def test_missing_data_stops_the_calculation_and_is_listed():
    points = {'P1': (0, 0, 3), 'P2': (5, 0, 3), 'P3': (9, 0, 1), 'P4': (0, 9, 1), 'P5': (5, 9, 1)}
    net = network(points, [('T1', 'P1', 'P2', 5, 32, ()), ('T2', 'P2', 'P3', 4, None, ()), ('T3', 'P4', 'P5', 5, 25, ())])
    base = {'source': {'point': 'P1', 'water_level_m': 6}}
    with pytest.raises(HydraulicInputError, match='sem bitola') as error:
        calculate_water(net, WaterRequest(**base, fixtures=[{'point': 'P3', 'kind': 'shower'}]))
    assert error.value.items == ['T2']
    with pytest.raises(HydraulicInputError, match='não estão ligados') as error:
        calculate_water(net, WaterRequest(**base, fixtures=[{'point': 'P5', 'kind': 'shower'}]))
    assert error.value.items == ['P5']
    result = calculate_water(net, WaterRequest(**base, fixtures=[{'point': 'P3', 'kind': 'shower'}], diameters_mm={'T2': 25}))
    assert {r.id: r.diameter_origin for r in result.stretches} == {'T1': 'texto ao lado do tubo', 'T2': 'pessoa, no cálculo'}
    assert result.out_of_calculation == ['T3']


def test_limits_come_from_the_person_and_the_height_of_use_adds_a_pipe():
    net = network({'P1': (0, 0, 2.8), 'P2': (6, 0, 2.8)}, [('T1', 'P1', 'P2', 6, 20, ())])
    result = calculate_water(net, WaterRequest(source={'point': 'P1', 'water_level_m': 3.5}, max_velocity_ms=.5, fixtures=[
        {'point': 'P2', 'kind': 'shower', 'elevation_m': 2.1, 'min_pressure_mca': 2}]))
    vertical = next(r for r in result.stretches if r.id == 'V-P2')
    assert vertical.length_m == pytest.approx(.7)
    point = result.points[0]
    assert point.static_mca == pytest.approx(1.4) and 'abaixo de 2 mca' in point.notes[0]
    assert any('acima de 0.5 m/s' in n for r in result.stretches for n in r.notes)
    text = ' '.join([*result.hypotheses, *result.sources, *result.formulas]).lower()
    assert 'conforme a norma' not in text and 'atende à nbr' not in text


def test_from_the_drawing_to_the_pressure(tmp_path):
    """DXF com nível, bitola em texto e um tê: a rede sai do desenho e o cálculo roda sobre ela."""
    doc = ezdxf.new('R2018')
    doc.units = 6
    space = doc.modelspace()
    for a, b, size in (((0, 0), (6, 0), 32), ((6, 0), (10, 0), 25), ((6, 0), (6, 4), 25)):
        space.add_line(a, b, dxfattribs={'layer': 'H-AF-TB'})
        space.add_text(f'%%C{size}', height=.1, dxfattribs={'layer': 'TEXTO', 'insert': ((a[0] + b[0]) / 2 + .05, (a[1] + b[1]) / 2 + .05)})
    path = tmp_path / 'agua.dxf'
    doc.saveas(path)
    _, _, project = CADToCBIMPipeline().run(DXFImporter().read(path), include_fire=False)
    net = build_network(project, 'cold_water')
    assert sorted((s.length_m, s.nominal_mm) for s in net.stretches.values()) == [(4, 25), (4, 25), (6, 32)]
    start = next(i for i, p in net.points.items() if p.kind == 'end' and math.hypot(p.x, p.y) < .1)
    ends = [i for i, p in net.points.items() if p.kind == 'end' and i != start]
    level = net.points[start].z + 4
    result = calculate_water(net, WaterRequest(source={'point': start, 'water_level_m': level}, fixtures=[{'point': e, 'kind': 'shower'} for e in ends]))
    assert all(3 < p.pressure_mca < 4 for p in result.points)
    assert {f for r in result.stretches for f in r.fittings} == {'Tê, passagem direta', 'Tê, saída lateral'}


def test_epanet_runs_from_a_folder_with_accents(tmp_path, monkeypatch, capsys):
    from compatibilizabim_core.hydraulics import cli
    folder = tmp_path / 'José Antônio'
    folder.mkdir()
    monkeypatch.setattr('tempfile.tempdir', str(folder))
    assert cli.main(['--self-test']) == 0
    assert '"ok": true' in capsys.readouterr().out
    assert not list(folder.iterdir())
