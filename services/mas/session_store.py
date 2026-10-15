"""Durable assistant-only state; never opens or migrates a business database.

One writable run per session. A store owns runs by a random instance token and
process identity; a second open is read-only with respect to those live runs.
Closing or detecting a dead owner interrupts a run, preserving all counters and
checkpoints. Resuming is explicit and never replays a tool or a business write.
"""
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import threading
from uuid import uuid4

from services.infra.contracts import canonical_json, content_hash

_WINDOWS = os.name == 'nt'
MAX_COUNTER = 2**63 - 1

RECORD_KINDS = frozenset({'dataset', 'assessment', 'forecast', 'maintenance_candidate',
                          'legacy_plan', 'import_preview', 'forecast_model', 'cost_catalog', 'knowledge', 'artifact'})
_TABLES = {'mas_meta', 'mas_sessions', 'mas_runs', 'mas_messages', 'mas_events',
           'mas_records', 'mas_checkpoints', 'mas_tool_calls', 'mas_actions',
           'mas_execution_leases', 'mas_reference_grants'}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _key(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise ValueError('Invalid state identifier')
    return value


def _encode(value):
    if is_dataclass(value):
        value = asdict(value)

    def check(item):
        if isinstance(item, dict):
            if any(not isinstance(k, str) for k in item):
                raise ValueError('State JSON keys must be text')
            for child in item.values():
                check(child)
        elif isinstance(item, list):
            for child in item:
                check(child)
        elif item is not None and type(item) not in (str, bool, int, float):
            raise ValueError('State must be finite JSON')
    try:
        check(value)
        return canonical_json(value)
    except (TypeError, ValueError, RecursionError, UnicodeError):
        raise ValueError('State must be finite JSON') from None


def _count(value):
    if type(value) is not int or not 0 <= value <= MAX_COUNTER:
        raise ValueError('Counters must fit nonnegative SQLite integers')
    return value


def _windows_process(pid):
    """Query process status/creation time without sending a signal on Windows."""
    import ctypes
    from ctypes import wintypes
    try:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel.GetProcessTimes.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() != 87, None  # Invalid PID is definitively dead.
        try:
            code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True, None
            times = [wintypes.FILETIME() for _ in range(4)]
            born = None
            if kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                born = str((times[0].dwHighDateTime << 32) | times[0].dwLowDateTime)
            return code.value == 259, born  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    except (OSError, AttributeError):
        return True, None  # Unknown ownership never authorizes takeover.


def _linux_process(pid):
    # Read state and creation identity together. Unreadable/incomplete /proc
    # metadata is unknown, including on non-Linux POSIX platforms.
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        return fields[0], fields[19]
    except (OSError, IndexError):
        return None, None


def _process_start(pid):
    if _WINDOWS:
        return _windows_process(pid)[1]
    return _linux_process(pid)[1]


def _alive(pid, start):
    if _WINDOWS:
        alive, current = _windows_process(pid)
        return alive and not (start is not None and current is not None and start != current)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True
    state, current = _linux_process(pid)
    if state in ('Z', 'X', 'x'):
        return False  # Exited owners cannot mutate state, even before reaping.
    return not (start is not None and current is not None and start != current)


class SessionStore:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._owner = uuid4().hex
        self._pid = os.getpid()
        self._start = _process_start(self._pid)
        self._closed = False
        self._conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=10)
        self._conn.row_factory = sqlite3.Row
        try:
            existing = {r[0] for r in self._conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if existing - _TABLES - {'sqlite_sequence'}:
                raise ValueError('Assistant state requires a separate database')
            if existing and ('mas_meta' not in existing or
                    [r[0] for r in self._conn.execute('SELECT version FROM mas_meta')] not in ([1], [2])):
                raise ValueError('Unsupported assistant state schema')
            if existing and [r[0] for r in self._conn.execute('SELECT version FROM mas_meta')] == [2]:
                if not _TABLES.issubset(existing) or 'pause_status' not in {
                        r[1] for r in self._conn.execute('PRAGMA table_info(mas_runs)')}:
                    raise ValueError('Incomplete assistant state schema')
            self._conn.execute('PRAGMA foreign_keys=ON')
            self._conn.executescript('''
                CREATE TABLE IF NOT EXISTS mas_meta (version INTEGER NOT NULL);
                INSERT INTO mas_meta SELECT 1 WHERE NOT EXISTS (SELECT 1 FROM mas_meta);
                CREATE TABLE IF NOT EXISTS mas_sessions (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS mas_runs (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES mas_sessions(id),
                    status TEXT NOT NULL CHECK(status IN ('running','interrupted','completed','failed','cancelled')),
                    model_calls INTEGER NOT NULL DEFAULT 0 CHECK(model_calls>=0),
                    tool_calls INTEGER NOT NULL DEFAULT 0 CHECK(tool_calls>=0),
                    owner TEXT, owner_pid INTEGER, owner_start TEXT,
                    created_at TEXT NOT NULL, finished_at TEXT,
                    UNIQUE(session_id,id));
                CREATE UNIQUE INDEX IF NOT EXISTS mas_one_active_run ON mas_runs(session_id)
                    WHERE status IN ('running','interrupted');
                CREATE TABLE IF NOT EXISTS mas_messages (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    message_json TEXT NOT NULL, created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id));
                CREATE TABLE IF NOT EXISTS mas_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    kind TEXT NOT NULL, data_json TEXT NOT NULL, tool_call_id TEXT, created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id));
                CREATE TABLE IF NOT EXISTS mas_tool_calls (
                    session_id TEXT NOT NULL, run_id TEXT NOT NULL, id TEXT NOT NULL,
                    role TEXT NOT NULL, call_json TEXT NOT NULL, result_json TEXT,
                    created_at TEXT NOT NULL, completed_at TEXT,
                    PRIMARY KEY(session_id,run_id,id),
                    FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id));
                CREATE TABLE IF NOT EXISTS mas_records (
                    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    kind TEXT NOT NULL, payload_json TEXT NOT NULL, content_hash TEXT NOT NULL,
                    target_hash TEXT NOT NULL, tool_call_id TEXT, created_at TEXT NOT NULL,
                    FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id));
                CREATE TABLE IF NOT EXISTS mas_checkpoints (
                    run_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id));
            ''')
            with self._transaction() as conn:
                version = conn.execute('SELECT version FROM mas_meta').fetchone()[0]
                if version == 1:
                    conn.execute('ALTER TABLE mas_runs ADD COLUMN pause_status TEXT')
                    conn.execute('CREATE TABLE mas_actions (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, '
                                 'run_id TEXT NOT NULL, descriptor_json TEXT NOT NULL, state TEXT NOT NULL, '
                                 'approved INTEGER, result_json TEXT, created_at TEXT NOT NULL, '
                                 'FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id))')
                    conn.execute('CREATE TABLE mas_execution_leases (session_id TEXT PRIMARY KEY REFERENCES mas_sessions(id), '
                                 'token TEXT NOT NULL, owner TEXT NOT NULL, owner_pid INTEGER NOT NULL, owner_start TEXT)')
                    conn.execute('CREATE TABLE mas_reference_grants (session_id TEXT NOT NULL, run_id TEXT NOT NULL, '
                                 'record_id TEXT NOT NULL REFERENCES mas_records(id), PRIMARY KEY(session_id,run_id,record_id), '
                                 'FOREIGN KEY(session_id,run_id) REFERENCES mas_runs(session_id,id))')
                    conn.execute('UPDATE mas_meta SET version=2')
                self._recover_abandoned()
        except BaseException:
            self._conn.close()
            self._closed = True
            raise

    @contextmanager
    def _transaction(self):
        with self._lock:
            if self._closed:
                raise ValueError('Assistant state is closed')
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                yield self._conn
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def _recover_abandoned(self):
        for row in self._conn.execute("SELECT * FROM mas_runs WHERE status='running'").fetchall():
            if not _alive(row['owner_pid'], row['owner_start']):
                self._conn.execute("UPDATE mas_runs SET status='interrupted',owner=NULL WHERE id=?", (row['id'],))

    def _session(self, session_id):
        _key(session_id)
        if self._conn.execute('SELECT 1 FROM mas_sessions WHERE id=?', (session_id,)).fetchone() is None:
            raise ValueError('Unknown session')

    def _run(self, session_id, run_id, *, writable=False):
        _key(session_id); _key(run_id)
        row = self._conn.execute('SELECT * FROM mas_runs WHERE session_id=? AND id=?', (session_id, run_id)).fetchone()
        if row is None:
            raise ValueError('Unknown session-owned run')
        if writable and (row['status'] != 'running' or row['owner'] != self._owner or os.getpid() != self._pid):
            raise ValueError('Run is not writable by this store')
        return row

    def create_session(self, title=''):
        if not isinstance(title, str):
            raise ValueError('Session title must be text')
        ident = 'session:' + uuid4().hex
        with self._transaction() as conn:
            conn.execute('INSERT INTO mas_sessions VALUES (?,?,?)', (ident, title, _now()))
        return ident

    def list_sessions(self):
        """Read-only detached session summaries in stable creation order."""
        with self._transaction() as conn:
            return [dict(row) for row in conn.execute(
                'SELECT id,title,created_at FROM mas_sessions ORDER BY created_at,rowid')]

    def list_runs(self, session_id):
        """Read-only public runs, scoped to a verified owning session."""
        with self._transaction() as conn:
            self._session(session_id)
            return [self._public_run(row) for row in conn.execute(
                'SELECT * FROM mas_runs WHERE session_id=? ORDER BY created_at,rowid', (session_id,))]

    def start_run(self, session_id):
        ident = 'run:' + uuid4().hex
        with self._transaction() as conn:
            self._session(session_id)
            self._recover_abandoned()
            if conn.execute("SELECT 1 FROM mas_runs WHERE session_id=? AND status IN ('running','interrupted')", (session_id,)).fetchone():
                raise ValueError('Session already has an active or interrupted run')
            conn.execute('INSERT INTO mas_runs (id,session_id,status,owner,owner_pid,owner_start,created_at) '
                         "VALUES (?,?,'running',?,?,?,?)", (ident, session_id, self._owner, self._pid, self._start, _now()))
        return ident

    def resume_run(self, session_id, run_id):
        with self._transaction() as conn:
            self._recover_abandoned()
            row = self._run(session_id, run_id)
            if row['status'] != 'interrupted':
                raise ValueError('Only interrupted runs may resume')
            conn.execute("UPDATE mas_runs SET status='running',owner=?,owner_pid=?,owner_start=?,pause_status=NULL WHERE id=?",
                         (self._owner, self._pid, self._start, run_id))
        return run_id

    def get_run(self, session_id, run_id):
        with self._transaction():
            row = self._run(session_id, run_id)
            return self._public_run(row)

    @staticmethod
    def _public_run(row):
        value = {k: row[k] for k in ('id', 'session_id', 'status', 'model_calls', 'tool_calls', 'created_at', 'finished_at')}
        if row['status'] == 'interrupted' and row['pause_status']:
            value['status'] = row['pause_status']
        return value

    def active_run(self, session_id):
        with self._transaction() as conn:
            self._session(session_id)
            self._recover_abandoned()
            row = conn.execute("SELECT * FROM mas_runs WHERE session_id=? AND status IN ('running','interrupted')", (session_id,)).fetchone()
            return self._public_run(row) if row else None

    def pause_run(self, session_id, run_id, *, status='interrupted'):
        if status not in ('interrupted', 'needs_input', 'awaiting_approval'):
            raise ValueError('Invalid suspended status')
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            conn.execute("UPDATE mas_runs SET status='interrupted',pause_status=?,owner=NULL WHERE id=?",
                         (None if status == 'interrupted' else status, run_id))

    @contextmanager
    def activity(self, session_id):
        """Exclusive application invocation, even for two services sharing a store.

        A waiting run can be resumed, but a live invocation cannot be stolen.
        This lease covers trusted confirmation and the complete reasoning loop.
        """
        token = uuid4().hex
        with self._transaction() as conn:
            self._session(session_id)
            old = conn.execute('SELECT * FROM mas_execution_leases WHERE session_id=?', (session_id,)).fetchone()
            if old is not None:
                if _alive(old['owner_pid'], old['owner_start']):
                    raise ValueError('Session invocation already active')
                conn.execute('DELETE FROM mas_execution_leases WHERE session_id=?', (session_id,))
            conn.execute('INSERT INTO mas_execution_leases VALUES (?,?,?,?,?)',
                         (session_id, token, self._owner, self._pid, self._start))
        try:
            yield
        finally:
            if not self._closed:
                with self._transaction() as conn:
                    conn.execute('DELETE FROM mas_execution_leases WHERE session_id=? AND token=?', (session_id, token))

    def available_references(self, session_id):
        """Trusted application enumeration of completed same-session provenance."""
        with self._transaction() as conn:
            self._session(session_id)
            return [r[0] for r in conn.execute("SELECT r.id FROM mas_records r JOIN mas_runs u ON r.run_id=u.id "
                    "WHERE r.session_id=? AND u.status='completed' ORDER BY r.created_at,r.id", (session_id,))]

    def allow_reference(self, session_id, run_id, record_id):
        """Intentionally grant a prior completed record; never copy its provenance."""
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            row = conn.execute('SELECT run_id FROM mas_records WHERE session_id=? AND id=?', (session_id, record_id)).fetchone()
            if row is None:
                raise ValueError('Unknown session-owned reference')
            origin = self._run(session_id, row['run_id'])
            if row['run_id'] != run_id and origin['status'] != 'completed':
                raise ValueError('Prior reference must originate in a completed run')
            self._record(session_id, row['run_id'], record_id)
            conn.execute('INSERT OR IGNORE INTO mas_reference_grants VALUES (?,?,?)', (session_id, run_id, record_id))

    def resolve_reference(self, session_id, run_id, record_id, *, kind=None):
        with self._transaction() as conn:
            self._run(session_id, run_id)
            row = conn.execute('SELECT run_id FROM mas_records WHERE session_id=? AND id=?', (session_id, record_id)).fetchone()
            if row is None or (row['run_id'] != run_id and conn.execute(
                    'SELECT 1 FROM mas_reference_grants WHERE session_id=? AND run_id=? AND record_id=?',
                    (session_id, run_id, record_id)).fetchone() is None):
                raise ValueError('Reference has not been granted to this run')
            return self._record(session_id, row['run_id'], record_id, kind)

    def create_action(self, session_id, run_id, descriptor):
        encoded = _encode(descriptor)
        ident = _key(descriptor['id'])
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            if descriptor['session_id'] != session_id or descriptor['run_id'] != run_id:
                raise ValueError('Action ownership mismatch')
            old = conn.execute('SELECT descriptor_json FROM mas_actions WHERE id=?', (ident,)).fetchone()
            if old is not None:
                if old[0] != encoded:
                    raise ValueError('Action descriptor is immutable')
                return ident
            conn.execute("INSERT INTO mas_actions VALUES (?,?,?,?,'pending',NULL,NULL,?)",
                         (ident, session_id, run_id, encoded, _now()))
        return ident

    def load_action(self, session_id, action_id):
        with self._transaction() as conn:
            self._session(session_id)
            row = conn.execute('SELECT * FROM mas_actions WHERE session_id=? AND id=?', (session_id, action_id)).fetchone()
            if row is None:
                raise ValueError('Unknown session-owned action')
            return {**json.loads(row['descriptor_json']), 'state':row['state'],
                    'approved':None if row['approved'] is None else bool(row['approved']),
                    'result':None if row['result_json'] is None else json.loads(row['result_json'])}

    def decide_action(self, session_id, action_id, approved):
        if type(approved) is not bool:
            raise ValueError('Approval must be a trusted boolean decision')
        with self._transaction() as conn:
            row = conn.execute('SELECT * FROM mas_actions WHERE session_id=? AND id=?', (session_id, action_id)).fetchone()
            if row is None:
                raise ValueError('Unknown session-owned action')
            self._run(session_id, row['run_id'], writable=True)
            if row['state'] == 'pending':
                conn.execute('UPDATE mas_actions SET state=?,approved=? WHERE id=?',
                             ('approved' if approved else 'denied', int(approved), action_id))
        return self.load_action(session_id, action_id)

    def complete_action(self, session_id, action_id, state, result):
        if state not in ('committed', 'stale', 'needs_review', 'denied'):
            raise ValueError('Invalid action result state')
        with self._transaction() as conn:
            row = conn.execute('SELECT * FROM mas_actions WHERE session_id=? AND id=?', (session_id, action_id)).fetchone()
            if row is None:
                raise ValueError('Unknown session-owned action')
            self._run(session_id, row['run_id'], writable=True)
            encoded = _encode(result)
            if row['result_json'] is not None and (row['state'] != state or row['result_json'] != encoded):
                raise ValueError('Action result is immutable')
            conn.execute('UPDATE mas_actions SET state=?,result_json=? WHERE id=?', (state, encoded, action_id))

    def increment_counters(self, session_id, run_id, *, model_calls=0, tool_calls=0):
        _count(model_calls); _count(tool_calls)
        with self._transaction() as conn:
            row = self._run(session_id, run_id, writable=True)
            _count(row['model_calls'] + model_calls); _count(row['tool_calls'] + tool_calls)
            conn.execute('UPDATE mas_runs SET model_calls=model_calls+?,tool_calls=tool_calls+? WHERE id=?',
                         (model_calls, tool_calls, run_id))
        return self.get_run(session_id, run_id)

    def save_message(self, session_id, run_id, message):
        encoded = _encode(message)
        if not isinstance(message, dict) or message.get('role') not in ('system', 'user', 'assistant', 'tool'):
            raise ValueError('Message requires a supported role')
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            return conn.execute('INSERT INTO mas_messages (session_id,run_id,message_json,created_at) VALUES (?,?,?,?)',
                                (session_id, run_id, encoded, _now())).lastrowid

    def history(self, session_id, *, run_id=None):
        with self._transaction() as conn:
            self._session(session_id)
            if run_id is not None:
                self._run(session_id, run_id)
            return [{'seq': r['seq'], 'session_id': r['session_id'], 'run_id': r['run_id'],
                     'message': json.loads(r['message_json']), 'created_at': r['created_at']}
                    for r in conn.execute('SELECT * FROM mas_messages WHERE session_id=? AND (? IS NULL OR run_id=?) ORDER BY seq',
                                          (session_id, run_id, run_id))]

    def _append_event(self, conn, session_id, run_id, kind, data, tool_call_id):
        _key(kind)
        if tool_call_id is not None:
            _key(tool_call_id)
            if conn.execute('SELECT 1 FROM mas_tool_calls WHERE session_id=? AND run_id=? AND id=?',
                            (session_id, run_id, tool_call_id)).fetchone() is None:
                raise ValueError('Unknown run-owned tool call')
        return conn.execute('INSERT INTO mas_events (session_id,run_id,kind,data_json,tool_call_id,created_at) '
                            'VALUES (?,?,?,?,?,?)', (session_id, run_id, kind, _encode(data), tool_call_id, _now())).lastrowid

    def append_event(self, session_id, run_id, kind, data, *, tool_call_id=None):
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            return self._append_event(conn, session_id, run_id, kind, data, tool_call_id)

    def events(self, session_id, run_id):
        with self._transaction() as conn:
            self._run(session_id, run_id)
            return [{'seq': r['seq'], 'session_id': r['session_id'], 'run_id': r['run_id'], 'kind': r['kind'],
                     'data': json.loads(r['data_json']), 'tool_call_id': r['tool_call_id'], 'created_at': r['created_at']}
                    for r in conn.execute('SELECT * FROM mas_events WHERE session_id=? AND run_id=? ORDER BY seq', (session_id, run_id))]

    def _checkpoint_in(self, conn, session_id, run_id, checkpoint):
        payload = json.loads(_encode(checkpoint))
        if not isinstance(payload, dict) or set(payload) - {'model_calls', 'tool_calls', 'pending_steps', 'model_messages', 'dataset_ids', 'orchestration'}:
            raise ValueError('Invalid checkpoint fields')
        for name in ('pending_steps', 'model_messages', 'dataset_ids'):
            if name in payload and not isinstance(payload[name], list):
                raise ValueError('Checkpoint collections must be lists')
        row = self._run(session_id, run_id, writable=True)
        for name in ('model_calls', 'tool_calls'):
            value = _count(payload.get(name, row[name]))
            if value < row[name]:
                raise ValueError('Checkpoint cannot lower durable counters')
            payload[name] = value
        for ident in payload.get('dataset_ids', []):
            self._record(session_id, run_id, ident, 'dataset')
        conn.execute('UPDATE mas_runs SET model_calls=?,tool_calls=? WHERE id=?',
                     (payload['model_calls'], payload['tool_calls'], run_id))
        conn.execute('INSERT INTO mas_checkpoints VALUES (?,?,?,?) ON CONFLICT(run_id) DO UPDATE '
                     'SET payload_json=excluded.payload_json,updated_at=excluded.updated_at',
                     (run_id, session_id, _encode(payload), _now()))


    def save_checkpoint(self, session_id, run_id, checkpoint):
        with self._transaction() as conn:
            self._checkpoint_in(conn, session_id, run_id, checkpoint)

    def save_progress(self, session_id, run_id, checkpoint, messages):
        """Commit raw protocol messages and the next execution phase together."""
        with self._transaction() as conn:
            self._checkpoint_in(conn, session_id, run_id, checkpoint)
            for message in messages:
                if not isinstance(message, dict) or message.get('role') not in ('system','user','assistant','tool'):
                    raise ValueError('Message requires a supported role')
                conn.execute('INSERT INTO mas_messages (session_id,run_id,message_json,created_at) VALUES (?,?,?,?)',
                             (session_id, run_id, _encode(message), _now()))

    def get_tool_call(self, session_id, run_id, call_id):
        """Inspect reservation status without consuming a new tool budget slot."""
        with self._transaction() as conn:
            self._run(session_id, run_id)
            row = conn.execute('SELECT role,call_json,result_json FROM mas_tool_calls WHERE session_id=? AND run_id=? AND id=?',
                               (session_id,run_id,call_id)).fetchone()
            if row is None: return None
            return {'role':row['role'], 'call':json.loads(row['call_json']),
                    'result':json.loads(row['result_json']) if row['result_json'] is not None else None}

    def load_checkpoint(self, session_id, run_id):
        with self._transaction() as conn:
            run = self._run(session_id, run_id)
            row = conn.execute('SELECT payload_json FROM mas_checkpoints WHERE session_id=? AND run_id=?', (session_id, run_id)).fetchone()
            payload = json.loads(row[0]) if row else {'pending_steps': [], 'model_messages': [], 'dataset_ids': []}
            payload.update(model_calls=run['model_calls'], tool_calls=run['tool_calls'])
            return payload

    def register_record(self, session_id, run_id, kind, payload, *, target_hash, record_id=None, tool_call_id=None):
        """Trusted local registration, deliberately absent from model tool schemas."""
        if kind not in RECORD_KINDS:
            raise ValueError('Unknown snapshot kind')
        _key(target_hash)
        encoded = _encode(payload)
        if not isinstance(json.loads(encoded), dict):
            raise ValueError('Snapshot payload must be an object')
        ident = _key(record_id) if record_id is not None else 'record:' + uuid4().hex
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            if tool_call_id is not None:
                _key(tool_call_id)
                if conn.execute('SELECT 1 FROM mas_tool_calls WHERE session_id=? AND run_id=? AND id=?',
                                (session_id, run_id, tool_call_id)).fetchone() is None:
                    raise ValueError('Unknown run-owned tool call')
            old = conn.execute('SELECT * FROM mas_records WHERE id=?', (ident,)).fetchone()
            if old is not None:
                expected = (session_id, run_id, kind, encoded, target_hash, tool_call_id)
                if tuple(old[k] for k in ('session_id', 'run_id', 'kind', 'payload_json', 'target_hash', 'tool_call_id')) != expected:
                    raise ValueError('Snapshot identity is immutable')
                return ident
            conn.execute('INSERT INTO mas_records VALUES (?,?,?,?,?,?,?,?,?)',
                         (ident, session_id, run_id, kind, encoded, content_hash(json.loads(encoded)), target_hash, tool_call_id, _now()))
        return ident

    def _record(self, session_id, run_id, record_id, kind=None):
        _key(record_id)
        self._run(session_id, run_id)
        row = self._conn.execute('SELECT * FROM mas_records WHERE session_id=? AND run_id=? AND id=?',
                                 (session_id, run_id, record_id)).fetchone()
        if row is None or kind is not None and row['kind'] != kind:
            raise ValueError('Unknown run-owned snapshot or wrong kind')
        payload = json.loads(row['payload_json'])
        if content_hash(payload) != row['content_hash']:
            raise ValueError('Snapshot integrity check failed')
        return {k: row[k] for k in ('id', 'session_id', 'run_id', 'kind', 'content_hash', 'target_hash', 'tool_call_id', 'created_at')} | {'payload': payload}

    def load_record(self, session_id, run_id, record_id, *, kind=None):
        with self._transaction():
            return self._record(session_id, run_id, record_id, kind)

    def save_dataset(self, session_id, run_id, payload, *, target_hash, tool_call_id=None):
        return self.register_record(session_id, run_id, 'dataset', payload, target_hash=target_hash, tool_call_id=tool_call_id)

    def load_dataset(self, session_id, run_id, dataset_id):
        return self.load_record(session_id, run_id, dataset_id, kind='dataset')['payload']

    def begin_tool_call(self, session_id, run_id, role, call):
        """Reserve a call ID and consume its durable counter before execution."""
        from services.mas.contracts import ToolCall
        if not isinstance(call, ToolCall):
            raise ValueError('Invalid tool call')
        _key(call.id); _key(call.name); _key(role)
        encoded = _encode(call)
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            row = conn.execute('SELECT * FROM mas_tool_calls WHERE session_id=? AND run_id=? AND id=?',
                               (session_id, run_id, call.id)).fetchone()
            if row is not None:
                if row['role'] != role or row['call_json'] != encoded:
                    raise ValueError('Tool call identity is immutable')
                return {'state': 'complete' if row['result_json'] is not None else 'pending',
                        'result': json.loads(row['result_json']) if row['result_json'] is not None else None}
            _count(self._run(session_id, run_id)['tool_calls'] + 1)
            conn.execute('INSERT INTO mas_tool_calls (session_id,run_id,id,role,call_json,created_at) VALUES (?,?,?,?,?,?)',
                         (session_id, run_id, call.id, role, encoded, _now()))
            conn.execute('UPDATE mas_runs SET tool_calls=tool_calls+1 WHERE id=?', (run_id,))
            self._append_event(conn, session_id, run_id, 'tool_call', {'role': role, 'call': json.loads(encoded)}, call.id)
            return {'state': 'started', 'result': None}

    def complete_tool_call(self, session_id, run_id, call_id, result):
        from services.mas.contracts import ToolResult
        if not isinstance(result, ToolResult) or type(result.ok) is not bool:
            raise ValueError('Invalid tool result')
        _key(call_id)
        encoded = _encode(result)
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            row = conn.execute('SELECT * FROM mas_tool_calls WHERE session_id=? AND run_id=? AND id=?',
                               (session_id, run_id, call_id)).fetchone()
            if row is None:
                raise ValueError('Unknown run-owned tool call')
            if row['result_json'] is not None:
                if row['result_json'] != encoded:
                    raise ValueError('Tool result is immutable')
                return
            conn.execute('UPDATE mas_tool_calls SET result_json=?,completed_at=? WHERE session_id=? AND run_id=? AND id=?',
                         (encoded, _now(), session_id, run_id, call_id))
            self._append_event(conn, session_id, run_id, 'tool_result', {'result': json.loads(encoded)}, call_id)

    def finish_run(self, session_id, run_id, *, status='completed'):
        if status not in ('completed', 'failed', 'cancelled'):
            raise ValueError('Invalid terminal run status')
        with self._transaction() as conn:
            self._run(session_id, run_id, writable=True)
            conn.execute('UPDATE mas_runs SET status=?,finished_at=?,owner=NULL WHERE id=?', (status, _now(), run_id))

    def close(self):
        with self._lock:
            if self._closed:
                return
            with self._transaction() as conn:
                conn.execute("UPDATE mas_runs SET status='interrupted',owner=NULL WHERE owner=? AND status='running'", (self._owner,))
            self._conn.close()
            self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
