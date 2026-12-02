"""Versioned schema migrations for an account database.

``PRAGMA user_version`` records the last migration applied to a database. Each
migration runs once, in order, inside its own transaction, so a failure leaves
the database at the previous version instead of half-migrated.

Rules for changing the schema:

* Never edit a migration that has shipped. Append a new one with the next
  number, even to fix a mistake in an earlier one.
* A migration must work on every database the previous version could have
  produced. Version 1 is special: it adopts databases created before
  versioning existed, so it only adds what is missing.
* Data rewrites belong in a migration, not in request handlers.
"""
import sqlite3

BASELINE_SQL = """
CREATE TABLE IF NOT EXISTS scenarios (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, category TEXT NOT NULL,
  data TEXT NOT NULL, custom INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations (
  id INTEGER PRIMARY KEY, scenario_id INTEGER NOT NULL REFERENCES scenarios(id),
  day TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
  started_at TEXT NOT NULL, finished_at TEXT, summary TEXT,
  summary_upto INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
  role TEXT NOT NULL CHECK(role IN ('partner','user')), content TEXT NOT NULL,
  feedback TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS speech_attempts (
  id INTEGER PRIMARY KEY,
  message_id INTEGER NOT NULL UNIQUE REFERENCES messages(id) ON DELETE CASCADE,
  conversation_id INTEGER NOT NULL REFERENCES conversations(id),
  audio_path TEXT NOT NULL, mime TEXT NOT NULL,
  duration_ms INTEGER NOT NULL DEFAULT 0, transcript TEXT,
  words INTEGER NOT NULL DEFAULT 0, wpm REAL NOT NULL DEFAULT 0,
  pauses INTEGER NOT NULL DEFAULT 0, fillers INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS debriefs (
  id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL UNIQUE REFERENCES conversations(id),
  data TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('mistake','expression')),
  entry_type TEXT NOT NULL DEFAULT 'sentence',
  conversation_id INTEGER REFERENCES conversations(id), data TEXT NOT NULL,
  error_type TEXT, saved INTEGER NOT NULL DEFAULT 1, deleted INTEGER NOT NULL DEFAULT 0,
  stage INTEGER NOT NULL DEFAULT 0, due TEXT NOT NULL, created_at TEXT NOT NULL,
  origin TEXT NOT NULL DEFAULT 'debrief',
  stability REAL NOT NULL DEFAULT 0, difficulty REAL NOT NULL DEFAULT 5,
  reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
  fsrs_state TEXT NOT NULL DEFAULT 'new', last_review TEXT,
  elapsed_days INTEGER NOT NULL DEFAULT 0, scheduled_days INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
  result TEXT NOT NULL, reviewed_at TEXT NOT NULL, next_due TEXT NOT NULL,
  elapsed_days INTEGER NOT NULL DEFAULT 0, scheduled_days INTEGER NOT NULL DEFAULT 0,
  stability_before REAL, stability_after REAL,
  difficulty_before REAL, difficulty_after REAL,
  state_before TEXT, state_after TEXT);
CREATE TABLE IF NOT EXISTS grammar_lessons (
  topic TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grammar_sessions (
  id INTEGER PRIMARY KEY, topic TEXT NOT NULL, items TEXT NOT NULL, results TEXT NOT NULL DEFAULT '{}',
  score INTEGER, created_at TEXT NOT NULL, finished_at TEXT);
CREATE TABLE IF NOT EXISTS lookups (
  key TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS series (
  id INTEGER PRIMARY KEY, data TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage_events (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'llm', task TEXT, conversation_id INTEGER,
  job_id TEXT,
  provider TEXT, model TEXT, prompt_tokens INTEGER NOT NULL DEFAULT 0,
  cached_tokens INTEGER NOT NULL DEFAULT 0, completion_tokens INTEGER NOT NULL DEFAULT 0,
  total_tokens INTEGER NOT NULL DEFAULT 0, chars INTEGER NOT NULL DEFAULT 0,
  cost REAL, priced INTEGER NOT NULL DEFAULT 1,
  estimated INTEGER NOT NULL DEFAULT 0, latency_ms INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ok', attempts INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS generation_jobs (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, status TEXT NOT NULL,
  stage TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, message TEXT,
  error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  finished_at TEXT, created_count INTEGER NOT NULL DEFAULT 0,
  replace_requested INTEGER NOT NULL DEFAULT 0, result TEXT);
CREATE INDEX IF NOT EXISTS messages_conv ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS speech_message ON speech_attempts(message_id);
CREATE INDEX IF NOT EXISTS speech_conversation ON speech_attempts(conversation_id);
CREATE INDEX IF NOT EXISTS items_due ON items(due);
CREATE INDEX IF NOT EXISTS items_due_visible ON items(saved, deleted, due);
CREATE INDEX IF NOT EXISTS items_visible_id ON items(deleted, id);
CREATE INDEX IF NOT EXISTS items_kind_created ON items(kind, created_at);
CREATE INDEX IF NOT EXISTS usage_events_created ON usage_events(created_at);
CREATE INDEX IF NOT EXISTS usage_events_conv ON usage_events(conversation_id);
CREATE INDEX IF NOT EXISTS usage_events_kind_created ON usage_events(kind, created_at);
CREATE INDEX IF NOT EXISTS messages_created ON messages(created_at);
CREATE INDEX IF NOT EXISTS reviews_at ON reviews(reviewed_at);
CREATE INDEX IF NOT EXISTS reviews_item ON reviews(item_id, id);
CREATE INDEX IF NOT EXISTS generation_jobs_user ON generation_jobs(user_id, status, updated_at);
"""

