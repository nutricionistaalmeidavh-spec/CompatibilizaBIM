"""P2 do roadmap: a memória em PDF traz hipóteses, fórmulas, entradas e o commit usado, sem declarar conformidade."""
import json
import re

import pytest

from pypdf import PdfReader

from compatibilizabim_core.commercial.workspace import WorkspaceStore
from compatibilizabim_core.hydraulics import cli
from compatibilizabim_core.memory import build
from compatibilizabim_core.memory.document import CONFORMITY_NOTICE
from compatibilizabim_core.product import ProjectConfiguration, build_import_plan
from test_pipe_network_p1 import Drawing


@pytest.fixture
def workspace(tmp_path):
    d = Drawing()
    for a, b, size in (((0, 0), (6, 0), 32), ((6, 0), (10, 0), 25), ((6, 0), (6, 4), 25)):
        d.pipe(a, b, layer='H-AF-TB', size=f'%%C{size}')
    d.pipe((20, 0), (30, 0), size='%%C100 i=1%')
    d.convert(tmp_path / 'casa.dxf')
    store = WorkspaceStore.create(tmp_path / 'studio-workspace', d.project, build_import_plan(['casa.dxf'], ProjectConfiguration(project_name='Casa #1 $x$ [a]')))
    return store.root


def ask(workspace, body, capsys):
    path = workspace.parent / 'pedido.json'
    path.write_text(json.dumps(body), encoding='utf-8')
    assert cli.main(['--workspace', str(workspace), '--request', str(path)]) == 0
    return json.loads(capsys.readouterr().out)


def water_request(network):
    points = network['points']
    start = min(points, key=lambda i: points[i]['x'])
    ends = [i for i, p in points.items() if p['kind'] == 'end' and i != start]
    return {'source': {'point': start, 'water_level_m': points[start]['z'] + 4}, 'fixtures': [{'point': e, 'kind': 'shower'} for e in ends]}


def test_memory_has_hypotheses_formulas_inputs_and_commit(workspace, capsys, monkeypatch):
    commit = 'a1b2c3d4e5f60718293a4b5c6d7e8f9012345678'
    monkeypatch.setattr('compatibilizabim_core.memory.document.build_identity', lambda: {'version': '9.9', 'commit': commit, 'modified': False})
    network = ask(workspace, {'action': 'network', 'system': 'cold_water'}, capsys)['network']
    answer = ask(workspace, {'action': 'memory', 'system': 'cold_water', 'request': water_request(network)}, capsys)
    assert answer['ok'], answer
    reader = PdfReader(answer['pdf'])
    text = re.sub(r'\s+', ' ', ' '.join(page.extract_text() for page in reader.pages))
    for expected in ('Hipóteses', 'Fórmulas', 'Entradas', 'Resultados', 'Origem dos valores de tabela', commit, 'Q = 0,3', 'EPANET', 'texto ao lado do tubo',
                     'Nível da água', 'Chuveiro ou ducha', re.sub(r'\s+', ' ', CONFORMITY_NOTICE)):
        assert expected in text, expected
    for claim in ('conforme a NBR', 'atende à NBR', 'de acordo com a NBR', 'em conformidade'):
        assert claim.lower() not in text.lower()


def test_sewer_memory_and_reopening_the_last_calculation(workspace, capsys):
    first = ask(workspace, {'action': 'network', 'system': 'sanitary'}, capsys)
    assert first['previous'] is None and first['options']['sewer']
    points = first['network']['points']
    outlet, end = max(points, key=lambda i: points[i]['x']), min(points, key=lambda i: points[i]['x'])
    request = {'outlet': outlet, 'fixtures': [{'point': end, 'kind': 'toilet'}]}
    answer = ask(workspace, {'action': 'memory', 'system': 'sanitary', 'request': request}, capsys)
    text = re.sub(r'\s+', ' ', ' '.join(page.extract_text() for page in PdfReader(answer['pdf']).pages))
    assert 'Bacia sanitária' in text and '1,00%' in text and 'texto do desenho' in text and 'Hunter' in text
    assert ask(workspace, {'action': 'network', 'system': 'sanitary'}, capsys)['previous']['request']['outlet'] == outlet
    # Modelo revisado muda a numeração: o cálculo antigo não volta.
    store = WorkspaceStore(workspace)
    store.save_project(store.load_project().model_copy(update={'name': 'Outro nome'}))
    assert ask(workspace, {'action': 'network', 'system': 'sanitary'}, capsys)['previous'] is None


def test_refused_input_comes_back_in_words(workspace, capsys):
    network = ask(workspace, {'action': 'network', 'system': 'cold_water'}, capsys)['network']
    request = water_request(network)
    answer = ask(workspace, {'action': 'calculate', 'system': 'cold_water', 'request': {**request, 'max_velocity_ms': 90}}, capsys)
    assert not answer['ok'] and 'max_velocity_ms' in answer['error']
    answer = ask(workspace, {'action': 'calculate', 'system': 'hot_water', 'request': request}, capsys)
    assert not answer['ok'] and 'não tem tubos' in answer['error']


def test_commit_comes_from_the_installer_or_from_the_repository(tmp_path, monkeypatch):
    stamp = tmp_path / '_build.json'
    monkeypatch.setattr(build, 'BUILD_FILE', stamp)
    assert re.fullmatch('[0-9a-f]{40}', build.build_identity()['commit'])
    stamp.write_text(json.dumps({'commit': 'f' * 40}), encoding='utf-8-sig')
    assert build.build_identity() == {'version': build.__version__, 'commit': 'f' * 40, 'modified': False}
