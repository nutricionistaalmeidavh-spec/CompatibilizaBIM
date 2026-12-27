"""P1 do roadmap: gabarito que conta tubos certos, inventados e perdidos."""
import csv

import ezdxf
import pytest
from cbim_sdk import CBIMProject
from cbim_sdk.models import Pipe, Point3D, System

from compatibilizabim_core.benchmark.answer_key import AnswerKey, AnswerPipe, score_project
from compatibilizabim_core.benchmark.cli import convert_known, main
from compatibilizabim_core.benchmark.known_drawings import KNOWN_DRAWINGS
from compatibilizabim_core.benchmark.review_sheet import score_review_sheet, write_review_sheet


def project(*pipes):
    systems = {name: System(name=name, discipline='plumbing', classification=name) for name in ('sanitary', 'cold_water')}
    return CBIMProject(name='x', systems=list(systems.values()), elements=[
        Pipe(path=[Point3D(x=x, y=y) for x, y in path], diameter=size and size / 1000, system_id=systems[system].id, confidence=.9) for system, path, size in pipes])


def key(*pipes):
    return AnswerKey(drawing='x', source='generated', pipes=[AnswerPipe(system=s, path=[(x, y, 0) for x, y in p], diameter_mm=d) for s, p, d in pipes])


def test_counter_does_not_forgive_errors():
    truth = key(('sanitary', [(0, 0), (10, 0)], 100), ('sanitary', [(0, 5), (4, 5)], 100), ('cold_water', [(0, 8), (3, 8)], 25))
    total = score_project(truth, project(
        ('sanitary', [(0, .01), (6, .01)], 75),      # certo em 6 dos 10 m, com a bitola errada
        ('sanitary', [(0, 0), (6, 0)], 100),         # repetido por cima: inventado
        ('sanitary', [(0, 20), (2, 20)], None),      # não existe
        ('sanitary', [(0, 8), (3, 8)], 25))).total   # existe, mas é água fria
    assert (total.expected_m, total.correct_m, total.missing_m, total.wrong_system_m) == (17, 6, 8, 3)
    assert total.invented_m == pytest.approx(8)
    assert (total.correct_pipes, total.partial_pipes, total.missing_pipes) == (0, 1, 2)


def test_counter_accepts_a_pipe_split_in_pieces():
    total = score_project(key(('sanitary', [(0, 0), (10, 0)], 100)), project(
        ('sanitary', [(0, 0), (4, 0)], 100), ('sanitary', [(10, 0), (4, 0)], 101))).total
    assert (total.correct_m, total.invented_m, total.diameter_correct_m, total.correct_pipes) == (10, 0, 10, 1)


def test_counter_separates_unknown_from_invented_diameter():
    truth = key(('sanitary', [(0, 0), (5, 0)], None), ('sanitary', [(0, 2), (5, 2)], 100))
    total = score_project(truth, project(('sanitary', [(0, 0), (5, 0)], 50), ('sanitary', [(0, 2), (5, 2)], None))).total
    assert (total.diameter_invented_m, total.diameter_missing_m, total.diameter_wrong_m) == (5, 5, 0)


def test_height_counts_unless_the_key_is_flat():
    found = project(('sanitary', [(0, 0), (5, 0)], 100))
    truth = key(('sanitary', [(0, 0), (5, 0)], 100))
    truth.pipes[0].path = [(0, 0, 3), (5, 0, 3)]
    assert score_project(truth, found).total.correct_m == 0
    truth.flat = True
    assert score_project(truth, found).total.correct_m == 5


@pytest.mark.parametrize('item', KNOWN_DRAWINGS, ids=lambda item: item.slug)
def test_known_drawings_come_out_right(item, tmp_path):
    sheet = item.build()
    path = tmp_path / 'a.dxf'
    sheet.doc.saveas(path)
    score = score_project(sheet.key, convert_known(path, sheet))
    total = score.total
    assert (total.missing_m, total.invented_m, total.wrong_system_m) == (0, 0, 0)
    assert (total.correct_pipes, total.invented_pipes) == (total.expected_pipes, 0)
    assert (total.diameter_wrong_m, total.diameter_missing_m, total.diameter_invented_m) == (0, 0, 0)
    if sheet.key.fittings:
        assert (total.correct_fittings, total.invented_fittings) == (total.expected_fittings, 0)
    for system, expected in sheet.key.networks.items():
        assert score.systems[system].networks == expected, system


def test_person_key_needs_a_name():
    with pytest.raises(ValueError, match='nome de quem conferiu'):
        AnswerKey(drawing='x', source='person', pipes=[])


def _answer(path, answers, extra=()):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter=';'))
    for row, (answer, right) in zip(rows, answers):
        row['resposta'], row['bitola_certa_mm'] = answer, right
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, rows[0].keys(), delimiter=';')
        writer.writeheader()
        writer.writerows([*rows, *extra])


def test_review_sheet_goes_out_in_drawing_units_and_comes_back_counted(tmp_path, capsys):
    source = project(('sanitary', [(0, 0), (4, 0)], 100), ('sanitary', [(0, 1), (3, 1)], 100), ('sanitary', [(0, 2), (2, 2)], None))
    sheet, overlay = write_review_sheet(source, tmp_path, scale_to_m=.001)
    lines = [e for e in ezdxf.readfile(overlay).modelspace() if e.dxftype() == 'LWPOLYLINE']
    assert len(lines) == 3 and max(p[0] for e in lines for p in e.get_points()) == 4000
    # Sem resposta, nada conta: o programa não dá nota para si mesmo.
    empty = score_review_sheet(sheet, 'Ana')
    assert (empty.answered_pipes, empty.complete, sum(empty.pipes.values())) == (0, False, 0)
    _answer(sheet, [('certo', ''), ('Certo', '75'), ('inventado', '')], [{'comprimento_m': '1,5', 'resposta': 'faltou'}])
    score = score_review_sheet(sheet, 'Ana')
    assert score.complete
    assert score.metres == {'correct': 7, 'invented': 2, 'wrong_system': 0, 'missing': 1.5}
    assert (score.diameter_correct_m, score.diameter_wrong_m) == (4, 3)
    assert main(['contar', '--sheet', str(sheet), '--checked-by', 'Ana']) == 0
    _answer(sheet, [('talvez', '')])
    assert main(['contar', '--sheet', str(sheet), '--checked-by', 'Ana']) == 2
    assert 'Linha 2' in capsys.readouterr().err
