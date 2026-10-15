"""Additive SQLite schema with online backups and copy-first validation.

Migration is explicit; importing services or opening legacy storage never runs it.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from functools import lru_cache
import sqlite3
import tempfile
import uuid

from app_config import INFRA_SCHEMA_VERSION
from services.infra.contracts import MigrationReceipt

VERSION = INFRA_SCHEMA_VERSION
TABLES = {name: f"infra_{name}" for name in (
    "sources", "assets", "components", "inspections", "observations", "evidence",
    "standards", "assessments", "assessment_inputs", "forecasts", "maintenance",
    "maintenance_assessments", "maintenance_forecasts", "operations", "legacy_links", "forecast_inputs",
)}


@contextmanager
def connect(path: Path, *, read_only: bool = False):
    path = Path(path).resolve()
    uri = path.as_uri() + ("?mode=ro" if read_only else "?mode=rwc")
    conn = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
    finally:
        if conn.in_transaction:
            conn.rollback()
        conn.close()


def now_text() -> str:
    return datetime.now(timezone.utc).isoformat()


DDL = (
    """CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)""",
    """CREATE TABLE infra_sources (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        kind TEXT NOT NULL CHECK(kind IN ('ltpp','simulated','vehicle','legacy','manual')),
        dataset_version TEXT, uri TEXT, sha256 TEXT, imported_at TEXT NOT NULL,
        seed INTEGER, units_description TEXT,
        CHECK(sha256 IS NULL OR length(sha256)=64))""",
    """CREATE TABLE infra_assets (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        asset_type TEXT NOT NULL CHECK(asset_type IN ('road','bridge','tunnel')),
        name TEXT NOT NULL, parent_id TEXT REFERENCES infra_assets(id),
        external_id TEXT, geometry_json TEXT, crs TEXT,
        source_id TEXT NOT NULL REFERENCES infra_sources(id),
        CHECK(parent_id IS NULL OR parent_id<>id),
        CHECK(geometry_json IS NULL OR (json_valid(geometry_json) AND crs IS NOT NULL)))""",
    """CREATE TABLE infra_components (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        asset_id TEXT NOT NULL REFERENCES infra_assets(id), parent_id TEXT,
        component_type TEXT NOT NULL CHECK(length(component_type)>0), name TEXT NOT NULL,
        UNIQUE(id,asset_id), CHECK(parent_id IS NULL OR parent_id<>id),
        FOREIGN KEY(parent_id,asset_id) REFERENCES infra_components(id,asset_id))""",
    """CREATE TABLE infra_evidence (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        source_id TEXT NOT NULL REFERENCES infra_sources(id),
        relative_path TEXT NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256)=64),
        media_type TEXT NOT NULL, capture_time TEXT)""",
    """CREATE TABLE infra_inspections (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        asset_id TEXT NOT NULL REFERENCES infra_assets(id), component_id TEXT,
        survey_batch_id TEXT, direction TEXT, lane TEXT,
        chainage_start_m REAL, chainage_end_m REAL, surveyed_length_m REAL, surveyed_area_m2 REAL,
        observed_at TEXT NOT NULL CHECK(length(observed_at)>0),
        recorded_at TEXT NOT NULL CHECK(length(recorded_at)>0),
        method TEXT NOT NULL, method_version TEXT,
        source_id TEXT NOT NULL REFERENCES infra_sources(id), source_record_id TEXT NOT NULL,
        UNIQUE(source_id,source_record_id), UNIQUE(id,asset_id),
        FOREIGN KEY(component_id,asset_id) REFERENCES infra_components(id,asset_id),
        CHECK(chainage_start_m IS NULL OR chainage_start_m>=0),
        CHECK(chainage_end_m IS NULL OR chainage_end_m>=chainage_start_m),
        CHECK(surveyed_length_m IS NULL OR surveyed_length_m>=0),
        CHECK(surveyed_area_m2 IS NULL OR surveyed_area_m2>=0))""",
    """CREATE TABLE infra_observations (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        inspection_id TEXT NOT NULL REFERENCES infra_inspections(id), metric_code TEXT NOT NULL,
        raw_value, raw_unit TEXT, value REAL, unit TEXT, raw_label TEXT, standard_label TEXT,
        severity_class TEXT, calibration_ref TEXT, quality_flag TEXT NOT NULL DEFAULT 'unverified',
        missing_reason TEXT, evidence_id TEXT REFERENCES infra_evidence(id),
        CHECK(value IS NULL OR typeof(value) IN ('real','integer')),
        CHECK(value IS NULL OR unit IS NOT NULL))""",
    """CREATE TABLE infra_standards (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0), code TEXT NOT NULL,
        edition TEXT NOT NULL, title TEXT NOT NULL, effective_date TEXT,
        applicability TEXT, source_uri TEXT, document_hash TEXT, verified_at TEXT,
        UNIQUE(code,edition))""",
    """CREATE TABLE infra_assessments (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        asset_id TEXT NOT NULL REFERENCES infra_assets(id), component_id TEXT, as_of TEXT NOT NULL,
        standard_id TEXT NOT NULL REFERENCES infra_standards(id),
        result_json TEXT NOT NULL CHECK(json_valid(result_json)), input_hash TEXT NOT NULL,
        algorithm_version TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('complete','partial','insufficient_data','not_applicable')),
        FOREIGN KEY(component_id,asset_id) REFERENCES infra_components(id,asset_id))""",
    """CREATE TABLE infra_assessment_inputs (
        assessment_id TEXT NOT NULL REFERENCES infra_assessments(id),
        observation_id TEXT NOT NULL REFERENCES infra_observations(id),
        PRIMARY KEY(assessment_id,observation_id))""",
    """CREATE TABLE infra_forecasts (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0),
        component_id TEXT NOT NULL REFERENCES infra_components(id), metric_code TEXT NOT NULL,
        origin_time TEXT NOT NULL, horizon_months INTEGER NOT NULL CHECK(typeof(horizon_months)='integer' AND horizon_months>0),
        model_version TEXT NOT NULL, input_hash TEXT NOT NULL,
        values_json TEXT NOT NULL CHECK(json_valid(values_json)),
        limitations_json TEXT NOT NULL CHECK(json_valid(limitations_json)),
        status TEXT NOT NULL CHECK(status IN ('complete','partial','insufficient_data','not_applicable')))""",
    """CREATE TABLE infra_maintenance (
        id TEXT PRIMARY KEY NOT NULL CHECK(length(id)>0), candidate_id TEXT NOT NULL,
        asset_id TEXT NOT NULL REFERENCES infra_assets(id), component_id TEXT,
        action TEXT NOT NULL, quantity REAL CHECK(quantity>=0), quantity_unit TEXT,
        unit_price REAL CHECK(unit_price>=0), cost_basis TEXT, effect_basis TEXT,
        cost_catalog_version TEXT, input_hash TEXT, assumptions_json TEXT,
        planned_at TEXT, performed_at TEXT, estimated_cost REAL CHECK(estimated_cost>=0),
        actual_cost REAL CHECK(actual_cost>=0), currency TEXT NOT NULL, status TEXT NOT NULL,
        FOREIGN KEY(component_id,asset_id) REFERENCES infra_components(id,asset_id),
        CHECK(assumptions_json IS NULL OR json_valid(assumptions_json)))""",
    """CREATE TABLE infra_maintenance_assessments (
        maintenance_id TEXT NOT NULL REFERENCES infra_maintenance(id),
        assessment_id TEXT NOT NULL REFERENCES infra_assessments(id),
        PRIMARY KEY(maintenance_id,assessment_id))""",
    """CREATE TABLE infra_maintenance_forecasts (
        maintenance_id TEXT NOT NULL REFERENCES infra_maintenance(id),
        forecast_id TEXT NOT NULL REFERENCES infra_forecasts(id),
        PRIMARY KEY(maintenance_id,forecast_id))""",
    """CREATE TABLE infra_operations (
        operation_id TEXT PRIMARY KEY NOT NULL CHECK(length(operation_id)>0),
        command TEXT NOT NULL, payload_hash TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('committed','pending_export','needs_review')),
        receipt_json TEXT NOT NULL CHECK(json_valid(receipt_json)), created_at TEXT NOT NULL)""",
    """CREATE TABLE infra_legacy_links (
        legacy_table TEXT NOT NULL CHECK(legacy_table IN ('inspections','decisions','ai_analyses')),
        legacy_id TEXT NOT NULL, entity_type TEXT NOT NULL CHECK(entity_type IN ('inspection','maintenance','assessment')),
        entity_id TEXT, PRIMARY KEY(legacy_table,legacy_id,entity_type))""",
)

INDEXES = (
    ('assets_source', 'assets', 'source_id'), ('assets_parent', 'assets', 'parent_id'),
    ('components_asset', 'components', 'asset_id'), ('components_parent', 'components', 'parent_id'),
    ('inspections_component_time', 'inspections', 'component_id,observed_at'),
    ('inspections_asset_time', 'inspections', 'asset_id,observed_at'),
    ('inspections_survey', 'inspections', 'survey_batch_id,direction,lane'),
    ('observations_metric', 'observations', 'inspection_id,metric_code'),
    ('observations_evidence', 'observations', 'evidence_id'),
    ('evidence_source', 'evidence', 'source_id'),
    ('assessments_component', 'assessments', 'component_id,as_of'),
    ('assessment_observation', 'assessment_inputs', 'observation_id'),
    ('forecasts_component', 'forecasts', 'component_id,origin_time'),
    ('maintenance_asset', 'maintenance', 'asset_id,performed_at'),
    ('maintenance_component', 'maintenance', 'component_id,performed_at'),
    ('maintenance_assessment', 'maintenance_assessments', 'assessment_id'),
    ('maintenance_forecast', 'maintenance_forecasts', 'forecast_id'),
)


def _triggers():
    # Enforce ownership even for callers outside the repository. INSERT and UPDATE
    # share these checks so later services cannot accidentally weaken the schema.
    rules = [
        ('assets', 'parent_type', "NEW.parent_id IS NOT NULL AND EXISTS(SELECT 1 FROM infra_assets p WHERE p.id=NEW.parent_id AND p.asset_type<>NEW.asset_type)", 'asset parent type mismatch'),
        ('assets', 'child_type', "EXISTS(SELECT 1 FROM infra_assets c WHERE c.parent_id=NEW.id AND c.asset_type<>NEW.asset_type)", 'asset child type mismatch'),
        ('assessment_inputs', 'input_owner', "EXISTS(SELECT 1 FROM infra_assessments a JOIN infra_observations o ON o.id=NEW.observation_id JOIN infra_inspections i ON i.id=o.inspection_id WHERE a.id=NEW.assessment_id AND (a.asset_id<>i.asset_id OR (a.component_id IS NOT NULL AND (i.component_id IS NULL OR a.component_id<>i.component_id))))", 'assessment input ownership mismatch'),
        ('maintenance_assessments', 'basis_owner', "EXISTS(SELECT 1 FROM infra_maintenance m JOIN infra_assessments a ON a.id=NEW.assessment_id WHERE m.id=NEW.maintenance_id AND (m.asset_id<>a.asset_id OR (m.component_id IS NOT NULL AND (a.component_id IS NULL OR m.component_id<>a.component_id))))", 'maintenance assessment ownership mismatch'),
        ('maintenance_forecasts', 'forecast_owner', "EXISTS(SELECT 1 FROM infra_maintenance m JOIN infra_forecasts f ON f.id=NEW.forecast_id JOIN infra_components c ON c.id=f.component_id WHERE m.id=NEW.maintenance_id AND (m.asset_id<>c.asset_id OR (m.component_id IS NOT NULL AND m.component_id<>f.component_id)))", 'maintenance forecast ownership mismatch'),
    ]
    for table in ('assets', 'components'):
        rules.append((table, 'acyclic', f"NEW.parent_id IS NOT NULL AND EXISTS(WITH RECURSIVE ancestors(id,parent_id) AS (SELECT id,parent_id FROM infra_{table} WHERE id=NEW.parent_id UNION SELECT p.id,p.parent_id FROM infra_{table} p JOIN ancestors a ON p.id=a.parent_id) SELECT 1 FROM ancestors WHERE id=NEW.id)", 'hierarchy cycle'))
    for table, columns in {
        'inspections': ('chainage_start_m','chainage_end_m','surveyed_length_m','surveyed_area_m2'),
        'observations': ('value',),
        'maintenance': ('quantity','unit_price','estimated_cost','actual_cost'),
    }.items():
        invalid = ' OR '.join(f"(NEW.{c} IS NOT NULL AND (typeof(NEW.{c}) NOT IN ('real','integer') OR abs(NEW.{c})>1.7976931348623157e308))" for c in columns)
        rules.append((table, 'finite_numbers', invalid, 'physical values must be finite numbers'))
    for table, suffix, predicate, error in rules:
        for event in ('INSERT', 'UPDATE'):
            yield f"CREATE TRIGGER infra_{table}_{suffix}_{event.lower()} BEFORE {event} ON infra_{table} WHEN {predicate} BEGIN SELECT RAISE(ABORT,'{error}'); END"
    # Ownership is immutable in v1. Corrected ownership requires a new record and
    # an explicit later reconciliation workflow, never silent provenance changes.
    for table, columns in {
        'components': ('asset_id',), 'inspections': ('asset_id', 'component_id'),
        'observations': ('inspection_id',), 'assessments': ('asset_id', 'component_id'),
        'forecasts': ('component_id',), 'maintenance': ('asset_id', 'component_id'),
    }.items():
        predicate = ' OR '.join(f'NEW.{c} IS NOT OLD.{c}' for c in columns)
        yield f"CREATE TRIGGER infra_{table}_immutable_owner BEFORE UPDATE ON infra_{table} WHEN {predicate} BEGIN SELECT RAISE(ABORT,'record ownership is immutable'); END"
    for kind, table in (('inspection', 'inspections'), ('maintenance', 'maintenance'), ('assessment', 'assessments')):
        for event in ('INSERT', 'UPDATE'):
            yield f"""CREATE TRIGGER infra_legacy_{kind}_{event.lower()} BEFORE {event} ON infra_legacy_links
                WHEN NEW.entity_type='{kind}' AND NEW.entity_id IS NOT NULL
                AND NOT EXISTS(SELECT 1 FROM infra_{table} WHERE id=NEW.entity_id)
                BEGIN SELECT RAISE(ABORT,'legacy link target missing'); END"""


def current_version(conn) -> int:
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone():
        return 0
    rows = [r[0] for r in conn.execute('SELECT version FROM schema_migrations ORDER BY version')]
    if rows and max(rows) > VERSION:
        raise ValueError('Database uses a newer infrastructure schema')
    if rows != list(range(1, len(rows) + 1)):
        raise ValueError('Non-contiguous infrastructure migrations')
    return rows[-1] if rows else 0


def _schema_statements():
    yield from DDL
    for suffix, table, columns in INDEXES:
        yield f'CREATE INDEX infra_{suffix}_idx ON infra_{table}({columns})'
    yield from _triggers()


HISTORY_DDL = (
    'ALTER TABLE infra_maintenance ADD COLUMN source_id TEXT REFERENCES infra_sources(id)',
    'ALTER TABLE infra_maintenance ADD COLUMN source_record_id TEXT',
    'CREATE UNIQUE INDEX infra_maintenance_source_key_idx ON infra_maintenance(source_id,source_record_id) WHERE source_id IS NOT NULL',
    'CREATE INDEX infra_maintenance_source_idx ON infra_maintenance(source_id)',
)


def _history_statements():
    yield from HISTORY_DDL
    for event in ('INSERT', 'UPDATE'):
        yield f"""CREATE TRIGGER infra_maintenance_history_{event.lower()} BEFORE {event} ON infra_maintenance
            WHEN (NEW.source_id IS NULL)<>(NEW.source_record_id IS NULL)
            OR (NEW.source_id IS NOT NULL AND (length(NEW.source_record_id)=0 OR NEW.status<>'performed' OR NEW.performed_at IS NULL OR length(NEW.performed_at)=0))
            BEGIN SELECT RAISE(ABORT,'historical maintenance requires source key and performed date'); END"""
    yield """CREATE TRIGGER infra_maintenance_immutable_source BEFORE UPDATE ON infra_maintenance
        WHEN NEW.source_id IS NOT OLD.source_id OR NEW.source_record_id IS NOT OLD.source_record_id
        BEGIN SELECT RAISE(ABORT,'maintenance source identity is immutable'); END"""


ASSESSMENT_DDL = (
    "ALTER TABLE infra_components ADD COLUMN road_class TEXT CHECK(road_class IS NULL OR road_class IN ('expressway','class_i','class_ii','class_iii','class_iv'))",
    "ALTER TABLE infra_components ADD COLUMN pavement_type TEXT CHECK(pavement_type IS NULL OR pavement_type IN ('asphalt','concrete'))",
    "ALTER TABLE infra_components ADD COLUMN applicability_json TEXT CHECK(applicability_json IS NULL OR (json_valid(applicability_json) AND json_type(applicability_json)='object'))",
    "ALTER TABLE infra_inspections ADD COLUMN survey_metadata_json TEXT CHECK(survey_metadata_json IS NULL OR (json_valid(survey_metadata_json) AND json_type(survey_metadata_json)='object'))",
)


ANALYSIS_DDL = (
    "ALTER TABLE infra_forecasts ADD COLUMN result_json TEXT CHECK(result_json IS NULL OR json_valid(result_json))",
    "ALTER TABLE infra_maintenance ADD COLUMN proposal_json TEXT CHECK(proposal_json IS NULL OR json_valid(proposal_json))",
    """CREATE TABLE infra_forecast_inputs (
        forecast_id TEXT NOT NULL REFERENCES infra_forecasts(id),
        observation_id TEXT NOT NULL REFERENCES infra_observations(id),
        PRIMARY KEY(forecast_id,observation_id))""",
    "CREATE INDEX infra_forecast_observation_idx ON infra_forecast_inputs(observation_id)",
)


def _analysis_statements():
    yield from ANALYSIS_DDL
    for event in ('INSERT','UPDATE'):
        yield f"""CREATE TRIGGER infra_forecast_inputs_owner_{event.lower()} BEFORE {event} ON infra_forecast_inputs
            WHEN EXISTS(SELECT 1 FROM infra_forecasts f JOIN infra_observations o ON o.id=NEW.observation_id
                JOIN infra_inspections i ON i.id=o.inspection_id WHERE f.id=NEW.forecast_id
                AND (i.component_id IS NULL OR i.component_id<>f.component_id))
            BEGIN SELECT RAISE(ABORT,'forecast input ownership mismatch'); END"""
        yield f"""CREATE TRIGGER infra_maintenance_history_proposal_{event.lower()} BEFORE {event} ON infra_maintenance
            WHEN NEW.source_id IS NOT NULL AND NEW.proposal_json IS NOT NULL
            BEGIN SELECT RAISE(ABORT,'historical maintenance is not an approved proposal'); END"""


def _apply_schema(conn):
    version = current_version(conn)
    if version == 0:
        for statement in _schema_statements():
            conn.execute(statement)
        conn.execute('INSERT INTO schema_migrations VALUES(?,?,?)', (1, 'infrastructure-core', now_text()))
        version = 1
    if version == 1:
        for statement in _history_statements():
            conn.execute(statement)
        conn.execute('INSERT INTO schema_migrations VALUES(?,?,?)', (2, 'historical-maintenance-provenance', now_text()))
        version = 2
    if version == 2:
        for statement in ASSESSMENT_DDL:
            conn.execute(statement)
        conn.execute('INSERT INTO schema_migrations VALUES(?,?,?)', (3, 'assessment-survey-evidence', now_text()))
        version = 3
    if version == 3:
        for statement in _analysis_statements():
            conn.execute(statement)
        conn.execute('INSERT INTO schema_migrations VALUES(?,?,?)', (4, 'analysis-snapshots-and-approved-proposals', now_text()))


@lru_cache(maxsize=4)
def _expected_structure(version):
    with sqlite3.connect(':memory:') as expected:
        for statement in _schema_statements():
            expected.execute(statement)
        if version >= 2:
            for statement in _history_statements():
                expected.execute(statement)
        if version >= 3:
            for statement in ASSESSMENT_DDL:
                expected.execute(statement)
        if version >= 4:
            for statement in _analysis_statements():
                expected.execute(statement)
        return {row[0]: ' '.join(row[1].split()) for row in expected.execute(
            'SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL')}


def _check(conn):
    if conn.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise ValueError('SQLite integrity check failed')
    if conn.execute('PRAGMA foreign_key_check').fetchall():
        raise ValueError('SQLite foreign key check failed')
    version = current_version(conn)
    if version > 0:
        actual = {row[0]: ' '.join(row[1].split()) for row in conn.execute(
            'SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL')}
        for name, definition in _expected_structure(version).items():
            if actual.get(name) != definition:
                raise ValueError(f'Infrastructure schema mismatch: {name}')


def migrate(path: Path) -> MigrationReceipt:
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        version = current_version(conn)
        if version == VERSION:
            _check(conn)
            return MigrationReceipt(version, version, None, False)
        backup_dir = path.parent / 'backups'
        backup_dir.mkdir(exist_ok=True)
        backup_path = backup_dir / f'{path.name}.pre-infra-v{VERSION}.{uuid.uuid4().hex}.sqlite3'
        with connect(backup_path) as backup:
            conn.backup(backup)
            _check(backup)
        # Validate the exact same migration on a disposable online-backup copy.
        with tempfile.TemporaryDirectory(prefix='infra-migration-', dir=path.parent) as directory:
            with connect(Path(directory) / 'validation.sqlite3') as preview:
                with connect(backup_path, read_only=True) as backup:
                    backup.backup(preview)
                preview.execute('BEGIN IMMEDIATE')
                _apply_schema(preview)
                _check(preview)
                preview.commit()
        conn.execute('BEGIN IMMEDIATE')
        try:
            # Another process may have completed this migration while validating.
            live_version = current_version(conn)
            if live_version != VERSION:
                _apply_schema(conn)
            _check(conn)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        return MigrationReceipt(version, VERSION, str(backup_path), live_version != VERSION)


def restore_backup(backup_path: Path, destination: Path) -> None:
    """Restore into a NEW file only; never overwrite a live database or WAL."""
    backup_path, destination = Path(backup_path).resolve(), Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    sidecars = [Path(str(destination) + suffix) for suffix in ('-wal', '-shm', '-journal')]
    if any(path.exists() for path in sidecars):
        raise FileExistsError('Restore destination has SQLite sidecar files')
    # Exclusive creation prevents an accidental overwrite between check and open.
    with destination.open('xb'):
        pass
    try:
        with connect(backup_path, read_only=True) as source, connect(destination) as target:
            _check(source)
            source.backup(target)
            _check(target)
    except BaseException:
        destination.unlink(missing_ok=True)
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)
        raise
