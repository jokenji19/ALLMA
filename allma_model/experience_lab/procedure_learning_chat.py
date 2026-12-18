"""Collect scoped observations for procedure learning in the ordinary chat."""

from fractions import Fraction
import re
import sqlite3
from uuid import uuid4

from allma_model.utils.exact_calculation import terminating_decimal

from .procedure_composition import _distinguishing_case
from .procedure_experiment import ProcedureStore
from .procedures import ComposedProcedure, Inputs, Procedure, condition_options


_NUMBER = r'[0-9]{1,7}(?:[.,][0-9]{1,5})?'
_BALANCE = r'(?:quando|con)\s+(?:il\s+)?saldo\s+(?:(?:è|di)\s+)?'
_PAIR = rf'([0-9]{{1,7}})\s*,?\s*(?:ottengo|il risultato è)\s+({_NUMBER})'
_EXAMPLES = re.compile(rf'(?:allma\s*[,.:]?\s*)?{_BALANCE}{_PAIR}\s*(?:[,;]\s*(?:mentre\s+)?|\s+e\s+)'
                       rf'(?:{_BALANCE}|quando\s+è\s+){_PAIR}[.!]?', re.I)
_RESULT = re.compile(rf'(?:(?:ottengo|il risultato è)\s+)?({_NUMBER})[.!]?', re.I)
_RESUME = re.compile(r'(?:riprendi|continua)\s+(?:la\s+)?verifica(?:\s+di\s+(Orion-[a-f0-9]{8}))?[.!]?', re.I)
_CANCEL = re.compile(r'(?:annulla|interrompi)\s+(?:la\s+)?verifica[.!]?', re.I)


def _number(text):
    return Fraction(text.replace(',', '.'))


def _display(value):
    number = Fraction(value)
    return (terminating_decimal(number) or str(number)).replace('.', ',')


def _reply(text, session=None):
    decision = {'source': 'procedure_learning', 'phase': session['phase'] if session else 'unavailable'}
    if session:
        decision.update(name=session['name'], session=session['id'], question=session.get('question'),
                        candidates=len(session['candidates']), confirmations=len(session['confirmation']))
    return (text, 'deduction_clarification', []), decision


def _record(session, values, total, kind):
    number = len(session['observed']) + len(session['confirmation']) + 1
    return {'values': values.document(), 'total': str(total), 'source': 'user_report',
            'reference': f"chat:{session['id']}:{kind}:{number}"}


def _session(name, conversation, candidates, *, rate=None, target=None):
    return {'id': uuid4().hex, 'name': name, 'conversation': conversation, 'target': target, 'rate': rate,
            'candidates': [method.document() for method in candidates], 'observed': [], 'confirmation': [],
            'known': [], 'phase': 'distinguish', 'question': None, 'queue': []}


def _used(session):
    return {Inputs(**row['values']) for row in [*session['observed'], *session['confirmation']]} | {
        Inputs(**values) for values in session['known']}


def _balance_examples(match, conversation):
    examples = [(int(balance), _number(total)) for balance, total in zip(match.groups()[::2], match.groups()[1::2])]
    if len({balance for balance, _ in examples}) != len(examples) or any(not 0 < balance <= 1_000_000 for balance, _ in examples):
        return None, None, 'Servono due saldi iniziali diversi, interi e positivi.'
    rates = {abs(total - balance) * 100 / balance for balance, total in examples if total != balance}
    if len(rates) != 1:
        return None, None, 'Indicami due esiti della stessa variazione percentuale, compreso almeno un caso in cui il saldo cambia.'
    rate, = rates
    if rate.denominator != 1 or not 1 <= rate <= 100:
        return None, None, 'Per questa verifica mi servono esempi con una percentuale intera tra 1 e 100.'
    rate = int(rate)
    candidates = [Procedure('add', 'add', 'fixed_then_current', *guard) for guard in condition_options()]
    examples = [(Inputs(balance, 0, 0, rate), expected) for balance, expected in examples]
    candidates = [method for method in candidates if all(Fraction(method.run(values)['total']) == expected
                                                          for values, expected in examples)]
    state = _session('Orion-' + uuid4().hex[:8].upper(), conversation, candidates, rate=rate)
    for values, total in examples:
        state['observed'].append(_record(state, values, total, 'esempio'))
    return state, candidates, None


