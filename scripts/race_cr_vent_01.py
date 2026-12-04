#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_cr_vent_01 · CAN-金枪-02 两路并发争同锁复现/验收脚本（收工说明配套）。

场景：两名排气席操作员在同一时间窗对同一装罐批开排气封口。
  阶段一（齐套批 RACE-CR-VENT-01，争切流锁）：
      修复前 -> 两路都 INSERT 成功 = 双成（红，exit 2）；
      修复后 -> 恰 1 成 1 拒(CR_VENT_RACE_LOCK)，台账 1 行、账册 1 指纹（绿，exit 0）。
  阶段二（草稿批 CAN-金枪-02，排气席只挡草稿开排气）：
      修复前 -> 草稿照样冒出排气行、台账计数上移（红）；
      修复后 -> 两路同拒 CR_VENT_CAN_DRAFT，台账 0 行、草稿时间戳不变（绿）。

用法：
  python3 scripts/race_cr_vent_01.py                 # 自动临时库，跑完保留路径打印
  python3 scripts/race_cr_vent_01.py --data-dir /tmp/race-db
  python3 scripts/race_cr_vent_01.py --rounds 5      # 多跑几轮压争用窗口
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

BATCH_LOCK = "RACE-CR-VENT-01"
BATCH_DRAFT = "CAN-金枪-02"
DRAFT_CODE = "CR_VENT_CAN_DRAFT"
LOCK_CODE = "CR_VENT_RACE_LOCK"


def prepare_world(data_dir: Path) -> None:
    os.environ["CANRETORT_DATA"] = str(data_dir)
    import db

    db.DATA = data_dir
    db.DB_PATH = data_dir / "canretort.sqlite3"
    db.ensure_db()
    from seed import seed_data

    seed_data()
    from services import can_svc

    # 种子库可能已含同名夹具则跳过（同一 data-dir 复跑）。
    existing = {r["batch_no"] for r in can_svc.list_items(500)}
    if BATCH_LOCK not in existing:
        can_svc.create_item(
            {"batch_no": BATCH_LOCK, "sku": "争用·金枪罐头", "qty": 2000,
             "status": "齐套", "note": "race_cr_vent_01 齐套争锁批"},
            "race-fixture",
        )
    if BATCH_DRAFT not in existing:
        can_svc.create_item(
            {"batch_no": BATCH_DRAFT, "sku": "金枪罐头·草稿", "qty": 2400,
             "status": "草稿", "note": "race_cr_vent_01 草稿挡闸批"},
            "race-fixture",
        )


def table_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def snapshot_counts(batch_no: str, can_ts_before: str | None = None) -> dict:
    import db

    out: dict = {"vent": None, "lock": None, "fingerprints": None,
                 "can_status": None, "can_updated_at": None, "ledger_table": False}
    with db.connect() as conn:
        out["vent"] = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=?", (batch_no,)
        ).fetchone()["c"]
        can = conn.execute(
            "SELECT status, updated_at FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1",
            (batch_no,),
        ).fetchone()
        if can:
            out["can_status"] = can["status"]
            out["can_updated_at"] = can["updated_at"]
        if table_exists(conn, "flow_switch_ledger"):
            out["ledger_table"] = True
            out["lock"] = conn.execute(
                "SELECT COUNT(*) c FROM flow_switch_ledger WHERE batch_no=?", (batch_no,)
            ).fetchone()["c"]
            out["fingerprints"] = conn.execute(
                "SELECT COUNT(DISTINCT fingerprint) c FROM flow_switch_ledger WHERE batch_no=?",
                (batch_no,),
            ).fetchone()["c"]
    if can_ts_before is not None:
        out["can_ts_unchanged"] = (out["can_updated_at"] == can_ts_before)
    return out


