"""Qual código fez a conta: o commit gravado na montagem do instalador ou, no desenvolvimento, o do repositório."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from .. import __version__

PACKAGE = Path(__file__).resolve().parent.parent
BUILD_FILE = PACKAGE / '_build.json'
_COMMIT = re.compile(r'[0-9a-f]{7,40}')


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(['git', *args], cwd=PACKAGE, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def build_identity() -> dict[str, str | bool | None]:
    try:
        commit = str(json.loads(BUILD_FILE.read_text(encoding='utf-8-sig')).get('commit') or '')
    except (OSError, ValueError, AttributeError):
        commit = ''
    if _COMMIT.fullmatch(commit):
        return {'version': __version__, 'commit': commit, 'modified': False}
    commit = _git('rev-parse', 'HEAD')
    return {'version': __version__, 'commit': commit, 'modified': bool(commit and _git('status', '--porcelain', '--untracked-files=no', '.'))}
