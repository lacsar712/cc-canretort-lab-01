# -*- coding: utf-8 -*-
"""CAN-金枪-02 · CR-F01 失败测丙（红测，须先失败）。

争用失败测：同一装罐批被两名操作员在同一时间窗同时开排气封口。
旧代码无闸无锁 -> 两路都 INSERT 成功（双成），vent_seal 落双行。

修复后（方案甲：齐套闸 + 杀菌釜切流锁指纹账册 flow_switch_ledger）：
  - 齐套批争同锁：恰好 1 路成功，另 1 路落 CR_VENT_RACE_LOCK（同窗只得一条拒因）；
  - vent_seal 该批恰 1 行，flow_switch_ledger 锁键唯一、指纹恰 1 条；
  - 草稿批并发：两路都被齐套闸挡在 CR_VENT_CAN_DRAFT，台账 0 行、草稿章时间戳不变。

运行：
  python3 tests/test_cr_f01_c.py
  /tmp/crvenv/bin/pytest tests/test_cr_f01_c.py -v
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

BATCH_DRAFT = "CAN-金枪-02"
BATCH_LOCK = "RACE-CR-VENT-01"
DRAFT_CODE = "CR_VENT_CAN_DRAFT"
LOCK_CODE = "CR_VENT_RACE_LOCK"


def fresh_world(prefix: str = "crf01c_") -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    os.environ["CANRETORT_DATA"] = str(tmp)
    import db

    db.DATA = tmp
    db.DB_PATH = tmp / "canretort.sqlite3"
    db.ensure_db()
    from seed import seed_data

    seed_data()
    return tmp


def make_can(batch_no: str, status: str, qty: int = 2000) -> None:
    from services import can_svc

    can_svc.create_item(
        {
            "batch_no": batch_no,
            "sku": "争用夹具·金枪罐头",
            "qty": qty,
            "status": status,
            "note": "CR-F01-C 并发争用夹具",
        },
        "ccop-fixture",
    )


def race_open(batch_no: str, seat_a: dict, seat_b: dict, vent_prefix: str):
    """两路线程用 Barrier 同窗齐发，返回 (results, threads)。"""
    from services import vent_svc

    barrier = threading.Barrier(2)
    results: list[tuple[str, object, object]] = []
    results_lock = threading.Lock()

    def worker(seat: str, vent_no: str) -> None:
        barrier.wait(timeout=10)
        try:
            item = vent_svc.create_item(
                {
                    "vent_no": vent_no,
                    "batch_no": batch_no,
                    "seal_bar": 1.6,
                    "status": "试排",
                    "note": f"race_cr_vent_01 {seat}",
                },
                seat,
            )
            outcome = ("ok", item, None)
        except Exception as exc:  # noqa: BLE001
            outcome = ("blocked", None, exc)
        with results_lock:
            results.append(outcome)

    t1 = threading.Thread(target=worker, args=("操作员甲", f"{vent_prefix}-A"), name="seat-A")
    t2 = threading.Thread(target=worker, args=("操作员乙", f"{vent_prefix}-B"), name="seat-B")
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)
    assert not t1.is_alive() and not t2.is_alive(), "并发工作线程超时未结束"
    return results


def db_counts(batch_no: str) -> dict:
    import db

    with db.connect() as conn:
        vent_n = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=?", (batch_no,)
        ).fetchone()["c"]
        lock_n = conn.execute(
            "SELECT COUNT(*) c FROM flow_switch_ledger WHERE batch_no=?", (batch_no,)
        ).fetchone()["c"]
        fp_n = conn.execute(
            "SELECT COUNT(DISTINCT fingerprint) c FROM flow_switch_ledger WHERE batch_no=?",
            (batch_no,),
        ).fetchone()["c"]
        can_ts = conn.execute(
            "SELECT updated_at, status FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1",
            (batch_no,),
        ).fetchone()
    return {
        "vent": vent_n,
        "lock": lock_n,
        "fingerprints": fp_n,
        "can_status": can_ts["status"] if can_ts else None,
        "can_updated_at": can_ts["updated_at"] if can_ts else None,
    }


def test_race_same_kit_batch_exactly_one_success_one_lock_reject() -> None:
    fresh_world()
    make_can(BATCH_LOCK, "齐套")

    results = race_open(BATCH_LOCK, {}, {}, "VT-RACE01")

    oks = [r for r in results if r[0] == "ok"]
    blocked = [r for r in results if r[0] == "blocked"]

    assert len(results) == 2, f"必须回收两路结果，实际 {results}"
    assert len(oks) == 1, (
        f"争用双成未根治：成功路数={len(oks)}（旧代码为 2 路双成）；"
        f"结果={[(r[0], getattr(r[2], 'code', None), str(r[2])) for r in results]}"
    )
    assert len(blocked) == 1, f"必须恰有一路被拦，实际 blocked={len(blocked)}"
    loser = blocked[0][2]
    assert getattr(loser, "code", None) == LOCK_CODE, (
        f"争用败路必须落 {LOCK_CODE}（同窗只得一条拒因），"
        f"实际 code={getattr(loser, 'code', None)!r} msg={loser}"
    )

    counts = db_counts(BATCH_LOCK)
    assert counts["vent"] == 1, f"同一批排气台账只能有 1 行，实际 {counts['vent']}"
    assert counts["lock"] == 1, f"切流账册只能有 1 条锁指纹，实际 {counts['lock']}"
    assert counts["fingerprints"] == 1

    winner = oks[0][1]
    assert winner["batch_no"] == BATCH_LOCK
    import db

    with db.connect() as conn:
        lock_rows = conn.execute(
            "SELECT lock_key, fingerprint, actor, status FROM flow_switch_ledger WHERE batch_no=?",
            (BATCH_LOCK,),
        ).fetchall()
    assert len(lock_rows) == 1
    assert lock_rows[0]["lock_key"] == f"vent:{BATCH_LOCK}"
    assert len(lock_rows[0]["fingerprint"]) >= 16
    assert lock_rows[0]["status"] == "已切流"
    assert lock_rows[0]["actor"] in ("操作员甲", "操作员乙")


def test_race_draft_batch_both_blocked_at_kit_gate_zero_rows() -> None:
    fresh_world()
    make_can(BATCH_DRAFT, "草稿")
    import db

    with db.connect() as conn:
        before_ts = conn.execute(
            "SELECT updated_at FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1",
            (BATCH_DRAFT,),
        ).fetchone()["updated_at"]

    results = race_open(BATCH_DRAFT, {}, {}, "VT-CRF01C-D")

    assert len(results) == 2
    assert all(r[0] == "blocked" for r in results), f"草稿批并发不得有任何一路成功：{results}"
    codes = {getattr(r[2], "code", None) for r in results}
    assert codes == {DRAFT_CODE}, f"两路拒因必须同为 {DRAFT_CODE}，实际 {codes}"

    counts = db_counts(BATCH_DRAFT)
    assert counts["vent"] == 0 and counts["lock"] == 0
    assert counts["can_status"] == "草稿"
    assert counts["can_updated_at"] == before_ts, "并发排气不得回刷装罐草稿时间戳"


def test_sequential_reopen_after_switch_is_lock_rejected() -> None:
    """串行再开同一齐套批：首开成功并切流，第二次被同锁拦（防重复排气行）。"""
    fresh_world()
    make_can(BATCH_LOCK, "齐套")
    from services import vent_svc

    first = vent_svc.create_item(
        {"vent_no": "VT-SEQ-1", "batch_no": BATCH_LOCK, "seal_bar": 1.5, "status": "试排"},
        "操作员甲",
    )
    assert first["vent_no"] == "VT-SEQ-1"
    try:
        vent_svc.create_item(
            {"vent_no": "VT-SEQ-2", "batch_no": BATCH_LOCK, "seal_bar": 1.5, "status": "试排"},
            "操作员乙",
        )
        rejected = None
    except Exception as exc:  # noqa: BLE001
        rejected = exc
    assert rejected is not None and getattr(rejected, "code", None) == LOCK_CODE
    assert db_counts(BATCH_LOCK)["vent"] == 1


def _run_all() -> int:
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS  {name}")
            except Exception:  # noqa: BLE001
                fails += 1
                print(f"FAIL  {name}")
                traceback.print_exc()
    print(f"\n test_cr_f01_c: {fails} 个失败" if fails else "\n test_cr_f01_c: 全部通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(_run_all())
