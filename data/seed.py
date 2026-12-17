import argparse
import datetime as dt
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from server import BonusService


def build_v1_snapshot(db_path: str) -> BonusService:
    if os.path.exists(db_path):
        os.remove(db_path)
    svc = BonusService(db_path, mode="v1", seed_default=True)
    svc.execute_command("S", {"commandId": "v1-m2", "action": "create_member", "code": "M2", "joined_date": "2027-02-10"})
    svc.execute_command(
        "B",
        {"commandId": "v1-r1", "action": "earn", "member": "M1", "receipt_no": "V1-R1", "op_date": "2027-03-01", "rub_amount": 250},
    )
    svc.execute_command(
        "B",
        {"commandId": "v1-r2", "action": "earn", "member": "M1", "receipt_no": "V1-R2", "op_date": "2027-03-01", "rub_amount": 149},
    )
    svc.execute_command(
        "B",
        {"commandId": "v1-s1", "action": "spend", "member": "M1", "spend_code": "V1-S1", "op_date": "2027-03-01", "points": 3},
    )
    svc.execute_command(
        "A",
        {
            "commandId": "v1-c1",
            "action": "create_case",
            "member": "M1",
            "operation": "spend",
            "op_date": "2027-03-01",
            "points": 3,
            "receipt_no": "V1-CASE",
        },
    )
    return svc


def generate_mass_db(db_path: str, seed: int = 19, target_events: int = 110) -> BonusService:
    if os.path.exists(db_path):
        os.remove(db_path)
    rng = random.Random(seed)
    svc = BonusService(db_path, mode="v2", seed_default=True)
    cmd_idx = 0

    def next_cid(prefix: str) -> str:
        nonlocal cmd_idx
        cmd_idx += 1
        return f"seed-{prefix}-{cmd_idx}"

    members = ["M1", "M2", "M3", "M4", "M5"]
    for code in members[1:]:
        svc.execute_command(
            "S",
            {"commandId": next_cid("mem"), "action": "create_member", "code": code, "joined_date": "2027-02-01"},
        )

    base_day = dt.date(2027, 3, 1)
    receipt_num = 1
    spend_num = 1

    for day_offset in range(0, 28):
        day_str = (base_day + dt.timedelta(days=day_offset)).isoformat()
        if day_offset > 0:
            svc.execute_command(
                "S",
                {"commandId": next_cid("day"), "action": "set_date", "date": day_str, "stamp": day_offset},
            )
        for code in members:
            rub = rng.choice([150, 250, 349, 450, 520])
            svc.execute_command(
                "B",
                {
                    "commandId": next_cid("earn"),
                    "action": "earn",
                    "member": code,
                    "receipt_no": f"R-{receipt_num:03d}",
                    "op_date": day_str,
                    "rub_amount": rub,
                },
            )
            receipt_num += 1

        if day_offset % 2 == 1:
            target = members[day_offset % len(members)]
            st = svc.get_state("B", {"member": [target], "date": [day_str]})
            avail = st["replay"]["totals"]["available"]
            if avail >= 3:
                pts = min(avail, rng.choice([3, 6]))
                spend_code = f"SP-{spend_num:03d}"
                spend_num += 1
                svc.execute_command(
                    "B",
                    {
                        "commandId": next_cid("sp"),
                        "action": "spend",
                        "member": target,
                        "spend_code": spend_code,
                        "op_date": day_str,
                        "points": pts,
                    },
                )
                if day_offset % 6 == 3:
                    svc.execute_command(
                        "S",
                        {
                            "commandId": next_cid("rf"),
                            "action": "refund_spend",
                            "spend_code": spend_code,
                            "refund_date": day_str,
                            "reason": "Тестовая отмена чека",
                        },
                    )
        st_now = svc.get_state("B", {})
        if len(st_now["events"]) >= target_events:
            break
    return svc


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v1-snapshot", default=os.path.join(ROOT, "db", "V1.db"))
    parser.add_argument("--mass-db", default="")
    parser.add_argument("--seed", type=int, default=19)
    parser.add_argument("--events", type=int, default=110)
    args = parser.parse_args()

    if args.v1_snapshot:
        v1 = build_v1_snapshot(args.v1_snapshot)
        st = v1.get_state("B", {"member": ["M1"]})
        print(f"V1 snapshot: {args.v1_snapshot}, events={len(st['events'])}, lots={len(st['lots'])}")
    if args.mass_db:
        v2 = generate_mass_db(args.mass_db, seed=args.seed, target_events=args.events)
        st = v2.get_state("B", {})
        print(f"Mass V2 DB: {args.mass_db}, events={len(st['events'])}, receipts={len(st['receipts'])}")


if __name__ == "__main__":
    main()
