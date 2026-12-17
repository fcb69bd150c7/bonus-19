import argparse
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from client_api import ApiClient, ApiError
from ui_kit import EditModal, PagedTable, StatusBar


class AppB:
    def __init__(
        self,
        root: tk.Tk,
        api: ApiClient | None = None,
        initial_profile: str = "S",
        show_dialogs: bool = True,
    ):
        self.root = root
        self.api = api or ApiClient(profile=initial_profile)
        self.show_dialogs = show_dialogs
        self.state: dict = {}
        self.profile_var = tk.StringVar(value=self.api.profile)
        self.filter_kind_var = tk.StringVar(value="all")
        self.filter_member_var = tk.StringVar(value="all")

        self.root.title("Проект B - Рабочее место кассира и администратора")
        self.root.geometry("1120x740")
        self.root.minsize(960, 640)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        top = ttk.Frame(self.root, padding=(10, 8, 10, 4))
        top.grid(row=0, column=0, sticky="ew")
        ttk.Label(top, text="Активный профиль:").pack(side="left")
        self.profile_combo = ttk.Combobox(top, textvariable=self.profile_var, values=["B", "S"], width=6, state="readonly")
        self.profile_combo.pack(side="left", padx=(6, 16))
        self.profile_combo.bind("<<ComboboxSelected>>", lambda _e: self._switch_profile())

        self.diag_btn = ttk.Button(top, text="Диагностика", command=self.toggle_diagnostics)
        self.diag_btn.pack(side="right")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.grid(row=1, column=0, sticky="nsew", padx=10, pady=4)

        self.tab_b1 = ttk.Frame(self.notebook, padding=10)
        self.tab_b2 = ttk.Frame(self.notebook, padding=10)
        self.tab_b3 = ttk.Frame(self.notebook, padding=10)
        self.tab_b4 = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_b1, text="B1. Журнал событий")
        self.notebook.add(self.tab_b2, text="B2. Партии, заявки и диагностика")
        self.notebook.add(self.tab_b3, text="B3. Операции, CSV и отчёт")
        self.notebook.add(self.tab_b4, text="B4. История объекта и ревизии")

        self.status_bar = StatusBar(self.root, on_refresh=self.refresh_state)
        self.status_bar.grid(row=2, column=0, sticky="ew", padx=10, pady=(2, 8))

        self._build_b1()
        self._build_b2()
        self._build_b3()
        self._build_b4()
        self.refresh_state(silent=True)

    def _switch_profile(self) -> None:
        self.api.profile = self.profile_var.get()
        self.refresh_state()

    def _build_b1(self) -> None:
        self.tab_b1.columnconfigure(0, weight=1)
        self.tab_b1.rowconfigure(1, weight=1)

        flt = ttk.Frame(self.tab_b1)
        flt.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(flt, text="Тип события:").pack(side="left")
        self.kind_combo = ttk.Combobox(
            flt,
            textvariable=self.filter_kind_var,
            values=["all", "earn", "spend", "expire", "refund", "case", "import", "clock", "snapshot", "dispute"],
            width=12,
            state="readonly",
        )
        self.kind_combo.pack(side="left", padx=(6, 14))
        self.kind_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_journal_filter())

        ttk.Label(flt, text="Участник:").pack(side="left")
        self.b1_member_combo = ttk.Combobox(flt, textvariable=self.filter_member_var, values=["all", "M1"], width=10, state="readonly")
        self.b1_member_combo.pack(side="left", padx=(6, 12))
        self.b1_member_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_journal_filter())

        self.b1_events_table = PagedTable(
            self.tab_b1,
            [
                ("id", "ID", 55),
                ("op_date", "Дата", 95),
                ("profile", "Профиль", 65),
                ("kind", "Тип", 75),
                ("object_type", "Объект", 75),
                ("object_id", "ID об.", 65),
                ("member_code", "Участник", 75),
                ("old_state", "Было", 130),
                ("new_state", "Стало", 130),
                ("details", "Детали", 260),
            ],
            page_size=20,
            height=18,
        )
        self.b1_events_table.grid(row=1, column=0, sticky="nsew")

    def _build_b2(self) -> None:
        self.tab_b2.columnconfigure(0, weight=1)
        self.tab_b2.rowconfigure(0, weight=1)
        self.tab_b2.rowconfigure(1, weight=1)

        lots_box = ttk.LabelFrame(self.tab_b2, text="Партии баллов", padding=6)
        lots_box.grid(row=0, column=0, sticky="nsew", pady=(0, 6))
        lots_box.columnconfigure(0, weight=1)
        lots_box.rowconfigure(0, weight=1)
        self.b2_lots_table = PagedTable(
            lots_box,
            [
                ("id", "ID", 50),
                ("member_code", "Участник", 75),
                ("receipt_no", "Чек", 100),
                ("earned_date", "Начислено", 95),
                ("expires_date", "Срок до", 95),
                ("initial_points", "Нач.", 60),
                ("available_points", "Дост.", 60),
                ("expired_points", "Истекло", 65),
                ("dispute_status", "Спор", 80),
            ],
            page_size=20,
            height=7,
        )
        self.b2_lots_table.grid(row=0, column=0, sticky="nsew")

        cases_box = ttk.LabelFrame(self.tab_b2, text="Входящие заявки покупателей", padding=6)
        cases_box.grid(row=1, column=0, sticky="nsew", pady=(0, 6))
        cases_box.columnconfigure(0, weight=1)
        cases_box.rowconfigure(0, weight=1)
        self.b2_cases_table = PagedTable(
            cases_box,
            [
                ("id", "Заявка", 70),
                ("member_code", "Участник", 70),
                ("operation", "Операция", 75),
                ("state", "Статус", 110),
                ("version", "Вер.", 45),
                ("op_date", "Дата", 90),
                ("points", "Баллы", 60),
                ("target_spend_code", "Списание", 85),
                ("public_note", "Комментарий C", 130),
                ("c_internal_note", "Внутр. зам. C", 140),
            ],
            page_size=20,
            height=7,
        )
        self.b2_cases_table.grid(row=0, column=0, sticky="nsew")

        btns = ttk.Frame(cases_box)
        btns.grid(row=1, column=0, sticky="e", pady=(4, 0))
        self.approve_btn = ttk.Button(btns, text="Одобрить", command=self.approve_selected_case)
        self.approve_btn.pack(side="left", padx=(0, 6))
        self.return_btn = ttk.Button(btns, text="Вернуть на правку", command=self.return_selected_case)
        self.return_btn.pack(side="left", padx=(0, 6))
        self.reject_btn = ttk.Button(btns, text="Отклонить", command=self.reject_selected_case)
        self.reject_btn.pack(side="left", padx=(0, 6))
        self.confirm_btn = ttk.Button(btns, text="Подтвердить (провести)", command=self.confirm_selected_case)
        self.confirm_btn.pack(side="left")

        self.diag_frame = ttk.LabelFrame(self.tab_b2, text="Диагностическая панель сервиса", padding=8)
        self.diag_frame.grid(row=2, column=0, sticky="ew")
        self.diag_var = tk.StringVar(value="Нет данных диагностики")
        ttk.Label(self.diag_frame, textvariable=self.diag_var, justify="left").pack(anchor="w")

    def _build_b3(self) -> None:
        self.tab_b3.columnconfigure(0, weight=1)
        self.tab_b3.columnconfigure(1, weight=1)

        earn_box = ttk.LabelFrame(self.tab_b3, text="Начисление по чеку (earn)", padding=8)
        earn_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        self.earn_member_var = tk.StringVar(value="M1")
        self.earn_receipt_var = tk.StringVar(value="R-100")
        self.earn_date_var = tk.StringVar(value="2027-03-01")
        self.earn_rub_var = tk.StringVar(value="250")
        self.earn_preview_var = tk.StringVar(value="Расчёт не выполнялся")

        ttk.Label(earn_box, text="Участник:").grid(row=0, column=0, sticky="w", pady=2)
        ttk.Entry(earn_box, textvariable=self.earn_member_var, width=14).grid(row=0, column=1, sticky="w", pady=2)
        ttk.Label(earn_box, text="Чек:").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Entry(earn_box, textvariable=self.earn_receipt_var, width=14).grid(row=1, column=1, sticky="w", pady=2)
        ttk.Label(earn_box, text="Дата:").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Entry(earn_box, textvariable=self.earn_date_var, width=14).grid(row=2, column=1, sticky="w", pady=2)
        ttk.Label(earn_box, text="Сумма (руб.):").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Entry(earn_box, textvariable=self.earn_rub_var, width=14).grid(row=3, column=1, sticky="w", pady=2)

        ebtns = ttk.Frame(earn_box)
        ebtns.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 4))
        self.b3_preview_earn_btn = ttk.Button(ebtns, text="Предпросмотр", command=self.preview_earn)
        self.b3_preview_earn_btn.pack(side="left", padx=(0, 6))
        self.b3_earn_btn = ttk.Button(ebtns, text="Провести начисление", command=self.do_earn)
        self.b3_earn_btn.pack(side="left")
        ttk.Label(earn_box, textvariable=self.earn_preview_var).grid(row=5, column=0, columnspan=2, sticky="w")

        spend_box = ttk.LabelFrame(self.tab_b3, text="Прямое списание и отмена чека", padding=8)
        spend_box.grid(row=0, column=1, sticky="nsew", pady=(0, 6))
        self.sp_member_var = tk.StringVar(value="M1")
        self.sp_code_var = tk.StringVar(value="S-100")
        self.sp_date_var = tk.StringVar(value="2027-03-04")
        self.sp_pts_var = tk.StringVar(value="6")
        self.rf_code_var = tk.StringVar(value="S-100")
        self.rf_date_var = tk.StringVar(value="2027-03-08")
        self.rf_reason_var = tk.StringVar(value="Отмена чека покупателем")

        ttk.Label(spend_box, text="Участник / Код списания:").grid(row=0, column=0, sticky="w", pady=2)
        r0 = ttk.Frame(spend_box)
        r0.grid(row=0, column=1, sticky="w")
        ttk.Entry(r0, textvariable=self.sp_member_var, width=6).pack(side="left", padx=(0, 4))
        ttk.Entry(r0, textvariable=self.sp_code_var, width=10).pack(side="left")
        ttk.Label(spend_box, text="Дата / Баллы:").grid(row=1, column=0, sticky="w", pady=2)
        r1 = ttk.Frame(spend_box)
        r1.grid(row=1, column=1, sticky="w")
        ttk.Entry(r1, textvariable=self.sp_date_var, width=11).pack(side="left", padx=(0, 4))
        ttk.Entry(r1, textvariable=self.sp_pts_var, width=6).pack(side="left")
        self.b3_spend_btn = ttk.Button(spend_box, text="Списать (FIFO)", command=self.do_spend)
        self.b3_spend_btn.grid(row=2, column=1, sticky="w", pady=(4, 8))

        ttk.Separator(spend_box, orient="horizontal").grid(row=3, column=0, columnspan=2, sticky="ew", pady=4)
        ttk.Label(spend_box, text="Отмена (код / дата):").grid(row=4, column=0, sticky="w", pady=2)
        r4 = ttk.Frame(spend_box)
        r4.grid(row=4, column=1, sticky="w")
        ttk.Entry(r4, textvariable=self.rf_code_var, width=10).pack(side="left", padx=(0, 4))
        ttk.Entry(r4, textvariable=self.rf_date_var, width=11).pack(side="left")
        ttk.Label(spend_box, text="Причина:").grid(row=5, column=0, sticky="w", pady=2)
        ttk.Entry(spend_box, textvariable=self.rf_reason_var, width=22).grid(row=5, column=1, sticky="w", pady=2)
        self.b3_refund_btn = ttk.Button(spend_box, text="Провести отмену (S, V2)", command=self.do_refund)
        self.b3_refund_btn.grid(row=6, column=1, sticky="w", pady=(4, 0))

        admin_box = ttk.LabelFrame(self.tab_b3, text="Участники и модельное время (профиль S)", padding=8)
        admin_box.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        self.new_mem_var = tk.StringVar(value="M2")
        self.new_mem_date_var = tk.StringVar(value="2027-03-01")
        self.set_date_var = tk.StringVar(value="2027-03-01")
        ttk.Label(admin_box, text="Новый участник (код / дата):").grid(row=0, column=0, sticky="w", pady=2)
        rm = ttk.Frame(admin_box)
        rm.grid(row=0, column=1, sticky="w")
        ttk.Entry(rm, textvariable=self.new_mem_var, width=8).pack(side="left", padx=(0, 4))
        ttk.Entry(rm, textvariable=self.new_mem_date_var, width=11).pack(side="left", padx=(0, 6))
        self.create_mem_btn = ttk.Button(rm, text="Создать", command=self.do_create_member)
        self.create_mem_btn.pack(side="left")

        ttk.Label(admin_box, text="Системная дата:").grid(row=1, column=0, sticky="w", pady=4)
        rd = ttk.Frame(admin_box)
        rd.grid(row=1, column=1, sticky="w")
        ttk.Entry(rd, textvariable=self.set_date_var, width=12).pack(side="left", padx=(0, 6))
        self.set_date_btn = ttk.Button(rd, text="Перевести дату", command=self.do_set_date)
        self.set_date_btn.pack(side="left")

        csv_box = ttk.LabelFrame(self.tab_b3, text="Пакетный CSV-импорт и отчёт (профиль S, V2)", padding=8)
        csv_box.grid(row=1, column=1, sticky="nsew", pady=(0, 6))
        csv_box.columnconfigure(1, weight=1)
        self.csv_path_var = tk.StringVar(value=os.path.join(ROOT, "data", "input.csv"))
        self.snapshot_code_var = tk.StringVar(value="")
        self.csv_status_var = tk.StringVar(value="CSV ещё не загружался.")

        ttk.Label(csv_box, text="Файл CSV:").grid(row=0, column=0, sticky="w")
        ttk.Entry(csv_box, textvariable=self.csv_path_var).grid(row=0, column=1, sticky="ew", padx=(4, 4))
        ttk.Button(csv_box, text="Обзор...", command=self.browse_csv).grid(row=0, column=2)

        cbtns = ttk.Frame(csv_box)
        cbtns.grid(row=1, column=0, columnspan=3, sticky="w", pady=6)
        self.csv_preview_btn = ttk.Button(cbtns, text="Проверить CSV", command=self.preview_csv)
        self.csv_preview_btn.pack(side="left", padx=(0, 6))
        self.csv_import_btn = ttk.Button(cbtns, text="Импортировать CSV", command=self.import_csv)
        self.csv_import_btn.pack(side="left")
        ttk.Label(csv_box, textvariable=self.csv_status_var, wraplength=420).grid(row=2, column=0, columnspan=3, sticky="w")

        rbtns = ttk.Frame(csv_box)
        rbtns.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        ttk.Label(rbtns, text="Код снимка:").pack(side="left")
        self.snap_combo = ttk.Combobox(rbtns, textvariable=self.snapshot_code_var, values=[], width=16)
        self.snap_combo.pack(side="left", padx=(6, 8))
        self.export_csv_btn = ttk.Button(rbtns, text="Экспорт report.csv", command=self.export_report)
        self.export_csv_btn.pack(side="left")

    def _build_b4(self) -> None:
        self.tab_b4.columnconfigure(0, weight=1)
        self.tab_b4.rowconfigure(0, weight=1)
        self.b4_revisions_table = PagedTable(
            self.tab_b4,
            [
                ("case_id", "Заявка", 75),
                ("version", "Версия", 60),
                ("profile", "Профиль", 70),
                ("action", "Действие", 110),
                ("payload_json", "Содержимое", 340),
                ("created_at", "Записано", 170),
            ],
            page_size=20,
            height=18,
        )
        self.b4_revisions_table.grid(row=0, column=0, sticky="nsew")

    def toggle_diagnostics(self) -> None:
        self.notebook.select(self.tab_b2)

    def _show_error(self, msg: str) -> None:
        self.status_bar.set_message(f"Ошибка: {msg}")
        if self.show_dialogs:
            messagebox.showerror("Ошибка", msg, parent=self.root)

    def _apply_journal_filter(self) -> None:
        kind = self.filter_kind_var.get()
        member = self.filter_member_var.get()
        rows = []
        for ev in self.state.get("events", []):
            if kind != "all" and ev.get("kind") != kind:
                continue
            if member != "all" and ev.get("member_code") != member:
                continue
            rows.append(ev)
        self.b1_events_table.set_rows(rows)

    def refresh_state(self, silent: bool = False) -> None:
        try:
            st = self.api.get_state()
        except ApiError as exc:
            if not silent:
                self._show_error(exc.message)
            else:
                self.status_bar.set_message(f"Офлайн: {exc.message}")
            return

        self.state = st
        self.status_bar.update_from_state(st, self.api.profile)
        self.status_bar.set_message("Данные обновлены")

        members = [m["code"] for m in st.get("members", [])]
        self.b1_member_combo.configure(values=["all"] + members)

        cur_d = st.get("current_date", "2027-03-01")
        if self.set_date_var.get() == "2027-03-01" and cur_d != "2027-03-01":
            self.set_date_var.set(cur_d)

        self._apply_journal_filter()
        lot_rows = []
        for l in st.get("lots", []):
            r = dict(l)
            r["expires_date"] = r.get("expires_date") or "без срока"
            lot_rows.append(r)
        self.b2_lots_table.set_rows(lot_rows)
        self.b2_cases_table.set_rows(st.get("cases", []))
        self.b4_revisions_table.set_rows(st.get("revisions", []))

        snaps = [s["snapshot_code"] for s in st.get("snapshots", [])]
        self.snap_combo.configure(values=snaps)
        if snaps and not self.snapshot_code_var.get():
            self.snapshot_code_var.set(snaps[0])

        last_cmd = st.get("last_command") or {}
        last_err = st.get("last_error")
        err_text = last_err.get("message", "нет") if isinstance(last_err, dict) else (last_err or "нет")
        self.diag_var.set(
            f"Версия приложения: {st.get('app_version')} | Схема БД: v{st.get('schema_version')} | "
            f"Модельная дата: {cur_d} (stamp={st.get('stamp')})\n"
            f"Участников: {len(members)} | Партий: {len(lot_rows)} | Событий: {len(st.get('events', []))} | "
            f"Заявок: {len(st.get('cases', []))}\n"
            f"Последняя команда: {last_cmd.get('action', '-')} ({last_cmd.get('command_id', '-')}) | "
            f"Последняя ошибка: {err_text}"
        )

    def _run_case_cmd(self, action: str, **extra) -> None:
        row = self.b2_cases_table.selected_row()
        if not row:
            self._show_error("Выберите заявку в таблице")
            return
        try:
            res = self.api.command(
                action,
                caseId=row["id"],
                expectedVersion=int(row["version"]),
                **extra,
            )
            self.status_bar.set_message(f"Заявка #{row['id']}: {res['state']}")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def approve_selected_case(self) -> None:
        self._run_case_cmd("approve_case")

    def confirm_selected_case(self) -> None:
        self._run_case_cmd("confirm_case")

    def return_selected_case(self) -> None:
        row = self.b2_cases_table.selected_row()
        if not row:
            self._show_error("Выберите заявку")
            return

        def _submit(vals: dict) -> bool:
            try:
                res = self.api.command(
                    "return_case",
                    caseId=row["id"],
                    expectedVersion=int(row["version"]),
                    reason=vals["reason"].strip(),
                )
                self.status_bar.set_message(f"Заявка #{row['id']} возвращена ({res['state']})")
                self.refresh_state(silent=True)
                return True
            except ApiError as exc:
                self._show_error(exc.message)
                return False

        EditModal(
            self.root,
            f"Возврат заявки #{row['id']}",
            [("reason", "Причина возврата:", "Уточните дату или сумму")],
            on_submit=_submit,
        )

    def reject_selected_case(self) -> None:
        row = self.b2_cases_table.selected_row()
        if not row:
            self._show_error("Выберите заявку")
            return

        def _submit(vals: dict) -> bool:
            try:
                res = self.api.command(
                    "reject_case",
                    caseId=row["id"],
                    expectedVersion=int(row["version"]),
                    reason=vals["reason"].strip(),
                )
                self.status_bar.set_message(f"Заявка #{row['id']} отклонена ({res['state']})")
                self.refresh_state(silent=True)
                return True
            except ApiError as exc:
                self._show_error(exc.message)
                return False

        EditModal(
            self.root,
            f"Отклонение заявки #{row['id']}",
            [("reason", "Причина отказа:", "Отказ оператора")],
            on_submit=_submit,
        )

    def preview_earn(self) -> None:
        try:
            rub = int(self.earn_rub_var.get().strip())
            res = self.api.preview("preview_earn", rub_amount=rub)
            p = res["preview"]
            self.earn_preview_var.set(f"Правило {p['rule_version']}: начисляется {p['points']} б.")
            self.status_bar.set_message(f"Предпросмотр: +{p['points']} б.")
        except ValueError:
            self._show_error("Сумма чека должна быть целым числом")
        except ApiError as exc:
            self.earn_preview_var.set(exc.message)
            self._show_error(exc.message)

    def do_earn(self) -> None:
        try:
            rub = int(self.earn_rub_var.get().strip())
            res = self.api.command(
                "earn",
                member=self.earn_member_var.get().strip(),
                receipt_no=self.earn_receipt_var.get().strip(),
                op_date=self.earn_date_var.get().strip(),
                rub_amount=rub,
            )
            r_no = self.earn_receipt_var.get().strip()
            self.earn_preview_var.set(f"Начислено {res['points_awarded']} б. (чек {r_no})")
            self.status_bar.set_message(f"Проведено начисление по чеку {r_no}")
            self.refresh_state(silent=True)
        except ValueError:
            self._show_error("Сумма чека должна быть целым числом")
        except ApiError as exc:
            self._show_error(exc.message)

    def do_spend(self) -> None:
        try:
            pts = int(self.sp_pts_var.get().strip())
            res = self.api.command(
                "spend",
                member=self.sp_member_var.get().strip(),
                spend_code=self.sp_code_var.get().strip(),
                op_date=self.sp_date_var.get().strip(),
                points=pts,
            )
            self.status_bar.set_message(f"Списание {res['spend_code']}: -{pts} б.")
            self.refresh_state(silent=True)
        except ValueError:
            self._show_error("Количество баллов должно быть целым числом")
        except ApiError as exc:
            self._show_error(exc.message)

    def do_refund(self) -> None:
        try:
            res = self.api.command(
                "refund_spend",
                spend_code=self.rf_code_var.get().strip(),
                refund_date=self.rf_date_var.get().strip(),
                reason=self.rf_reason_var.get().strip(),
            )
            self.status_bar.set_message(
                f"Возврат {res['spend_code']}: доступно +{res['available_restored']}, истекло {res['expired_restored']}"
            )
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def do_create_member(self) -> None:
        try:
            res = self.api.command(
                "create_member",
                code=self.new_mem_var.get().strip(),
                joined_date=self.new_mem_date_var.get().strip(),
            )
            self.status_bar.set_message(f"Создан участник {res['code']}")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def do_set_date(self) -> None:
        stamp = int((self.state or {}).get("stamp", 1))
        try:
            res = self.api.command("set_date", date=self.set_date_var.get().strip(), stamp=stamp)
            self.status_bar.set_message(f"Системная дата изменена на {res['current_date']}")
            self.refresh_state(silent=True)
        except ApiError as exc:
            self._show_error(exc.message)

    def browse_csv(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if path:
            self.csv_path_var.set(path)

    def _read_csv_text(self) -> tuple[str, str]:
        path = self.csv_path_var.get().strip()
        with open(path, "r", encoding="utf-8") as f:
            return os.path.basename(path), f.read()

    def preview_csv(self) -> None:
        try:
            _, text = self._read_csv_text()
            res = self.api.preview("preview_csv", csv_text=text)
            self.csv_status_var.set(f"Проверка успешна: строк к загрузке {len(res.get('rows', []))}")
            self.status_bar.set_message("Проверка CSV выполнена")
        except OSError as exc:
            self._show_error(f"Не удалось прочитать файл: {exc}")
        except ApiError as exc:
            self.csv_status_var.set(f"Ошибка CSV: {exc.message}")
            self._show_error(exc.message)

    def import_csv(self) -> None:
        try:
            fname, text = self._read_csv_text()
            res = self.api.command("import_csv", file_name=fname, csv_text=text)
            self.csv_status_var.set(f"Импорт {fname} завершён: добавлено чеков {res['accepted']}")
            self.status_bar.set_message(f"Импортировано чеков: {res['accepted']}")
            self.refresh_state(silent=True)
        except OSError as exc:
            self._show_error(f"Не удалось прочитать файл: {exc}")
        except ApiError as exc:
            self.csv_status_var.set(f"Импорт отклонён (откат): {exc.message}")
            self._show_error(exc.message)
            self.refresh_state(silent=True)

    def export_report(self, target_path: str | None = None) -> str | None:
        code = self.snapshot_code_var.get().strip()
        if not code:
            self._show_error("Укажите код снимка отчёта (создаётся в Проекте C)")
            return None
        try:
            csv_text = self.api.get_report(code)
        except ApiError as exc:
            self._show_error(exc.message)
            return None
        if target_path is None:
            if self.show_dialogs:
                target_path = filedialog.asksaveasfilename(
                    initialfile="report.csv",
                    defaultextension=".csv",
                    filetypes=[("CSV files", "*.csv")],
                )
            else:
                target_path = os.path.join(ROOT, "report.csv")
        if not target_path:
            return None
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(csv_text)
        self.csv_status_var.set(f"Отчёт {code} сохранён: {target_path}")
        self.status_bar.set_message(f"Экспорт отчёта {code} выполнен")
        return target_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8150")
    parser.add_argument("--profile", default="B")
    args = parser.parse_args()

    root = tk.Tk()
    api = ApiClient(base_url=args.url, profile=args.profile)
    AppB(root, api=api, initial_profile=args.profile)
    root.mainloop()


if __name__ == "__main__":
    main()