def race_once(batch_no: str, tag: str) -> list[dict]:
    """Barrier 同窗两席齐发，返回两路结果字典。"""
    from services import vent_svc

    barrier = threading.Barrier(2)
    results: list[dict] = []
    gate = threading.Lock()

    def worker(seat: str, vent_no: str) -> None:
        barrier.wait(timeout=15)
        t0 = time.perf_counter()
        try:
            item = vent_svc.create_item(
                {"vent_no": vent_no, "batch_no": batch_no, "seal_bar": 1.6,
                 "status": "试排", "note": f"race_cr_vent_01 {tag} {seat}"},
                seat,
            )
            rec = {"seat": seat, "ok": True, "code": None, "vent_no": item.get("vent_no"),
                   "ms": round((time.perf_counter() - t0) * 1000, 1)}
        except Exception as exc:  # noqa: BLE001
            rec = {"seat": seat, "ok": False, "code": getattr(exc, "code", None),
                   "etype": type(exc).__name__, "msg": str(getattr(exc, "reason", exc)),
                   "ms": round((time.perf_counter() - t0) * 1000, 1)}
        with gate:
            results.append(rec)

    threads = [
        threading.Thread(target=worker, args=("操作员甲", f"VT-RACE-{tag}-A"), name="seat-A"),
        threading.Thread(target=worker, args=("操作员乙", f"VT-RACE-{tag}-B"), name="seat-B"),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    if any(t.is_alive() for t in threads):
        raise RuntimeError("并发线程超时")
    results.sort(key=lambda r: r["seat"])
    return results


def report_phase(title: str, batch_no: str, results: list[dict], expect_code: str,
                 expect_successes: int, can_ts_before: str | None = None) -> tuple[bool, list[str]]:
    lines = [f"\n== {title} ==  批={batch_no}"]
    for r in results:
        if r["ok"]:
            lines.append(f"  [{r['seat']}] 成功 vent_no={r['vent_no']} 耗时={r['ms']}ms")
        else:
            lines.append(f"  [{r['seat']}] 被拦 code={r['code']} type={r.get('etype')} "
                         f"msg={r['msg']} 耗时={r['ms']}ms")
    oks = [r for r in results if r["ok"]]
    blocks = [r for r in results if not r["ok"]]
    codes = {r["code"] for r in blocks}
    checks: list[tuple[str, bool]] = []
    checks.append((f"成功路数恰为 {expect_successes}（实际 {len(oks)}）", len(oks) == expect_successes))
    if expect_successes == 0:
        checks.append((f"两路拒因同为 {expect_code}（实际 {codes}）", codes == {expect_code}))
    else:
        checks.append((f"唯一败路落 {expect_code}（实际 {codes}）",
                       len(blocks) == 1 and blocks[0]["code"] == expect_code))
    counts = snapshot_counts(batch_no, can_ts_before)
    lines.append(f"  台账计数: {counts}")
    checks.append((f"vent_seal 行数恰为 {expect_successes}", counts["vent"] == expect_successes))
    if expect_successes == 1:
        checks.append(("切流账册锁行=1 且指纹唯一", counts["lock"] == 1 and counts["fingerprints"] == 1))
    if batch_no == BATCH_DRAFT and can_ts_before is not None:
        checks.append(("草稿状态不变且 updated_at 不被回刷",
                       counts.get("can_status") == "草稿" and counts.get("can_ts_unchanged") is True))
    ok = all(passed for _, passed in checks)
    for name, passed in checks:
        lines.append(f"  [{'PASS' if passed else 'FAIL'}] {name}")
    return ok, lines


def main() -> int:
    ap = argparse.ArgumentParser(description="race_cr_vent_01 并发争锁复现/验收")
    ap.add_argument("--data-dir", default="", help="持久化数据目录（默认临时目录）")
    ap.add_argument("--rounds", type=int, default=1, help="齐套争锁阶段重复轮数")
    ap.add_argument("--keep", action="store_true", help="保留临时数据目录")
    args = ap.parse_args()

    if args.data_dir:
        data_dir = Path(args.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = None
    else:
        tmp_dir = Path(tempfile.mkdtemp(prefix="race_cr_vent_01_"))
        data_dir = tmp_dir
    print(f"race_cr_vent_01 数据目录: {data_dir}")
    try:
        prepare_world(data_dir)
        # 记录草稿批时间戳用于回刷比对
        before_draft = snapshot_counts(BATCH_DRAFT)["can_updated_at"]

        all_lines: list[str] = []
        overall = True

        # 阶段二先跑草稿（幂等：每轮用新 vent 号，但草稿永远 0 行）
        draft_results = race_once(BATCH_DRAFT, "D")
        draft_ok, lines = report_phase(
            "阶段二 · 草稿批 CAN-金枪-02 并发偷开（排气席只挡草稿）",
            BATCH_DRAFT, draft_results, DRAFT_CODE, expect_successes=0,
            can_ts_before=before_draft,
        )
        all_lines.extend(lines)
        overall = overall and draft_ok

        # 阶段一：齐套争锁，多轮（每轮换批不行——同批第二轮应被串行锁拦，
        # 故每轮用独立批号 RACE-CR-VENT-01-Rn）
        from services import can_svc
        for r in range(1, args.rounds + 1):
            batch = BATCH_LOCK if args.rounds == 1 else f"{BATCH_LOCK}-R{r}"
            if batch != BATCH_LOCK:
                can_svc.create_item(
                    {"batch_no": batch, "sku": "争用·金枪罐头", "qty": 2000,
                     "status": "齐套", "note": f"race round {r}"}, "race-fixture",
                )
            results = race_once(batch, f"R{r}")
            ok, lines = report_phase(
                f"阶段一 · 齐套批 {batch} 两路争切流锁（第 {r}/{args.rounds} 轮）",
                batch, results, LOCK_CODE, expect_successes=1,
            )
            all_lines.extend(lines)
            overall = overall and ok

        print("\n".join(all_lines))
        print("\n" + ("=" * 64))
        if overall:
            print("race_cr_vent_01  verdict: GREEN —— 无双成，一成一拒，锁账册一条指纹，草稿零行不变色。")
            return 0
        print("race_cr_vent_01  verdict: RED —— 复现争用双成/草稿偷开/台账上移（修复前预期）。")
        return 2
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        print("race_cr_vent_01  verdict: ERROR（脚本自身异常，可能是新表尚未建立等环境问题）")
        return 3
    finally:
        if tmp_dir is not None and not args.keep and not args.data_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
