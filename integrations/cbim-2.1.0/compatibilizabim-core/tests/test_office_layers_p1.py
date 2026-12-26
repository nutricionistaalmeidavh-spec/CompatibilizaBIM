"""P1 do roadmap: três padrões de escritório convertem igual, só com o que a pessoa confirma na tela."""
import json
import math

import ezdxf
import pytest

from compatibilizabim_core.cad.dxf import DXFImporter
from compatibilizabim_core.cad.model import CadDocument, CadLine, CadPoint
from compatibilizabim_core.layers import DrawingSetup, apply_setup, load_office_profiles, office_profile, save_office_profile, survey_drawing
from compatibilizabim_core.pipeline import CADToCBIMPipeline
from compatibilizabim_core.validation import dxf_cli

# O mesmo desenho com os nomes de cada escritório: (água fria, esgoto, parede, texto, carimbo).
OFFICES = {
    'nomes conhecidos': ('H-AF-TB', 'H-ES-TB', 'PAREDE', 'TEXTO', 'FOLHA'),
    'números': ('HID-TUBO-01', 'HID-TUBO-02', 'ARQ-010', 'HID-TX', 'A-90'),
    'cores': ('Azul claro', 'Marrom', 'Branco', 'Amarelo', 'Cinza'),
}
USES = ('cold_water', 'sanitary', 'wall', 'annotation', 'ignore')


def drawing(names, path, *, floors=((0, 0),), units=1000):
    cold, sewer, wall, text, sheet = names
    doc = ezdxf.new('R2018')
    doc.units = {1000: 4, 1: 6}[units]
    space = doc.modelspace()
    elbow = doc.blocks.new('PECA-7')
    elbow.add_circle((0, 0), .05 * units)

    def line(a, b, layer, dx, dy):
        space.add_line(((a[0] + dx) * units, (a[1] + dy) * units), ((b[0] + dx) * units, (b[1] + dy) * units), dxfattribs={'layer': layer})
    for number, (dx, dy) in enumerate(floors):
        for a, b in [((1, 1), (6, 1)), ((6, 1), (6, 5))]:
            line(a, b, cold, dx, dy)
        for a, b in [((1, 2), (5, 2)), ((3, 4), (3, 2))]:
            line(a, b, sewer, dx, dy)
        for a, b in [((0, 0), (8, 0)), ((0, .15), (8, .15)), ((0, 6), (8, 6)), ((0, 6.15), (8, 6.15))]:
            line(a, b, wall, dx, dy)
        for i in range(10):
            line((0, 7 + i / 10), (8, 7 + i / 10), sheet, dx, dy)
        for content, x, y, height in [('Ø25', 3, 1.05, .1), ('Ø100', 2, 2.05, .1), (f'PLANTA BAIXA {number + 1}º PAVIMENTO', 0, -1, .3)]:
            space.add_text(content, height=height * units, dxfattribs={'layer': text, 'insert': ((x + dx) * units, (y + dy) * units)})
        space.add_blockref('PECA-7', ((6 + dx) * units, (1 + dy) * units), dxfattribs={'layer': cold})
    doc.saveas(path)
    return path


def setup(names, **values):
    return DrawingSetup(confirmed_by='Teste', layers=dict(zip(names, USES)), **values)


def convert(path, chosen=None, scale=.001):
    document = DXFImporter().read(path)
    levels = None
    if chosen:
        document, levels = apply_setup(document, chosen), chosen.levels(scale)
    return CADToCBIMPipeline().run(document, levels=levels, include_fire=False)[2]


def result(project):
    systems = {s.id: s.classification for s in project.systems}
    pipes = sorted((systems[e.system_id], round(1000 * (e.diameter or 0)), round(sum(math.dist((a.x, a.y), (b.x, b.y)) for a, b in zip(e.path, e.path[1:])), 3))
                   for e in project.elements if e.type == 'pipe')
    return pipes, len([e for e in project.elements if e.type == 'wall']), sorted((e.fitting_type, systems[e.system_id]) for e in project.elements if e.type == 'fitting')


@pytest.mark.parametrize('office', OFFICES)
def test_three_offices_give_the_same_model(office, tmp_path):
    names = OFFICES[office]
    pipes, walls, fittings = result(convert(drawing(names, tmp_path / 'a.dxf'), setup(names)))
    # Zero é o ramal sem bitola escrita; o trecho depois do joelho segue a do tubo.
    assert pipes == [('cold_water', 25, 4), ('cold_water', 25, 5), ('sanitary', 0, 2), ('sanitary', 100, 4)]
    assert walls == 2
    assert fittings == [('elbow', 'cold_water'), ('tee', 'sanitary')]


