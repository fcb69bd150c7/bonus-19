PRAGMA foreign_keys = OFF;
BEGIN IMMEDIATE;

CREATE TABLE lot_v2 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_id INTEGER NOT NULL UNIQUE REFERENCES receipt(id),
    member_id INTEGER NOT NULL REFERENCES member(id),
    earned_date TEXT NOT NULL,
    expires_date TEXT,
    initial_points INTEGER NOT NULL CHECK (initial_points >= 0),
    available_points INTEGER NOT NULL CHECK (available_points >= 0),
    used_points INTEGER NOT NULL DEFAULT 0 CHECK (used_points >= 0),
    expired_points INTEGER NOT NULL DEFAULT 0 CHECK (expired_points >= 0),
    rule_version INTEGER NOT NULL DEFAULT 1 CHECK (rule_version IN (1, 2)),
    dispute_status TEXT NOT NULL DEFAULT 'none' CHECK (dispute_status IN ('none', 'open', 'resolved')),
    CHECK (available_points + used_points + expired_points = initial_points)
);

INSERT INTO lot_v2 (
    id, receipt_id, member_id, earned_date, expires_date,
    initial_points, available_points, used_points, expired_points,
    rule_version, dispute_status
)
SELECT
    id, receipt_id, member_id, earned_date, NULL,
    initial_points, available_points, used_points, 0,
    rule_version, 'none'
FROM lot;

DROP TABLE lot;
ALTER TABLE lot_v2 RENAME TO lot;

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

PRAGMA user_version = 2;
COMMIT;
PRAGMA foreign_keys = ON;
