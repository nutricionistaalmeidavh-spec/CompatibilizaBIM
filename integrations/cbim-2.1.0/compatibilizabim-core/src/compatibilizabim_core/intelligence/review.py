"""Conferido é só o que uma pessoa conferiu."""
from __future__ import annotations

from cbim_sdk import CBIMProject

# Versões anteriores gravavam ``confirmed`` sozinhas quando a nota passava de 97%.
LEGACY_AUTO_ACTION = 'auto_confirm_candidate'
HIGH_CONFIDENCE_ACTION = 'high_confidence'


def demote_machine_confirmations(project: CBIMProject) -> tuple[CBIMProject, int]:
    """Devolve para "pendente" o que o programa confirmou sozinho em projeto antigo.

    O projeto antigo não registra quem confirmou. Na dúvida, a peça volta para a
    revisão: refazer um clique custa menos que tratar palpite como conferência.
    """
    legacy = [e for e in project.elements if e.properties.get('intelligence_action') == LEGACY_AUTO_ACTION]
    if not legacy:
        return project, 0
    result = project.model_copy(deep=True)
    demoted = 0
    for element in result.elements:
        if element.properties.get('intelligence_action') != LEGACY_AUTO_ACTION:
            continue
        element.properties['intelligence_action'] = HIGH_CONFIDENCE_ACTION
        if element.review_state == 'confirmed':
            element.review_state = 'auto'
            demoted += 1
    if demoted:
        result.metadata['machine_confirmations_demoted'] = demoted
    return result, demoted
