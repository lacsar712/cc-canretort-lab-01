# -*- coding: utf-8 -*-
"""CAN-金枪-02 · CR-F01 失败测乙（红测，须先失败）。

盯排气视镜灯把草稿误刷成「可排气绿」。假绿分属三个模块，须分模块救绿：
  - services.can_svc     -> kit_badge()  装罐详情草稿徽章（草稿章不变色）
  - services.vent_svc    -> vent_chip()  排气芯片（拦阻码留在芯片上）
  - services.batch_gate  -> vent_light() 批次闸视镜灯（联读快照 vent_gate）

每个投影对草稿 CAN-金枪-02 必须为红 + CR_VENT_CAN_DRAFT；
对真正齐套批必须为绿 + CR_VENT_OK（防止一刀切全红的假修复）。

运行：
  python3 tests/test_cr_f01_b.py
  /tmp/crvenv/bin/pytest tests/test_cr_f01_b.py -v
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
BATCH_KIT = "CAN-金枪-OK01"
DRAFT_CODE = "CR_VENT_CAN_DRAFT"
OK_CODE = "CR_VENT_OK"


def fresh_world(prefix: str = "crf01b_") -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    os.environ["CANRETORT_DATA"] = str(tmp)
    import db

    db.DATA = tmp
    db.DB_PATH = tmp / "canretort.sqlite3"
    db.ensure_db()
    from seed import seed_data

    seed_data()
    return tmp


def seed_fixtures() -> None:
    from services import can_svc

    can_svc.create_item(
        {
            "batch_no": BATCH_DRAFT,
            "sku": "金枪罐头·夹具",
            "qty": 2400,
            "status": "草稿",
            "note": "CR-F01-B：视镜灯不得为草稿亮绿",
        },
        "ccop-fixture",
    )
    can_svc.create_item(
        {
            "batch_no": BATCH_KIT,
            "sku": "金枪罐头·齐套正控",
            "qty": 1800,
            "status": "齐套",
            "note": "CR-F01-B：齐套正控，灯必须绿",
        },
        "ccop-fixture",
    )


def test_can_svc_draft_badge_keeps_draft_tone() -> None:
    fresh_world()
    seed_fixtures()
    from services import can_svc

    fn = getattr(can_svc, "kit_badge", None)
    assert callable(fn), "can_svc 缺少 kit_badge() 装罐草稿徽章投影（假绿源·装罐模块）"

    badge = fn(BATCH_DRAFT)
    assert badge["found"] is True
    assert badge["status"] == "草稿"
    assert badge["kit_complete"] is False
    assert badge["tone"] == "draft", f"草稿章色调必须是 draft，实际 {badge.get('tone')!r}"
    assert badge["badge_class"] == "badge-draft"
    assert badge["vent_open_allowed"] is False
    assert badge["block_code"] == DRAFT_CODE

    ok = fn(BATCH_KIT)
    assert ok["kit_complete"] is True and ok["tone"] == "ok"
    assert ok["badge_class"] == "badge-kit"
    assert ok["vent_open_allowed"] is True and ok["block_code"] is None

    missing = fn("CAN-不存在-999")
    assert missing["found"] is False and missing["vent_open_allowed"] is False
    assert missing["block_code"] == "CR_CAN_NOT_FOUND"


def test_vent_svc_chip_carries_block_code_and_red_lamp() -> None:
    fresh_world()
    seed_fixtures()
    from services import vent_svc

    fn = getattr(vent_svc, "vent_chip", None)
    assert callable(fn), "vent_svc 缺少 vent_chip() 排气芯片投影（假绿源·排气模块）"

    chip = fn(BATCH_DRAFT)
    assert chip["lamp"] == "red", f"草稿排气视镜灯必须红，实际 {chip.get('lamp')!r}"
    assert chip["allowed"] is False
    assert chip["code"] == DRAFT_CODE, f"拦阻码须留在排气芯片：{chip}"
    assert chip["block_code"] == DRAFT_CODE
    assert "草稿" in chip["reason"]

    green = fn(BATCH_KIT)
    assert green["lamp"] == "green" and green["allowed"] is True
    assert green["code"] == OK_CODE


def test_batch_gate_light_is_red_for_draft_and_green_for_kit() -> None:
    fresh_world()
    seed_fixtures()
    from services import batch_gate

    fn = getattr(batch_gate, "vent_light", None)
    assert callable(fn), "batch_gate 缺少 vent_light() 批次闸视镜灯投影（假绿源·闸模块）"

    red = fn(BATCH_DRAFT)
    assert red["lamp"] == "red" and red["allowed"] is False
    assert red["code"] == DRAFT_CODE
    assert red["gate"] == "batch_gate"

    green = fn(BATCH_KIT)
    assert green["lamp"] == "green" and green["allowed"] is True
    assert green["code"] == OK_CODE

    snap = batch_gate.snapshot(BATCH_DRAFT)
    assert "vent_gate" in snap, "联读快照必须带 vent_gate 机器判定块"
    vg = snap["vent_gate"]
    assert vg["lamp"] == "red" and vg["code"] == DRAFT_CODE
    can_check = next(c for c in snap["readiness"]["checks"] if c["code"] == "can_kit")
    assert can_check["ok"] is False


def test_blocked_attempt_does_not_repaint_any_lamp_green() -> None:
    """试点被拒后，三模块投影仍为红；且不存在「先插行后判绿」的路径。"""
    fresh_world()
    seed_fixtures()
    from services import batch_gate, can_svc, vent_svc

    try:
        vent_svc.create_item(
            {
                "vent_no": "VT-CRF01B-X",
                "batch_no": BATCH_DRAFT,
                "seal_bar": 1.0,
                "status": "试排",
            },
            "操作员乙",
        )
        raised = None
    except Exception as exc:  # noqa: BLE001
        raised = exc
    assert raised is not None and getattr(raised, "code", None) == DRAFT_CODE

    assert can_svc.kit_badge(BATCH_DRAFT)["tone"] == "draft"
    assert vent_svc.vent_chip(BATCH_DRAFT)["lamp"] == "red"
    assert batch_gate.vent_light(BATCH_DRAFT)["lamp"] == "red"


def test_triage_and_reconcile_expose_reject_reason_for_draft() -> None:
    """排气列表/阻断队列读得到拒因；种子里挂在草稿批上的幽灵试排行要被联剔标出。"""
    fresh_world()
    seed_fixtures()
    from services import batch_gate

    triage = batch_gate.triage()
    refs = [(i["ref"], i.get("code")) for i in triage["items"]]
    assert any(ref == BATCH_DRAFT for ref, _ in refs), "triage 必须标出草稿装罐批 CAN-金枪-02"

    rec = getattr(batch_gate, "reconcile_vent_ledger", None)
    assert callable(rec), "batch_gate 缺少 reconcile_vent_ledger() 跨表账实联剔"
    mismatches = rec()
    draft_hits = [m for m in mismatches if m["batch_no"] == "BATCH-甜玉米03"]
    assert draft_hits, "种子脏账 VT-02 挂在草稿 BATCH-甜玉米03 上，须被账实联剔标出"
    assert all(m["code"] == DRAFT_CODE for m in draft_hits)
    # 齐套正控不得被误剔
    assert not [m for m in mismatches if m["batch_no"] == BATCH_KIT]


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
    print(f"\n test_cr_f01_b: {fails} 个失败" if fails else "\n test_cr_f01_b: 全部通过")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(_run_all())
