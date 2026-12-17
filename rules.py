import csv
from datetime import date, timedelta
import io


def calc_points(rub, rule_version=2):
    if isinstance(rub, bool) or not isinstance(rub, int):
        raise ValueError("Сумма должна быть целым числом")
    if rub < 0:
        raise ValueError("Отказ: сумма меньше нуля")
    if rule_version not in (1, 2):
        raise ValueError("Неизвестная версия правила")
    hundreds = rub // 100
    if rule_version == 2 and (rub % 100) >= 50:
        hundreds += 1
    return {
        "rub": rub,
        "hundreds": hundreds,
        "points": hundreds * 3,
        "rule_version": rule_version,
    }


def validate_iso_date(text):
    if not isinstance(text, str):
        raise ValueError("Дата должна быть строкой ГГГГ-ММ-ДД")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("Неверный формат даты, ожидается ГГГГ-ММ-ДД") from exc


def compute_expires_date(earned_date_str, rule_version=2):
    dt = validate_iso_date(earned_date_str)
    if rule_version == 1:
        return None
    return (dt + timedelta(days=7)).isoformat()


def is_lot_expired(expires_date_str, as_of_date_str):
    if not expires_date_str:
        return False
    validate_iso_date(expires_date_str)
    validate_iso_date(as_of_date_str)
    return as_of_date_str >= expires_date_str


def plan_fifo(lots, amount, as_of_date=None):
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValueError("Сумма списания должна быть положительным целым числом")
    active = []
    for lot in lots:
        avail = int(lot.get("available_points", 0))
        if avail <= 0:
            continue
        if as_of_date and is_lot_expired(lot.get("expires_date"), as_of_date):
            continue
        active.append(dict(lot))
    ordered = sorted(active, key=lambda x: (x["earned_date"], int(x["id"])))
    total_avail = sum(int(x["available_points"]) for x in ordered)
    if amount > total_avail:
        raise ValueError(f"Недостаточно баллов: доступно {total_avail}, запрошено {amount}")
    remaining = amount
    plan = []
    for item in ordered:
        if remaining == 0:
            break
        take = min(int(item["available_points"]), remaining)
        if take > 0:
            plan.append({
                "lot_id": int(item["id"]),
                "receipt_no": item.get("receipt_no", ""),
                "earned_date": item["earned_date"],
                "expires_date": item.get("expires_date"),
                "take": take,
                "remaining_after": int(item["available_points"]) - take,
            })
            remaining -= take
    return plan


def calc_refund_allocations(allocations_with_lots, refund_date):
    validate_iso_date(refund_date)
    items = []
    total_available = 0
    total_expired = 0
    for row in allocations_with_lots:
        pts = int(row["points_used"])
        exp_date = row.get("expires_date")
        expired = is_lot_expired(exp_date, refund_date)
        to_avail = 0 if expired else pts
        to_exp = pts if expired else 0
        total_available += to_avail
        total_expired += to_exp
        items.append({
            "lot_id": int(row["lot_id"]),
            "receipt_no": row.get("receipt_no", ""),
            "expires_date": exp_date,
            "points_restored": pts,
            "to_available": to_avail,
            "to_expired": to_exp,
            "is_expired": expired,
        })
    return {
        "available_restored": total_available,
        "expired_restored": total_expired,
        "items": items,
    }


