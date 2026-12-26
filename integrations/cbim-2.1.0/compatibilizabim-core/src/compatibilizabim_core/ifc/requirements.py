"""Confere o IFC contra os requisitos do cliente, num arquivo IDS da buildingSMART."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

MINIMUM_IDS = Path(__file__).with_name('requisitos-minimos.ids')
MAX_LISTED = 200
IFCTESTER_MISSING = ('O IfcTester não está disponível, então os requisitos não foram conferidos. '
                     'Em desenvolvimento, execute: python -m pip install --no-deps "ifctester==0.8.5"')


class RequirementModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class RequirementFailure(RequirementModel):
    global_id: str
    name: str | None = None
    ifc_class: str
    reason: str


class RequirementResult(RequirementModel):
    name: str
    description: str | None = None
    # Falso quando nenhuma peça do modelo entra na regra: não passou nem falhou.
    applicable: int
    passed: int
    status: str
    requirements: list[str] = Field(default_factory=list)
    failure_count: int = 0
    failures: list[RequirementFailure] = Field(default_factory=list)


class RequirementReport(RequirementModel):
    source: str
    title: str | None = None
    results: list[RequirementResult] = Field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and all(r.status != 'failed' for r in self.results)


_REASONS = {
    'The property set does not contain the required property': 'A propriedade pedida não foi informada',
    'The required property set does not exist': 'O conjunto de propriedades pedido não existe',
    'The entity has no material': 'Sem material informado',
    'The entity has no classification': 'Sem classificação',
    'The entity has no relationship': 'Não pertence ao grupo ou conjunto pedido',
    'The required attribute did not exist': 'O atributo pedido não existe',
}


def _reason(text: str) -> str:
    if text in _REASONS:
        return _REASONS[text]
    if text.startswith('The attribute value '):
        return f'O valor {text.split(chr(34))[1] if chr(34) in text else ""} não atende ao requisito'.replace('  ', ' ')
    return text


def check_requirements(ifc_path: str | Path, ids_path: str | Path | None = None) -> RequirementReport:
    path = Path(ids_path) if ids_path else MINIMUM_IDS
    source = path.name if ids_path else 'Requisitos mínimos do CompatibilizaBIM'
    try:
        import ifcopenshell
        from ifctester import ids
    except ImportError:
        return RequirementReport(source=source, error=IFCTESTER_MISSING)
    try:
        specs = ids.open(str(path), validate=True)
    except Exception as exc:  # noqa: BLE001 - o arquivo é do cliente e pode falhar de muitos jeitos
        return RequirementReport(source=source, error=f'O arquivo IDS não pôde ser lido: {str(exc).splitlines()[0][:300]}')
    model = ifcopenshell.open(str(ifc_path))
    specs.validate(model)
    results = []
    for spec in specs.specifications:
        applicable = list(spec.applicable_entities)
        failures, failed = [], Counter()
        for requirement in spec.requirements:
            for item in requirement.failures:
                element = item['element']
                failed[element.id()] += 1
                failures.append(RequirementFailure(global_id=getattr(element, 'GlobalId', '') or '', name=getattr(element, 'Name', None),
                                                   ifc_class=element.is_a(), reason=_reason(str(item['reason']))))
        ok = spec.status is True
        status = 'passed' if ok and applicable else 'not_applicable' if ok or (not applicable and spec.minOccurs == 0) else 'failed'
        results.append(RequirementResult(
            name=spec.name, description=getattr(spec, 'description', None), applicable=len(applicable), passed=len(applicable) - len(failed), status=status,
            requirements=[r.to_string('requirement', spec, r) for r in spec.requirements], failure_count=len(failures), failures=failures[:MAX_LISTED]))
    return RequirementReport(source=source, title=specs.info.get('title'), results=results)
