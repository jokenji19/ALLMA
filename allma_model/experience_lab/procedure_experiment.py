"""Persist a laboratory procedure and test it against a separate synthetic evaluator."""

from contextlib import closing
from fractions import Fraction
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random, SystemRandom
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from allma_model.utils import quantitative_reasoning, quantity_sequence

from . import procedures
from .procedures import ComposedProcedure, Inputs, Observation, Procedure, THRESHOLDS


def _encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


class ProcedureStore:
    def __init__(self, directory):
        self.path = Path(directory) / 'procedures.sqlite3'

    def _read(self, column, name=None):
        if not self.path.is_file():
            return None
        with closing(sqlite3.connect(f'{self.path.resolve().as_uri()}?mode=ro', uri=True)) as db:
            return self._row(db, column, name)

    @staticmethod
    def _row(db, column, name):
        # Column names come only from internal readers.
        row = (db.execute(f'SELECT {column} FROM studies ORDER BY rowid DESC LIMIT 1').fetchone()
               if name is None else db.execute(f'SELECT {column} FROM studies WHERE name=?', (name,)).fetchone())
        return json.loads(row[0]) if row else None

    def latest(self):
        if not self.path.is_file():
            return None
        with closing(sqlite3.connect(f'{self.path.resolve().as_uri()}?mode=ro', uri=True)) as db:
            for raw, in db.execute('SELECT snapshot FROM studies ORDER BY rowid DESC'):
                snapshot = json.loads(raw)
                if snapshot.get('owner') is None:
                    return snapshot
        return None

    def evaluator(self, name):
        return self._read('evaluator', name)

    def lookup(self, name, *, owner=None):
        if not isinstance(name, str) or not name or len(name) > 40:
            raise ValueError('Nome della procedura non valido')
        snapshot = self._read('snapshot', name)
        return snapshot if snapshot and snapshot.get('owner') in (None, owner) else None

    @staticmethod
    def verified_prefix(snapshot, revision):
        if (snapshot and snapshot['status'] == 'active' and snapshot['revision'] == revision
                and snapshot.get('family') == 'two_steps' and snapshot['verification']['status'] == 'verified'
                and snapshot['plan'] == snapshot['verification']['selected']):
            return Procedure(**snapshot['plan'])
        return None

    @classmethod
    def _composition(cls, db, plan):
        dependency = plan['dependency']
        source = cls._row(db, 'snapshot', dependency['name'])
        prefix = cls.verified_prefix(source, dependency['revision'])
        if prefix:
            return ComposedProcedure(dependency['name'], dependency['revision'], prefix, plan['comparison'],
                                     plan['threshold'], plan['conditional'])
        return None

    def display(self, snapshot):
        if snapshot and snapshot['status'] == 'active' and snapshot.get('family') == 'composition':
            dependency = snapshot['plan']['dependency']
            if not self.verified_prefix(self.lookup(dependency['name']), dependency['revision']):
                return {**snapshot, 'status': 'blocked_dependency'}
        return snapshot

    @classmethod
    def _index_snapshot(cls, db, snapshot):
        name = snapshot['name']
        verification = snapshot.get('verification') or {}
        plan = snapshot.get('plan')
        db.execute('DELETE FROM procedure_routes WHERE name=?', (name,))
        if (not snapshot.get('automatic', True) or snapshot['status'] != 'active'
                or verification.get('status') != 'verified' or not isinstance(plan, dict)
                or plan != verification.get('selected')):
            return
        source = None
        if snapshot.get('family') == 'composition':
            method = cls._composition(db, plan)
            if method is None:
                return
            source = method.source
            route = method.routing_plan()
        else:
            route = Procedure(**plan)
        db.execute('INSERT INTO procedure_routes(name, signature, source) VALUES (?, ?, ?)',
                   (name, _encode(route.document()), source))

    def _prepare_routes(self, db):
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS studies ('
                   'name TEXT NOT NULL PRIMARY KEY, snapshot TEXT NOT NULL, evaluator TEXT NOT NULL)')
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version < 2:
            # The index is derived. Keep the existing studies, including every
            # blocked composition, and rebuild from the currently verified revisions.
            db.execute('DROP TABLE IF EXISTS procedure_routes')
            db.execute('CREATE TABLE procedure_routes (name TEXT NOT NULL PRIMARY KEY, '
                       'signature TEXT NOT NULL, source TEXT)')
            db.execute('CREATE INDEX procedure_routes_signature ON procedure_routes(signature)')
            db.execute('CREATE INDEX procedure_routes_source ON procedure_routes(source)')
            for raw, in db.execute('SELECT snapshot FROM studies'):
                self._index_snapshot(db, json.loads(raw))
        if version < 3:
            db.execute('CREATE TABLE IF NOT EXISTS procedure_dialogues (owner TEXT NOT NULL PRIMARY KEY, state TEXT NOT NULL)')
            db.execute('PRAGMA user_version=3')

    def match_verified(self, plan, *, owner=None):
        if not self.path.is_file():
            return None
        signature = _encode(plan.document())
        with closing(sqlite3.connect(f'{self.path.resolve().as_uri()}?mode=ro', uri=True)) as db:
            current = db.execute('PRAGMA user_version').fetchone()[0]
            if current >= 2:
                # Identical signatures have identical behaviour; the newest
                # independent, verified study supplies the provenance.
                for name, raw in db.execute(
                        'SELECT studies.name, studies.snapshot FROM procedure_routes JOIN studies USING(name) '
                        'WHERE procedure_routes.signature=? ORDER BY studies.rowid DESC', (signature,)):
                    if json.loads(raw).get('owner') in (None, owner):
                        return name
                return None
        with closing(sqlite3.connect(self.path)) as db, db:
            self._prepare_routes(db)
        return self.match_verified(plan, owner=owner)

    def dialogue(self, owner):
        if not self.path.is_file():
            return None
        with closing(sqlite3.connect(f'{self.path.resolve().as_uri()}?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA user_version').fetchone()[0] < 3:
                return None
            row = db.execute('SELECT state FROM procedure_dialogues WHERE owner=?', (owner,)).fetchone()
            return json.loads(row[0]) if row else None

    def save_dialogue(self, owner, session, previous, *, study=None, previous_study=None):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            self._prepare_routes(db)
            if previous is None:
                changed = db.execute('INSERT INTO procedure_dialogues VALUES (?, ?) ON CONFLICT(owner) DO NOTHING',
                                     (owner, _encode(session)))
            else:
                changed = db.execute('UPDATE procedure_dialogues SET state=? WHERE owner=? AND state=?',
                                     (_encode(session), owner, _encode(previous)))
            if changed.rowcount != 1:
                raise ValueError('La verifica in chat è cambiata')
            if study is not None:
                self._save_study(db, study, previous_study, None)

    def save(self, snapshot, previous=None, *, evaluator=None):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            self._prepare_routes(db)
            self._save_study(db, snapshot, previous, evaluator)
        return snapshot

    def save_revalidation(self, snapshot, previous, aster, suspended_aster, *, aster_evaluator, orion_evaluator):
        # A conflicting update leaves both old revisions intact. The chat can
        # never see the revised Orion before its revised source is committed.
        with closing(sqlite3.connect(self.path)) as db, db:
            self._prepare_routes(db)
            self._save_study(db, aster, suspended_aster, aster_evaluator)
            self._save_study(db, snapshot, previous, orion_evaluator)
        return snapshot

    def _save_study(self, db, snapshot, previous, evaluator):
        name = snapshot['name']
        if (snapshot.get('family') == 'composition' and snapshot['status'] == 'active'
                and not self._composition(db, snapshot['plan'])):
            raise ValueError('La revisione di Aster non è più disponibile')
        if previous is None:
            db.execute('INSERT INTO studies VALUES (?, ?, ?)', (name, _encode(snapshot), _encode(evaluator)))
        else:
            updated_evaluator = _encode(evaluator) if evaluator is not None else None
            changed = db.execute('UPDATE studies SET snapshot=?, evaluator=COALESCE(?, evaluator) '
                                 'WHERE name=? AND snapshot=?',
                                 (_encode(snapshot), updated_evaluator, name, _encode(previous)))
            if changed.rowcount != 1:
                raise ValueError('Lo stato della procedura è cambiato')
            if previous.get('family') == 'two_steps':
                revision = previous['revision']
                if self.verified_prefix(snapshot, revision) != self.verified_prefix(previous, revision):
                    db.execute('DELETE FROM procedure_routes WHERE source=?', (name,))
        self._index_snapshot(db, snapshot)

    def predict(self, name, values, *, expected_plan=None, owner=None):
        if not isinstance(name, str) or not name or len(name) > 40:
            raise ValueError('Nome della procedura non valido')
        if not self.path.is_file():
            return {'status': 'unknown', 'result': None}
        dependency = None
        with closing(sqlite3.connect(f'{self.path.resolve().as_uri()}?mode=ro', uri=True)) as db:
            # Read Orion and its exact Aster revision in the same SQLite snapshot.
            db.execute('BEGIN')
            snapshot = self._row(db, 'snapshot', name)
            if snapshot and snapshot.get('owner') not in (None, owner):
                snapshot = None
            if not snapshot or snapshot['status'] != 'active':
                return {'status': snapshot['status'] if snapshot else 'unknown', 'result': None}
            if snapshot.get('family') == 'qualitative_chat':
                return {'status': 'incompatible', 'result': None}
            plan = snapshot['plan']
            if snapshot.get('family') == 'composition':
                dependency = plan['dependency']
                method = self._composition(db, plan)
                if method is None:
                    return {'status': 'blocked_dependency', 'result': None, 'dependency': dependency}
            else:
                method = Procedure(**plan)
            if snapshot.get('family') == 'balance_condition' and (
                    values.amount or values.rate or values.conditional_rate != snapshot['observed_rate']):
                return {'status': 'incompatible', 'result': None}
            if expected_plan is not None:
                route = method.routing_plan() if dependency else method
                if route != expected_plan:
                    return {'status': 'incompatible', 'result': None}
        result = method.run(values)
        alternative = (snapshot.get('revalidation') or {}).get('alternative') or {}
        proof = [row['reference'] for row in snapshot['validation']]
        proof.extend(snapshot.get('user_evidence') or ())
        if alternative.get('status') == 'verified':
            proof.extend(step['evidence']['reference'] for step in alternative.get('distinguishing', []) if step['evidence'])
        return {'status': 'applied' if result else 'inconsistent', 'revision': snapshot['revision'],
                'result': result, 'proof': proof,
                **({'verified_alternative': True} if alternative.get('status') == 'verified' else {}),
                **({'user_observations': True} if snapshot.get('user_observations') else {}),
                **({'dependency': dependency} if dependency else {})}


def _learner_digest():
    digest = sha256()
    for module in (procedures, quantity_sequence, quantitative_reasoning):
        digest.update(Path(module.__file__).read_bytes())
    return digest.hexdigest()


def _draw_values(rng, lower, *, amount=None, rate=None, conditional_rate=None):
    return Inputs(rng.randrange(lower, lower + 200),
                  rng.randrange(4, 45) if amount is None else amount,
                  rng.randrange(5, 36) if rate is None else rate, conditional_rate)


def _unguarded(plan, values):
    initial = Fraction(values.initial)
    fixed = values.amount if plan['fixed'] == 'add' else -values.amount
    ratio = Fraction(values.rate if plan['percent'] == 'add' else -values.rate, 100)
    if plan['order'] == 'rate_first':
        intermediate = initial * (1 + ratio)
        return intermediate, intermediate + fixed
    intermediate = initial + fixed
    base = initial if plan['order'] == 'fixed_then_initial' else intermediate
    return intermediate, intermediate + base * ratio


def _oracle(plan, values):
    # Compute independently of the learner and of the chat's quantity solver.
    intermediate, balance = _unguarded(plan, values)
    if 'comparison' not in plan:
        return intermediate, balance
    applies = balance < plan['threshold'] if plan['comparison'] == 'below' else balance >= plan['threshold']
    if applies:
        rate = values.conditional_rate if plan['conditional'] == 'add' else -values.conditional_rate
        balance *= 1 + Fraction(rate, 100)
    return intermediate, balance


def _observe(name, phase, index, evaluator, values, *, checkpoint=False, verified=True):
    middle, total = _oracle(evaluator, values)
    return Observation(f'scheda-sintetica:{name}:{phase}:{index}', phase, values, str(total),
                       str(middle) if checkpoint else None, verified)


def start(store, *, rng=None, conditional=False, automatic=True):
    learner_hash = _learner_digest()
    rng = rng if rng is not None else SystemRandom()
    name = 'Aster-' + uuid4().hex[:8].upper()
    evaluator = {
        'plan': {'fixed': rng.choice(('add', 'subtract')), 'percent': rng.choice(('add', 'subtract')),
                 'order': rng.choice(('rate_first', 'fixed_then_initial', 'fixed_then_current'))},
        'seed': rng.getrandbits(64),
    }
    if conditional:
        evaluator['plan'].update(comparison=rng.choice(('below', 'at_least')),
                                 threshold=rng.choice(THRESHOLDS), conditional=rng.choice(('add', 'subtract')))
    unused_rate = 0 if conditional else None
    formation = (
        _observe(name, 'formation', 1, evaluator['plan'], _draw_values(rng, 100, amount=0, conditional_rate=unused_rate)),
        _observe(name, 'formation', 2, evaluator['plan'], _draw_values(rng, 300, rate=0, conditional_rate=unused_rate)),
    )
    candidates = procedures.propose(formation)
    question = procedures.design_check(candidates, _draw_values(rng, 500, conditional_rate=unused_rate))
    snapshot = {'schema': 1, 'name': name, 'status': 'proposed', 'revision': 0, 'plan': None,
                'family': 'conditional' if conditional else 'two_steps',
                'learner_sha256': learner_hash, 'formation': [row.document() for row in formation],
                'candidates': [plan.document() for plan in candidates], 'question': question}
    if not automatic:
        snapshot['automatic'] = False
    return store.save(snapshot, evaluator=evaluator)


def verify(store, snapshot):
    if snapshot['status'] != 'proposed':
        raise ValueError('La procedura è già stata verificata')
    name = snapshot['name']
    evaluator = store.evaluator(name)
    rng = Random(evaluator['seed'])
    question = snapshot['question']
    conditional = snapshot.get('family') == 'conditional'
    jobs = [
        (Inputs(**question['values']), question['measure_intermediate']),
        (_draw_values(rng, 700, conditional_rate=0 if conditional else None), False),
    ]
    if conditional:
        # Isolate the condition with both earlier changes set to zero. A
        # probe at each candidate threshold distinguishes strict boundaries.
        jobs.extend((Inputs(value, 0, 0, 10), False) for value in (THRESHOLDS[0] - 1, *THRESHOLDS))
    validation = tuple(
        _observe(name, 'validation', index, evaluator['plan'], values, checkpoint=checkpoint)
        for index, (values, checkpoint) in enumerate(jobs, 1)
    )
    evaluation = procedures.verify(tuple(Observation.read(row) for row in snapshot['formation']), validation)
    plan = evaluation['selected']
    updated = {**snapshot, 'status': 'active' if plan else 'verification_failed', 'revision': int(bool(plan)),
               'plan': plan, 'validation': [row.document() for row in validation], 'verification': evaluation,
               'verified_process': os.getpid()}
    return store.save(updated, snapshot)


def _conditional_inputs(plan):
    threshold = plan['threshold']
    found = {}
    for initial in range(25, 205, 5):
        for amount in range(7, 42):
            for rate in (20, 25):
                values = Inputs(initial, amount, rate, 7 + initial % 9)
                first, balance = _unguarded(plan, values)
                distance = balance - threshold
                if first < 0 or not -15 <= distance < 30:
                    continue
                band = 'below' if distance < 0 else 'at' if not distance else 'near' if distance < 8 else 'above'
                found.setdefault(band, values)
                if len(found) == 4:
                    return tuple(found[key] for key in ('below', 'at', 'near', 'above'))
    raise ValueError('Non ho trovato casi distinti ai lati della soglia')


def reuse(store, snapshot):
    if snapshot['status'] not in ('active', 'suspended'):
        raise ValueError('Completa prima la verifica')
    name = snapshot['name']
    evaluator = store.evaluator(name)
    rng = Random(evaluator['seed'])
    seen = [*snapshot['formation'], *snapshot['validation']]
    conditional = snapshot.get('family') == 'conditional'
    trials = (_conditional_inputs(evaluator['plan']) if conditional else
              tuple(_draw_values(rng, 1000 + 200 * index) for index in range(4)))
    rows = []
    with TemporaryDirectory(prefix='allma-procedure-empty-') as empty_dir:
        empty = ProcedureStore(empty_dir)
        for values in trials:
            predicted = store.predict(name, values)
            result = predicted['result']
            example = next((row['total'] for row in seen if row['values'] == values.document()), None)
            expected = _oracle(evaluator['plan'], values)
            rows.append({'values': values.document(), 'status': predicted['status'],
                         'prediction': result and result['total'], 'expected': str(expected[1]),
                         'intermediate': result and result['intermediate'], 'expected_intermediate': str(expected[0]),
                         'empty': empty.predict(name, values)['result'], 'examples_only': example,
                         **({'condition': result and result['condition']} if conditional else {})})
    return store.save({**snapshot, 'reuse': {'rows': rows, 'process': os.getpid(), 'revision': snapshot['revision'],
                                            'after_restart': os.getpid() != snapshot['verified_process']}}, snapshot)


def simulate_counterexample(store, snapshot):
    if snapshot['status'] != 'active':
        raise ValueError('Serve una procedura attiva')
    name = snapshot['name']
    evaluator = store.evaluator(name)
    values = _draw_values(Random(evaluator['seed']), 2000)
    # The simulation changes just one observed operation. Only the new
    # observation crosses from the evaluator into the learner's review.
    teacher = evaluator['plan']
    field = 'percent'
    if 'comparison' in teacher:
        field = 'conditional'
        index = 0 if teacher['comparison'] == 'below' else 1
        values = _conditional_inputs(teacher)[index]
        values = Inputs(values.initial, values.amount, values.rate, values.conditional_rate + 1)
    alternative = {**teacher, field: 'subtract' if teacher[field] == 'add' else 'add'}
    pending = _observe(name, 'review', 1, alternative, values, checkpoint=True, verified=False)
    unconfirmed = procedures.review(snapshot, pending)
    confirmed = _observe(name, 'review', 2, alternative, values, checkpoint=True)
    result = procedures.review(snapshot, confirmed)
    suspended = result['status'] == 'suspended'
    updated = {**snapshot, 'status': 'suspended' if suspended else 'active',
               'revision': snapshot['revision'] + int(suspended),
               'review': {'unconfirmed': unconfirmed, 'confirmed': result}}
    return store.save(updated, snapshot)