def replay_member_on_date(lots, spends, allocations, refunds, as_of_date):
    validate_iso_date(as_of_date)
    lot_map = {}
    for l in lots:
        if l["earned_date"] <= as_of_date:
            lot_map[int(l["id"])] = {
                "lot_id": int(l["id"]),
                "receipt_no": l.get("receipt_no", ""),
                "earned_date": l["earned_date"],
                "expires_date": l.get("expires_date"),
                "rule_version": int(l.get("rule_version", 2)),
                "accrued": int(l["initial_points"]),
                "available": int(l["initial_points"]),
                "used": 0,
                "expired": 0,
                "expired_applied": False,
            }

    alloc_by_spend = {}
    for a in allocations:
        alloc_by_spend.setdefault(int(a["spend_id"]), []).append(a)

    refund_by_spend = {}
    for r in refunds:
        refund_by_spend[int(r["spend_id"])] = r

    timeline = []
    for l in lot_map.values():
        if l["expires_date"] and l["expires_date"] <= as_of_date:
            timeline.append((l["expires_date"], 0, l["lot_id"], "expire", l))

    for s in spends:
        if s["spend_date"] <= as_of_date:
            timeline.append((s["spend_date"], 1, int(s["id"]), "spend", s))
            r = refund_by_spend.get(int(s["id"]))
            if r and r["refund_date"] <= as_of_date:
                timeline.append((r["refund_date"], 2, int(r["id"]), "refund", (s, r)))

    timeline.sort(key=lambda item: (item[0], item[1], item[2]))

    for ev_date, _, _, kind, obj in timeline:
        if kind == "expire":
            if not obj["expired_applied"] and obj["available"] > 0:
                obj["expired"] += obj["available"]
                obj["available"] = 0
                obj["expired_applied"] = True
        elif kind == "spend":
            for a in alloc_by_spend.get(int(obj["id"]), []):
                lot_state = lot_map.get(int(a["lot_id"]))
                if lot_state:
                    pts = int(a["points_used"])
                    lot_state["available"] -= pts
                    lot_state["used"] += pts
        elif kind == "refund":
            s, _ = obj
            for a in alloc_by_spend.get(int(s["id"]), []):
                lot_state = lot_map.get(int(a["lot_id"]))
                if lot_state:
                    pts = int(a["points_used"])
                    lot_state["used"] -= pts
                    if is_lot_expired(lot_state["expires_date"], ev_date):
                        lot_state["expired"] += pts
                    else:
                        lot_state["available"] += pts

    lot_rows = sorted(lot_map.values(), key=lambda x: (x["earned_date"], x["lot_id"]))
    totals = {
        "as_of_date": as_of_date,
        "accrued": sum(x["accrued"] for x in lot_rows),
        "used": sum(x["used"] for x in lot_rows),
        "expired": sum(x["expired"] for x in lot_rows),
        "available": sum(x["available"] for x in lot_rows),
    }
    return {"totals": totals, "lots": lot_rows}


def parse_receipts_csv(text):
    if not isinstance(text, str):
        raise ValueError("Ожидается текстовое содержимое CSV")
    clean = text.lstrip("\ufeff")
    lines = clean.splitlines()
    if not lines:
        raise ValueError("Строка 1: пустой CSV-файл")
    rows = list(csv.reader(io.StringIO(clean), delimiter=";"))
    if not rows:
        raise ValueError("Строка 1: отсутствует заголовок")
    header = [c.strip() for c in rows[0]]
    if header != ["receipt", "member", "date", "rub"]:
        raise ValueError("Строка 1: ожидается заголовок receipt;member;date;rub")
    parsed = []
    seen_receipts = set()
    for idx, row in enumerate(rows[1:], start=2):
        if len(row) != 4:
            raise ValueError(f"Строка {idx}: должно быть 4 колонки")
        receipt_no = row[0].strip()
        member_code = row[1].strip()
        date_str = row[2].strip()
        rub_str = row[3].strip()
        if not receipt_no:
            raise ValueError(f"Строка {idx}, поле receipt: пустой номер чека")
        if receipt_no in seen_receipts:
            raise ValueError(f"Строка {idx}, поле receipt: повтор чека {receipt_no} внутри файла")
        seen_receipts.add(receipt_no)
        if not member_code:
            raise ValueError(f"Строка {idx}, поле member: пустой код участника")
        try:
            validate_iso_date(date_str)
        except ValueError as exc:
            raise ValueError(f"Строка {idx}, поле date: {exc}") from exc
        try:
            rub = int(rub_str)
        except ValueError as exc:
            raise ValueError(f"Строка {idx}, поле rub: ожидается целое число") from exc
        if rub < 0:
            raise ValueError(f"Строка {idx}, поле rub: сумма меньше нуля")
        parsed.append({
            "line_no": idx,
            "receipt_no": receipt_no,
            "member": member_code,
            "op_date": date_str,
            "rub_amount": rub,
        })
    return parsed
