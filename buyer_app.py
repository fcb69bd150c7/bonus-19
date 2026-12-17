import argparse
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from client_api import ApiClient, ApiError, DraftStore
from ui_kit import EditModal, PagedTable, StatusBar


class AppA:
    def __init__(
        self,
        root: tk.Tk,
        api: ApiClient | None = None,
        draft_store: DraftStore | None = None,
        initial_member: str = "M1",
        show_dialogs: bool = True,
    ):
        self.root = root
        self.api = api or ApiClient(profile="A")
        self.draft_store = draft_store or DraftStore()
        self.show_dialogs = show_dialogs
        self.state: dict = {}
        self.active_member = tk.StringVar(value=initial_member)
        self.as_of_date = tk.StringVar(value="2027-03-01")

        self.root.title("Проект A - Личный кабинет покупателя")
        self.root.geometry("1040x700")
        self.root.minsize(920, 620)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        top = ttk.Frame(self.root, padding=(10, 8, 10, 4))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Участник:").pack(side="left")
        self.member_combo = ttk.Combobox(top, textvariable=self.active_member, values=[initial_member], width=12, state="readonly")
        self.member_combo.pack(side="left", padx=(6, 14))
        self.member_combo.bind("<<ComboboxSelected>>", lambda _e: self.refresh_state())

        ttk.Label(top, text="Расчёт на дату:").pack(side="left")
        self.date_entry = ttk.Entry(top, textvariable=self.as_of_date, width=14)
        self.date_entry.pack(side="left", padx=(6, 8))
        self.show_date_btn = ttk.Button(top, text="Показать", command=self.refresh_state)
        self.show_date_btn.pack(side="left")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=1, column=0, sticky="nsew", padx=10, pady=4)

        self.tab_a1 = ttk.Frame(self.notebook, padding=10)
        self.tab_a2 = ttk.Frame(self.notebook, padding=10)
        self.tab_a3 = ttk.Frame(self.notebook, padding=10)
        self.tab_a4 = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_a1, text="A1. Баланс и расчёт")
        self.notebook.add(self.tab_a2, text="A2. История чеков")
        self.notebook.add(self.tab_a3, text="A3. План списания и заявки")
        self.notebook.add(self.tab_a4, text="A4. Отмена чека")

        self.status_bar = StatusBar(self.root, on_refresh=self.refresh_state)
        self.status_bar.grid(row=2, column=0, sticky="ew", padx=10, pady=(2, 8))

        self._build_a1()
        self._build_a2()
        self._build_a3()
        self._build_a4()
        self._reload_drafts_table()
        self.refresh_state(silent=True)

    def _build_a1(self) -> None:
        self.tab_a1.columnconfigure(0, weight=1)
        self.tab_a1.rowconfigure(2, weight=1)

        cards = ttk.LabelFrame(self.tab_a1, text="Итоги счёта на выбранную дату", padding=10)
        cards.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.summary_vars = {
            "accrued": tk.StringVar(value="0"),
            "used": tk.StringVar(value="0"),
            "expired": tk.StringVar(value="0"),
            "available": tk.StringVar(value="0"),
        }
        labels = [
            ("accrued", "Начислено"),
            ("used", "Списано"),
            ("expired", "Истекло"),
            ("available", "Доступно"),
        ]
        for idx, (key, title) in enumerate(labels):
            box = ttk.Frame(cards, padding=(8, 4))
            box.grid(row=0, column=idx, sticky="w", padx=(0, 24))
            ttk.Label(box, text=title).pack(anchor="w")
            ttk.Label(box, textvariable=self.summary_vars[key], font=("TkDefaultFont", 14, "bold")).pack(anchor="w")

        calc = ttk.LabelFrame(self.tab_a1, text="Шкала начисления и проверка чека", padding=10)
        calc.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.calc_rub_var = tk.StringVar(value="250")
        self.calc_result_var = tk.StringVar(value="Введите сумму чека в рублях и нажмите «Рассчитать».")
        ttk.Label(calc, text="Сумма чека (руб.):").grid(row=0, column=0, padx=(0, 8))
        self.calc_rub_entry = ttk.Entry(calc, textvariable=self.calc_rub_var, width=14)
        self.calc_rub_entry.grid(row=0, column=1, padx=(0, 8))
        self.calc_btn = ttk.Button(calc, text="Рассчитать", command=self.preview_earn)
        self.calc_btn.grid(row=0, column=2, padx=(0, 14))
        ttk.Label(calc, textvariable=self.calc_result_var).grid(row=0, column=3, sticky="w")

        self.a1_lots_table = PagedTable(
            self.tab_a1,
            [
                ("receipt_no", "Чек", 120),
                ("earned_date", "Дата начисления", 120),
                ("expires_date", "Сгорает", 110),
                ("accrued", "Начислено", 90),
                ("used", "Списано", 90),
                ("expired", "Истекло", 90),
                ("available", "Доступно", 90),
            ],
            page_size=20,
            height=9,
        )
        self.a1_lots_table.grid(row=2, column=0, sticky="nsew")

    def _build_a2(self) -> None:
        self.tab_a2.columnconfigure(0, weight=1)
        self.tab_a2.rowconfigure(0, weight=1)
        self.tab_a2.rowconfigure(1, weight=1)

        f1 = ttk.LabelFrame(self.tab_a2, text="Чеки и партии баллов", padding=6)
        f1.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        f1.columnconfigure(0, weight=1)
        f1.rowconfigure(0, weight=1)
        self.a2_receipts_table = PagedTable(
            f1,
            [
                ("receipt_no", "Чек", 120),
                ("purchase_date", "Дата покупки", 110),
                ("rub_amount", "Сумма (руб.)", 100),
                ("points_awarded", "Баллы", 80),
                ("expires_date", "Срок до", 110),
                ("available_points", "Доступно", 90),
                ("dispute_status", "Спор", 90),
            ],
            page_size=20,
            height=8,
        )
        self.a2_receipts_table.grid(row=0, column=0, sticky="nsew")

        f2 = ttk.LabelFrame(self.tab_a2, text="Списания участника", padding=6)
        f2.grid(row=1, column=0, sticky="nsew")
        f2.columnconfigure(0, weight=1)
        f2.rowconfigure(0, weight=1)
        self.a2_spends_table = PagedTable(
            f2,
            [
                ("spend_code", "Код списания", 130),
                ("spend_date", "Дата", 110),
                ("points_total", "Списано", 90),
                ("status", "Статус", 120),
            ],
            page_size=20,
            height=6,
        )
        self.a2_spends_table.grid(row=0, column=0, sticky="nsew")

    def _build_a3(self) -> None:
        self.tab_a3.columnconfigure(0, weight=1)
        self.tab_a3.rowconfigure(2, weight=1)
        self.tab_a3.rowconfigure(3, weight=1)

        form = ttk.LabelFrame(self.tab_a3, text="План списания (FIFO) и отправка заявки", padding=8)
        form.grid(row=0, column=0, sticky="ew", pady=(0, 6))

        self.spend_points_var = tk.StringVar(value="3")
        self.spend_date_var = tk.StringVar(value="2027-03-01")
        self.spend_receipt_var = tk.StringVar(value="REQ-1")
        self.forecast_date_var = tk.StringVar(value="")

        ttk.Label(form, text="Баллы:").grid(row=0, column=0, padx=(0, 4))
        self.spend_points_entry = ttk.Entry(form, textvariable=self.spend_points_var, width=8)
        self.spend_points_entry.grid(row=0, column=1, padx=(0, 10))

        ttk.Label(form, text="Дата операции:").grid(row=0, column=2, padx=(0, 4))
        self.spend_date_entry = ttk.Entry(form, textvariable=self.spend_date_var, width=12)
        self.spend_date_entry.grid(row=0, column=3, padx=(0, 10))

        ttk.Label(form, text="Основание:").grid(row=0, column=4, padx=(0, 4))
        self.spend_receipt_entry = ttk.Entry(form, textvariable=self.spend_receipt_var, width=14)
        self.spend_receipt_entry.grid(row=0, column=5, padx=(0, 10))

        self.preview_fifo_btn = ttk.Button(form, text="План FIFO", command=self.preview_spend)
        self.preview_fifo_btn.grid(row=0, column=6, padx=(0, 6))
        self.submit_case_btn = ttk.Button(form, text="Отправить заявку", command=self.submit_spend_case)
        self.submit_case_btn.grid(row=0, column=7, padx=(0, 6))
        self.save_draft_btn = ttk.Button(form, text="Сохранить черновик", command=self.save_draft)
        self.save_draft_btn.grid(row=0, column=8)

        self.fifo_label_var = tk.StringVar(value="Предпросмотр FIFO не выполнялся.")
        ttk.Label(self.tab_a3, textvariable=self.fifo_label_var).grid(row=1, column=0, sticky="w", pady=(0, 4))

        mid = ttk.Frame(self.tab_a3)
        mid.grid(row=2, column=0, sticky="nsew", pady=(0, 6))
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)
        mid.rowconfigure(0, weight=1)

        fifo_box = ttk.LabelFrame(mid, text="Разбивка плана FIFO по партиям", padding=6)
        fifo_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        fifo_box.columnconfigure(0, weight=1)
        fifo_box.rowconfigure(0, weight=1)
        self.fifo_table = PagedTable(
            fifo_box,
            [
                ("receipt_no", "Чек", 90),
                ("expires_date", "Срок", 100),
                ("take", "Списать", 70),
                ("remaining_after", "Остаток", 70),
            ],
            page_size=20,
            search_enabled=False,
            height=6,
        )
        self.fifo_table.grid(row=0, column=0, sticky="nsew")

        drafts_box = ttk.LabelFrame(mid, text="Локальные черновики (офлайн)", padding=6)
        drafts_box.grid(row=0, column=1, sticky="nsew")
        drafts_box.columnconfigure(0, weight=1)
        drafts_box.rowconfigure(0, weight=1)
        self.drafts_table = PagedTable(
            drafts_box,
            [
                ("draftId", "ID", 70),
                ("member", "Участник", 70),
                ("op_date", "Дата", 95),
                ("points", "Баллы", 60),
                ("receipt_no", "Основание", 90),
            ],
            page_size=20,
            search_enabled=False,
            height=5,
        )
        self.drafts_table.grid(row=0, column=0, sticky="nsew")
        dbtn = ttk.Frame(drafts_box)
        dbtn.grid(row=1, column=0, sticky="e", pady=(4, 0))
        self.send_draft_btn = ttk.Button(dbtn, text="Отправить черновик", command=self.send_selected_draft)
        self.send_draft_btn.pack(side="left", padx=(0, 6))
        self.del_draft_btn = ttk.Button(dbtn, text="Удалить", command=self.delete_selected_draft)
        self.del_draft_btn.pack(side="left")

        cases_box = ttk.LabelFrame(self.tab_a3, text="Заявки покупателя", padding=6)
        cases_box.grid(row=3, column=0, sticky="nsew")
        cases_box.columnconfigure(0, weight=1)
        cases_box.rowconfigure(0, weight=1)
        self.cases_table = PagedTable(
            cases_box,
            [
                ("id", "Заявка", 70),
                ("operation", "Операция", 80),
                ("state", "Статус", 110),
                ("version", "Вер.", 45),
                ("op_date", "Дата", 95),
                ("points", "Баллы", 60),
                ("target_spend_code", "Чек списания", 95),
                ("reason", "Причина возврата", 160),
                ("public_note", "Комментарий C", 160),
            ],
            page_size=20,
            height=6,
        )
        self.cases_table.grid(row=0, column=0, sticky="nsew")
        cbtn = ttk.Frame(cases_box)
        cbtn.grid(row=1, column=0, sticky="e", pady=(4, 0))
        self.revise_btn = ttk.Button(cbtn, text="Исправить возвращённую", command=self.open_revise_dialog)
        self.revise_btn.pack(side="left")

    def _build_a4(self) -> None:
        self.tab_a4.columnconfigure(0, weight=1)
        self.tab_a4.rowconfigure(1, weight=1)

        form = ttk.LabelFrame(self.tab_a4, text="Запрос отмены чека (возврат списания)", padding=8)
        form.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.refund_spend_var = tk.StringVar(value="")
        self.refund_date_var = tk.StringVar(value="2027-03-08")
        self.refund_reason_var = tk.StringVar(value="Возврат товара по чеку")

        ttk.Label(form, text="Код списания:").grid(row=0, column=0, padx=(0, 4))
        self.refund_spend_entry = ttk.Entry(form, textvariable=self.refund_spend_var, width=14)
        self.refund_spend_entry.grid(row=0, column=1, padx=(0, 10))
        ttk.Label(form, text="Дата отмены:").grid(row=0, column=2, padx=(0, 4))
        self.refund_date_entry = ttk.Entry(form, textvariable=self.refund_date_var, width=12)
        self.refund_date_entry.grid(row=0, column=3, padx=(0, 10))
        ttk.Label(form, text="Причина:").grid(row=0, column=4, padx=(0, 4))
        self.refund_reason_entry = ttk.Entry(form, textvariable=self.refund_reason_var, width=26)
        self.refund_reason_entry.grid(row=0, column=5, padx=(0, 10))
        self.refund_req_btn = ttk.Button(form, text="Запросить возврат", command=self.submit_refund_case)
        self.refund_req_btn.grid(row=0, column=6)

        ref_box = ttk.LabelFrame(
            self.tab_a4,
            text="Возвраты по счёту (для покупателя отражается только доступное к трате восстановление)",
            padding=6,
        )
        ref_box.grid(row=1, column=0, sticky="nsew")
        ref_box.columnconfigure(0, weight=1)
        ref_box.rowconfigure(0, weight=1)
        self.a4_refunds_table = PagedTable(
            ref_box,
            [
                ("spend_code", "Списание", 110),
                ("refund_date", "Дата возврата", 110),
                ("available_text", "Доступно к списанию", 150),
                ("reason", "Основание", 280),
            ],
            page_size=20,
            height=10,
        )
        self.a4_refunds_table.grid(row=0, column=0, sticky="nsew")

    def _show_error(self, msg: str) -> None:
        self.status_bar.set_message(f"Ошибка: {msg}")
        if self.show_dialogs:
            messagebox.showerror("Ошибка", msg, parent=self.root)

    def refresh_state(self, silent: bool = False) -> None:
        member = self.active_member.get().strip() or "M1"
        date_val = self.as_of_date.get().strip()
        try:
            st = self.api.get_state(member=member, as_of_date=date_val)
        except ApiError as exc:
            if not silent:
                self._show_error(exc.message)
            else:
                self.status_bar.set_message(f"Офлайн: {exc.message}")
            return

        self.state = st
        self.status_bar.update_from_state(st, "A (Покупатель)")
        self.status_bar.set_message("Данные обновлены")

        members = [m["code"] for m in st.get("members", [])]
        if members:
            self.member_combo.configure(values=members)
            if member not in members:
                self.active_member.set(members[0])
                member = members[0]

        if not date_val:
            self.as_of_date.set(st.get("current_date", "2027-03-01"))
        if self.spend_date_var.get() == "2027-03-01" and st.get("current_date"):
            self.spend_date_var.set(st["current_date"])
        if st.get("current_date"):
            self.refund_date_var.set(st["current_date"])

        replay = st.get("replay", {})
        totals = replay.get("totals", {})
        for k in self.summary_vars:
            self.summary_vars[k].set(str(totals.get(k, 0)))

        lot_rows = []
        for l in replay.get("lots", []):
            row = dict(l)
            row["expires_date"] = row.get("expires_date") or "без срока"
            lot_rows.append(row)
        self.a1_lots_table.set_rows(lot_rows)

        receipts_by_no = {l["receipt_no"]: l for l in st.get("lots", []) if l.get("member_code") == member}
        rec_rows = []
        for r in st.get("receipts", []):
            if r.get("member_code") != member:
                continue
            lot = receipts_by_no.get(r["receipt_no"], {})
            rec_rows.append({
                "receipt_no": r["receipt_no"],
                "purchase_date": r["purchase_date"],
                "rub_amount": r["rub_amount"],
                "points_awarded": r["points_awarded"],
                "expires_date": lot.get("expires_date") or "без срока",
                "available_points": lot.get("available_points", 0),
                "dispute_status": lot.get("dispute_status", "none"),
            })
        self.a2_receipts_table.set_rows(rec_rows)

        sp_rows = [s for s in st.get("spends", []) if s.get("member_code") == member]
        self.a2_spends_table.set_rows(sp_rows)

        case_rows = [c for c in st.get("cases", []) if c.get("member_code") == member]
        self.cases_table.set_rows(case_rows)

        ref_rows = []
        for rf in st.get("refunds", []):
            if rf.get("member_code") != member:
                continue
            avail_pts = int(rf.get("available_restored", 0))
            ref_rows.append({
                "spend_code": rf["spend_code"],
                "refund_date": rf["refund_date"],
                "available_restored": avail_pts,
                "available_text": f"+{avail_pts} б. (доступно)",
                "reason": rf.get("reason", ""),
            })
        self.a4_refunds_table.set_rows(ref_rows)

    def preview_earn(self) -> None:
        try:
            rub = int(self.calc_rub_var.get().strip())
        except ValueError:
            self.calc_result_var.set("Отказ: сумма должна быть целым числом")
            self._show_error("Отказ: сумма должна быть целым числом")
            return
        try:
            res = self.api.preview("preview_earn", rub_amount=rub)
            p = res["preview"]
            self.calc_result_var.set(
                f"Правило {p['rule_version']}: сотен {p['hundreds']}, начисляется {p['points']} б."
            )
            self.status_bar.set_message(f"Расчёт чека на {rub} руб.: +{p['points']} б.")
        except ApiError as exc:
            self.calc_result_var.set(exc.message)
            self._show_error(exc.message)

    def preview_spend(self) -> None:
        member = self.active_member.get().strip() or "M1"
        try:
            pts = int(self.spend_points_var.get().strip())
        except ValueError:
            self._show_error("Количество баллов должно быть целым числом")
            return
        op_date = self.spend_date_var.get().strip()
        try:
            res = self.api.preview("preview_spend", member=member, as_of_date=op_date, points=pts)
            self.forecast_date_var.set(res.get("forecast_date", op_date))
            plan = res.get("plan", [])
            rows = []
            for it in plan:
                rows.append({
                    "receipt_no": it.get("receipt_no", ""),
                    "expires_date": it.get("expires_date") or "без срока",
                    "take": it.get("take", 0),
                    "remaining_after": it.get("remaining_after", 0),
                })
            self.fifo_table.set_rows(rows)
            self.fifo_label_var.set(
                f"План FIFO от {self.forecast_date_var.get()}: к списанию {pts} б. (доступно {res.get('total_available', 0)} б.)"
            )
            self.status_bar.set_message("План FIFO рассчитан")
        except ApiError as exc:
            self._show_error(exc.message)

    def submit_spend_case(self) -> None:
        member = self.active_member.get().strip() or "M1"
        try:
            pts = int(self.spend_points_var.get().strip())
        except ValueError:
            self._show_error("Количество баллов должно быть целым числом")
            return
        payload = {
            "member": member,
            "operation": "spend",
            "op_date": self.spend_date_var.get().strip(),
            "points": pts,
            "receipt_no": self.spend_receipt_var.get().strip(),
        }
        if self.forecast_date_var.get().strip():
            payload["forecast_date"] = self.forecast_date_var.get().strip()
        try:
            res = self.api.command("create_case", **payload)
            self.status_bar.set_message(f"Заявка #{res['caseId']} отправлена")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def _reload_drafts_table(self) -> None:
        self.drafts_table.set_rows(self.draft_store.load())

    def save_draft(self) -> None:
        try:
            pts = int(self.spend_points_var.get().strip())
        except ValueError:
            self._show_error("Количество баллов должно быть целым числом")
            return
        self.draft_store.add({
            "member": self.active_member.get().strip() or "M1",
            "operation": "spend",
            "op_date": self.spend_date_var.get().strip(),
            "points": pts,
            "receipt_no": self.spend_receipt_var.get().strip(),
            "forecast_date": self.forecast_date_var.get().strip(),
        })
        self._reload_drafts_table()
        self.status_bar.set_message("Черновик сохранён локально")

    def send_selected_draft(self) -> None:
        row = self.drafts_table.selected_row()
        if not row:
            self._show_error("Выберите черновик в таблице")
            return
        payload = {
            "member": row["member"],
            "operation": row.get("operation", "spend"),
            "op_date": row["op_date"],
            "points": int(row["points"]),
            "receipt_no": row.get("receipt_no", ""),
        }
        if row.get("forecast_date"):
            payload["forecast_date"] = row["forecast_date"]
        try:
            res = self.api.command("create_case", **payload)
            self.draft_store.remove(row["draftId"])
            self._reload_drafts_table()
            self.status_bar.set_message(f"Черновик отправлен как заявка #{res['caseId']}")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def delete_selected_draft(self) -> None:
        row = self.drafts_table.selected_row()
        if not row:
            return
        self.draft_store.remove(row["draftId"])
        self._reload_drafts_table()
        self.status_bar.set_message("Черновик удалён")

    def open_revise_dialog(self) -> None:
        row = self.cases_table.selected_row()
        if not row:
            self._show_error("Выберите заявку для исправления")
            return
        if row.get("state") != "needs_revision":
            self._show_error("Исправлять можно только заявку в статусе needs_revision")
            return

        def _submit(vals: dict) -> bool:
            try:
                pts = int(vals["points"].strip())
            except ValueError:
                self._show_error("Баллы должны быть целым числом")
                return False
            try:
                res = self.api.command(
                    "revise_case",
                    caseId=row["id"],
                    expectedVersion=int(row["version"]),
                    op_date=vals["op_date"].strip(),
                    points=pts,
                    receipt_no=vals["receipt_no"].strip(),
                )
                self.status_bar.set_message(f"Заявка #{row['id']} исправлена (вер. {res['version']})")
                self.refresh_state(silent=True)
                return True
            except ApiError as exc:
                self._show_error(exc.message)
                return False

        EditModal(
            self.root,
            f"Исправление заявки #{row['id']}",
            [
                ("op_date", "Дата операции:", row.get("op_date", "")),
                ("points", "Баллы:", str(row.get("points", 0))),
                ("receipt_no", "Основание / чек:", row.get("receipt_no", "")),
            ],
            on_submit=_submit,
        )

    def submit_refund_case(self) -> None:
        member = self.active_member.get().strip() or "M1"
        spend_code = self.refund_spend_var.get().strip()
        if not spend_code:
            self._show_error("Укажите код списания для отмены")
            return
        try:
            res = self.api.command(
                "create_case",
                member=member,
                operation="refund",
                op_date=self.refund_date_var.get().strip(),
                target_spend_code=spend_code,
                receipt_no=self.refund_reason_var.get().strip(),
            )
            self.status_bar.set_message(f"Заявка на отмену #{res['caseId']} отправлена")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8150")
    parser.add_argument("--member", default="M1")
    parser.add_argument("--drafts", default="")
    args = parser.parse_args()

    root = tk.Tk()
    api = ApiClient(base_url=args.url, profile="A")
    store = DraftStore(path=args.drafts or None)
    AppA(root, api=api, draft_store=store, initial_member=args.member)
    root.mainloop()


if __name__ == "__main__":
    main()