# Columns added to the original tables before versioning existed. Version 1
# adds whichever ones an old database is missing.
LEGACY_COLUMNS = (
    ('scenarios', 'series_id', 'INTEGER'), ('scenarios', 'episode_no', 'INTEGER'),
    ('scenarios', 'challenge', 'TEXT'), ('conversations', 'difficulty', 'INTEGER'),
    ('conversations', 'listening', 'INTEGER NOT NULL DEFAULT 0'), ('grammar_sessions', 'story', 'TEXT'),
    ('conversations', 'summary', 'TEXT'),
    ('conversations', 'summary_upto', 'INTEGER NOT NULL DEFAULT 0'),
    ('messages', 'translation', 'TEXT'), ('items', 'origin', "TEXT NOT NULL DEFAULT 'debrief'"),
    ('usage_events', 'kind', "TEXT NOT NULL DEFAULT 'llm'"),
    ('usage_events', 'chars', 'INTEGER NOT NULL DEFAULT 0'),
    ('usage_events', 'job_id', 'TEXT'),
    ('usage_events', 'latency_ms', 'INTEGER NOT NULL DEFAULT 0'),
    ('usage_events', 'status', "TEXT NOT NULL DEFAULT 'ok'"),
    ('usage_events', 'attempts', 'INTEGER NOT NULL DEFAULT 1'),
    ('items', 'entry_type', "TEXT NOT NULL DEFAULT 'sentence'"),
    ('items', 'stability', 'REAL NOT NULL DEFAULT 0'),
    ('items', 'difficulty', 'REAL NOT NULL DEFAULT 5'),
    ('items', 'reps', 'INTEGER NOT NULL DEFAULT 0'),
    ('items', 'lapses', 'INTEGER NOT NULL DEFAULT 0'),
    ('items', 'fsrs_state', "TEXT NOT NULL DEFAULT 'new'"),
    ('items', 'last_review', 'TEXT'),
    ('items', 'elapsed_days', 'INTEGER NOT NULL DEFAULT 0'),
    ('items', 'scheduled_days', 'INTEGER NOT NULL DEFAULT 0'),
    ('items', 'suspended', 'INTEGER NOT NULL DEFAULT 0'),
    ('reviews', 'elapsed_days', 'INTEGER NOT NULL DEFAULT 0'),
    ('reviews', 'scheduled_days', 'INTEGER NOT NULL DEFAULT 0'),
    ('reviews', 'stability_before', 'REAL'),
    ('reviews', 'stability_after', 'REAL'),
    ('reviews', 'difficulty_before', 'REAL'),
    ('reviews', 'difficulty_after', 'REAL'),
    ('reviews', 'state_before', 'TEXT'),
    ('reviews', 'state_after', 'TEXT'),
)


