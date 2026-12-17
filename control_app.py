import argparse
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from client_api import ApiClient, ApiError
from ui_kit import EditModal, PagedTable, StatusBar


class AppC:
    def __init__(
        self,
        root: tk.Tk,
        api: ApiClient | None = None,
        initial_member: str = "M1",
        show_dialogs: bool = True,
    ):
        self.root = root
        self.api = api or ApiClient(profile="C")
        self.show_dialogs = show_dialogs
        self.state: dict = {}
        self.member_var = tk.StringVar(value=initial_member)
        self.replay_date_var = tk.StringVar(value="2027-03-08")

        self.root.title("Проект C - Контроль сроков сгорания и споров")
        self.root.geometry("1100x720")
        self.root.minsize(940, 620)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        top = ttk.Frame(self.root, padding=(10, 8, 10, 4))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Участник:").pack(side="left")
        self.member_combo = ttk.Combobox(top, textvariable=self.member_var, values=[initial_member], width=10, state="readonly")
        self.member_combo.pack(side="left", padx=(6, 14))
        self.member_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_state())

        ttk.Label(top, text="Дата сверки:").pack(side="left")
        ttk.Entry(top, textvariable=self.replay_date_var, width=13).pack(side="left", padx=(6, 8))
        ttk.Button(top, text="Обновить сверку", command=self.refresh_state).pack(side="left")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=1, column=0, sticky="nsew", padx=10, pady=4)

        self.tab_c1 = ttk.Frame(self.notebook, padding=10)
        self.tab_c2 = ttk.Frame(self.notebook, padding=10)
        self.tab_c3 = ttk.Frame(self.notebook, padding=10)
        self.tab_c4 = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_c1, text="C1. Календарь истечения")
        self.notebook.add(self.tab_c2, text="C2. Движения и споры")
        self.notebook.add(self.tab_c3, text="C3. Возвраты и контроль")
        self.notebook.add(self.tab_c4, text="C4. Сверка и снимок")

        self.status_bar = StatusBar(self.root, on_refresh=self.refresh_state)
        self.status_bar.grid(row=2, column=0, sticky="ew", padx=10, pady=(2, 8))

        self._build_c1()
        self._build_c2()
        self._build_c3()
        self._build_c4()
        self.refresh_state(silent=True)

    def _build_c1(self) -> None:
        self.tab_c1.columnconfigure(0, weight=1)
        self.tab_c1.rowconfigure(1, weight=1)

        clk = ttk.LabelFrame(self.tab_c1, text="Модельное время и истечение 7-дневных партий", padding=8)
        clk.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.clock_date_var = tk.StringVar(value="2027-03-08")
        ttk.Label(clk, text="Новая системная дата:").pack(side="left")
        self.clock_entry = ttk.Entry(clk, textvariable=self.clock_date_var, width=14)
        self.clock_entry.pack(side="left", padx=(6, 8))
        self.set_clock_btn = ttk.Button(clk, text="Перевести часы", command=self.do_set_date)
        self.set_clock_btn.pack(side="left", padx=(0, 14))
        ttk.Label(clk, text="На 8-й день (expires_date <= current_date) остаток партии переходит в истёкшие.").pack(side="left")

        self.c1_lots_table = PagedTable(
            self.tab_c1,
            [
                ("id", "Партия", 60),
                ("member_code", "Участник", 75),
                ("receipt_no", "Чек", 100),
                ("earned_date", "Дата начисления", 110),
                ("expires_date", "Истекает", 105),
                ("initial_points", "Начально", 75),
                ("available_points", "Доступно", 75),
                ("expired_points", "Истекло", 75),
                ("dispute_status", "Спор", 90),
            ],
            page_size=20,
            height=15,
        )
        self.c1_lots_table.grid(row=1, column=0, sticky="nsew")

    def _build_c2(self) -> None:
        self.tab_c2.columnconfigure(0, weight=1)
        self.tab_c2.rowconfigure(0, weight=1)

        box = ttk.LabelFrame(self.tab_c2, text="Распределение списаний по партиям (FIFO)", padding=6)
        box.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.c2_alloc_table = PagedTable(
            box,
            [
                ("spend_code", "Списание", 100),
                ("spend_date", "Дата списания", 110),
                ("lot_id", "Партия", 70),
                ("receipt_no", "Чек-источник", 110),
                ("earned_date", "Начислено", 100),
                ("expires_date", "Срок партии", 105),
                ("points_used", "Взято баллов", 95),
            ],
            page_size=20,
            height=12,
        )
        self.c2_alloc_table.grid(row=0, column=0, sticky="nsew")

        disp = ttk.LabelFrame(self.tab_c2, text="Открыть спор по партии (V2)", padding=8)
        disp.grid(row=1, column=0, sticky="ew")
        self.dispute_lot_var = tk.StringVar(value="")
        self.dispute_reason_var = tk.StringVar(value="Проверка источника начисления")
        self.dispute_note_var = tk.StringVar(value="Внутренняя пометка C")
        ttk.Label(disp, text="ID партии (или выберите в C1):").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ttk.Entry(disp, textvariable=self.dispute_lot_var, width=8).grid(row=0, column=1, padx=(0, 10))
        ttk.Label(disp, text="Причина:").grid(row=0, column=2, sticky="w", padx=(0, 6))
        ttk.Entry(disp, textvariable=self.dispute_reason_var, width=26).grid(row=0, column=3, padx=(0, 10))
        ttk.Label(disp, text="Внутр. заметка:").grid(row=0, column=4, sticky="w", padx=(0, 6))
        ttk.Entry(disp, textvariable=self.dispute_note_var, width=22).grid(row=0, column=5, padx=(0, 10))
        self.open_dispute_btn = ttk.Button(disp, text="Открыть спор", command=self.do_open_dispute)
        self.open_dispute_btn.grid(row=0, column=6)

    def _build_c3(self) -> None:
        self.tab_c3.columnconfigure(0, weight=1)
        self.tab_c3.rowconfigure(0, weight=1)
        self.tab_c3.rowconfigure(1, weight=1)

        ref_box = ttk.LabelFrame(
            self.tab_c3,
            text="Возвраты по партиям (истёкшая доля выделяется с указанием чека-источника)",
            padding=6,
        )
        ref_box.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        ref_box.columnconfigure(0, weight=1)
        ref_box.rowconfigure(0, weight=1)
        self.c3_refund_alloc_table = PagedTable(
            ref_box,
            [
                ("spend_code", "Списание", 95),
                ("refund_date", "Дата отмены", 100),
                ("receipt_no", "Чек-источник", 110),
                ("expires_date", "Истекала", 95),
                ("to_available", "Доступно (+)", 95),
                ("to_expired", "Истёкшая доля", 105),
                ("highlight", "Статус доли", 180),
            ],
            page_size=20,
            height=8,
        )
        self.c3_refund_alloc_table.tree.tag_configure("expired_share", background="#fde2e2", foreground="#8b0000")
        self.c3_refund_alloc_table.grid(row=0, column=0, sticky="nsew")

        ctrl_box = ttk.LabelFrame(self.tab_c3, text="Очередь контроля заявок (C)", padding=6)
        ctrl_box.grid(row=1, column=0, sticky="nsew")
        ctrl_box.columnconfigure(0, weight=1)
        ctrl_box.rowconfigure(0, weight=1)
        self.c3_cases_table = PagedTable(
            ctrl_box,
            [
                ("id", "Заявка", 70),
                ("member_code", "Участник", 70),
                ("operation", "Операция", 80),
                ("state", "Статус", 110),
                ("version", "Вер.", 45),
                ("op_date", "Дата", 90),
                ("target_spend_code", "Списание", 90),
                ("public_note", "Публ. комментарий", 170),
                ("c_internal_note", "Служ. заметка C", 180),
            ],
            page_size=20,
            height=7,
        )
        self.c3_cases_table.grid(row=0, column=0, sticky="nsew")

        cbtns = ttk.Frame(ctrl_box)
        cbtns.grid(row=1, column=0, sticky="e", pady=(4, 0))
        self.c_approve_btn = ttk.Button(cbtns, text="Согласовать (C)", command=lambda: self.open_decide_modal("approve"))
        self.c_approve_btn.pack(side="left", padx=(0, 6))
        self.c_dispute_btn = ttk.Button(cbtns, text="Назначить спор (C)", command=lambda: self.open_decide_modal("dispute"))
        self.c_dispute_btn.pack(side="left")

    def _build_c4(self) -> None:
        self.tab_c4.columnconfigure(0, weight=1)
        self.tab_c4.rowconfigure(1, weight=1)

        snap_box = ttk.LabelFrame(self.tab_c4, text="Сверка баланса и сохранение снимка отчёта (Ф-09)", padding=8)
        snap_box.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.c4_totals_var = tk.StringVar(value="Сверка не загружена")
        ttk.Label(snap_box, textvariable=self.c4_totals_var).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 6))

        self.snap_code_var = tk.StringVar(value="SNAP-01")
        self.snap_filter_var = tk.StringVar(value="")
        ttk.Label(snap_box, text="Код снимка:").grid(row=1, column=0, sticky="w")
        self.snap_code_entry = ttk.Entry(snap_box, textvariable=self.snap_code_var, width=16)
        self.snap_code_entry.grid(row=1, column=1, padx=(6, 12))
        ttk.Label(snap_box, text="Фильтр чека:").grid(row=1, column=2, sticky="w")
        ttk.Entry(snap_box, textvariable=self.snap_filter_var, width=16).grid(row=1, column=3, padx=(6, 12))
        self.save_snap_btn = ttk.Button(snap_box, text="Сохранить снимок", command=self.do_save_snapshot)
        self.save_snap_btn.grid(row=1, column=4)

        self.c4_replay_table = PagedTable(
            self.tab_c4,
            [
                ("receipt_no", "Чек", 110),
                ("earned_date", "Начислено", 105),
                ("expires_date", "Истекает", 105),
                ("accrued", "Всего", 75),
                ("used", "Списано", 75),
                ("expired", "Истекло", 75),
                ("available", "Доступно", 75),
            ],
            page_size=20,
            height=13,
        )
        self.c4_replay_table.grid(row=1, column=0, sticky="nsew")

    def _show_error(self, msg: str) -> None:
        self.status_bar.set_message(f"Ошибка: {msg}")
        if self.show_dialogs:
            messagebox.showerror("Ошибка", msg, parent=self.root)

    def refresh_state(self, silent: bool = False) -> None:
        member = self.member_var.get().strip() or "M1"
        date_val = self.replay_date_var.get().strip()
        try:
            st = self.api.get_state(member=member, as_of_date=date_val)
        except ApiError as exc:
            if not silent:
                self._show_error(exc.message)
            else:
                self.status_bar.set_message(f"Офлайн: {exc.message}")
            return

        self.state = st
        self.status_bar.update_from_state(st, "C (Контроль)")
        self.status_bar.set_message("Данные обновлены")

        members = [m["code"] for m in st.get("members", [])]
        if members:
            self.member_combo.configure(values=members)
        if st.get("current_date"):
            self.clock_date_var.set(st["current_date"])
            if not date_val:
                self.replay_date_var.set(st["current_date"])

        lots = []
        for l in st.get("lots", []):
            r = dict(l)
            r["expires_date"] = r.get("expires_date") or "без срока"
            lots.append(r)
        self.c1_lots_table.set_rows(lots)

        lots_by_id = {l["id"]: l for l in st.get("lots", [])}
        alloc_rows = []
        for a in st.get("allocations", []):
            r = dict(a)
            src_lot = lots_by_id.get(a.get("lot_id"), {})
            r["earned_date"] = src_lot.get("earned_date", "")
            r["expires_date"] = src_lot.get("expires_date") or "без срока"
            alloc_rows.append(r)
        self.c2_alloc_table.set_rows(alloc_rows)

        refunds_by_id = {rf["id"]: rf for rf in st.get("refunds", [])}
        ref_rows = []
        for ra in st.get("refund_allocations", []):
            r = dict(ra)
            rf = refunds_by_id.get(ra.get("refund_id"), {})
            r["refund_date"] = rf.get("refund_date", "")
            exp_share = int(r.get("to_expired", 0))
            r["expires_date"] = r.get("expires_date") or "без срока"
            r["highlight"] = f"ИСТЕКЛА (+{exp_share} из {r.get('receipt_no')})" if exp_share > 0 else "Доступна"
            ref_rows.append(r)
        self.c3_refund_alloc_table.set_rows(ref_rows)
        for iid, row in self.c3_refund_alloc_table._iid_to_row.items():
            if int(row.get("to_expired", 0)) > 0:
                self.c3_refund_alloc_table.tree.item(iid, tags=("expired_share",))

        self.c3_cases_table.set_rows(st.get("cases", []))

        replay = st.get("replay", {})
        t = replay.get("totals", {})
        self.c4_totals_var.set(
            f"Сверка ({member} на {t.get('as_of_date', '-') }): начислено {t.get('accrued', 0)} - списано {t.get('used', 0)} "
            f"- истекло {t.get('expired', 0)} = доступно {t.get('available', 0)} б."
        )
        rep_lots = []
        for l in replay.get("lots", []):
            row = dict(l)
            row["expires_date"] = row.get("expires_date") or "без срока"
            rep_lots.append(row)
        self.c4_replay_table.set_rows(rep_lots)

    def do_set_date(self) -> None:
        stamp = int((self.state or {}).get("stamp", 1))
        try:
            res = self.api.command("set_date", date=self.clock_date_var.get().strip(), stamp=stamp)
            self.replay_date_var.set(res["current_date"])
            self.status_bar.set_message(f"Дата изменена на {res['current_date']} (истекших партий: {len(res.get('expired_lots', []))})")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def do_open_dispute(self) -> None:
        lot_text = self.dispute_lot_var.get().strip()
        if not lot_text:
            sel = self.c1_lots_table.selected_row()
            if sel:
                lot_text = str(sel["id"])
        if not lot_text or not lot_text.isdigit():
            self._show_error("Укажите числовой ID партии или выберите её на вкладке C1")
            return
        try:
            res = self.api.command(
                "open_dispute",
                lot_id=int(lot_text),
                reason=self.dispute_reason_var.get().strip(),
                internal_note=self.dispute_note_var.get().strip(),
            )
            self.status_bar.set_message(f"Открыт спор по партии #{res['lot_id']}")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def open_decide_modal(self, decision: str) -> None:
        row = self.c3_cases_table.selected_row()
        if not row:
            self._show_error("Выберите заявку в таблице")
            return

        def _submit(vals: dict) -> bool:
            try:
                res = self.api.command(
                    "c_decide",
                    caseId=row["id"],
                    expectedVersion=int(row["version"]),
                    decision=decision,
                    public_note=vals["public_note"].strip(),
                    internal_note=vals["internal_note"].strip(),
                )
                self.status_bar.set_message(f"Решение C по заявке #{row['id']}: {res['state']}")
                self.refresh_state(silent=True)
                return True
            except ApiError as exc:
                self._show_error(exc.message)
                return False

        title = f"Решение C ({decision}) по заявке #{row['id']}"
        EditModal(
            self.root,
            title,
            [
                ("public_note", "Публичный комментарий (виден A):", "Проверено контролёром C"),
                ("internal_note", "Служебная заметка C (скрыта от A):", "Внутренний аудит C"),
            ],
            on_submit=_submit,
        )

    def do_save_snapshot(self) -> None:
        code = self.snap_code_var.get().strip()
        if not code:
            self._show_error("Укажите код снимка")
            return
        try:
            res = self.api.command(
                "save_snapshot",
                snapshot_code=code,
                member=self.member_var.get().strip() or "M1",
                as_of_date=self.replay_date_var.get().strip(),
                receipt_filter=self.snap_filter_var.get().strip(),
            )
            self.status_bar.set_message(f"Снимок {res['snapshot_code']} сохранён (строк: {res['rows_count']})")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8150")
    parser.add_argument("--member", default="M1")
    args = parser.parse_args()

    root = tk.Tk()
    api = ApiClient(base_url=args.url, profile="C")
    AppC(root, api=api, initial_member=args.member)
    root.mainloop()


if __name__ == "__main__":
    main()