def test_without_confirmation_unknown_layers_become_nothing(tmp_path):
    names = OFFICES['cores']
    pipes, walls, fittings = result(convert(drawing(names, tmp_path / 'a.dxf')))
    assert (pipes, walls, fittings) == ([], 0, [])
    rows = {r.name: r for r in survey_drawing(DXFImporter().read(tmp_path / 'a.dxf')).layers}
    assert (rows['Azul claro'].suggested, rows['Azul claro'].length_m, rows['Azul claro'].blocks) == (None, 9, 1)


def test_confirmed_use_wins_over_a_name_the_program_knows(tmp_path):
    names = ('PAREDE', 'H-AF-TB', 'H-ES-TB', 'VIGA', 'TEXTO')
    pipes, walls, _ = result(convert(drawing(names, tmp_path / 'a.dxf'), setup(names)))
    assert {s for s, *_ in pipes} == {'cold_water', 'sanitary'}
    assert (len(pipes), walls) == (4, 2)


def test_office_profile_suggests_the_next_drawing_but_never_decides(tmp_path):
    folder = tmp_path / 'perfis'
    folder.mkdir()
    names = OFFICES['números']
    office_profile(setup(names, office='Escritório B')).save(folder / 'b.json')
    (folder / 'quebrado.json').write_text('{', encoding='utf-8')
    profiles = load_office_profiles(folder)
    assert [p.name for p in profiles] == ['Escritório B']
    renamed = ('HIDR_TUBO_01', 'HID-TUBO-03', 'ARQ-010', 'HID-TX', 'A-90')
    document = DXFImporter().read(drawing(renamed, tmp_path / 'a.dxf'))
    rows = {r.name: r for r in survey_drawing(document, profiles=profiles).layers}
    assert (rows['ARQ-010'].suggested, rows['ARQ-010'].origin) == ('wall', 'office')
    assert (rows['HIDR_TUBO_01'].suggested, rows['HIDR_TUBO_01'].origin) == ('cold_water', 'similar')
    # O número é o que separa um sistema do outro: "TUBO-03" não pode virar "TUBO-02".
    assert rows['HID-TUBO-03'].suggested is None
    assert result(convert(tmp_path / 'a.dxf'))[0] == []


@pytest.mark.parametrize('layer,use', [
    ('HID-AF-TEXTO', 'annotation'), ('02_ESGOTO_PRIMARIO', 'sanitary'), ('Tubulação Pluvial', 'rainwater'), ('xref$0$AGUA FRIA', 'cold_water'),
    ('hid|ESGOTTO', 'sanitary'), ('CAFE', None), ('ESTACIONAMENTO', None), ('PARAFUSO', None)])
def test_layer_name_suggestions(layer, use):
    row = survey_drawing(CadDocument(source_id='x', entities=[CadLine(id='1', layer=layer, start=CadPoint(x=0, y=0), end=CadPoint(x=1, y=0))])).layers[0]
    assert row.suggested == use


def test_confirming_again_adds_to_the_same_office_profile(tmp_path):
    first = save_office_profile(tmp_path, DrawingSetup(confirmed_by='A', office='Água & Cia', layers={'X': 'wall', 'Y': 'beam'}))
    second = save_office_profile(tmp_path, DrawingSetup(confirmed_by='A', office='Água & Cia', layers={'Y': 'column', 'Z': 'sanitary'}))
    assert first == second == tmp_path / 'agua-cia.json'
    assert {r.layer: r.system or r.target for r in load_office_profiles(tmp_path)[0].rules} == {'X': 'wall', 'Y': 'column', 'Z': 'sanitary'}
    assert save_office_profile(tmp_path, DrawingSetup(confirmed_by='A', layers={'X': 'wall'})) is None


