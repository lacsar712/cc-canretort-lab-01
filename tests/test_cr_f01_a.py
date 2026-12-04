# -*- coding: utf-8 -*-
"""CAN-金枪-02 · CR-F01 失败测甲（红测，须先失败）。

切口：装罐未齐套（仍停在「草稿」态）禁开排气封口。
盯三件事：
  1. 草稿装罐试点排气封口，旧代码会真的插入 vent_seal 行（草稿冒出排气行）；
  2. 排气台账计数上移（且不得新增「正式排气」行）；
  3. 拒回刷：装罐主表 can_batch 的草稿状态/updated_at 不得被排气动作改写
     （装罐草稿章不变色），拦阻必须带稳定拦阻码 CR_VENT_CAN_DRAFT。

运行：
  python3 tests/test_cr_f01_a.py            # stdlib 直跑
  /tmp/crvenv/bin/pytest tests/test_cr_f01_a.py -v
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

BATCH_DRAFT = "CAN-金枪-02"
DRAFT_CODE = "CR_VENT_CAN_DRAFT"


def fresh_world(prefix: str = "crf01a_") -> Path:
    """每个用例一个全新临时库，避免与种子库/其它用例串账。"""
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    os.environ["CANRETORT_DATA"] = str(tmp)
    import db

    db.DATA = tmp
    db.DB_PATH = tmp / "canretort.sqlite3"
    db.ensure_db()
    from seed import seed_data

    seed_data()
    return tmp


def make_draft_can(batch_no: str = BATCH_DRAFT, status: str = "草稿") -> dict:
    from services import can_svc

    return can_svc.create_item(
        {
            "batch_no": batch_no,
            "sku": "金枪罐头·夹具",
            "qty": 2400,
            "status": status,
            "note": "CR-F01-A 夹具：停在装罐页的草稿批",
        },
        "ccop-fixture",
    )


def can_row(batch_no: str) -> dict | None:
    import db

    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1",
            (batch_no,),
        ).fetchone()
    return dict(row) if row else None


def vent_counts(batch_no: str | None = None) -> tuple[int, int]:
    """返回 (排气台账总行数, 该批排气行数)。"""
    import db

    with db.connect() as conn:
        total = conn.execute("SELECT COUNT(*) c FROM vent_seal").fetchone()["c"]
        if batch_no is None:
            return total, total
        for_batch = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=?", (batch_no,)
        ).fetchone()["c"]
        formal = conn.execute(
            "SELECT COUNT(*) c FROM vent_seal WHERE batch_no=? AND status='正式排气'",
            (batch_no,),
        ).fetchone()["c"]
    return total, for_batch, formal  # type: ignore[return-value]


def attempt_vent(batch_no: str = BATCH_DRAFT, vent_no: str = "VT-CRF01A-02"):
    """以排气席身份试点开排气封口；返回 (结果, 异常)。"""
    from services import vent_svc

    try:
        item = vent_svc.create_item(
            {
                "vent_no": vent_no,
                "batch_no": batch_no,
                "seal_bar": 1.25,
                "status": "试排",
                "note": "草稿偷开排气·失败测甲夹具",
            },
            "操作员甲",
        )
        return item, None
    except Exception as exc:  # noqa: BLE001 - 红测要按行为分类，不预设异常类型
        return None, exc


def test_draft_can_must_not_spawn_vent_row_or_move_ledger() -> None:
    fresh_world()
    can = make_draft_can()
    assert can["status"] == "草稿"

    total_before, batch_before, formal_before = vent_counts(BATCH_DRAFT)
    can_before = can_row(BATCH_DRAFT)
    assert batch_before == 0 and formal_before == 0

    item, exc = attempt_vent()

    # 核心红/绿分界：旧代码这里会返回 item（草稿冒出排气行）。
    assert exc is not None, (
        "红复现：草稿装罐 CAN-金枪-02 竟开成排气封口并写入 vent_seal，"
        f"返回行={item!r}，台账计数已上移"
    )
    code = getattr(exc, "code", None)
    assert code == DRAFT_CODE, (
        f"拦阻码必须留在闸口异常上且为 {DRAFT_CODE}，实际 code={code!r} type={type(exc).__name__} "
        f"msg={exc}"
    )
    reason = str(getattr(exc, "reason", exc))
    assert ("草稿" in reason or "齐套" in reason), f"拒因须点明未齐套/草稿：{reason}"

    total_after, batch_after, formal_after = vent_counts(BATCH_DRAFT)
    assert total_after == total_before, (
        f"排气台账总数不得上移：before={total_before} after={total_after}"
    )
    assert batch_after == 0, f"草稿批 {BATCH_DRAFT} 不得留下任何排气行，实际 {batch_after} 行"
    assert formal_after == 0, "草稿批不得新增「正式排气」行"

    can_after = can_row(BATCH_DRAFT)
    assert can_after is not None
    assert can_after["status"] == "草稿", "装罐草稿章不得被排气动作改色"
    assert can_after["updated_at"] == can_before["updated_at"], (
        "排气开闸不得拒回刷 can_batch：updated_at 被改写"
    )
    assert can_after["note"] == can_before["note"]


def test_rejected_attempt_leaves_no_lock_fingerprint_for_draft() -> None:
    """草稿在齐套闸之前就被挡，切流账册不得为草稿写指纹。"""
    fresh_world()
    make_draft_can()
    _, exc = attempt_vent(vent_no="VT-CRF01A-NOFP")
    assert exc is not None and getattr(exc, "code", None) == DRAFT_CODE
    import db

    with db.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) c FROM flow_switch_ledger WHERE batch_no=?",
            (BATCH_DRAFT,),
        ).fetchone()["c"]
    assert n == 0, f"草稿被拦时不得写切流锁指纹账册，实际 {n} 行"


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
    print(f"\n test_cr_f01_a: {fails} 个失败" if fails else "\n test_cr_f01_a: 全部通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(_run_all())
