PRAGMA foreign_keys = ON;
PRAGMA user_version = 2;

CREATE TABLE IF NOT EXISTS system_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    current_date TEXT NOT NULL,
    stamp INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS member (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    joined_date TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS receipt (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_no TEXT NOT NULL UNIQUE,
    member_id INTEGER NOT NULL REFERENCES member(id),
    purchase_date TEXT NOT NULL,
    rub_amount INTEGER NOT NULL CHECK (rub_amount >= 0),
    full_hundreds INTEGER NOT NULL CHECK (full_hundreds >= 0),
    points_awarded INTEGER NOT NULL CHECK (points_awarded >= 0),
    rule_version INTEGER NOT NULL DEFAULT 2 CHECK (rule_version IN (1, 2)),
    confirmed INTEGER NOT NULL DEFAULT 1 CHECK (confirmed IN (0, 1)),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS lot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_id INTEGER NOT NULL UNIQUE REFERENCES receipt(id),
    member_id INTEGER NOT NULL REFERENCES member(id),
    earned_date TEXT NOT NULL,
    expires_date TEXT,
    initial_points INTEGER NOT NULL CHECK (initial_points >= 0),
    available_points INTEGER NOT NULL CHECK (available_points >= 0),
    used_points INTEGER NOT NULL DEFAULT 0 CHECK (used_points >= 0),
    expired_points INTEGER NOT NULL DEFAULT 0 CHECK (expired_points >= 0),
    rule_version INTEGER NOT NULL DEFAULT 2 CHECK (rule_version IN (1, 2)),
    dispute_status TEXT NOT NULL DEFAULT 'none' CHECK (dispute_status IN ('none', 'open', 'resolved')),
    CHECK (available_points + used_points + expired_points = initial_points)
);

CREATE TABLE IF NOT EXISTS spend (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spend_code TEXT NOT NULL UNIQUE,
    member_id INTEGER NOT NULL REFERENCES member(id),
    spend_date TEXT NOT NULL,
    points_total INTEGER NOT NULL CHECK (points_total > 0),
    status TEXT NOT NULL DEFAULT 'applied' CHECK (status IN ('applied', 'refunded')),
    case_id INTEGER
);

CREATE TABLE IF NOT EXISTS allocation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spend_id INTEGER NOT NULL REFERENCES spend(id),
    lot_id INTEGER NOT NULL REFERENCES lot(id),
    points_used INTEGER NOT NULL CHECK (points_used > 0),
    UNIQUE (spend_id, lot_id)
);

CREATE TABLE IF NOT EXISTS refund (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spend_id INTEGER NOT NULL UNIQUE REFERENCES spend(id),
    member_id INTEGER NOT NULL REFERENCES member(id),
    refund_date TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    available_restored INTEGER NOT NULL CHECK (available_restored >= 0),
    expired_restored INTEGER NOT NULL CHECK (expired_restored >= 0),
    case_id INTEGER
);

CREATE TABLE IF NOT EXISTS refund_allocation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    refund_id INTEGER NOT NULL REFERENCES refund(id),
    lot_id INTEGER NOT NULL REFERENCES lot(id),
    points_restored INTEGER NOT NULL CHECK (points_restored > 0),
    to_available INTEGER NOT NULL CHECK (to_available >= 0),
    to_expired INTEGER NOT NULL CHECK (to_expired >= 0),
    CHECK (to_available + to_expired = points_restored)
);

CREATE TABLE IF NOT EXISTS case_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id INTEGER NOT NULL REFERENCES member(id),
    operation TEXT NOT NULL CHECK (operation IN ('earn', 'spend', 'refund', 'dispute')),
    op_date TEXT NOT NULL,
    points INTEGER NOT NULL CHECK (points >= 0),
    receipt_no TEXT NOT NULL DEFAULT '',
    target_spend_code TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('on_review', 'needs_revision', 'in_control', 'awaiting_confirm', 'completed', 'rejected')),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    reason TEXT NOT NULL DEFAULT '',
    c_decision TEXT NOT NULL DEFAULT '',
    c_internal_note TEXT NOT NULL DEFAULT '',
    public_note TEXT NOT NULL DEFAULT '',
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_revision (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL REFERENCES case_item(id),
    version INTEGER NOT NULL,
    profile TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (case_id, version)
);

CREATE TABLE IF NOT EXISTS event (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_time TEXT NOT NULL,
    op_date TEXT NOT NULL,
    profile TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id INTEGER NOT NULL,
    member_id INTEGER REFERENCES member(id),
    kind TEXT NOT NULL,
    old_state TEXT NOT NULL DEFAULT '',
    new_state TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '',
    command_id TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS command_receipt (
    command_id TEXT PRIMARY KEY,
    profile TEXT NOT NULL,
    action TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    response_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshot (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_code TEXT NOT NULL UNIQUE,
    author_profile TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    filter_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT NOT NULL,
    author_profile TEXT NOT NULL,
    accepted_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    rejected_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
