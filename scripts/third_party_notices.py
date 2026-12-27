"""Monta o arquivo de avisos de licença do instalador a partir do que está instalado de verdade.

A montagem para se aparecer uma dependência GPL ou AGPL que ninguém avaliou.
"""
from __future__ import annotations

import argparse
import importlib.metadata as metadata
import json
import re
import sys
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
TEXTS = Path(__file__).with_name('licencas')
LICENSE_FILE = re.compile(r'(^|/)(licen[cs]es?|copying|notice|authors)([^/]*)$', re.I)
FORBIDDEN = re.compile(r'\bA?GPL|GNU (Affero )?General Public', re.I)
# Avaliados: a exceção do PyInstaller libera programas de qualquer licença; do pacote de hooks,
# só os de execução entram no programa, e esses são Apache-2.0.
REVIEWED = {'pyinstaller', 'pyinstaller-hooks-contrib'}
# Sem licença nos metadados, mas com o texto dela no pacote, que foi lido.
READ = {'structuralcodes': 'Apache-2.0'}
OWN = {'compatibilizabim-core', 'cbim-sdk'}
STATIC = [
    ('ACadSharp', '3.8.0', 'MIT', 'https://github.com/DomCR/ACadSharp', ['ACadSharp-LICENSE.txt'], 'Lê o DWG.'),
    ('.NET Runtime', '8', 'MIT', 'https://github.com/dotnet/runtime', ['dotnet-LICENSE.txt'], 'Vai dentro do leitor de DWG.'),
    ('EPANET', '2.2', 'MIT', 'https://github.com/OpenWaterAnalytics/EPANET', ['EPANET-LICENSE.txt'], 'Vai dentro do WNTR.'),
    ('Typst, com as fontes Libertinus, New Computer Modern e DejaVu', '0.15', 'Apache-2.0, OFL-1.1, GUST e Bitstream Vera', 'https://github.com/typst/typst', ['typst-NOTICE.txt'], 'Monta a memória em PDF.'),
    ('IfcOpenShell e IfcTester', '0.8.5', 'LGPL-3.0-or-later', 'https://github.com/IfcOpenShell/IfcOpenShell', ['LGPL-3.0.txt'],
     'Ficam como arquivos soltos em resources/runtime/_internal/ifcopenshell e ifctester. Você pode trocar essas pastas por outra versão compatível.'),
    ('Open CASCADE Technology', '7.8', 'LGPL-2.1 com exceção', 'https://github.com/Open-Cascade-SAS/OCCT', ['LGPL-2.1.txt', 'OCCT-exception.txt'], 'Vai dentro do arquivo binário do IfcOpenShell.'),
    ('CGAL', '', 'LGPL-3.0-or-later e GPL-3.0-or-later', 'https://github.com/CGAL/cgal', ['GPL-3.0.txt'],
     'Vai dentro do arquivo binário do IfcOpenShell publicado no PyPI, com os pacotes Nef_3 e Polygon_mesh_processing, que são GPL.'),
    ('Electron e Chromium', '', 'MIT, BSD e outras', 'https://github.com/electron/electron', [], 'Os textos completos estão em LICENSE.electron.txt e LICENSES.chromium.html, na pasta do programa.'),
]


def key(name: str) -> str:
    return re.sub(r'[-_.]+', '-', name).lower()


def python_packages() -> dict[str, metadata.Distribution]:
    core = tomllib.loads((ROOT / 'integrations/cbim-2.1.0/compatibilizabim-core/pyproject.toml').read_text(encoding='utf-8'))
    lines = (ROOT / 'modules/compatibilizabim-requirements.txt').read_text(encoding='utf-8').splitlines()
    waiting = [Requirement(r) for r in core['project']['dependencies']]
    waiting += [Requirement(r) for r in lines if r.strip() and not r.startswith('#')] + [Requirement('pyinstaller')]
    found: dict[str, metadata.Distribution] = {}
    while waiting:
        requirement = waiting.pop()
        if key(requirement.name) in found or key(requirement.name) in OWN or requirement.marker and not requirement.marker.evaluate({'extra': ''}):
            continue
        try:
            dist = metadata.distribution(requirement.name)
        except metadata.PackageNotFoundError:
            raise SystemExit(f'{requirement.name} não está instalado: sem ele o arquivo de avisos sai incompleto.') from None
        found[key(requirement.name)] = dist
        waiting += [Requirement(r) for r in dist.requires or []]
    # O IfcTester entra sem as dependências que declara.
    found['ifctester'] = metadata.distribution('ifctester')
    # O structuralcodes também, para o MeshPy (Triangle e TetGen) não entrar no programa.
    found['structuralcodes'] = metadata.distribution('structuralcodes')
    if 'meshpy' in found:
        raise SystemExit('O MeshPy entrou na lista de dependências. Ele traz código AGPL e código que proíbe uso comercial.')
    return found


