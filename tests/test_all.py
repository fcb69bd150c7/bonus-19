from http.server import ThreadingHTTPServer
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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
from server import BonusService, make_handler
from buyer_app import AppA
from cashier_app import AppB
from control_app import AppC
from data.seed import build_v1_snapshot, generate_mass_db
from client_api import ApiClient, ApiError, DraftStore


class RunningApiServer:
    def __init__(self, db_path: str, mode: str = "v2", seed_default: bool = True):
        self.service = BonusService(db_path, mode=mode, seed_default=seed_default)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.service))
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def client(self, profile: str = "A") -> ApiClient:
        return ApiClient(base_url=self.base_url, profile=profile, timeout=5.0)

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


class ModuleRulesTests(unittest.TestCase):
    def test_m01_v1_calc_points(self):
        self.assertEqual(calc_points(250, rule_version=1)["points"], 6)
        self.assertEqual(calc_points(149, rule_version=1)["points"], 3)
        self.assertEqual(calc_points(0, rule_version=1)["points"], 0)
        with self.assertRaises(ValueError):
            calc_points(-10, rule_version=1)

    def test_m02_v2_calc_points_threshold(self):
        self.assertEqual(calc_points(249, rule_version=2)["points"], 6)
        self.assertEqual(calc_points(250, rule_version=2)["points"], 9)
        self.assertEqual(calc_points(349, rule_version=2)["points"], 9)
        self.assertEqual(calc_points(350, rule_version=2)["points"], 12)

    def test_m03_compute_expires_date(self):
        self.assertIsNone(compute_expires_date("2027-03-01", rule_version=1))
        self.assertEqual(compute_expires_date("2027-03-01", rule_version=2), "2027-03-08")

    def test_m04_expiry_boundary_8th_day(self):
        self.assertFalse(is_lot_expired("2027-03-08", "2027-03-07"))
        self.assertTrue(is_lot_expired("2027-03-08", "2027-03-08"))
        self.assertFalse(is_lot_expired(None, "2027-12-31"))

    def test_m05_plan_fifo_order_and_skip_expired(self):
        lots = [
            {"id": 1, "receipt_no": "R0", "earned_date": "2027-02-20", "expires_date": "2027-02-27", "available_points": 6},
            {"id": 2, "receipt_no": "R1", "earned_date": "2027-03-01", "expires_date": "2027-03-08", "available_points": 6},
            {"id": 3, "receipt_no": "R2", "earned_date": "2027-03-02", "expires_date": "2027-03-09", "available_points": 9},
        ]
        plan = plan_fifo(lots, 10, as_of_date="2027-03-04")
        self.assertEqual([(p["lot_id"], p["take"]) for p in plan], [(2, 6), (3, 4)])

    def test_m06_plan_fifo_rejects_insufficient_or_invalid(self):
        lots = [{"id": 1, "receipt_no": "R1", "earned_date": "2027-03-01", "expires_date": "2027-03-08", "available_points": 3}]
        with self.assertRaises(ValueError):
            plan_fifo(lots, 6, as_of_date="2027-03-04")
        with self.assertRaises(ValueError):
            plan_fifo(lots, 0, as_of_date="2027-03-04")

    def test_m07_calc_refund_allocations_split(self):
        allocs = [
            {"lot_id": 1, "receipt_no": "R1", "expires_date": "2027-03-08", "points_used": 9},
            {"lot_id": 2, "receipt_no": "R2", "expires_date": "2027-03-10", "points_used": 6},
        ]
        res = calc_refund_allocations(allocs, "2027-03-08")
        self.assertEqual(res["available_restored"], 6)
        self.assertEqual(res["expired_restored"], 9)

    def test_m08_replay_member_on_date(self):
        lots = [
            {"id": 1, "receipt_no": "R1", "earned_date": "2027-03-01", "expires_date": "2027-03-08", "initial_points": 9},
            {"id": 2, "receipt_no": "R2", "earned_date": "2027-03-03", "expires_date": "2027-03-10", "initial_points": 6},
        ]
        spends = [{"id": 1, "spend_date": "2027-03-04"}]
        allocs = [{"spend_id": 1, "lot_id": 1, "points_used": 9}, {"spend_id": 1, "lot_id": 2, "points_used": 6}]
        refunds = [{"id": 1, "spend_id": 1, "refund_date": "2027-03-08"}]

        before_refund = replay_member_on_date(lots, spends, allocs, refunds, "2027-03-07")
        self.assertEqual(before_refund["totals"]["available"], 0)
        after_refund = replay_member_on_date(lots, spends, allocs, refunds, "2027-03-08")
        self.assertEqual(after_refund["totals"]["available"], 6)
        self.assertEqual(after_refund["totals"]["expired"], 9)

    def test_m09_parse_receipts_csv_valid_and_invalid(self):
        with open(os.path.join(ROOT, "data", "input.csv"), "r", encoding="utf-8") as f:
            rows = parse_receipts_csv(f.read())
        self.assertEqual(len(rows), 3)
        with open(os.path.join(ROOT, "data", "invalid.csv"), "r", encoding="utf-8") as f:
            bad_text = f.read()
        with self.assertRaises(ValueError) as ctx:
            parse_receipts_csv(bad_text)
        self.assertIn("Строка 3", str(ctx.exception))

    def test_m10_validate_iso_date_rejects_bad_calendar(self):
        self.assertEqual(validate_iso_date("2027-03-01").isoformat(), "2027-03-01")
        with self.assertRaises(ValueError):
            validate_iso_date("2027-02-30")


class IntegrationApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test.db")
        self.srv = RunningApiServer(self.db_path, mode="v2")

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()

    def test_i01_p01_v1_rules_and_snapshot(self):
        v1_db = os.path.join(self.tmp.name, "v1_test.db")
        srv1 = RunningApiServer(v1_db, mode="v1")
        try:
            b = srv1.client("B")
            self.assertEqual(b.health()["app_version"], "V1")
            r1 = b.command("earn", member="M1", receipt_no="R-250", op_date="2027-03-01", rub_amount=250)
            self.assertEqual(r1["points_awarded"], 6)
            self.assertIsNone(r1["expires_date"])
            r2 = b.command("earn", member="M1", receipt_no="R-149", op_date="2027-03-01", rub_amount=149)
            self.assertEqual(r2["points_awarded"], 3)
            with self.assertRaises(ApiError) as ctx:
                b.command("earn", member="M1", receipt_no="R-NEG", op_date="2027-03-01", rub_amount=-10)
            self.assertEqual(ctx.exception.status, 422)
        finally:
            srv1.close()

        snap_copy = os.path.join(self.tmp.name, "V1.db")
        shutil.copyfile(os.path.join(ROOT, "db", "V1.db"), snap_copy)
        conn = sqlite3.connect(snap_copy)
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.close()
        self.assertEqual(ver, 1)

    def test_i02_p02_k2_migration_v1_to_v2(self):
        mig_db = os.path.join(self.tmp.name, "mig.db")
        shutil.copyfile(os.path.join(ROOT, "db", "V1.db"), mig_db)
        srv2 = RunningApiServer(mig_db, mode="v2", seed_default=False)
        try:
            st = srv2.client("B").get_state(member="M1")
            self.assertEqual(st["schema_version"], 2)
            self.assertEqual(len(st["lots"]), 2)
            self.assertTrue(all(l["expires_date"] is None for l in st["lots"]))
            self.assertEqual(len(st["cases"]), 1)
            self.assertEqual(st["cases"][0]["state"], "on_review")
        finally:
            srv2.close()

    def test_i03_p04_chronology_and_joined_date(self):
        s = self.srv.client("S")
        b = self.srv.client("B")
        s.command("create_member", code="M2", joined_date="2027-03-05")
        with self.assertRaises(ApiError):
            b.command("earn", member="M2", receipt_no="R-EARLY", op_date="2027-03-04", rub_amount=200)
        b.command("earn", member="M2", receipt_no="R-OK", op_date="2027-03-05", rub_amount=200)
        with self.assertRaises(ApiError):
            b.command("earn", member="M2", receipt_no="R-BACK", op_date="2027-03-04", rub_amount=100)

    def test_i04_p05_p06_idempotency_stamp_and_simulated_crash(self):
        b = self.srv.client("B")
        c = self.srv.client("C")
        r1 = b.command("earn", command_id="cmd-1", member="M1", receipt_no="R-IDEM", op_date="2027-03-01", rub_amount=250)
        r2 = b.command("earn", command_id="cmd-1", member="M1", receipt_no="R-IDEM", op_date="2027-03-01", rub_amount=250)
        self.assertEqual(r1["lot_id"], r2["lot_id"])
        with self.assertRaises(ApiError) as conflict_err:
            b.command("earn", command_id="cmd-1", member="M1", receipt_no="R-OTHER", op_date="2027-03-01", rub_amount=250)
        self.assertEqual(conflict_err.exception.status, 409)

        with self.assertRaises(ApiError) as stamp_err:
            c.command("set_date", date="2027-03-02", stamp=999)
        self.assertEqual(stamp_err.exception.status, 409)

        s = self.srv.client("S")
        s.command("create_member", code="M2", joined_date="2027-02-01")
        with open(os.path.join(ROOT, "data", "input.csv"), "r", encoding="utf-8") as f:
            csv_ok = f.read()
        with self.assertRaises(ApiError) as crash_err:
            s.command(
                "import_csv",
                command_id="cmd-crash",
                extra_headers={"X-Simulate-Crash": "after_first_write"},
                file_name="input.csv",
                csv_text=csv_ok,
            )
        self.assertEqual(crash_err.exception.status, 500)
        st = b.get_state(member="M1")
        self.assertFalse(any(r["receipt_no"] == "CSV-01" for r in st["receipts"]))
        self.assertIsNotNone(st["last_error"])

    def test_i05_p09_role_matrix_403(self):
        a = self.srv.client("A")
        b = self.srv.client("B")
        s = self.srv.client("S")
        with self.assertRaises(ApiError) as e_a:
            a.command("earn", member="M1", receipt_no="RA", op_date="2027-03-01", rub_amount=200)
        self.assertEqual(e_a.exception.status, 403)

        with self.assertRaises(ApiError) as e_b1:
            b.command("create_member", code="M3", joined_date="2027-03-01")
        self.assertEqual(e_b1.exception.status, 403)

        with self.assertRaises(ApiError) as e_b2:
            b.command("import_csv", file_name="x.csv", csv_text="receipt;member;date;rub\n")
        self.assertEqual(e_b2.exception.status, 403)

        res = s.command("create_member", code="M3", joined_date="2027-03-01")
        self.assertEqual(res["code"], "M3")

    def test_i06_p10_internal_notes_hidden_from_a(self):
        a = self.srv.client("A")
        b = self.srv.client("B")
        c = self.srv.client("C")
        b.command("earn", member="M1", receipt_no="R1", op_date="2027-03-01", rub_amount=250)
        case = a.command("create_case", member="M1", operation="spend", op_date="2027-03-01", points=3, receipt_no="C1")
        b.command("approve_case", caseId=case["caseId"], expectedVersion=1)
        c.command(
            "c_decide",
            caseId=case["caseId"],
            expectedVersion=2,
            decision="approve",
            public_note="Видно A",
            internal_note="Секрет C",
        )
        st_a = a.get_state(member="M1")
        st_b = b.get_state(member="M1")
        self.assertNotIn("c_internal_note", st_a["cases"][0])
        self.assertEqual(st_a["revisions"], [])
        self.assertEqual(st_b["cases"][0]["c_internal_note"], "Секрет C")
        self.assertGreaterEqual(len(st_b["revisions"]), 3)

    def test_i07_p11_expected_version_conflict(self):
        a = self.srv.client("A")
        b = self.srv.client("B")
        c1 = a.command("create_case", member="M1", operation="spend", op_date="2027-03-01", points=3, receipt_no="CV")
        b.command("return_case", caseId=c1["caseId"], expectedVersion=1, reason="Уточнить")
        with self.assertRaises(ApiError) as stale:
            a.command("revise_case", caseId=c1["caseId"], expectedVersion=1, op_date="2027-03-01", points=3, receipt_no="CV2")
        self.assertEqual(stale.exception.status, 409)

    def test_i08_f08_atomic_csv_import(self):
        s = self.srv.client("S")
        s.command("create_member", code="M2", joined_date="2027-02-01")
        with open(os.path.join(ROOT, "data", "invalid.csv"), "r", encoding="utf-8") as f:
            bad_csv = f.read()
        with self.assertRaises(ApiError):
            s.command("import_csv", file_name="invalid.csv", csv_text=bad_csv)
        st_after_bad = s.get_state(member="M1")
        self.assertEqual(len(st_after_bad["receipts"]), 0)
        self.assertEqual(st_after_bad["import_logs"][0]["file_name"], "invalid.csv")

        with open(os.path.join(ROOT, "data", "input.csv"), "r", encoding="utf-8") as f:
            ok_csv = f.read()
        res = s.command("import_csv", file_name="input.csv", csv_text=ok_csv)
        self.assertEqual(res["accepted"], 3)
        self.assertEqual(len(s.get_state(member="M1")["receipts"]), 3)

    def test_i09_f09_snapshot_and_report_csv(self):
        b = self.srv.client("B")
        c = self.srv.client("C")
        s = self.srv.client("S")
        b.command("earn", member="M1", receipt_no="R-SNAP", op_date="2027-03-01", rub_amount=250)
        snap = c.command("save_snapshot", snapshot_code="SN-01", member="M1", as_of_date="2027-03-01", receipt_filter="")
        self.assertEqual(snap["rows_count"], 1)
        csv_out = s.get_report("SN-01")
        self.assertIn("R-SNAP", csv_out)
        with self.assertRaises(ApiError) as err_b:
            b.get_report("SN-01")
        self.assertEqual(err_b.exception.status, 403)

    def test_i10_p12_stale_forecast_rejected(self):
        a = self.srv.client("A")
        b = self.srv.client("B")
        c = self.srv.client("C")
        b.command("earn", member="M1", receipt_no="R-EXP", op_date="2027-03-01", rub_amount=250)
        prev = a.preview("preview_spend", member="M1", as_of_date="2027-03-01", points=6)
        self.assertEqual(prev["forecast_date"], "2027-03-01")
        c.command("set_date", date="2027-03-08", stamp=1)
        with self.assertRaises(ApiError) as stale:
            a.command(
                "create_case",
                member="M1",
                operation="spend",
                op_date="2027-03-08",
                points=6,
                receipt_no="R-REQ",
                forecast_date="2027-03-01",
            )
        self.assertEqual(stale.exception.status, 409)


class TkinterUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "ui.db")
        self.srv = RunningApiServer(self.db_path, mode="v2")
        self.root = tk.Tk()
        self.root.withdraw()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        if self.srv:
            self.srv.close()
        self.tmp.cleanup()

    def test_u01_app_a_calc_preserves_input_on_negative(self):
        app = AppA(self.root, api=self.srv.client("A"), draft_store=DraftStore(os.path.join(self.tmp.name, "d.json")), show_dialogs=False)
        app.calc_rub_var.set("250")
        app.preview_earn()
        self.assertIn("9 б.", app.calc_result_var.get())

        app.calc_rub_var.set("-10")
        app.preview_earn()
        self.assertEqual(app.calc_rub_var.get(), "-10")
        self.assertIn("сумма меньше нуля", app.calc_result_var.get())

    def test_u02_app_a_offline_draft_survives_restart(self):
        drafts_path = os.path.join(self.tmp.name, "drafts.json")
        self.srv.close()
        self.srv = None

        app1 = AppA(self.root, api=ApiClient(base_url="http://127.0.0.1:1", profile="A", timeout=0.5), draft_store=DraftStore(drafts_path), show_dialogs=False)
        app1.spend_points_var.set("3")
        app1.spend_date_var.set("2027-03-02")
        app1.spend_receipt_var.set("OFFLINE-1")
        app1.save_draft()
        self.assertEqual(len(app1.drafts_table.all_rows), 1)

        self.srv = RunningApiServer(self.db_path, mode="v2", seed_default=True)
        root2 = tk.Toplevel(self.root)
        app2 = AppA(root2, api=self.srv.client("A"), draft_store=DraftStore(drafts_path), show_dialogs=False)
        self.assertEqual(len(app2.drafts_table.all_rows), 1)
        first_iid = app2.drafts_table.tree.get_children()[0]
        app2.drafts_table.tree.selection_set(first_iid)
        app2.send_selected_draft()
        root2.update()
        self.assertEqual(len(app2.drafts_table.all_rows), 0)
        self.assertEqual(len(self.srv.client("B").get_state(member="M1")["cases"]), 1)

    def test_u03_app_a_revise_modal_dirty_and_preserve(self):
        a_api = self.srv.client("A")
        b_api = self.srv.client("B")
        c_res = a_api.command("create_case", member="M1", operation="spend", op_date="2027-03-01", points=3, receipt_no="REV-1")
        b_api.command("return_case", caseId=c_res["caseId"], expectedVersion=1, reason="Поправьте чек")

        app = AppA(self.root, api=a_api, draft_store=DraftStore(os.path.join(self.tmp.name, "d2.json")), show_dialogs=False)
        app.refresh_state()
        iid = app.cases_table.tree.get_children()[0]
        app.cases_table.tree.selection_set(iid)
        app.open_revise_dialog()
        self.root.update()
        modals = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(len(modals), 1)
        modal = modals[0]
        modal.vars["receipt_no"].set("REV-FIXED")
        self.assertTrue(modal.is_dirty())
        modal.vars["points"].set("bad")
        modal._submit()
        self.assertTrue(modal.winfo_exists())
        modal.vars["points"].set("6")
        modal._submit()
        self.root.update()
        self.assertEqual(a_api.get_state(member="M1")["cases"][0]["receipt_no"], "REV-FIXED")

    def test_u04_app_b_profile_switch_and_import(self):
        app = AppB(self.root, api=self.srv.client("B"), initial_profile="B", show_dialogs=False)
        app.new_mem_var.set("M2")
        app.do_create_member()
        self.assertIn("Ошибка:", app.status_bar.message_var.get())

        app.profile_var.set("S")
        app._switch_profile()
        app.do_create_member()
        app.csv_path_var.set(os.path.join(ROOT, "data", "input.csv"))
        app.import_csv()
        self.root.update()
        self.assertIn("3", app.csv_status_var.get())
        self.assertEqual(len(app.state["members"]), 2)
        self.assertEqual(len(app.b1_events_table.all_rows), 3)

    def test_u05_app_c_expire_dispute_refund_highlight_and_snapshot(self):
        b = self.srv.client("B")
        s = self.srv.client("S")
        b.command("earn", member="M1", receipt_no="R1", op_date="2027-03-01", rub_amount=250)
        b.command("earn", member="M1", receipt_no="R2", op_date="2027-03-03", rub_amount=200)
        b.command("spend", member="M1", spend_code="SP1", op_date="2027-03-04", points=15)

        app = AppC(self.root, api=self.srv.client("C"), show_dialogs=False)
        app.clock_date_var.set("2027-03-08")
        app.do_set_date()
        s.command("refund_spend", spend_code="SP1", refund_date="2027-03-08", reason="Отмена")
        app.dispute_lot_var.set("1")
        app.do_open_dispute()
        app.snap_code_var.set("U05-SN")
        app.do_save_snapshot()
        self.root.update()

        tags = [app.c3_refund_alloc_table.tree.item(i, "tags") for i in app.c3_refund_alloc_table.tree.get_children()]
        self.assertTrue(any("expired_share" in t for t in tags))

    def test_u06_mass_pagination_search_sort_and_resize(self):
        mass_db = os.path.join(self.tmp.name, "mass.db")
        self.srv.close()
        generate_mass_db(mass_db, seed=19, target_events=110)
        self.srv = RunningApiServer(mass_db, mode="v2", seed_default=False)

        app = AppB(self.root, api=self.srv.client("S"), initial_profile="S", show_dialogs=False)
        self.root.geometry("960x640")
        self.root.update_idletasks()
        total_events = len(app.b1_events_table.all_rows)
        self.assertGreaterEqual(total_events, 100)
        self.assertEqual(len(app.b1_events_table.tree.get_children()), 20)
        app.b1_events_table.next_page()
        self.assertGreaterEqual(app.b1_events_table.page, 1)
        app.b1_events_table.toggle_sort("op_date")
        app.b1_events_table.search_var.set("R-001")
        self.assertGreaterEqual(len(app.b1_events_table.filtered_rows), 1)


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "e2e.db")
        self.srv = RunningApiServer(self.db_path, mode="v2")

    def tearDown(self):
        self.srv.close()
        self.tmp.cleanup()

    def test_e01_mandatory_3_project_scenario_p03(self):
        a = self.srv.client("A")
        b = self.srv.client("B")
        c = self.srv.client("C")
        s = self.srv.client("S")

        b.command("earn", member="M1", receipt_no="R1", op_date="2027-03-01", rub_amount=250)
        b.command("earn", member="M1", receipt_no="R2", op_date="2027-03-03", rub_amount=200)
        c.command("set_date", date="2027-03-04", stamp=1)
        b.command("spend", member="M1", spend_code="SP-BOTH", op_date="2027-03-04", points=15)
        c.command("set_date", date="2027-03-08", stamp=2)

        case = a.command("create_case", member="M1", operation="refund", op_date="2027-03-08", target_spend_code="SP-BOTH", receipt_no="Отмена 08.03")
        b.command("approve_case", caseId=case["caseId"], expectedVersion=1)
        c.command("c_decide", caseId=case["caseId"], expectedVersion=2, decision="approve", public_note="R1 истекла", internal_note="Контроль 03-08")
        s.command("confirm_case", caseId=case["caseId"], expectedVersion=3)

        st_a = a.get_state(member="M1", as_of_date="2027-03-08")
        st_c = c.get_state(member="M1", as_of_date="2027-03-08")
        self.assertEqual(len(st_a["lots"]), 2)
        self.assertEqual(st_a["refunds"][0]["available_restored"], 6)
        self.assertEqual(st_a["replay"]["totals"]["available"], 6)
        self.assertEqual(st_c["replay"]["totals"]["expired"], 9)
        exp_alloc = [ra for ra in st_c["refund_allocations"] if ra["to_expired"] > 0]
        self.assertEqual(len(exp_alloc), 1)
        self.assertEqual(exp_alloc[0]["receipt_no"], "R1")
        self.assertEqual(exp_alloc[0]["to_expired"], 9)

    def test_e02_f25_full_case_revision_lifecycle(self):
        a = self.srv.client("A")
        b = self.srv.client("B")
        c = self.srv.client("C")
        s = self.srv.client("S")
        b.command("earn", member="M1", receipt_no="R1", op_date="2027-03-01", rub_amount=250)

        c1 = a.command("create_case", member="M1", operation="spend", op_date="2027-03-01", points=9, receipt_no="BUY-1")
        b.command("return_case", caseId=c1["caseId"], expectedVersion=1, reason="Спишите 6")
        a.command("revise_case", caseId=c1["caseId"], expectedVersion=2, op_date="2027-03-01", points=6, receipt_no="BUY-1-FIX")
        b.command("approve_case", caseId=c1["caseId"], expectedVersion=3)
        c.command("c_decide", caseId=c1["caseId"], expectedVersion=4, decision="approve", public_note="ОК", internal_note="C-лог")
        fin = s.command("confirm_case", caseId=c1["caseId"], expectedVersion=5)
        self.assertEqual(fin["state"], "completed")
        self.assertEqual(fin["version"], 6)
        st = s.get_state(member="M1")
        self.assertEqual(len(st["revisions"]), 6)
        self.assertEqual(st["replay"]["totals"]["available"], 3)

    def test_e03_mass_dataset_reconciliation_and_report(self):
        mass_db = os.path.join(self.tmp.name, "mass_e2e.db")
        self.srv.close()
        generate_mass_db(mass_db, seed=19, target_events=110)
        self.srv = RunningApiServer(mass_db, mode="v2", seed_default=False)
        c = self.srv.client("C")
        s = self.srv.client("S")
        base_st = s.get_state(member="M1")
        cur_date = base_st["current_date"]
        self.assertGreaterEqual(len(base_st["events"]), 100)
        for m in base_st["members"]:
            st_m = s.get_state(member=m["code"], as_of_date=cur_date)
            t = st_m["replay"]["totals"]
            self.assertEqual(t["accrued"] - t["used"] - t["expired"], t["available"])
        c.command("save_snapshot", snapshot_code="MASS-M1", member="M1", as_of_date=cur_date, receipt_filter="")
        rep = s.get_report("MASS-M1")
        self.assertIn("receipt;member;earned_date", rep)

    def test_e04_defect_review_and_k4_scripts(self):
        bug_run = subprocess.run([sys.executable, os.path.join(ROOT, "debug", "buggy_calc.py")], capture_output=True, text=True)
        self.assertNotEqual(bug_run.returncode, 0)
        fix_run = subprocess.run([sys.executable, os.path.join(ROOT, "debug", "fixed_calc.py")], capture_output=True, text=True)
        self.assertEqual(fix_run.returncode, 0)
        rev_norm = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "review.py")], capture_output=True, text=True)
        self.assertEqual(rev_norm.returncode, 0)
        self.assertIn("'assert_active': True", rev_norm.stdout)
        rev_opt = subprocess.run([sys.executable, "-O", os.path.join(ROOT, "tests", "review.py")], capture_output=True, text=True)
        self.assertEqual(rev_opt.returncode, 0)
        self.assertIn("'assert_active': False", rev_opt.stdout)
        k4_run = subprocess.run([sys.executable, os.path.join(ROOT, "debug", "test_k4.py")], capture_output=True, text=True)
        self.assertEqual(k4_run.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