def test_plans_drawn_side_by_side_become_stacked_storeys(tmp_path):
    names = OFFICES['cores']
    path = drawing(names, tmp_path / 'a.dxf', floors=((0, 0), (30, 0)))
    survey = survey_drawing(DXFImporter().read(path))
    assert sorted(a.title for a in survey.areas) == ['PLANTA BAIXA 1º PAVIMENTO', 'PLANTA BAIXA 2º PAVIMENTO']
    # As áreas voltam nas unidades do desenho, que aqui é milímetro.
    ground, first = sorted((a.area for a in survey.areas))
    assert ground[2] < 10000 < 29000 < first[0] < 30000
    chosen = setup(names, storeys=[
        {'name': '1º pavimento', 'elevation_m': 3.1, 'height_m': 3, 'area': first, 'common_point': (30000, 0)},
        {'name': 'Térreo', 'elevation_m': 0, 'height_m': 3.1, 'area': ground, 'common_point': (0, 0)}])
    project = convert(path, chosen)
    storeys = {s.id: s.name for s in project.storeys}
    assert list(storeys.values()) == ['Térreo', '1º pavimento']
    pipes = [e for e in project.elements if e.type == 'pipe']
    by_floor = {name: sorted((min(p.x for p in e.path), {p.z for p in e.path}.pop()) for e in pipes if storeys[e.storey_id] == name) for name in storeys.values()}
    assert [x for x, _ in by_floor['Térreo']] == [x for x, _ in by_floor['1º pavimento']]
    assert {z for _, z in by_floor['Térreo']} == {0}
    assert {z for _, z in by_floor['1º pavimento']} == {3.1}
    fittings = [e for e in project.elements if e.type == 'fitting' and storeys[e.storey_id] == '1º pavimento']
    assert fittings and all(e.position.z == pytest.approx(3.1) for e in fittings)


def test_what_is_outside_the_storey_areas_stays_out(tmp_path):
    names = OFFICES['cores']
    path = drawing(names, tmp_path / 'a.dxf', floors=((0, 0), (30, 0)))
    ground = min(a.area for a in survey_drawing(DXFImporter().read(path)).areas)
    project = convert(path, setup(names, storeys=[{'name': 'Térreo', 'elevation_m': 0, 'height_m': 3, 'area': ground}]))
    assert len([e for e in project.elements if e.type == 'pipe']) == 4


@pytest.mark.parametrize('storeys,message', [
    ([{'name': 'A', 'elevation_m': 0, 'height_m': 3}, {'name': 'B', 'elevation_m': 3, 'height_m': 3}], 'sua área'),
    ([{'name': 'A', 'elevation_m': 0, 'height_m': 3, 'area': (0, 0, 5, 5)}, {'name': 'a', 'elevation_m': 3, 'height_m': 3, 'area': (9, 0, 12, 5)}], 'mesmo nome'),
    ([{'name': 'A', 'elevation_m': 0, 'height_m': 3, 'area': (0, 0, 5, 5)}, {'name': 'B', 'elevation_m': 3, 'height_m': 3, 'area': (4, 0, 9, 5)}], 'sobrepõem')])
def test_impossible_storeys_are_refused(storeys, message):
    with pytest.raises(ValueError, match=message):
        DrawingSetup(confirmed_by='Teste', storeys=storeys)


def test_command_line_shows_the_layers_then_uses_the_confirmation(tmp_path, capsys):
    names = OFFICES['cores']
    path = drawing(names, tmp_path / 'rede.dxf')
    base = ['--source', str(path), '--discipline', 'hydraulic', '--output', str(tmp_path / 'out')]
    assert dxf_cli.main(base) == 5
    survey = json.loads((tmp_path / 'out/hydraulic-rede.survey.json').read_text(encoding='utf-8'))
    assert {r['name'] for r in survey['layers']} == set(names)
    (tmp_path / 's.json').write_text(setup(names, storeys=[{'name': 'Subsolo', 'elevation_m': -3, 'height_m': 3}]).model_dump_json(), encoding='utf-8')
    dxf_cli.main([*base, '--confirm-scale', '8000:8', '--scale-confirmed-by', 'Teste', '--setup', str(tmp_path / 's.json')])
    report = json.loads((tmp_path / 'out/hydraulic-rede.validation.json').read_text(encoding='utf-8'))
    assert (report['setup_confirmed_by'], report['setup_layer_count'], report['ignored_by_setup']) == ('Teste', 5, 10)
    assert (report['storeys'][0]['name'], report['storeys'][0]['elevation_m']) == ('Subsolo', -3)
    assert report['pipe_length_m'] == pytest.approx(15)
    assert report['ifcopenshell_valid'] is True
    capsys.readouterr()