def python_license(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    if meta.get('License-Expression'):
        return meta['License-Expression']
    classifiers = [c.split(' :: ')[-1] for c in meta.get_all('Classifier') or [] if c.startswith('License ::') and c.count('::') > 1]
    text = (meta.get('License') or '').strip().splitlines()
    return ' e '.join(classifiers) or (text[0] if text else READ.get(key(meta['Name']), 'não declarada'))


def python_texts(dist: metadata.Distribution) -> list[tuple[str, str]]:
    rows = []
    for file in dist.files or []:
        if LICENSE_FILE.search(str(file)) and not str(file).endswith(('.py', '.pyc')):
            path = Path(str(dist.locate_file(file)))
            if path.is_file():
                rows.append((path.name, path.read_text(encoding='utf-8', errors='replace')))
    return rows


def node_packages(modules: Path) -> dict[str, tuple[Path, dict]]:
    app = json.loads((modules.parent / 'package.json').read_text(encoding='utf-8'))
    found, waiting = {}, [(name, modules) for name in app['dependencies']]
    while waiting:
        name, base = waiting.pop()
        places = [base, *(p / 'node_modules' for p in base.parents if p.is_relative_to(modules.parent)), modules]
        folder = next((p / name for p in places if (p / name / 'package.json').is_file()), None)
        if folder is None:
            continue  # Dependência opcional de outro sistema.
        if str(folder) in found:
            continue
        package = json.loads((folder / 'package.json').read_text(encoding='utf-8'))
        found[str(folder)] = (folder, package)
        waiting += [(n, folder / 'node_modules') for n in package.get('dependencies') or {}]
    return found


def node_license(package: dict) -> str:
    value = package.get('license') or package.get('licenses') or 'não declarada'
    if isinstance(value, list):
        return ' ou '.join(v.get('type', '') if isinstance(v, dict) else str(v) for v in value)
    return value.get('type', '') if isinstance(value, dict) else str(value)


def only_forbidden(expression: str) -> bool:
    """"MIT OR GPL" pode ser usado como MIT; LGPL não é GPL."""
    choices = re.split(r'\s+(?:OR|ou)\s+', expression)
    return all(FORBIDDEN.search(re.sub(r'L(esser )?GPL|Lesser General Public', '', c)) for c in choices)


def build(modules: Path) -> tuple[str, list[str]]:
    rows, problems = [], []
    for name, dist in sorted(python_packages().items()):
        if name in {'ifcopenshell', 'ifctester', 'typst'}:
            continue  # Já estão na lista fixa, com os textos.
        rows.append((dist.metadata['Name'], dist.version, python_license(dist), dist.metadata.get('Home-page') or '', python_texts(dist), 'Python'))
        if only_forbidden(rows[-1][2]) and name not in REVIEWED:
            problems.append(f'{name} {dist.version}: {rows[-1][2]}')
    for folder, package in sorted(node_packages(modules).values(), key=lambda p: p[1]['name']):
        texts = [(f.name, f.read_text(encoding='utf-8', errors='replace')) for f in sorted(folder.iterdir()) if f.is_file() and LICENSE_FILE.search(f.name) and f.suffix not in {'.js', '.ts'}]
        rows.append((package['name'], package.get('version', ''), node_license(package), package.get('homepage') or '', texts, 'Tela'))
        if only_forbidden(rows[-1][2]):
            problems.append(f'{package["name"]} {package.get("version")}: {rows[-1][2]}')
    base = Path(sys.base_prefix)
    python_text = next((p for p in (base / 'LICENSE.txt', base / 'LICENSE', Path(json.__file__).parent.parent / 'LICENSE.txt') if p.is_file()), None)
    rows.append(('Python', sys.version.split()[0], 'PSF-2.0', 'https://www.python.org', [('LICENSE.txt', python_text.read_text(encoding='utf-8', errors='replace'))] if python_text else [], 'Python'))
    static = [(n, v, l, u, [(t, (TEXTS / t).read_text(encoding='utf-8')) for t in files], note) for n, v, l, u, files, note in STATIC]
    out = ['AVISOS DE LICENÇA DE TERCEIROS', '', 'O CompatibilizaBIM usa os programas abaixo. Cada um continua com a licença e os autores dele.', '', 'LISTA', '']
    everything = [*static, *rows]
    out += [f'- {n}{" " + v if v else ""}: {l}' for n, v, l, *_ in everything]
    seen: dict[str, str] = {}
    for n, v, l, url, texts, note in everything:
        out += ['', '=' * 80, f'{n} {v}'.strip(), f'Licença: {l}', *([url] if url else []), *([note] if note not in {'Python', 'Tela'} else []), '=' * 80]
        if not texts and note in {'Python', 'Tela'}:
            out.append('O pacote não traz o texto da licença; vale a licença declarada acima.')
        for file, text in texts:
            text = text.strip()
            if text in seen:
                out += ['', f'[{file}] Texto igual ao de {seen[text]}.']
            else:
                seen[text] = n
                out += ['', f'[{file}]', text]
    return '\n'.join(out) + '\n', problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--node-modules', default=str(ROOT / 'app/node_modules'))
    args = parser.parse_args()
    text, problems = build(Path(args.node_modules).resolve())
    if problems:
        print('Licença que não pode ir no instalador:\n' + '\n'.join(problems), file=sys.stderr)
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding='utf-8-sig', newline='\r\n')
    print(f'{out}: {len(text)} letras')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