def _existing_candidates(store, state, owner):
    if state['target'] is None:
        return [Procedure(**plan) for plan in state['candidates']], None
    study = store.lookup(state['name'], owner=owner)
    if not study or study['status'] != 'blocked_revalidation' or study['revision'] != state['target']:
        return [], None
    dependency = study['revalidation']['candidate']['dependency']
    prefix = store.verified_prefix(store.lookup(dependency['name']), dependency['revision'])
    if prefix is None:
        return [], None
    return [ComposedProcedure(dependency['name'], dependency['revision'], prefix, plan['comparison'],
                              plan['threshold'], plan['conditional']) for plan in state['candidates']], study


def _open_orion(store, owner, name, conversation):
    study = store.lookup(name, owner=owner)
    if not study or study['status'] != 'blocked_revalidation':
        return None, []
    review = study['revalidation']
    alternative = review.get('alternative') or {}
    if alternative.get('status') != 'ambiguous' or len(alternative.get('remaining') or ()) < 2:
        return None, []
    state = _session(name, conversation, (), target=study['revision'])
    state['candidates'] = alternative['remaining']
    known = [row['values'] for row in [*study['formation'], *study['validation'], *study['comparison']['holdout']]]
    known.extend(case['evidence']['values'] for case in review['cases'])
    known.extend(step['evidence']['values'] for step in alternative.get('distinguishing', []) if step['evidence'])
    state['known'] = known
    candidates, _ = _existing_candidates(store, state, owner)
    return state if candidates else None, candidates


def _confirmation_values(method, used, rate):
    threshold = method.threshold
    samples = ([value for balance in balances if (value := Inputs(balance, 0, 0, rate)) not in used][:4]
               for balances in (range(threshold - 1, 0, -1), range(threshold, threshold + len(used) + 4)))
    lower, upper = samples
    return [value.document() for value in [*lower, *upper]] if len(lower) == len(upper) == 4 else []


def _next_question(state, candidates, prefix=''):
    state['candidates'] = [method.document() for method in candidates]
    if not candidates:
        state.update(phase='refuted', question=None)
        return prefix + 'Gli esiti non confermano nessuna delle procedure considerate. Orion resta bloccato.'
    if len(candidates) > 1:
        proposal = _distinguishing_case(candidates, _used(state), rate=state['rate'])
        if proposal is None:
            state.update(phase='refuted', question=None)
            return prefix + 'Restano più procedure compatibili. Orion resta bloccato finché non ho un riscontro che le distingua.'
        values, _ = proposal
        state.update(phase='distinguish', question=uuid4().hex, values=values.document())
        return prefix + _prompt(state)
    if not state['queue']:
        state['queue'] = _confirmation_values(candidates[0], _used(state), state['rate'] or 5)
        if not state['queue']:
            state.update(phase='refuted', question=None)
            return prefix + 'Non ho abbastanza casi nuovi per la conferma. Orion resta bloccato.'
        prefix += 'Resta una sola ipotesi. La verificherò su otto casi nuovi prima di attivarla. '
    state.update(phase='confirm', question=uuid4().hex, values=state['queue'][len(state['confirmation'])])
    return prefix + _prompt(state)


def _prompt(state):
    values = state['values']
    scenario = f"Con saldo {values['initial']} e tasso condizionale del {values['conditional_rate']}%, che risultato ottieni?"
    if state['phase'] == 'distinguish':
        return f"Restano {len(state['candidates'])} procedure compatibili. {scenario}"
    return f"Prova indipendente {len(state['confirmation']) + 1}/8. {scenario}"


def _completed_study(state, method, owner, prior):
    document = method.document()
    verification = {'status': 'verified', 'selected': document, 'trials': [{'plan': document, 'counterexamples': []}]}
    metadata = {'status': 'active', 'plan': document, 'verification': verification,
                'validation': state['confirmation'], 'user_observations': True, 'owner': owner,
                'user_evidence': [row['reference'] for row in state['observed']]}
    if prior:
        review = prior['revalidation']
        alternative = {**review['alternative'], 'status': 'verified', 'remaining': [document]}
        return {**prior, **metadata, 'revision': prior['revision'] + 1, 'source': document['dependency'],
                'revalidation': {**review, 'alternative': alternative}}
    return {'schema': 1, 'name': state['name'], 'revision': 1, 'family': 'balance_condition',
            'automatic': False, 'observed_rate': state['rate'], 'formation': state['observed'], **metadata}