def run_script(db, script):
    """Execute a multi-statement script inside the current transaction.

    ``Connection.executescript`` commits before it runs, which would break the
    one-transaction-per-migration guarantee, so statements are split here.
    """
    statement = ''
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            if statement.strip():
                db.execute(statement)
            statement = ''
    if statement.strip():
        raise sqlite3.ProgrammingError('incomplete SQL in migration: ' + statement[:80])


def _columns(db, table):
    return {row[1] for row in db.execute(f'PRAGMA table_info({table})')}


def m001_baseline(db):
    run_script(db, BASELINE_SQL)
    for table, col, decl in LEGACY_COLUMNS:
        if col not in _columns(db, table):
            db.execute(f'ALTER TABLE {table} ADD COLUMN {col} {decl}')
    # Indexes on columns that very old databases only gain in the loop above.
    db.execute('CREATE INDEX IF NOT EXISTS items_type_due ON items(entry_type, saved, deleted, due)')
    db.execute('CREATE INDEX IF NOT EXISTS usage_events_job ON usage_events(job_id)')


def fts5_trigram_available(db):
    try:
        db.execute("CREATE VIRTUAL TABLE temp.fts_probe USING fts5(x, tokenize='trigram')")
        db.execute('DROP TABLE temp.fts_probe')
        return True
    except sqlite3.OperationalError:
        return False


def item_search_text(row):
    """SQL expression for the searchable text of one item row.

    Every string value inside the item's JSON (not the key names), plus its
    error type. Malformed JSON is indexed as raw text.
    """
    return (
        f"COALESCE(CASE WHEN json_valid({row}.data) "
        f"THEN (SELECT group_concat(value, ' ') FROM json_tree({row}.data) WHERE type = 'text') "
        f"ELSE {row}.data END, '') || ' ' || COALESCE({row}.error_type, '')"
    )


def m002_items_search(db):
    """Full-text index for notebook search: substring matching, any case."""
    if not fts5_trigram_available(db):
        return  # services.catalog falls back to LIKE when items_fts is missing
    new = item_search_text('new')
    run_script(db, f"""
CREATE VIRTUAL TABLE items_fts USING fts5(body, tokenize='trigram');
INSERT INTO items_fts(rowid, body) SELECT id, {item_search_text('items')} FROM items;
CREATE TRIGGER items_fts_insert AFTER INSERT ON items BEGIN
  INSERT INTO items_fts(rowid, body) VALUES (new.id, {new});
END;
CREATE TRIGGER items_fts_update AFTER UPDATE OF data, error_type ON items BEGIN
  DELETE FROM items_fts WHERE rowid = old.id;
  INSERT INTO items_fts(rowid, body) VALUES (new.id, {new});
END;
CREATE TRIGGER items_fts_delete AFTER DELETE ON items BEGIN
  DELETE FROM items_fts WHERE rowid = old.id;
END;
""")


def m003_usage_request_id(db):
    """Which HTTP request made each model or speech call (see core.observability)."""
    if 'request_id' not in _columns(db, 'usage_events'):
        db.execute('ALTER TABLE usage_events ADD COLUMN request_id TEXT')
    db.execute('CREATE INDEX IF NOT EXISTS usage_events_request ON usage_events(request_id)')


MIGRATIONS = (
    (1, 'baseline', m001_baseline),
    (2, 'items_search', m002_items_search),
    (3, 'usage_request_id', m003_usage_request_id),
)
LATEST = MIGRATIONS[-1][0]


def current_version(db):
    return db.execute('PRAGMA user_version').fetchone()[0]


def migrate(db):
    """Bring ``db`` (opened with ``isolation_level=None``) up to ``LATEST``.

    Returns the versions applied. A database written by a newer Parley, whose
    version is above ``LATEST``, is left as it is.
    """
    applied = []
    for version, _name, step in MIGRATIONS:
        if version <= current_version(db):
            continue
        db.execute('BEGIN IMMEDIATE')
        try:
            if version > current_version(db):  # another process may have migrated meanwhile
                step(db)
                db.execute(f'PRAGMA user_version = {version}')
                applied.append(version)
            db.execute('COMMIT')
        except BaseException:
            db.execute('ROLLBACK')
            raise
    return applied
