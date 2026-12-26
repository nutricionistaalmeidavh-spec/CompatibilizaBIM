"""P0 do roadmap: convertido é do programa, conferido é de uma pessoa."""
import json

from cbim_sdk import CBIMProject
from cbim_sdk.models import Point3D, SourceRef, Wall

from compatibilizabim_core.cad.model import CadDocument, CadLine, CadPoint
from compatibilizabim_core.commercial.workspace import WorkspaceStore
from compatibilizabim_core.desktop.server import DesktopApplication
from compatibilizabim_core.dwg.models import DWGImportDiagnostics
from compatibilizabim_core.intelligence import demote_machine_confirmations
from compatibilizabim_core.pipeline import CADToCBIMPipeline
from compatibilizabim_core.product.import_wizard import build_import_plan
from compatibilizabim_core.product.models import ProjectConfiguration
from compatibilizabim_core.product.profile_learning import CADProfileLearner
from compatibilizabim_core.validation import ProjectValidationEngine, ValidationCase


def _wall(index, action=None, state='auto'):
    return Wall(id=f'w{index}', start=Point3D(x=index, y=0), end=Point3D(x=index, y=3), thickness=.14, height=2.8, confidence=.99,
                review_state=state, source_refs=[SourceRef(source_id='cad', entity_id=f'e{index}', layer='A-WALL')],
                properties={'intelligence_action': action} if action else {})


def _mixed_document():
    lines = [CadLine(id=f'dn{i}', layer='AF_DN25', start=CadPoint(x=i, y=0), end=CadPoint(x=i + 1, y=0)) for i in range(3)]
    # Camada com cara de água quente, sem bitola, conexão ou texto que comprove.
    unknown = [CadLine(id=f'aq{i}', layer='H-AQ-TB', start=CadPoint(x=i * 5, y=9), end=CadPoint(x=i * 5 + 1, y=9 + i)) for i in range(2)]
    return CadDocument(source_id='x', entities=lines + unknown)


def _report(document, **kwargs):
    cad, _, project = CADToCBIMPipeline().run(document, include_fire=False)
    diagnostics = DWGImportDiagnostics(provider='acadsharp', source_path='x', total_entities=5, converted_entities=5)
    case = ValidationCase(name='x', discipline='hydraulic', source_path='x')
    return project, ProjectValidationEngine().validate(
        case, diagnostics, project, canonical_entity_count=len(cad.entities), canonical_document=cad, **kwargs)


def test_conversion_never_marks_an_element_as_reviewed():
    project, report = _report(_mixed_document())
    assert project.elements and all(e.review_state == 'auto' for e in project.elements)
    assert report.human_reviewed_count == 0
    assert report.review_pending_count == report.relevant_elements


def test_report_lists_what_was_left_out_and_counts_it_in_the_rate():
    _, report = _report(_mixed_document())
    assert report.candidate_by_layer == {'H-AQ-TB': 2}
    assert report.recognition_rate < 1
    assert report.recognized_source_entities + 2 == report.eligible_source_entities


def test_old_project_loses_only_the_confirmations_made_by_the_program(tmp_path):
    project = CBIMProject(name='Antigo', elements=[
        _wall(0, 'auto_confirm_candidate', 'confirmed'), _wall(1, 'keep', 'confirmed'), _wall(2, 'auto_confirm_candidate', 'edited')])
    result, demoted = demote_machine_confirmations(project)
    assert demoted == 1
    assert [e.review_state for e in result.elements] == ['auto', 'confirmed', 'edited']
    # Depois que a pessoa confirma na versão nova, a confirmação permanece.
    result.elements[0].review_state = 'confirmed'
    assert demote_machine_confirmations(result) == (result, 0)

    store = WorkspaceStore.create(tmp_path / 'w', project, build_import_plan(['a.dwg'], ProjectConfiguration(project_name='Antigo')))
    assert [e.review_state for e in store.load_project().elements] == ['auto', 'confirmed', 'edited']


def test_learning_ignores_what_the_program_confirmed():
    machine = CBIMProject(name='x', elements=[_wall(i, 'auto_confirm_candidate', 'confirmed') for i in range(3)])
    human = CBIMProject(name='x', elements=[_wall(i, 'high_confidence', 'confirmed') for i in range(3)])
    assert CADProfileLearner().learn(machine)[0].rules == []
    assert [r.layer for r in CADProfileLearner().learn(human)[0].rules] == ['A-WALL']


def test_saving_a_review_records_who_changed_what(tmp_path):
    project = CBIMProject(name='X', elements=[_wall(i) for i in range(3)])
    plan = build_import_plan(['a.dwg'], ProjectConfiguration(project_name='X'))
    store = WorkspaceStore.create(tmp_path / 'w', project, plan)
    app = DesktopApplication(store.root)
    changed = project.model_copy(deep=True)
    changed.elements[0].review_state = changed.elements[1].review_state = 'confirmed'
    app.save_workspace_payload(json.dumps({
        'project': changed.model_dump(mode='json', exclude_computed_fields=True), 'plan': store.load_import_plan().model_dump(mode='json')}).encode())
    entry = app.audit_payload()['items'][-1]
    assert (entry['action'], entry['metadata']['count'], entry['metadata']['element_ids']) == ('review.confirmed', 2, ['w0', 'w1'])
