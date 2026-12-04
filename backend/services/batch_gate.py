# -*- coding: utf-8 -*-
"""杀菌釜联读：跨表只读拼装 + 批次闸（CAN-金枪-02 / CR-F01 切口）。

本模块是「装罐未齐套禁开排气封口」的唯一闸口语义来源：
  - decision_for_can / evaluate_vent：齐套判定 + 稳定拦阻码；
  - acquire_vent_lock：齐套后写杀菌釜切流账册（flow_switch_ledger），
    lock_key 唯一 + 切流指纹，同窗两路并发只落一条；
  - vent_light：排气视镜灯投影（batch_gate 这一色）；
  - reconcile_vent_ledger：跨表账实联剔（排气行挂在草稿/缺批上即不符）。
闸口只拦不回刷：排气链不得 UPDATE can_batch，装罐草稿章保持原色。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from db import connect, now_iso
from services.retort_rules import readiness_from_snapshot

# ---- 全台统一拦阻码（留在排气芯片 / 视镜灯 / API error.code） ----
VENT_OK = "CR_VENT_OK"                # 装罐齐套且未切流，允许开排气封口
CAN_NOT_FOUND = "CR_CAN_NOT_FOUND"    # 装罐批不存在
CAN_DRAFT = "CR_VENT_CAN_DRAFT"       # 装罐仍为草稿、未齐套（本切口主拦阻码）
CAN_NOT_KIT = "CR_VENT_CAN_NOT_KIT"   # 装罐为其它非齐套态（如已出库）
RACE_LOCK = "CR_VENT_RACE_LOCK"       # 切流锁被同窗另一席抢占 / 该批已开排气

KIT_STATUS = "齐套"
DRAFT_STATUS = "草稿"
STAGE_VENT = "排气封口"


class BatchGateError(ValueError):
    """批次闸拦截：携带稳定 code 与 HTTP 状态，路由据此回 JSON 错误体。"""

    def __init__(self, code: str, reason: str, http_status: int = 409):
        super().__init__(f"[{code}] {reason}")
        self.code = code
        self.reason = reason
        self.http_status = http_status


def _row(conn, sql: str, args: tuple = ()) -> Any:
    return conn.execute(sql, args).fetchone()


def vent_lock_key(batch_no: str) -> str:
    """同一装罐批的排气切流锁键（两路并发争的就是这把锁）。"""
    return f"vent:{batch_no}"


def make_fingerprint(*, batch_no: str, can: dict[str, Any], vent_no: str,
                     seal_bar: float, actor: str, ts: str) -> str:
    """切流锁指纹：钉住本次切流所依据的齐套装罐快照（can 行 id/状态/更新时间）。"""
    raw = json.dumps(
        {
            "lock_key": vent_lock_key(batch_no),
            "batch_no": batch_no,
            "stage": STAGE_VENT,
            "can_id": can.get("id"),
            "can_status": can.get("status"),
            "can_updated_at": can.get("updated_at"),
            "vent_no": vent_no,
            "seal_bar": seal_bar,
            "actor": actor,
            "ts": ts,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(("crf01-vent-flow-lock|" + raw).encode("utf-8")).hexdigest()


def decision_for_can(can: dict[str, Any] | None) -> dict[str, Any]:
    """纯判定：装罐主表行 -> 排气开闸决策（不含锁占用判定）。"""
    if not can:
        return {
            "allowed": False, "lamp": "red", "code": CAN_NOT_FOUND,
            "reason": "装罐批不存在，禁开排气封口", "http_status": 404,
            "can_status": None, "fingerprint": None,
        }
    status = str(can.get("status") or "")
    if status != KIT_STATUS:
        if status == DRAFT_STATUS:
            code, reason, http_status = CAN_DRAFT, (
                f"装罐批仍停在「{DRAFT_STATUS}」态、主从未齐套，禁开排气封口"
            ), 422
        else:
            code, reason, http_status = CAN_NOT_KIT, (
                f"装罐批状态为「{status}」而非「{KIT_STATUS}」，未齐套禁开排气封口"
            ), 422
        return {
            "allowed": False, "lamp": "red", "code": code, "reason": reason,
            "http_status": http_status, "can_status": status, "fingerprint": None,
        }
    return {
        "allowed": True, "lamp": "green", "code": VENT_OK,
        "reason": "装罐主从已齐套，可开排气封口", "http_status": 200,
        "can_status": status, "fingerprint": None,
    }


def evaluate_vent(batch_no: str) -> dict[str, Any]:
    """联读判定：装罐行 + 最新排气行 + 切流锁，给出视镜灯/芯片共用结论。"""
    with connect() as conn:
        can = _row(conn, "SELECT * FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        vent = _row(conn, "SELECT * FROM vent_seal WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        lock = _row(conn, "SELECT * FROM flow_switch_ledger WHERE lock_key=?", (vent_lock_key(batch_no),))
    can_d = dict(can) if can else None
    decision = decision_for_can(can_d)
    vent_d = dict(vent) if vent else None
    lock_d = dict(lock) if lock else None

    if decision["allowed"] and lock_d is not None:
        # 齐套但已切流：视镜灯保持绿（排气工位已作业），但新开一路被锁拦。
        decision.update({
            "allowed": False, "lamp": "green", "code": RACE_LOCK,
            "reason": f"批次 {batch_no} 已写切流锁（指纹 {str(lock_d.get('fingerprint'))[:12]}…），"
                      "同窗争用/重复开排气只允许一路",
            "http_status": 409, "fingerprint": lock_d.get("fingerprint"),
        })
    elif lock_d is not None:
        decision["fingerprint"] = lock_d.get("fingerprint")
    return {
        **decision,
        "batch_no": batch_no,
        "vent_no": vent_d.get("vent_no") if vent_d else None,
        "vent_status": vent_d.get("status") if vent_d else None,
        "lock_status": lock_d.get("status") if lock_d else None,
    }


def vent_light(batch_no: str) -> dict[str, Any]:
    """排气视镜灯（batch_gate 这一色）：草稿/缺批红，齐套可开或已切流绿。"""
    d = evaluate_vent(batch_no)
    light_text = "可排气" if d["lamp"] == "green" and d["code"] == VENT_OK else (
        "已切流·排气在档" if d["lamp"] == "green" else "禁排气"
    )
    return {
        "gate": "batch_gate",
        "batch_no": batch_no,
        "lamp": d["lamp"],
        "light_text": light_text,
        "allowed": d["allowed"],
        "code": d["code"],
        "reason": d["reason"],
        "can_status": d.get("can_status"),
        "vent_status": d.get("vent_status"),
        "fingerprint": d.get("fingerprint"),
    }


def acquire_vent_lock(conn: sqlite3.Connection, *, batch_no: str, can: dict[str, Any],
                      vent_no: str, seal_bar: float, actor: str) -> str:
    """在调用方事务内原子写入切流锁指纹；锁键唯一，败路抛 RACE_LOCK。

    与 vent_seal 插入同事务：锁成而排气行落库失败则整体回滚，不留半条账册。
    """
    ts = now_iso()
    fingerprint = make_fingerprint(
        batch_no=batch_no, can=can, vent_no=vent_no, seal_bar=seal_bar, actor=actor, ts=ts
    )
    try:
        conn.execute(
            "INSERT INTO flow_switch_ledger"
            "(lock_key, batch_no, stage, vent_no, fingerprint, can_id, can_status, actor,"
            " status, block_code, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                vent_lock_key(batch_no), batch_no, STAGE_VENT, vent_no, fingerprint,
                can.get("id"), can.get("status"), actor, "已切流", None, ts, ts,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise BatchGateError(
            RACE_LOCK,
            f"批次 {batch_no} 的排气切流锁已被同一时间窗的另一席占用（或该批已开排气封口），"
            "本次开排气被拦，不得落双行",
            409,
        ) from exc
    return fingerprint


def reconcile_vent_ledger() -> list[dict[str, Any]]:
    """跨表账实联剔：排气台账行挂在草稿/非齐套/缺失装罐批上，即账实不符。

    只读标记、不删账；返回的每一条都带统一拦阻码，供阻断队列与排气芯片读拒因。
    """
    mismatches: list[dict[str, Any]] = []
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT v.id AS vent_id, v.vent_no AS vent_no, v.batch_no AS batch_no,
                   v.status AS vent_status, v.actor AS vent_actor,
                   c.id AS can_id, c.status AS can_status
              FROM vent_seal v
              LEFT JOIN can_batch c
                ON c.id = (SELECT id FROM can_batch WHERE batch_no = v.batch_no
                           ORDER BY id DESC LIMIT 1)
             ORDER BY v.id DESC
            """
        ).fetchall()
    for r in rows:
        can_status = r["can_status"]
        if can_status == KIT_STATUS:
            continue
        if can_status is None:
            code = CAN_NOT_FOUND
            state_text = "装罐批缺失"
        elif can_status == DRAFT_STATUS:
            code = CAN_DRAFT
            state_text = "装罐草稿未齐套"
        else:
            code = CAN_NOT_KIT
            state_text = f"装罐状态「{can_status}」非齐套"
        mismatches.append({
            "vent_id": r["vent_id"],
            "vent_no": r["vent_no"],
            "batch_no": r["batch_no"],
            "vent_status": r["vent_status"],
            "can_status": can_status,
            "code": code,
            "reason": f"排气行 {r['vent_no']} 挂在{state_text}的 {r['batch_no']} 上，"
                      "跨表账实不符，剔出齐套可排气集合",
        })
    return mismatches


