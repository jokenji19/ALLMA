import json
from types import SimpleNamespace
from threading import Event

import pytest

from allma_model.ui.workflow_controller import WorkflowController
from allma_model.workflow.dialogue import respond


@pytest.fixture
def linked(tmp_path):
    session = SimpleNamespace(conversation_id='A')
    bridge = SimpleNamespace(core=SimpleNamespace(db_path=tmp_path/'local.db'), chat_session=session,
                             call_js_function=lambda key, data: json.loads(data))
    controller = WorkflowController(bridge)
    controller._perform('workflow_create', {'title': 'Offerte'})
    controller.observe('Prima offerta', 'schermo')
    controller._perform('workflow_keep', {'event':controller.observation['event'], 'amount':'99,99'})
    controller.observe('Seconda offerta', 'fotocamera')
    controller._perform('workflow_keep', {'event':controller.observation['event'], 'amount':'105,09'})
    controller._perform('workflow_link', {'conversation':'A', 'id':controller.work_id})
    turn = SimpleNamespace(conversation_id='A', voice_delivery=False, cancelled=Event())
    return controller, turn


def test_cross_surface_proposals_are_bound_to_the_actual_revision(linked):
    controller, turn = linked
    get = lambda: controller.store.get(controller.work_id)
    before = get()
    assert '5,10 €' in controller.dialogue(turn, 'Confronta gli importi.')
    turn.voice_delivery = True
    assert '85,00' in controller.dialogue(turn, 'Correggi il secondo importo a ottantacinque euro')
    token = controller.proposal[0]
    assert before == get()
    with pytest.raises(ValueError):
        controller._confirm({'token': 'inventato'})
    controller._confirm({'token':token})
    assert get()['items'][1]['text'] == 'Seconda offerta'
    assert '14,99 €' in controller.dialogue(turn, 'Quanto risparmio scegliendo il secondo?')
    assert 'in più' in controller.dialogue(turn, 'Quanto risparmio con il primo?')
    with pytest.raises(ValueError):
        controller._confirm({'token':token})
    with pytest.raises(ValueError):
        controller.store.approve(controller.work_id, before['revision'],
                                 controller.store.preview_digest(controller.store.preview(before)))
    assert 'conferma' in controller.dialogue(turn, 'Aggiungi al percorso: consegna inclusa')
    token = controller.proposal[0]
    controller._confirm({'token': token})
    assert get()['items'][-1]['source'] == 'voce'
    assert '14,99 €' in controller.dialogue(turn, 'Dove eravamo rimasti?')


def test_conflicting_changes_switch_and_cancel_never_write(linked):
    controller, turn = linked
    assert controller.dialogue(turn, 'Come funzionano i motori?') is None
    turn.cancelled.set()
    controller.dialogue(turn, 'Correggi il primo a 50')
    assert not controller.proposal
    turn.cancelled.clear()
    controller.dialogue(turn, 'Correggi il primo a 50')
    key = controller.work_id
    token = controller.proposal[0]
    controller.store.add(key, 'altra voce', 'utente', 'user-change')
    with pytest.raises(ValueError):
        controller._confirm({'token': token})
    controller._emit()
    assert not controller.proposal
    turn.conversation_id = 'B'
    assert controller.dialogue(turn, 'Confronta gli importi') is None
    controller._perform('workflow_create', {'title':'Altro'})
    assert not controller.link and not controller.proposal
    assert controller.store.get(key)['items'][0]['amount'] == '99.99'


def test_unconfirmed_amounts_and_spoken_ambiguity(linked):
    controller, turn = linked
    work = controller.store.get(controller.work_id)
    for value in ('85 o 75', '7,123', '50 euro e poi esporta', '9999999999'):
        assert respond(work, 'Correggi il secondo a '+value)[1] is None
    assert respond(work,'Correggi il primo a 79,03 euro')[1].amount == '79.03'
    assert respond(work,'Salva il riepilogo')[0] is None
    assert respond(work,'Aggiungi al percorso: demo')[1].source == 'chat'
    work['items'][0]['amount'] = ''
    assert 'risparmi' not in respond(work,'Quanto risparmio?')[0]


def test_model_sees_only_a_selected_revision_on_explicit_analysis(linked):
    controller, turn = linked
    assert controller.dialogue(turn, 'Riassumi un articolo sul mare') is None
    assert not getattr(turn, 'local_material', None)
    assert controller.dialogue(turn, 'Analizza la voce 2 del percorso') is None
    material = json.loads(turn.local_material)
    assert len(material['voci']) == 1
    assert material['voci'][0]['importo_confermato'] == '105.09'
    assert material['voci'][0]['testo'] == 'Seconda offerta'
    assert '99.99' not in turn.local_material
    assert controller.proposal is None
    controller.store.add(controller.work_id, 'x' * 3000, 'utente', 'large')
    assert 'voci' in controller.dialogue(turn, 'Analizza le note del percorso')
    assert 'Controlla' in controller.dialogue(turn, 'Riassumi le voci 1 e 20 del percorso')
