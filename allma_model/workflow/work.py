"""Persist Percorsi and verify host-authorized exports without a model."""
from contextlib import closing, contextmanager
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
from uuid import uuid4

from allma_model.utils.persistence import sync_directory
from .handoff import handoff_roster


SOURCES = {'schermo': 'Schermo condiviso', 'fotocamera': 'Fotocamera', 'documento': 'Documento condiviso · prima pagina',
           'galleria': 'Galleria', 'utente': 'Nota dell’utente', 'chat': 'Chat', 'voce': 'Voce'}
_AMOUNT = re.compile(r'[+-]?[0-9]{1,9}(?:[.,][0-9]{1,2})?\Z')
_KEY = re.compile(r'[a-f0-9]{32}\Z')
_MODULES = ('osserva', 'verifica', 'riepiloga')


class WorkStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = self.directory / 'percorsi.sqlite3'
        self.artifacts = self.directory / 'risultati'
        self.artifacts.mkdir(mode=0o700, exist_ok=True)
        with self._connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS work (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, updated REAL NOT NULL,
                status TEXT NOT NULL, items TEXT NOT NULL, revision INTEGER NOT NULL,
                digest TEXT
            )''')

    @contextmanager
    def _connect(self, write=False):
        with closing(sqlite3.connect(self.db, timeout=1.5)) as db:
            db.row_factory = sqlite3.Row
            with db:
                if write:
                    db.execute('BEGIN IMMEDIATE')
                yield db

    @staticmethod
    def _record(row):
        if row is None:
            raise ValueError('Percorso non disponibile.')
        return {**dict(row), 'items': json.loads(row['items'])}

    def all(self):
        with self._connect() as db:
            rows = db.execute('SELECT * FROM work ORDER BY updated DESC LIMIT 50').fetchall()
        return [self._record(row) for row in rows]

    def get(self, work_id):
        with self._connect() as db:
            return self._record(db.execute('SELECT * FROM work WHERE id=?', (work_id,)).fetchone())

    def create(self, title):
        clean = ' '.join(title.split())
        if not 1 <= len(clean) <= 100:
            raise ValueError('Scrivi un titolo da 1 a 100 caratteri.')
        key = uuid4().hex
        with self._connect(write=True) as db:
            db.execute('INSERT INTO work VALUES (?, ?, ?, ?, ?, ?, NULL)',
                       (key, clean, time.time(), 'raccolta', '[]', 0))
        return key

    def add(self, work_id, text, source, event, amount='', *, expected_revision=None):
        text, amount = text.strip(), amount.strip()
        if source not in SOURCES or not text or len(text) > 16000 or not 1 <= len(event) <= 100:
            raise ValueError('Osservazione non valida o troppo lunga.')
        if amount and not _AMOUNT.fullmatch(amount):
            raise ValueError('Inserisci un importo numerico con al massimo due decimali.')
        entry = {'source': source, 'text': text, 'event': event,
                 'amount': str(Decimal(amount.replace(',', '.'))) if amount else ''}
        with self._connect(write=True) as db:
            work = self._record(db.execute('SELECT * FROM work WHERE id=?', (work_id,)).fetchone())
            if expected_revision is not None and work['revision'] != expected_revision:
                raise ValueError('Il percorso è cambiato. Controlla le voci e riprova.')
            if any(row['event'] == event for row in work['items']):
                return False
            if work['status'] not in ('raccolta', 'pronto'):
                raise ValueError('Riprendi il percorso prima di aggiungere un’osservazione.')
            if len(work['items']) >= 24:
                raise ValueError('Questo percorso ha raggiunto 24 osservazioni.')
            db.execute("UPDATE work SET items=?, updated=?, status='raccolta', revision=revision+1, digest=NULL WHERE id=?",
                       (json.dumps(work['items'] + [entry], ensure_ascii=False), time.time(), work_id))
        return True

    def change_amount(self, work_id, revision, event, amount):
        """Apply one reviewed correction without modifying the original observation."""
        if not _AMOUNT.fullmatch(amount):
            raise ValueError('Importo non valido.')
        with self._connect(write=True) as db:
            work = self._record(db.execute('SELECT * FROM work WHERE id=?', (work_id,)).fetchone())
            if work['revision'] != revision or work['status'] not in ('raccolta', 'pronto'):
                raise ValueError('Il percorso è cambiato. Controlla di nuovo gli importi.')
            item = next((row for row in work['items'] if row['event'] == event), None)
            if item is None:
                raise ValueError('Osservazione non disponibile.')
            item['amount'] = str(Decimal(amount.replace(',', '.')))
            db.execute("UPDATE work SET items=?, updated=?, status='raccolta', revision=revision+1, digest=NULL WHERE id=?",
                       (json.dumps(work['items'], ensure_ascii=False), time.time(), work_id))

    def transition(self, work_id, expected, target):
        with self._connect(write=True) as db:
            changed = db.execute('UPDATE work SET status=?, updated=? WHERE id=? AND status=?',
                                 (target, time.time(), work_id, expected)).rowcount
            if not changed:
                raise ValueError('Il percorso è già cambiato. Aggiorna la scheda.')

    def review(self, work_id):
        with self._connect(write=True) as db:
            work = self._record(db.execute('SELECT * FROM work WHERE id=?', (work_id,)).fetchone())
            if work['status'] == 'raccolta':
                destinations, _ = handoff_roster(_MODULES[0], _MODULES, (), _MODULES[1:], False)
                if not work['items'] or destinations != list(_MODULES[1:]):
                    raise ValueError('Aggiungi almeno un’osservazione prima della verifica.')
                db.execute("UPDATE work SET status='pronto', updated=? WHERE id=?", (time.time(), work_id))
            elif work['status'] != 'pronto':
                raise ValueError('Riprendi il percorso per verificare le osservazioni.')
            return self.preview(work)

    def pending(self):
        with self._connect() as db:
            return [(row['id'], row['status']) for row in db.execute(
                """SELECT id, status FROM work WHERE status='approvato'
                   OR (status='raccolta' AND items<>'[]') ORDER BY updated""")]

    def approval_count(self):
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM work WHERE status='pronto'").fetchone()[0]

    def approve(self, work_id, revision, digest):
        with self._connect(write=True) as db:
            work = self._record(db.execute('SELECT * FROM work WHERE id=?', (work_id,)).fetchone())
            if (type(revision) is not int or revision != work['revision'] or work['status'] != 'pronto'
                    or digest != self.preview_digest(self.preview(work))):
                raise ValueError('Il riepilogo è cambiato. Controlla la nuova anteprima.')
            db.execute("UPDATE work SET status='approvato', digest=?, updated=? WHERE id=?",
                       (digest, time.time(), work_id))

    @staticmethod
    def preview_digest(preview):
        return hashlib.sha256(preview.encode('utf-8')).hexdigest()

    @staticmethod
    def preview(work):
        lines = [work['title'], '']
        amounts = []
        for index, row in enumerate(work['items'], 1):
            lines.extend((f"{index}. {SOURCES[row['source']]}", row['text']))
            if row['amount']:
                try:
                    amounts.append(Decimal(row['amount']))
                except InvalidOperation as error:
                    raise ValueError('Importo salvato non valido.') from error
                lines.append('Importo confermato dall’utente · ' + row['amount'])
            lines.append('')
        if amounts:
            lines.append(f'Importi confermati {len(amounts)}/{len(work["items"])} · Totale {sum(amounts):.2f}')
        return '\n'.join(lines).rstrip() + '\n'

    def result(self, work):
        key = work['id']
        if not _KEY.fullmatch(key):
            raise ValueError('Identificatore percorso non valido.')
        return self.artifacts / (key + '-' + str(int(work['revision'])) + '.txt')

    def export(self, work_id, revision, owner, authority):
        work = self.get(work_id)
        if type(revision) is not int or revision != work['revision'] or work['status'] not in ('approvato', 'completato'):
            raise ValueError('Il riepilogo è cambiato. Verificalo e confermalo di nuovo.')
        expected = self.preview(work).encode('utf-8')
        digest = hashlib.sha256(expected).hexdigest()
        if work['digest'] != digest:
            raise ValueError('Il contenuto non coincide con la conferma.')
        path = self.result(work)
        if work['status'] == 'completato':
            if not path.is_file() or path.read_bytes() != expected:
                raise ValueError('Il risultato salvato non coincide con il riepilogo.')
            return path
        goal = authority.open_goal(owner, 'Salvare il riepilogo verificato del percorso',
                                   event_id=f'percorso:{work_id}:{revision}', allowed_actions={'save_work': 'state_write'})
        with authority.lock:
            grant = authority.snapshot(owner, goal)
            if not grant:
                raise PermissionError('La conferma del salvataggio non è più disponibile.')
            if grant['status'] == 'active':
                with authority.admission(owner, goal, 'save_work', 'state_write'):
                    if not path.is_file() or path.read_bytes() != expected:
                        with tempfile.NamedTemporaryFile(dir=self.artifacts, delete=False) as pending:
                            prepared = Path(pending.name)
                            try:
                                pending.write(expected)
                                pending.flush()
                                os.fsync(pending.fileno())
                                prepared.replace(path)
                                sync_directory(self.artifacts)
                            finally:
                                prepared.unlink(missing_ok=True)
                    if not authority.complete(owner, goal, evidence=digest,
                                              verify=lambda _: path.read_bytes() == expected):
                        raise ValueError('Il risultato non ha superato la verifica.')
            elif grant['status'] != 'completed':
                raise PermissionError('La conferma del salvataggio non è più attiva.')
            # If the process ended after verification, recover metadata only.
            if not path.is_file() or path.read_bytes() != expected:
                raise ValueError('Il risultato non ha superato la verifica.')
            with self._connect(write=True) as db:
                db.execute("UPDATE work SET status='completato', updated=? WHERE id=? AND revision=? AND status='approvato' AND digest=?",
                           (time.time(), work_id, revision, digest))
        return path