def snapshot(batch_no: str) -> dict[str, Any]:
    with connect() as conn:
        can = _row(conn, "SELECT * FROM can_batch WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        vent = _row(conn, "SELECT * FROM vent_seal WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        curve = _row(conn, "SELECT * FROM retort_curve WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        f0 = _row(conn, "SELECT * FROM f0_total WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        cool = _row(conn, "SELECT * FROM cool_depress WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        insp = _row(conn, "SELECT * FROM qc_inspection WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        incu = _row(conn, "SELECT * FROM hold_incubation WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
        cert = _row(conn, "SELECT * FROM out_cert WHERE batch_no=? ORDER BY id DESC LIMIT 1", (batch_no,))
    snap = {
        "batch_no": batch_no,
        "can": dict(can) if can else None,
        "vent": dict(vent) if vent else None,
        "curve": dict(curve) if curve else None,
        "f0": dict(f0) if f0 else None,
        "cool": dict(cool) if cool else None,
        "insp": dict(insp) if insp else None,
        "incu": dict(incu) if incu else None,
        "cert": dict(cert) if cert else None,
    }
    snap["vent_gate"] = evaluate_vent(batch_no)
    snap["readiness"] = readiness_from_snapshot(snap)
    return snap


def triage() -> dict[str, Any]:
    hints: list[dict[str, str]] = []
    with connect() as conn:
        for row in conn.execute("SELECT * FROM can_batch WHERE status='草稿'").fetchall():
            hints.append({"kind": "装罐草稿", "ref": row["batch_no"],
                          "text": "草稿装罐不得开排气封口", "code": CAN_DRAFT})
        for row in conn.execute("SELECT * FROM vent_seal WHERE status='试排'").fetchall():
            hints.append({"kind": "试排", "ref": row["batch_no"], "text": "试排禁开杀菌曲线"})
        for row in conn.execute("SELECT * FROM retort_curve WHERE status='杀菌中'").fetchall():
            hints.append({"kind": "杀菌中", "ref": row["batch_no"], "text": "杀菌进行中禁改目标温度工艺档"})
        for row in conn.execute("SELECT * FROM retort_curve WHERE status!='已闭档'").fetchall():
            if row["status"] == "杀菌中":
                continue
            hints.append({"kind": "曲线未闭", "ref": row["batch_no"], "text": "曲线未闭禁累计 F0"})
        for row in conn.execute("SELECT * FROM f0_total WHERE status!='已达标'").fetchall():
            hints.append({"kind": "F0未达", "ref": row["batch_no"], "text": "F0 未达禁开冷却减压"})
        for row in conn.execute("SELECT * FROM cool_depress WHERE status!='已稳温'").fetchall():
            hints.append({"kind": "冷却未稳", "ref": row["batch_no"], "text": "冷却未稳禁商检抽样"})
        for row in conn.execute("SELECT * FROM qc_inspection WHERE status!='已过'").fetchall():
            hints.append({"kind": "商检未过", "ref": row["batch_no"], "text": "商检未过禁开保温试验"})
        for row in conn.execute("SELECT * FROM hold_incubation WHERE status='失败'").fetchall():
            hints.append({"kind": "保温失败", "ref": row["batch_no"], "text": "保温失败禁签发合格单"})
        for row in conn.execute("SELECT * FROM out_cert WHERE status='草稿'").fetchall():
            hints.append({"kind": "草稿合格单", "ref": row["cert_no"], "text": "草稿合格单不得冒充已签发"})
        for row in conn.execute("SELECT * FROM out_cert WHERE status='已签发'").fetchall():
            hints.append({"kind": "已签发", "ref": row["cert_no"], "text": "已签发禁回改草稿合格单"})
    # 跨表账实联剔：排气台账里挂在草稿/缺批上的幽灵行，带拦阻码进阻断队列。
    for m in reconcile_vent_ledger():
        hints.append({
            "kind": "排气挂草稿",
            "ref": m["batch_no"],
            "text": f"{m['vent_no']} 账实不符：{m['reason']}",
            "code": m["code"],
        })
    return {"count": len(hints), "items": hints[:80]}


def board() -> dict[str, Any]:
    with connect() as conn:
        batches = conn.execute("SELECT batch_no, status FROM can_batch ORDER BY id").fetchall()
    cards = []
    for p in batches:
        snap = snapshot(p["batch_no"])
        cards.append(
            {
                "batch_no": p["batch_no"],
                "status": p["status"],
                "blocked_count": snap["readiness"]["blocked_count"],
                "summary_zh": snap["readiness"]["summary_zh"],
            }
        )
    return {"count": len(cards), "items": cards}