def _learn(message, history, store, owner, conversation):
    text = message.strip()
    start = _EXAMPLES.fullmatch(text)
    resume = _RESUME.fullmatch(text)
    cancel = _CANCEL.fullmatch(text)
    answer = _RESULT.fullmatch(text)
    if not (start or resume or cancel or answer):
        return None
    latest = (history[-1].metadata or {}).get('decision', {}) if history and history[-1].role == 'assistant' else {}
    if answer and latest.get('source') != 'procedure_learning':
        return None
    previous = store.dialogue(owner)
    pending = previous and previous.get('question') is not None
    if cancel:
        if not pending or previous['conversation'] != conversation:
            return _reply('Non c’è una verifica in corso in questa chat.')
        state = {**previous, 'phase': 'cancelled', 'question': None}
        store.save_dialogue(owner, state, previous)
        return _reply('Ho interrotto la verifica. La procedura non è stata attivata.', state)

    if start or resume:
        name = 'Orion-' + resume[1][6:].upper() if resume and resume[1] else None
        if pending:
            if start or (name and name != previous['name']):
                return _reply(f"È già in corso la verifica di {previous['name']}. Scrivi «Riprendi la verifica» per continuarla.")
            state = {**previous, 'conversation': conversation}
            candidates, _ = _existing_candidates(store, state, owner)
            if not candidates:
                state.update(phase='refuted', question=None)
                store.save_dialogue(owner, state, previous)
                return _reply('La revisione necessaria non è più disponibile. Orion resta bloccato.', state)
            store.save_dialogue(owner, state, previous)
            return _reply('Riprendo la verifica salvata. ' + _prompt(state), state)
        if start:
            state, candidates, error = _balance_examples(start, conversation)
            if error:
                return _reply(error)
        elif name:
            state, candidates = _open_orion(store, owner, name, conversation)
            if state is None:
                return _reply('Non trovo una verifica ambigua da riprendere per questa procedura.')
        else:
            return _reply('Non c’è una verifica salvata da riprendere. Per riprenderne una dal Laboratorio, indica il nome di Orion.')
        result = _next_question(state, candidates)
        store.save_dialogue(owner, state, previous)
        return _reply(result, state)

    if (not pending or previous['conversation'] != conversation or latest.get('session') != previous['id']
            or latest.get('question') != previous['question']):
        return None
    state = {**previous, 'observed': list(previous['observed']), 'confirmation': list(previous['confirmation'])}
    candidates, prior = _existing_candidates(store, state, owner)
    values = Inputs(**state['values'])
    total = _number(answer[1])
    matches = [method for method in candidates if (result := method.run(values)) and Fraction(result['total']) == total]
    if state['phase'] == 'distinguish':
        state['observed'].append(_record(state, values, total, 'distinzione'))
        rejected = len(candidates) - len(matches)
        reply = _next_question(state, matches, f"Il tuo riscontro esclude {rejected} ipotesi. " if candidates else '')
        store.save_dialogue(owner, state, previous)
        return _reply(reply, state)

    state['confirmation'].append(_record(state, values, total, 'conferma'))
    if not matches:
        state.update(phase='refuted', question=None, candidates=[])
        store.save_dialogue(owner, state, previous)
        return _reply('Questo esito è in conflitto con l’ipotesi rimasta. Orion resta bloccato.', state)
    if len(state['confirmation']) < 8:
        reply = _next_question(state, matches)
        store.save_dialogue(owner, state, previous)
        return _reply(reply, state)
    state.update(phase='verified', question=None)
    study = _completed_study(state, matches[0], owner, prior)
    store.save_dialogue(owner, state, previous, study=study, previous_study=prior)
    return _reply(f"I tuoi otto riscontri coincidono con l’ipotesi. Ho attivato {state['name']} per questa procedura.", state)


def procedure_learning_reply(message, history, directory, owner, conversation):
    if len(message) > 400:
        return None
    try:
        return _learn(message, history, ProcedureStore(directory), owner, conversation)
    except (OSError, sqlite3.Error, ValueError):
        return _reply('Non riesco ad aggiornare la verifica salvata. Puoi riaprirla con «Riprendi la verifica».')
