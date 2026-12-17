import datetime as dt


def filter_lots_before(lots: list[dict], only_available: bool = True) -> list[dict]:
    if not only_available:
        return list(lots)
    return [lot for lot in lots if int(lot.get("available_points", 0)) > 0]


def filter_lots_after(lots: list[dict], as_of_date: str, expiring_within_days: int | None = None) -> list[dict]:
    ref_day = dt.date.fromisoformat(as_of_date)
    result = []
    for lot in lots:
        if int(lot.get("available_points", 0)) <= 0:
            continue
        if expiring_within_days is not None:
            exp_raw = lot.get("expires_date")
            if not exp_raw:
                continue
            delta = (dt.date.fromisoformat(exp_raw) - ref_day).days
            if delta < 0 or delta > expiring_within_days:
                continue
        result.append(lot)
    return result
