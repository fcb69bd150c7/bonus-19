import argparse
import csv
from datetime import datetime, timezone, timedelta
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import sqlite3
import sys
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from rules import (
    calc_points,
    calc_refund_allocations,
    compute_expires_date,
    is_lot_expired,
    parse_receipts_csv,
    plan_fifo,
    replay_member_on_date,
    validate_iso_date,
)

TZ_PLUS_7 = timezone(timedelta(hours=7))


def now_iso():
    return datetime.now(TZ_PLUS_7).isoformat(timespec="seconds")


def body_digest(data):
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApiError(Exception):
    def __init__(self, status, message, field=None, extra=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.field = field
        self.extra = extra or {}


class BonusService:
    def __init__(self, db_path, mode="v2", seed_default=True):
        self.db_path = db_path
        self.mode = mode.lower()
        if self.mode not in ("v1", "v2"):
            raise ValueError("Режим должен быть v1 или v2")
        self.rule_version = 1 if self.mode == "v1" else 2
        self.last_error = None
        self.init_or_migrate_db(seed_default=seed_default)

    def connect(self):
        conn = sqlite3.connect(self.db_path, isolation_level=None, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init_or_migrate_db(self, seed_default=True):
        db_dir = os.path.join(ROOT, "db")
        schema_v1 = os.path.join(db_dir, "schema_v1.sql")
        schema_v2 = os.path.join(db_dir, "schema_v2.sql")
        migrate_sql = os.path.join(db_dir, "migrate_v1_to_v2.sql")
        conn = self.connect()
        try:
            has_table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='system_state'"
            ).fetchone()
            if not has_table:
                target = schema_v1 if self.mode == "v1" else schema_v2
                with open(target, "r", encoding="utf-8") as f:
                    conn.executescript(f.read())
            elif self.mode == "v2":
                ver = conn.execute("PRAGMA user_version").fetchone()[0]
                if ver < 2:
                    with open(migrate_sql, "r", encoding="utf-8") as f:
                        conn.executescript(f.read())
            if seed_default:
                st = conn.execute("SELECT id FROM system_state WHERE id=1").fetchone()
                if not st:
                    conn.execute(
                        "INSERT INTO system_state (id, current_date, stamp) VALUES (1, ?, 1)",
                        ("2027-03-01",),
                    )
                m = conn.execute("SELECT id FROM member WHERE code='M1'").fetchone()
                if not m:
                    conn.execute(
                        "INSERT INTO member (code, joined_date, active) VALUES ('M1', '2027-02-01', 1)"
                    )
        finally:
            conn.close()

    def _get_member(self, conn, code):
        row = conn.execute("SELECT * FROM member WHERE code = ?", (code,)).fetchone()
        if not row:
            raise ApiError(422, f"Участник {code} не найден", field="member")
        if not row["active"]:
            raise ApiError(422, f"Участник {code} неактивен", field="member")
        return row

    def _check_op_date_order(self, conn, member_row, op_date, extra_max_date=None):
        validate_iso_date(op_date)
        if op_date < member_row["joined_date"]:
            raise ApiError(
                422,
                f"Дата операции {op_date} раньше даты вступления {member_row['joined_date']}",
                field="op_date",
            )
        last_ev = conn.execute(
            "SELECT MAX(op_date) AS max_d FROM event WHERE member_id = ? AND kind IN ('earn', 'spend', 'refund')",
            (member_row["id"],),
        ).fetchone()
        max_d = last_ev["max_d"] if last_ev and last_ev["max_d"] else None
        if extra_max_date and (not max_d or extra_max_date > max_d):
            max_d = extra_max_date
        if max_d and op_date < max_d:
            raise ApiError(
                422,
                f"Дата операции {op_date} раньше последнего события участника ({max_d})",
                field="op_date",
            )

    def _add_event(
        self,
        conn,
        op_date,
        profile,
        object_type,
        object_id,
        member_id,
        kind,
        old_state,
        new_state,
        details,
        command_id,
    ):
        conn.execute(
            """
            INSERT INTO event (
                event_time, op_date, profile, object_type, object_id,
                member_id, kind, old_state, new_state, details, command_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso(),
                op_date,
                profile,
                object_type,
                object_id,
                member_id,
                kind,
                old_state,
                new_state,
                details,
                command_id,
            ),
        )

    def _expire_lots_up_to(self, conn, as_of_date, profile, command_id):
        if self.mode == "v1":
            return []
        rows = conn.execute(
            """
            SELECT l.*, r.receipt_no
            FROM lot l
            JOIN receipt r ON r.id = l.receipt_id
            WHERE l.expires_date IS NOT NULL
              AND l.expires_date <= ?
              AND l.available_points > 0
            ORDER BY l.id ASC
            """,
            (as_of_date,),
        ).fetchall()
        expired_ids = []
        for row in rows:
            pts = row["available_points"]
            conn.execute(
                "UPDATE lot SET available_points = 0, expired_points = expired_points + ? WHERE id = ?",
                (pts, row["id"]),
            )
            self._add_event(
                conn,
                row["expires_date"],
                profile,
                "lot",
                row["id"],
                row["member_id"],
                "expire",
                f"available:{pts}",
                f"expired:{row['expired_points'] + pts}",
                f"Истечение партии чека {row['receipt_no']}: сгорело {pts} б.",
                command_id,
            )
            expired_ids.append(row["id"])
        return expired_ids

    def _perform_spend(
        self,
        conn,
        profile,
        member_row,
        spend_code,
        op_date,
        points,
        case_id,
        command_id,
        forecast_date=None,
    ):
        sys_date = conn.execute("SELECT system_state.current_date FROM system_state WHERE id=1").fetchone()["current_date"]
        if self.mode == "v2" and forecast_date and forecast_date < sys_date:
            exp_since = conn.execute(
                """
                SELECT COUNT(*) AS c FROM lot
                WHERE member_id = ? AND expires_date IS NOT NULL
                  AND expires_date > ? AND expires_date <= ?
                """,
                (member_row["id"], forecast_date, sys_date),
            ).fetchone()["c"]
            if exp_since > 0:
                raise ApiError(
                    409,
                    f"Прогноз от {forecast_date} устарел: на {sys_date} часть баллов уже истекла",
                    field="forecast_date",
                )
        self._check_op_date_order(conn, member_row, op_date)
        if not spend_code:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM spend").fetchone()["c"]
            spend_code = f"S{cnt + 1}"
        dup = conn.execute("SELECT id FROM spend WHERE spend_code = ?", (spend_code,)).fetchone()
        if dup:
            raise ApiError(409, f"Списание {spend_code} уже существует (id={dup['id']})", field="spend_code")
        lots = conn.execute(
            """
            SELECT l.*, r.receipt_no
            FROM lot l
            JOIN receipt r ON r.id = l.receipt_id
            WHERE l.member_id = ? AND l.available_points > 0
            ORDER BY l.earned_date ASC, l.id ASC
            """,
            (member_row["id"],),
        ).fetchall()
        try:
            allocs = plan_fifo([dict(x) for x in lots], points, as_of_date=(op_date if self.mode == "v2" else None))
        except ValueError as exc:
            raise ApiError(422, str(exc), field="points") from exc
        cur = conn.execute(
            """
            INSERT INTO spend (spend_code, member_id, spend_date, points_total, status, case_id)
            VALUES (?, ?, ?, ?, 'applied', ?)
            """,
            (spend_code, member_row["id"], op_date, points, case_id),
        )
        spend_id = cur.lastrowid
        for a in allocs:
            conn.execute(
                "INSERT INTO allocation (spend_id, lot_id, points_used) VALUES (?, ?, ?)",
                (spend_id, a["lot_id"], a["take"]),
            )
            conn.execute(
                "UPDATE lot SET available_points = available_points - ?, used_points = used_points + ? WHERE id = ?",
                (a["take"], a["take"], a["lot_id"]),
            )
        summary = ", ".join(f"{a['receipt_no']}:{a['take']}" for a in allocs)
        self._add_event(
            conn,
            op_date,
            profile,
            "spend",
            spend_id,
            member_row["id"],
            "spend",
            "",
            "applied",
            f"Списание {spend_code}: -{points} б. ({summary})",
            command_id,
        )
        return {"spend_id": spend_id, "spend_code": spend_code, "allocations": allocs}

    def _perform_refund(
        self,
        conn,
        profile,
        spend_code,
        refund_date,
        reason,
        case_id,
        command_id,
        simulate_crash=False,
    ):
        if self.mode == "v1":
            raise ApiError(422, "Возврат списания Ф-07 доступен только в V2")
        validate_iso_date(refund_date)
        sp = conn.execute("SELECT * FROM spend WHERE spend_code = ?", (spend_code,)).fetchone()
        if not sp:
            raise ApiError(422, f"Списание {spend_code} не найдено", field="spend_code")
        if sp["status"] == "refunded":
            raise ApiError(409, f"Списание {spend_code} уже возвращено", field="spend_code")
        member_row = conn.execute("SELECT * FROM member WHERE id = ?", (sp["member_id"],)).fetchone()
        self._check_op_date_order(conn, member_row, refund_date)
        self._expire_lots_up_to(conn, refund_date, profile, command_id)

        alloc_rows = conn.execute(
            """
            SELECT a.*, l.expires_date, r.receipt_no
            FROM allocation a
            JOIN lot l ON l.id = a.lot_id
            JOIN receipt r ON r.id = l.receipt_id
            WHERE a.spend_id = ?
            ORDER BY a.id ASC
            """,
            (sp["id"],),
        ).fetchall()
        calc = calc_refund_allocations([dict(x) for x in alloc_rows], refund_date)

        cur = conn.execute(
            """
            INSERT INTO refund (spend_id, member_id, refund_date, reason, available_restored, expired_restored, case_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sp["id"],
                sp["member_id"],
                refund_date,
                reason,
                calc["available_restored"],
                calc["expired_restored"],
                case_id,
            ),
        )
        refund_id = cur.lastrowid

        if simulate_crash:
            raise RuntimeError("Искусственный сбой после первой записи возврата (П-05)")

        for item in calc["items"]:
            conn.execute(
                """
                INSERT INTO refund_allocation (refund_id, lot_id, points_restored, to_available, to_expired)
                VALUES (?, ?, ?, ?, ?)
                """,
                (refund_id, item["lot_id"], item["points_restored"], item["to_available"], item["to_expired"]),
            )
            conn.execute(
                """
                UPDATE lot
                SET used_points = used_points - ?,
                    available_points = available_points + ?,
                    expired_points = expired_points + ?
                WHERE id = ?
                """,
                (item["points_restored"], item["to_available"], item["to_expired"], item["lot_id"]),
            )
        conn.execute("UPDATE spend SET status = 'refunded' WHERE id = ?", (sp["id"],))
        self._add_event(
            conn,
            refund_date,
            profile,
            "refund",
            refund_id,
            sp["member_id"],
            "refund",
            "applied",
            "refunded",
            f"Возврат {spend_code}: доступно +{calc['available_restored']} б., истекло +{calc['expired_restored']} б.",
            command_id,
        )
        return {
            "refund_id": refund_id,
            "spend_code": spend_code,
            "available_restored": calc["available_restored"],
            "expired_restored": calc["expired_restored"],
            "items": calc["items"],
        }

    def _log_import_failure(self, file_name, profile, reason):
        if self.mode == "v1":
            return
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO import_log (file_name, author_profile, accepted_count, skipped_count, rejected_reason, created_at)
                VALUES (?, ?, 0, 0, ?, ?)
                """,
                (file_name, profile, reason, now_iso()),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()

    def _compute_snapshot_rows(self, conn, member_code, as_of_date, receipt_filter=""):
        members = (
            conn.execute("SELECT * FROM member WHERE code = ?", (member_code,)).fetchall()
            if member_code
            else conn.execute("SELECT * FROM member ORDER BY code").fetchall()
        )
        result_rows = []
        for m in members:
            lots = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT l.*, r.receipt_no
                    FROM lot l
                    JOIN receipt r ON r.id = l.receipt_id
                    WHERE l.member_id = ?
                    ORDER BY l.earned_date ASC, l.id ASC
                    """,
                    (m["id"],),
                ).fetchall()
            ]
            spends = [
                dict(r)
                for r in conn.execute("SELECT * FROM spend WHERE member_id = ? ORDER BY id ASC", (m["id"],)).fetchall()
            ]
            allocs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT a.* FROM allocation a
                    JOIN spend s ON s.id = a.spend_id
                    WHERE s.member_id = ?
                    ORDER BY a.id ASC
                    """,
                    (m["id"],),
                ).fetchall()
            ]
            refunds = [
                dict(r)
                for r in conn.execute("SELECT * FROM refund WHERE member_id = ? ORDER BY id ASC", (m["id"],)).fetchall()
            ]
            rep = replay_member_on_date(lots, spends, allocs, refunds, as_of_date)
            for lr in rep["lots"]:
                if receipt_filter and receipt_filter.lower() not in lr["receipt_no"].lower():
                    continue
                result_rows.append({
                    "receipt": lr["receipt_no"],
                    "member": m["code"],
                    "earned_date": lr["earned_date"],
                    "expires_date": lr["expires_date"] or "Бессрочно",
                    "accrued_pts": lr["accrued"],
                    "used_pts": lr["used"],
                    "expired_pts": lr["expired"],
                    "available_pts": lr["available"],
                })
        return result_rows

    def preview(self, profile, data):
        action = data.get("action")
        conn = self.connect()
        try:
            conn.execute("BEGIN")
            if action == "preview_earn":
                rub = data.get("rub_amount")
                try:
                    res = calc_points(rub, rule_version=self.rule_version)
                except ValueError as exc:
                    raise ApiError(422, str(exc), field="rub_amount") from exc
                return {"ok": True, "preview": res}
            if action == "preview_spend":
                member_code = data.get("member", "M1")
                amount = data.get("points")
                as_of_date = data.get("as_of_date") or conn.execute(
                    "SELECT system_state.current_date FROM system_state WHERE id=1"
                ).fetchone()["current_date"]
                member_row = self._get_member(conn, member_code)
                lots = conn.execute(
                    """
                    SELECT l.*, r.receipt_no
                    FROM lot l
                    JOIN receipt r ON r.id = l.receipt_id
                    WHERE l.member_id = ? AND l.available_points > 0
                    ORDER BY l.earned_date ASC, l.id ASC
                    """,
                    (member_row["id"],),
                ).fetchall()
                try:
                    plan = plan_fifo(
                        [dict(x) for x in lots],
                        amount,
                        as_of_date=(as_of_date if self.mode == "v2" else None),
                    )
                except ValueError as exc:
                    raise ApiError(422, str(exc), field="points") from exc
                total_avail = sum(
                    l["available_points"]
                    for l in lots
                    if self.mode == "v1" or not is_lot_expired(l["expires_date"] if "expires_date" in l.keys() else None, as_of_date)
                )
                return {"ok": True, "plan": plan, "forecast_date": as_of_date, "total_available": total_avail}
            if action == "preview_csv":
                if self.mode == "v1":
                    raise ApiError(422, "Импорт CSV доступен только в V2")
                text = data.get("csv_text", "")
                try:
                    rows = parse_receipts_csv(text)
                except ValueError as exc:
                    raise ApiError(422, str(exc), field="csv_file") from exc
                checked = []
                batch_max = {}
                for row in rows:
                    m_row = self._get_member(conn, row["member"])
                    dup = conn.execute(
                        """
                        SELECT r.*, m.code AS member_code
                        FROM receipt r
                        JOIN member m ON m.id = r.member_id
                        WHERE r.receipt_no = ?
                        """,
                        (row["receipt_no"],),
                    ).fetchone()
                    if dup:
                        same = (
                            dup["member_code"] == row["member"]
                            and dup["purchase_date"] == row["op_date"]
                            and dup["rub_amount"] == row["rub_amount"]
                        )
                        if not same:
                            raise ApiError(
                                409,
                                f"Строка {row['line_no']}: конфликт чека {row['receipt_no']} с записью id={dup['id']}",
                                field="csv_file",
                            )
                        checked.append({**row, "status": "skip", "existing_id": dup["id"]})
                    else:
                        try:
                            self._check_op_date_order(conn, m_row, row["op_date"], batch_max.get(row["member"]))
                        except ApiError as err:
                            raise ApiError(
                                422,
                                f"Строка {row['line_no']}, поле date: {err.message}",
                                field="csv_file",
                            ) from err
                        if row["member"] not in batch_max or row["op_date"] > batch_max[row["member"]]:
                            batch_max[row["member"]] = row["op_date"]
                        calc = calc_points(row["rub_amount"], rule_version=2)
                        checked.append({**row, "status": "add", "points": calc["points"]})
                return {"ok": True, "rows": checked}
            raise ApiError(422, f"Неизвестное действие предпросмотра: {action}")
        finally:
            conn.execute("ROLLBACK")
            conn.close()

    def get_report_csv(self, profile, code):
        if self.mode == "v1":
            raise ApiError(422, "Выгрузка отчёта доступна только в V2")
        if profile != "S":
            raise ApiError(403, "Выгрузка отчёта доступна только менеджеру программы (S)")
        conn = self.connect()
        try:
            conn.execute("BEGIN")
            row = conn.execute("SELECT * FROM snapshot WHERE snapshot_code = ?", (code,)).fetchone()
            if not row:
                raise ApiError(404, f"Снимок {code} не найден")
            items = json.loads(row["payload_json"])
            buf = io.StringIO()
            writer = csv.writer(buf, delimiter=";", lineterminator="\n")
            writer.writerow([
                "receipt",
                "member",
                "earned_date",
                "expires_date",
                "accrued_pts",
                "used_pts",
                "expired_pts",
                "available_pts",
            ])
            for it in items:
                writer.writerow([
                    it["receipt"],
                    it["member"],
                    it["earned_date"],
                    it["expires_date"],
                    it["accrued_pts"],
                    it["used_pts"],
                    it["expired_pts"],
                    it["available_pts"],
                ])
            return buf.getvalue()
        finally:
            conn.execute("ROLLBACK")
            conn.close()

    def get_state(self, profile, query):
        if profile not in ("A", "B", "S", "C"):
            raise ApiError(403, "Неизвестный учебный профиль")
        conn = self.connect()
        try:
            conn.execute("BEGIN")
            schema_ver = conn.execute("PRAGMA user_version").fetchone()[0]
            sys_row = dict(conn.execute("SELECT * FROM system_state WHERE id=1").fetchone())
            target_date = (query.get("date") or [sys_row["current_date"]])[0]
            validate_iso_date(target_date)
            target_member = (query.get("member") or ["M1"])[0]

            members = [dict(r) for r in conn.execute("SELECT * FROM member ORDER BY code").fetchall()]
            receipts = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT r.*, m.code AS member_code
                    FROM receipt r
                    JOIN member m ON m.id = r.member_id
                    ORDER BY r.purchase_date ASC, r.id ASC
                    """
                ).fetchall()
            ]
            lots = []
            for r in conn.execute(
                """
                SELECT l.*, r.receipt_no, r.rub_amount, r.full_hundreds, m.code AS member_code
                FROM lot l
                JOIN receipt r ON r.id = l.receipt_id
                JOIN member m ON m.id = l.member_id
                ORDER BY l.earned_date ASC, l.id ASC
                """
            ).fetchall():
                d = dict(r)
                d.setdefault("expires_date", None)
                d.setdefault("expired_points", 0)
                d.setdefault("dispute_status", "none")
                lots.append(d)

            spends = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT s.*, m.code AS member_code
                    FROM spend s
                    JOIN member m ON m.id = s.member_id
                    ORDER BY s.spend_date ASC, s.id ASC
                    """
                ).fetchall()
            ]
            allocations = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT a.*, r.receipt_no, s.spend_code, s.spend_date
                    FROM allocation a
                    JOIN lot l ON l.id = a.lot_id
                    JOIN receipt r ON r.id = l.receipt_id
                    JOIN spend s ON s.id = a.spend_id
                    ORDER BY a.id ASC
                    """
                ).fetchall()
            ]
            if schema_ver >= 2:
                refunds = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT rf.*, s.spend_code, m.code AS member_code
                        FROM refund rf
                        JOIN spend s ON s.id = rf.spend_id
                        JOIN member m ON m.id = rf.member_id
                        ORDER BY rf.id ASC
                        """
                    ).fetchall()
                ]
                refund_allocations = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT ra.*, r.receipt_no, s.spend_code, l.expires_date
                        FROM refund_allocation ra
                        JOIN refund rf ON rf.id = ra.refund_id
                        JOIN spend s ON s.id = rf.spend_id
                        JOIN lot l ON l.id = ra.lot_id
                        JOIN receipt r ON r.id = l.receipt_id
                        ORDER BY ra.id ASC
                        """
                    ).fetchall()
                ]
                snapshots = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT id, snapshot_code, author_profile, as_of_date, filter_json, created_at FROM snapshot ORDER BY id DESC"
                    ).fetchall()
                ]
                import_logs = [
                    dict(r) for r in conn.execute("SELECT * FROM import_log ORDER BY id DESC").fetchall()
                ]
            else:
                refunds = []
                refund_allocations = []
                snapshots = []
                import_logs = []

            cases = []
            for row in conn.execute(
                """
                SELECT c.*, m.code AS member_code
                FROM case_item c
                JOIN member m ON m.id = c.member_id
                ORDER BY c.id ASC
                """
            ).fetchall():
                item = dict(row)
                if profile == "A":
                    item.pop("c_internal_note", None)
                cases.append(item)

            revisions = (
                [dict(r) for r in conn.execute("SELECT * FROM case_revision ORDER BY case_id ASC, version ASC").fetchall()]
                if profile != "A"
                else []
            )
            events = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT e.*, m.code AS member_code
                    FROM event e
                    LEFT JOIN member m ON m.id = e.member_id
                    ORDER BY e.id ASC
                    """
                ).fetchall()
            ]
            last_cmd_row = conn.execute(
                "SELECT command_id, profile, action, status_code, created_at FROM command_receipt ORDER BY rowid DESC LIMIT 1"
            ).fetchone()

            m_row = conn.execute("SELECT * FROM member WHERE code = ?", (target_member,)).fetchone()
            replay = None
            if m_row:
                m_lots = [l for l in lots if l["member_id"] == m_row["id"]]
                m_spends = [s for s in spends if s["member_id"] == m_row["id"]]
                m_spend_ids = {s["id"] for s in m_spends}
                m_allocs = [a for a in allocations if a["spend_id"] in m_spend_ids]
                m_refunds = [rf for rf in refunds if rf["member_id"] == m_row["id"]]
                replay = replay_member_on_date(m_lots, m_spends, m_allocs, m_refunds, target_date)

            return {
                "ok": True,
                "app_version": self.mode.upper(),
                "schema_version": schema_ver,
                "current_date": sys_row["current_date"],
                "stamp": sys_row["stamp"],
                "target_date": target_date,
                "target_member": target_member,
                "replay": replay,
                "members": members,
                "receipts": receipts,
                "lots": lots,
                "spends": spends,
                "allocations": allocations,
                "refunds": refunds,
                "refund_allocations": refund_allocations,
                "cases": cases,
                "revisions": revisions,
                "events": events,
                "snapshots": snapshots,
                "import_logs": import_logs,
                "last_command": dict(last_cmd_row) if last_cmd_row else None,
                "last_error": self.last_error,
            }
        finally:
            conn.execute("ROLLBACK")
            conn.close()

    def execute_command(self, profile, data, simulate_crash_header=False):
        if profile not in ("A", "B", "S", "C"):
            raise ApiError(403, "Неизвестный учебный профиль")
        command_id = data.get("commandId")
        action = data.get("action")
        if not command_id or not isinstance(command_id, str):
            raise ApiError(422, "Требуется уникальный commandId", field="commandId")
        if not action or not isinstance(action, str):
            raise ApiError(422, "Требуется action", field="action")

        digest = body_digest({"profile": profile, "payload": data})
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM command_receipt WHERE command_id = ?", (command_id,)
            ).fetchone()
            if existing:
                conn.execute("ROLLBACK")
                if existing["body_hash"] != digest:
                    raise ApiError(
                        409,
                        "Конфликт ключа команды: с этим commandId передано другое тело",
                        field="commandId",
                    )
                return int(existing["status_code"]), json.loads(existing["response_json"])

            simulate_crash = bool(data.get("simulate_crash") or simulate_crash_header)
            result = self._dispatch(conn, profile, action, data, command_id, simulate_crash=simulate_crash)
            resp = {"ok": True, **result}
            resp_json = json.dumps(resp, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO command_receipt (command_id, profile, action, body_hash, status_code, response_json, created_at)
                VALUES (?, ?, ?, ?, 200, ?, ?)
                """,
                (command_id, profile, action, digest, resp_json, now_iso()),
            )
            conn.execute("COMMIT")
            return 200, resp
        except ApiError as err:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            if action == "import_csv" and err.status in (409, 422):
                self._log_import_failure(data.get("file_name") or "upload.csv", profile, err.message)
            self.last_error = f"{err.status}: {err.message}"
            raise
        except Exception as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            self.last_error = f"500: {exc}"
            raise ApiError(500, f"Внутренняя ошибка: {exc}") from exc
        finally:
            conn.close()

    def _dispatch(self, conn, profile, action, data, command_id, simulate_crash=False):
        if action == "create_member":
            if profile != "S":
                raise ApiError(403, "Добавление участника доступно только менеджеру (S)")
            code = (data.get("code") or "").strip()
            joined_date = data.get("joined_date") or "2027-02-01"
            if not code:
                raise ApiError(422, "Код участника обязателен", field="code")
            validate_iso_date(joined_date)
            dup = conn.execute("SELECT id FROM member WHERE code = ?", (code,)).fetchone()
            if dup:
                raise ApiError(409, f"Участник {code} уже существует (id={dup['id']})", field="code")
            cur = conn.execute(
                "INSERT INTO member (code, joined_date, active) VALUES (?, ?, 1)",
                (code, joined_date),
            )
            return {"member_id": cur.lastrowid, "code": code}

        if action == "set_date":
            if profile not in ("S", "C"):
                raise ApiError(403, "Сдвиг учебной даты доступен только менеджеру (S) или аналитику (C)")
            new_date = data.get("date") or ""
            exp_stamp = data.get("stamp")
            validate_iso_date(new_date)
            sys_row = conn.execute("SELECT * FROM system_state WHERE id=1").fetchone()
            if exp_stamp is not None and int(exp_stamp) != int(sys_row["stamp"]):
                raise ApiError(409, f"Конфликт версии часов: ожидалась {exp_stamp}, сейчас {sys_row['stamp']}", field="stamp")
            if new_date < sys_row["current_date"]:
                raise ApiError(422, f"Новая дата {new_date} меньше текущей {sys_row['current_date']}", field="date")
            new_stamp = int(sys_row["stamp"]) + 1
            conn.execute(
                "UPDATE system_state SET current_date = ?, stamp = ? WHERE id = 1",
                (new_date, new_stamp),
            )
            expired_lots = self._expire_lots_up_to(conn, new_date, profile, command_id)
            return {"current_date": new_date, "stamp": new_stamp, "expired_lots": expired_lots}

        if action == "earn":
            if profile not in ("B", "S"):
                raise ApiError(403, "Начисление по чеку доступно только сотрудникам B/S")
            member_code = (data.get("member") or "").strip()
            receipt_no = (data.get("receipt_no") or "").strip()
            op_date = data.get("op_date") or ""
            rub_amount = data.get("rub_amount")
            if not receipt_no:
                raise ApiError(422, "Номер чека обязателен", field="receipt_no")
            member_row = self._get_member(conn, member_code)
            self._check_op_date_order(conn, member_row, op_date)
            dup = conn.execute("SELECT id FROM receipt WHERE receipt_no = ?", (receipt_no,)).fetchone()
            if dup:
                raise ApiError(
                    409,
                    f"Чек {receipt_no} уже зарегистрирован (id={dup['id']})",
                    field="receipt_no",
                    extra={"existing_id": dup["id"]},
                )
            try:
                calc = calc_points(rub_amount, rule_version=self.rule_version)
            except ValueError as exc:
                raise ApiError(422, str(exc), field="rub_amount") from exc
            expires_date = compute_expires_date(op_date, rule_version=self.rule_version)
            cur_r = conn.execute(
                """
                INSERT INTO receipt (
                    receipt_no, member_id, purchase_date, rub_amount,
                    full_hundreds, points_awarded, rule_version, confirmed, active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1)
                """,
                (receipt_no, member_row["id"], op_date, rub_amount, calc["hundreds"], calc["points"], self.rule_version),
            )
            receipt_id = cur_r.lastrowid
            if self.mode == "v1":
                cur_l = conn.execute(
                    """
                    INSERT INTO lot (
                        receipt_id, member_id, earned_date, initial_points,
                        available_points, used_points, rule_version
                    ) VALUES (?, ?, ?, ?, ?, 0, 1)
                    """,
                    (receipt_id, member_row["id"], op_date, calc["points"], calc["points"]),
                )
            else:
                cur_l = conn.execute(
                    """
                    INSERT INTO lot (
                        receipt_id, member_id, earned_date, expires_date,
                        initial_points, available_points, used_points, expired_points, rule_version
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 2)
                    """,
                    (receipt_id, member_row["id"], op_date, expires_date, calc["points"], calc["points"]),
                )
            lot_id = cur_l.lastrowid
            term_note = f" (до {expires_date})" if expires_date else " (бессрочно V1)"
            self._add_event(
                conn,
                op_date,
                profile,
                "lot",
                lot_id,
                member_row["id"],
                "earn",
                "",
                "active",
                f"Чек {receipt_no}: {rub_amount} руб., сотен {calc['hundreds']}, +{calc['points']} б.{term_note}",
                command_id,
            )
            return {
                "receipt_id": receipt_id,
                "lot_id": lot_id,
                "points_awarded": calc["points"],
                "full_hundreds": calc["hundreds"],
                "expires_date": expires_date,
            }

        if action == "spend":
            if profile not in ("B", "S"):
                raise ApiError(403, "Проведение списания доступно только сотрудникам B/S")
            member_code = (data.get("member") or "").strip()
            spend_code = (data.get("spend_code") or "").strip()
            op_date = data.get("op_date") or ""
            points = data.get("points")
            forecast_date = data.get("forecast_date")
            member_row = self._get_member(conn, member_code)
            return self._perform_spend(
                conn, profile, member_row, spend_code, op_date, points, None, command_id, forecast_date=forecast_date
            )

        if action == "refund_spend":
            if profile != "S":
                raise ApiError(403, "Отмена списания доступна только менеджеру программы (S)")
            spend_code = (data.get("spend_code") or "").strip()
            refund_date = data.get("refund_date") or ""
            reason = (data.get("reason") or "Отмена списания").strip()
            return self._perform_refund(
                conn, profile, spend_code, refund_date, reason, None, command_id, simulate_crash=simulate_crash
            )

        if action == "import_csv":
            if self.mode == "v1":
                raise ApiError(422, "Импорт CSV доступен только в V2")
            if profile != "S":
                raise ApiError(403, "Импорт CSV доступен только менеджеру программы (S)")
            csv_text = data.get("csv_text") or ""
            file_name = (data.get("file_name") or "input.csv").strip()
            try:
                rows = parse_receipts_csv(csv_text)
            except ValueError as exc:
                raise ApiError(422, str(exc), field="csv_file") from exc
            accepted = 0
            skipped = 0
            existing_ids = []
            batch_max = {}
            for row in rows:
                m_row = self._get_member(conn, row["member"])
                dup = conn.execute(
                    """
                    SELECT r.*, m.code AS member_code
                    FROM receipt r
                    JOIN member m ON m.id = r.member_id
                    WHERE r.receipt_no = ?
                    """,
                    (row["receipt_no"],),
                ).fetchone()
                if dup:
                    same = (
                        dup["member_code"] == row["member"]
                        and dup["purchase_date"] == row["op_date"]
                        and dup["rub_amount"] == row["rub_amount"]
                    )
                    if not same:
                        raise ApiError(
                            409,
                            f"Строка {row['line_no']}: конфликт чека {row['receipt_no']} с существующей записью id={dup['id']}",
                            field="csv_file",
                            extra={"existing_id": dup["id"]},
                        )
                    skipped += 1
                    existing_ids.append(dup["id"])
                    continue

                try:
                    self._check_op_date_order(conn, m_row, row["op_date"], batch_max.get(row["member"]))
                except ApiError as err:
                    raise ApiError(
                        422,
                        f"Строка {row['line_no']}, поле date: {err.message}",
                        field="csv_file",
                    ) from err
                if row["member"] not in batch_max or row["op_date"] > batch_max[row["member"]]:
                    batch_max[row["member"]] = row["op_date"]

                calc = calc_points(row["rub_amount"], rule_version=2)
                expires_date = compute_expires_date(row["op_date"], rule_version=2)
                cur_r = conn.execute(
                    """
                    INSERT INTO receipt (
                        receipt_no, member_id, purchase_date, rub_amount,
                        full_hundreds, points_awarded, rule_version, confirmed, active
                    ) VALUES (?, ?, ?, ?, ?, ?, 2, 1, 1)
                    """,
                    (row["receipt_no"], m_row["id"], row["op_date"], row["rub_amount"], calc["hundreds"], calc["points"]),
                )
                rid = cur_r.lastrowid
                cur_l = conn.execute(
                    """
                    INSERT INTO lot (
                        receipt_id, member_id, earned_date, expires_date,
                        initial_points, available_points, used_points, expired_points, rule_version
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 2)
                    """,
                    (rid, m_row["id"], row["op_date"], expires_date, calc["points"], calc["points"]),
                )
                self._add_event(
                    conn,
                    row["op_date"],
                    profile,
                    "lot",
                    cur_l.lastrowid,
                    m_row["id"],
                    "import",
                    "",
                    "active",
                    f"Импорт {file_name}, чек {row['receipt_no']}: +{calc['points']} б.",
                    command_id,
                )
                accepted += 1
                existing_ids.append(rid)
                if simulate_crash:
                    raise RuntimeError("Искусственный сбой внутри импорта (П-05)")

            conn.execute(
                """
                INSERT INTO import_log (file_name, author_profile, accepted_count, skipped_count, rejected_reason, created_at)
                VALUES (?, ?, ?, ?, '', ?)
                """,
                (file_name, profile, accepted, skipped, now_iso()),
            )
            return {"file_name": file_name, "accepted": accepted, "skipped": skipped, "receipt_ids": existing_ids}

        if action == "save_snapshot":
            if self.mode == "v1":
                raise ApiError(422, "Снимки сводки доступны только в V2")
            if profile not in ("C", "S"):
                raise ApiError(403, "Сохранение снимка доступно только аналитику (C) или менеджеру (S)")
            code = (data.get("snapshot_code") or "").strip()
            if not code:
                cnt = conn.execute("SELECT COUNT(*) AS c FROM snapshot").fetchone()["c"]
                code = f"SNAP-{cnt + 1}"
            dup = conn.execute("SELECT id FROM snapshot WHERE snapshot_code = ?", (code,)).fetchone()
            if dup:
                raise ApiError(409, f"Код снимка {code} уже занят", field="snapshot_code")
            as_of_date = data.get("as_of_date") or conn.execute(
                "SELECT system_state.current_date FROM system_state WHERE id=1"
            ).fetchone()["current_date"]
            validate_iso_date(as_of_date)
            member_code = (data.get("member") or "").strip()
            receipt_filter = (data.get("receipt_filter") or "").strip()
            rows = self._compute_snapshot_rows(conn, member_code, as_of_date, receipt_filter)
            flt = {"member": member_code, "as_of_date": as_of_date, "receipt_filter": receipt_filter}
            cur = conn.execute(
                """
                INSERT INTO snapshot (snapshot_code, author_profile, as_of_date, filter_json, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (code, profile, as_of_date, json.dumps(flt, ensure_ascii=False), json.dumps(rows, ensure_ascii=False), now_iso()),
            )
            self._add_event(
                conn,
                as_of_date,
                profile,
                "snapshot",
                cur.lastrowid,
                None,
                "snapshot_saved",
                "",
                code,
                f"Снимок {code} ({len(rows)} строк на {as_of_date})",
                command_id,
            )
            return {"snapshot_id": cur.lastrowid, "snapshot_code": code, "rows_count": len(rows), "rows": rows}

        if action == "open_dispute":
            if self.mode == "v1":
                raise ApiError(422, "Споры по партиям доступны только в V2")
            if profile != "C":
                raise ApiError(403, "Открытие спора по партии доступно только аналитику (C)")
            lot_id = data.get("lot_id")
            reason = (data.get("reason") or "").strip()
            if not reason:
                raise ApiError(422, "Укажите причину спора по партии", field="reason")
            lot_row = conn.execute(
                "SELECT l.*, r.receipt_no FROM lot l JOIN receipt r ON r.id = l.receipt_id WHERE l.id = ?",
                (lot_id,),
            ).fetchone()
            if not lot_row:
                raise ApiError(422, f"Партия #{lot_id} не найдена", field="lot_id")
            sys_date = conn.execute("SELECT system_state.current_date FROM system_state WHERE id=1").fetchone()["current_date"]
            ts = now_iso()
            cur = conn.execute(
                """
                INSERT INTO case_item (
                    member_id, operation, op_date, points, receipt_no,
                    state, version, reason, c_decision, c_internal_note, public_note,
                    created_at, updated_at
                ) VALUES (?, 'dispute', ?, ?, ?, 'awaiting_confirm', 1, ?, 'dispute', ?, ?, ?, ?)
                """,
                (
                    lot_row["member_id"],
                    sys_date,
                    lot_row["available_points"],
                    lot_row["receipt_no"],
                    reason,
                    data.get("internal_note") or reason,
                    f"Спор по партии чека {lot_row['receipt_no']}: {reason}",
                    ts,
                    ts,
                ),
            )
            case_id = cur.lastrowid
            conn.execute("UPDATE lot SET dispute_status = 'open' WHERE id = ?", (lot_id,))
            self._add_event(
                conn,
                sys_date,
                profile,
                "lot",
                lot_id,
                lot_row["member_id"],
                "dispute_opened",
                lot_row["dispute_status"],
                "open",
                f"Спор по партии #{lot_id} ({lot_row['receipt_no']}): {reason}",
                command_id,
            )
            return {"caseId": case_id, "lot_id": lot_id, "dispute_status": "open"}

        if action == "create_case":
            if profile != "A":
                raise ApiError(403, "Заявку участника создаёт клиент A")
            member_code = (data.get("member") or "").strip()
            operation = data.get("operation") or "spend"
            op_date = data.get("op_date") or ""
            points = data.get("points")
            receipt_no = (data.get("receipt_no") or "").strip()
            target_spend_code = (data.get("target_spend_code") or "").strip()
            forecast_date = data.get("forecast_date")
            if operation not in ("spend", "refund"):
                raise ApiError(422, "Допустимы операции spend или refund", field="operation")
            member_row = self._get_member(conn, member_code)
            validate_iso_date(op_date)
            sys_date = conn.execute("SELECT system_state.current_date FROM system_state WHERE id=1").fetchone()["current_date"]
            if self.mode == "v2" and forecast_date and forecast_date < sys_date and operation == "spend":
                exp_since = conn.execute(
                    """
                    SELECT COUNT(*) AS c FROM lot
                    WHERE member_id = ? AND expires_date IS NOT NULL
                      AND expires_date > ? AND expires_date <= ?
                    """,
                    (member_row["id"], forecast_date, sys_date),
                ).fetchone()["c"]
                if exp_since > 0:
                    raise ApiError(
                        409,
                        f"Старый прогноз от {forecast_date} недействителен на {sys_date}: часть баллов истекла",
                        field="forecast_date",
                    )
            if operation == "spend":
                if isinstance(points, bool) or not isinstance(points, int) or points <= 0:
                    raise ApiError(422, "Количество баллов должно быть положительным целым числом", field="points")
            else:
                if not target_spend_code:
                    raise ApiError(422, "Укажите код списания для возврата", field="target_spend_code")
                sp_row = conn.execute("SELECT * FROM spend WHERE spend_code = ?", (target_spend_code,)).fetchone()
                if not sp_row:
                    raise ApiError(422, f"Списание {target_spend_code} не найдено", field="target_spend_code")
                points = sp_row["points_total"]

            ts = now_iso()
            cur = conn.execute(
                """
                INSERT INTO case_item (
                    member_id, operation, op_date, points, receipt_no, target_spend_code,
                    state, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'on_review', 1, ?, ?)
                """,
                (member_row["id"], operation, op_date, points, receipt_no, target_spend_code, ts, ts),
            )
            case_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO case_revision (case_id, version, profile, action, payload_json, created_at)
                VALUES (?, 1, ?, 'create_case', ?, ?)
                """,
                (case_id, profile, json.dumps(data, ensure_ascii=False), ts),
            )
            self._add_event(
                conn,
                op_date,
                profile,
                "case",
                case_id,
                member_row["id"],
                "case_created",
                "",
                "on_review",
                f"Заявка #{case_id}: {operation}, {points} б., чек/списание {receipt_no or target_spend_code}",
                command_id,
            )
            return {"caseId": case_id, "version": 1, "state": "on_review"}

        if action == "revise_case":
            if profile != "A":
                raise ApiError(403, "Доработка заявки доступна только клиенту A")
            case_id = data.get("caseId")
            exp_ver = data.get("expectedVersion")
            row = conn.execute("SELECT * FROM case_item WHERE id = ?", (case_id,)).fetchone()
            if not row:
                raise ApiError(422, f"Дело #{case_id} не найдено", field="caseId")
            if row["version"] != exp_ver:
                raise ApiError(409, f"Конфликт версии: ожидалась {exp_ver}, сейчас {row['version']}", field="version")
            if row["state"] != "needs_revision":
                raise ApiError(409, f"Доработка недопустима в состоянии {row['state']}")
            new_op_date = data.get("op_date", row["op_date"])
            new_points = data.get("points", row["points"])
            new_receipt = data.get("receipt_no", row["receipt_no"])
            validate_iso_date(new_op_date)
            if isinstance(new_points, bool) or not isinstance(new_points, int) or new_points <= 0:
                raise ApiError(422, "Количество баллов должно быть положительным целым числом", field="points")
            new_ver = row["version"] + 1
            ts = now_iso()
            conn.execute(
                """
                UPDATE case_item
                SET op_date = ?, points = ?, receipt_no = ?, state = 'on_review', version = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_op_date, new_points, new_receipt, new_ver, ts, case_id),
            )
            conn.execute(
                """
                INSERT INTO case_revision (case_id, version, profile, action, payload_json, created_at)
                VALUES (?, ?, ?, 'revise_case', ?, ?)
                """,
                (case_id, new_ver, profile, json.dumps(data, ensure_ascii=False), ts),
            )
            self._add_event(
                conn,
                new_op_date,
                profile,
                "case",
                case_id,
                row["member_id"],
                "case_revised",
                "needs_revision",
                "on_review",
                f"Исправление #{case_id}: {new_points} б., дата {new_op_date}",
                command_id,
            )
            return {"caseId": case_id, "version": new_ver, "state": "on_review"}

        if action in ("return_case", "approve_case", "reject_case", "confirm_case"):
            if profile not in ("B", "S"):
                raise ApiError(403, "Проверка и подтверждение дела доступны только B/S")
            case_id = data.get("caseId")
            exp_ver = data.get("expectedVersion")
            row = conn.execute("SELECT * FROM case_item WHERE id = ?", (case_id,)).fetchone()
            if not row:
                raise ApiError(422, f"Дело #{case_id} не найдено", field="caseId")
            if row["version"] != exp_ver:
                raise ApiError(409, f"Конфликт версии: ожидалась {exp_ver}, сейчас {row['version']}", field="version")

            new_ver = row["version"] + 1
            ts = now_iso()
            if action == "return_case":
                if row["state"] != "on_review":
                    raise ApiError(409, f"Возврат на правку недопустим из состояния {row['state']}")
                reason = (data.get("reason") or "").strip()
                if not reason:
                    raise ApiError(422, "Укажите причину возврата", field="reason")
                new_state = "needs_revision"
                conn.execute(
                    "UPDATE case_item SET state=?, reason=?, version=?, updated_at=? WHERE id=?",
                    (new_state, reason, new_ver, ts, case_id),
                )
                details = f"Возврат #{case_id}: {reason}"
            elif action == "approve_case":
                if row["state"] != "on_review":
                    raise ApiError(409, f"Передача в C недопустима из состояния {row['state']}")
                new_state = "in_control"
                conn.execute(
                    "UPDATE case_item SET state=?, version=?, updated_at=? WHERE id=?",
                    (new_state, new_ver, ts, case_id),
                )
                details = f"Передано в C по делу #{case_id}"
            elif action == "reject_case":
                if row["state"] not in ("on_review", "awaiting_confirm"):
                    raise ApiError(409, f"Отклонение недопустимо из состояния {row['state']}")
                reason = (data.get("reason") or "").strip() or "Отклонено оператором"
                new_state = "rejected"
                conn.execute(
                    "UPDATE case_item SET state=?, reason=?, version=?, updated_at=? WHERE id=?",
                    (new_state, reason, new_ver, ts, case_id),
                )
                details = f"Отклонено #{case_id}: {reason}"
            else:
                if row["state"] != "awaiting_confirm":
                    raise ApiError(409, f"Подтверждение возможно только из состояния awaiting_confirm (сейчас {row['state']})")
                if row["operation"] in ("refund", "dispute") and profile != "S":
                    raise ApiError(403, "Подтверждение возврата и спора доступно только менеджеру (S)")
                member_row = conn.execute("SELECT * FROM member WHERE id=?", (row["member_id"],)).fetchone()
                pub = row["public_note"] or "Итог подтверждён"
                if row["operation"] == "spend" and row["c_decision"] == "approve":
                    spend_res = self._perform_spend(
                        conn, profile, member_row, f"SC{case_id}", row["op_date"], row["points"], case_id, command_id
                    )
                    pub = f"Списание {spend_res['spend_code']} проведено"
                elif row["operation"] == "refund" and row["c_decision"] == "approve":
                    ref_res = self._perform_refund(
                        conn,
                        profile,
                        row["target_spend_code"],
                        row["op_date"],
                        row["public_note"] or "Возврат по заявке",
                        case_id,
                        command_id,
                    )
                    pub = f"Возврат по {row['target_spend_code']}: доступно +{ref_res['available_restored']} б."
                elif row["operation"] == "dispute":
                    conn.execute(
                        "UPDATE lot SET dispute_status = 'resolved' WHERE receipt_id IN (SELECT id FROM receipt WHERE receipt_no = ?)",
                        (row["receipt_no"],),
                    )
                    pub = f"Спор по чеку {row['receipt_no']} урегулирован"
                new_state = "completed"
                conn.execute(
                    "UPDATE case_item SET state=?, confirmed=1, public_note=?, version=?, updated_at=? WHERE id=?",
                    (new_state, pub, new_ver, ts, case_id),
                )
                details = f"Итог #{case_id} подтверждён ({pub})"

            conn.execute(
                """
                INSERT INTO case_revision (case_id, version, profile, action, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (case_id, new_ver, profile, action, json.dumps(data, ensure_ascii=False), ts),
            )
            self._add_event(
                conn,
                row["op_date"],
                profile,
                "case",
                case_id,
                row["member_id"],
                action,
                row["state"],
                new_state,
                details,
                command_id,
            )
            return {"caseId": case_id, "version": new_ver, "state": new_state}

        if action == "c_decide":
            if profile != "C":
                raise ApiError(403, "Решение аналитика может принять только профиль C")
            case_id = data.get("caseId")
            exp_ver = data.get("expectedVersion")
            decision = data.get("decision")
            if decision not in ("approve", "dispute"):
                raise ApiError(422, "Решение C должно быть approve или dispute", field="decision")
            row = conn.execute("SELECT * FROM case_item WHERE id = ?", (case_id,)).fetchone()
            if not row:
                raise ApiError(422, f"Дело #{case_id} не найдено", field="caseId")
            if row["version"] != exp_ver:
                raise ApiError(409, f"Конфликт версии: ожидалась {exp_ver}, сейчас {row['version']}", field="version")
            if row["state"] != "in_control":
                raise ApiError(409, f"Дело #{case_id} не находится на проверке в C")
            new_ver = row["version"] + 1
            ts = now_iso()
            internal_note = (data.get("internal_note") or "").strip()
            public_note = (data.get("public_note") or "").strip()
            conn.execute(
                """
                UPDATE case_item
                SET state='awaiting_confirm', c_decision=?, c_internal_note=?, public_note=?, version=?, updated_at=?
                WHERE id=?
                """,
                (decision, internal_note, public_note, new_ver, ts, case_id),
            )
            conn.execute(
                """
                INSERT INTO case_revision (case_id, version, profile, action, payload_json, created_at)
                VALUES (?, ?, ?, 'c_decide', ?, ?)
                """,
                (case_id, new_ver, profile, json.dumps(data, ensure_ascii=False), ts),
            )
            self._add_event(
                conn,
                row["op_date"],
                profile,
                "case",
                case_id,
                row["member_id"],
                "c_decide",
                "in_control",
                "awaiting_confirm",
                f"Решение C по делу #{case_id}: {decision}",
                command_id,
            )
            return {"caseId": case_id, "version": new_ver, "state": "awaiting_confirm"}

        raise ApiError(422, f"Неизвестная команда: {action}", field="action")


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            if __debug__:
                sys.stderr.write(f"[API-{service.mode.upper()}] {format % args}\n")

        def _send_json(self, status, payload):
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_csv(self, csv_text, filename="report.csv"):
            raw = csv_text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urlparse(self.path)
            profile = self.headers.get("X-Profile", "A").strip().upper()
            query = parse_qs(parsed.query)
            try:
                if parsed.path == "/health":
                    self._send_json(200, {"ok": True, "app_version": service.mode.upper()})
                    return
                if parsed.path == "/state":
                    self._send_json(200, service.get_state(profile, query))
                    return
                if parsed.path == "/report":
                    code = (query.get("code") or [""])[0]
                    self._send_csv(service.get_report_csv(profile, code))
                    return
                self._send_json(404, {"ok": False, "error": "Маршрут не найден"})
            except ApiError as err:
                self._send_json(err.status, {"ok": False, "error": err.message, "field": err.field, **err.extra})

        def do_POST(self):
            parsed = urlparse(self.path)
            profile = self.headers.get("X-Profile", "A").strip().upper()
            crash_hdr = self.headers.get("X-Simulate-Crash", "") == "after_first_write"
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                data = json.loads(raw.decode("utf-8"))
            except Exception:
                self._send_json(422, {"ok": False, "error": "Некорректный JSON"})
                return

            try:
                if parsed.path == "/preview":
                    self._send_json(200, service.preview(profile, data))
                    return
                if parsed.path == "/command":
                    status, payload = service.execute_command(profile, data, simulate_crash_header=crash_hdr)
                    self._send_json(status, payload)
                    return
                self._send_json(404, {"ok": False, "error": "Маршрут не найден"})
            except ApiError as err:
                self._send_json(err.status, {"ok": False, "error": err.message, "field": err.field, **err.extra})

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("db_path", nargs="?", default="v2_demo.db")
    parser.add_argument("--mode", choices=["v1", "v2"], default="v2")
    parser.add_argument("--port", type=int, default=8150)
    args = parser.parse_args()
    service = BonusService(args.db_path, mode=args.mode)
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(service))
    if __debug__:
        print(f"API ({args.mode.upper()}) listening on 127.0.0.1:{args.port}, db={args.db_path}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
