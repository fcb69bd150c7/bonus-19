import tkinter as tk
from tkinter import messagebox, ttk


class PagedTable(ttk.Frame):
    def __init__(
        self,
        parent,
        columns: list[tuple[str, str, int]],
        page_size: int = 20,
        search_enabled: bool = True,
        height: int = 12,
        on_select=None,
    ):
        super().__init__(parent)
        self.columns = columns
        self.page_size = page_size
        self.on_select = on_select
        self.all_rows: list[dict] = []
        self.filtered_rows: list[dict] = []
        self.page = 0
        self.sort_col = ""
        self.sort_desc = False
        self.search_var = tk.StringVar()

        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        if search_enabled:
            top = ttk.Frame(self)
            top.grid(row=0, column=0, sticky="ew", pady=(0, 4))
            top.columnconfigure(1, weight=1)
            ttk.Label(top, text="Поиск:").grid(row=0, column=0, padx=(0, 6))
            self.search_entry = ttk.Entry(top, textvariable=self.search_var)
            self.search_entry.grid(row=0, column=1, sticky="ew", padx=(0, 6))
            ttk.Button(top, text="Сброс", command=self.clear_search).grid(row=0, column=2)
            self.search_var.trace_add("write", lambda *_: self.apply_filter(reset_page=True))
        else:
            self.search_entry = None

        table_wrap = ttk.Frame(self)
        table_wrap.grid(row=1, column=0, sticky="nsew")
        table_wrap.columnconfigure(0, weight=1)
        table_wrap.rowconfigure(0, weight=1)

        col_ids = [c[0] for c in columns]
        self.tree = ttk.Treeview(table_wrap, columns=col_ids, show="headings", height=height, selectmode="browse")
        for col_id, title, width in columns:
            self.tree.heading(col_id, text=title, command=lambda c=col_id: self.toggle_sort(c))
            self.tree.column(col_id, width=width, minwidth=max(50, width // 2), anchor="w")

        vsb = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

        if on_select:
            self.tree.bind("<<TreeviewSelect>>", lambda _e: on_select(self.selected_row()))

        nav = ttk.Frame(self)
        nav.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self.prev_btn = ttk.Button(nav, text="Назад", command=self.prev_page)
        self.prev_btn.pack(side="left")
        self.next_btn = ttk.Button(nav, text="Вперёд", command=self.next_page)
        self.next_btn.pack(side="left", padx=(6, 12))
        self.page_label = ttk.Label(nav, text="Стр. 1 / 1 (0)")
        self.page_label.pack(side="left")

        self._iid_to_row: dict[str, dict] = {}

    def clear_search(self) -> None:
        self.search_var.set("")

    def set_rows(self, rows: list[dict]) -> None:
        self.all_rows = list(rows)
        self.apply_filter(reset_page=False)

    def _sort_key(self, row: dict):
        val = row.get(self.sort_col, "")
        if isinstance(val, (int, float)):
            return (0, float(val), "")
        text = str(val or "")
        if text.lstrip("-").isdigit():
            return (0, float(int(text)), text)
        return (1, 0.0, text.lower())

    def toggle_sort(self, col_id: str) -> None:
        if self.sort_col == col_id:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col = col_id
            self.sort_desc = False
        self.apply_filter(reset_page=False)

    def apply_filter(self, reset_page: bool = False) -> None:
        query = self.search_var.get().strip().lower()
        if query:
            cols = [c[0] for c in self.columns]
            rows = [r for r in self.all_rows if any(query in str(r.get(k, "")).lower() for k in cols)]
        else:
            rows = list(self.all_rows)
        if self.sort_col:
            rows.sort(key=self._sort_key, reverse=self.sort_desc)
        self.filtered_rows = rows
        total_pages = max(1, (len(rows) + self.page_size - 1) // self.page_size)
        if reset_page:
            self.page = 0
        elif self.page >= total_pages:
            self.page = total_pages - 1
        self._render_page()

    def _render_page(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._iid_to_row.clear()

        total = len(self.filtered_rows)
        total_pages = max(1, (total + self.page_size - 1) // self.page_size)
        start = self.page * self.page_size
        end = start + self.page_size
        page_rows = self.filtered_rows[start:end]

        col_ids = [c[0] for c in self.columns]
        for idx, row in enumerate(page_rows):
            iid = f"r_{start + idx}"
            values = [row.get(c, "") for c in col_ids]
            self.tree.insert("", "end", iid=iid, values=values)
            self._iid_to_row[iid] = row

        self.page_label.configure(text=f"Стр. {self.page + 1} / {total_pages} (записей: {total})")
        self.prev_btn.configure(state="normal" if self.page > 0 else "disabled")
        self.next_btn.configure(state="normal" if self.page + 1 < total_pages else "disabled")

    def prev_page(self) -> None:
        if self.page > 0:
            self.page -= 1
            self._render_page()

    def next_page(self) -> None:
        total_pages = max(1, (len(self.filtered_rows) + self.page_size - 1) // self.page_size)
        if self.page + 1 < total_pages:
            self.page += 1
            self._render_page()

    def selected_row(self) -> dict | None:
        sel = self.tree.selection()
        if not sel:
            return None
        return self._iid_to_row.get(sel[0])


class StatusBar(ttk.Frame):
    def __init__(self, parent, on_refresh=None):
        super().__init__(parent)
        self.columnconfigure(1, weight=1)
        self.version_var = tk.StringVar(value="Среда: -")
        self.date_var = tk.StringVar(value="Дата: -")
        self.message_var = tk.StringVar(value="Готово")

        ttk.Label(self, textvariable=self.version_var).grid(row=0, column=0, sticky="w", padx=(0, 12))
        ttk.Label(self, textvariable=self.message_var, anchor="w").grid(row=0, column=1, sticky="ew")
        ttk.Label(self, textvariable=self.date_var, anchor="e").grid(row=0, column=2, sticky="e", padx=(8, 8))
        if on_refresh:
            self.refresh_btn = ttk.Button(self, text="Перечитать", command=on_refresh)
            self.refresh_btn.grid(row=0, column=3, sticky="e")

    def update_from_state(self, state: dict, profile: str) -> None:
        app_ver = state.get("app_version", "?")
        sch_ver = state.get("schema_version", "?")
        self.version_var.set(f"{app_ver} (БД v{sch_ver}) | Профиль: {profile}")
        self.date_var.set(f"Дата: {state.get('current_date', '-')} ({state.get('stamp', '')})")

    def set_message(self, text: str) -> None:
        self.message_var.set(text)


class EditModal(tk.Toplevel):
    def __init__(self, parent, title: str, fields: list[tuple[str, str, str]], on_submit, confirm_dirty: bool = True):
        super().__init__(parent)
        self.title(title)
        self.transient(parent)
        self.grab_set()
        self.resizable(False, False)
        self.on_submit = on_submit
        self.confirm_dirty = confirm_dirty
        self.vars: dict[str, tk.StringVar] = {}
        self._initial: dict[str, str] = {}

        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        for row_idx, (key, label, initial) in enumerate(fields):
            ttk.Label(body, text=label).grid(row=row_idx, column=0, sticky="w", pady=4, padx=(0, 8))
            var = tk.StringVar(value=str(initial))
            self.vars[key] = var
            self._initial[key] = str(initial)
            entry = ttk.Entry(body, textvariable=var, width=32)
            entry.grid(row=row_idx, column=1, sticky="ew", pady=4)
            if row_idx == 0:
                entry.focus_set()

        btns = ttk.Frame(body)
        btns.grid(row=len(fields), column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="Сохранить", command=self._submit).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Отмена", command=self._cancel).pack(side="left")

        self.bind("<Escape>", lambda _e: self._cancel())
        self.protocol("WM_DELETE_WINDOW", self._cancel)

    def is_dirty(self) -> bool:
        return any(self.vars[k].get() != self._initial[k] for k in self.vars)

    def _submit(self) -> None:
        values = {k: v.get() for k, v in self.vars.items()}
        if self.on_submit(values):
            self.destroy()

    def _cancel(self) -> None:
        if self.confirm_dirty and self.is_dirty():
            if not messagebox.askyesno("Закрыть форму", "Есть несохранённые изменения. Закрыть окно?", parent=self):
                return
        self.destroy()
