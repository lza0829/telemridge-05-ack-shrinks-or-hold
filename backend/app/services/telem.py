from __future__ import annotations
import sqlite3
from app.services.common import now

ACK_RELEASE = "立刻释放"
ACK_HOLD = "占位保留"
ACK_MODES = (ACK_RELEASE, ACK_HOLD)


class AckRejected(Exception):
    """回执不成立；调用方应整笔回退，深度不得变动。"""

    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def get_policy(conn: sqlite3.Connection) -> sqlite3.Row:
    return conn.execute("SELECT * FROM policy WHERE id=1").fetchone()


def ack_mode(conn: sqlite3.Connection) -> str:
    pol = get_policy(conn)
    mode = pol["ack_depth_mode"] if "ack_depth_mode" in pol.keys() else ACK_RELEASE
    return mode if mode in ACK_MODES else ACK_RELEASE


def active_depth(conn: sqlite3.Connection, device_id: int | None = None) -> int:
    """在缓集合深度：态为在缓/待补即占名额。

    立刻释放侧回执后该序离缓（态变已发），深度随之下降；
    占位保留侧回执只记回执态，行仍在缓，深度不因回执下降。
    """
    if device_id is None:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM buffer_rows WHERE status IN ('在缓','待补')"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM buffer_rows WHERE device_id=? AND status IN ('在缓','待补')",
            (device_id,),
        ).fetchone()
    return int(row["c"] or 0)


def device_depths(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT d.id AS device_id, d.name AS device_name, "
        "(SELECT COUNT(*) FROM buffer_rows b WHERE b.device_id=d.id AND b.status IN ('在缓','待补')) AS depth "
        "FROM devices d ORDER BY d.id"
    ).fetchall()
    return [dict(r) for r in rows]


def current_device(conn: sqlite3.Connection) -> dict:
    pol = get_policy(conn)
    dev_id = int(pol["current_device_id"]) if "current_device_id" in pol.keys() else 1
    dev = conn.execute("SELECT id, name FROM devices WHERE id=?", (dev_id,)).fetchone()
    if dev is None:
        dev = conn.execute("SELECT id, name FROM devices ORDER BY id LIMIT 1").fetchone()
    if dev is None:
        return {"device_id": None, "device_name": None, "depth": 0}
    return {
        "device_id": int(dev["id"]),
        "device_name": dev["name"],
        "depth": active_depth(conn, int(dev["id"])),
    }


def next_seq(conn: sqlite3.Connection, device_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq),0) AS m FROM buffer_rows WHERE device_id=?",
        (device_id,),
    ).fetchone()
    return int(row["m"] or 0) + 1


def add_event(conn: sqlite3.Connection, device_id: int | None, kind: str, detail: str) -> None:
    conn.execute(
        "INSERT INTO events(device_id, kind, detail, at) VALUES (?,?,?,?)",
        (device_id, kind, detail, now()),
    )


def refresh_verify(conn: sqlite3.Connection) -> None:
    pol = get_policy(conn)
    depth = active_depth(conn)
    cur = current_device(conn)
    devs = device_depths(conn)
    online = conn.execute("SELECT COUNT(*) AS c FROM devices WHERE online='是'").fetchone()["c"]
    pending = conn.execute("SELECT COALESCE(SUM(pending),0) AS c FROM disconnects").fetchone()["c"]
    acked = conn.execute("SELECT COUNT(*) AS c FROM acks WHERE source='在缓'").fetchone()["c"]
    seg = "、".join(f"{d['device_name']}={d['depth']}" for d in devs) or "无端"
    proj = (
        f"深度={depth}/{pol['buffer_cap']};软={pol['soft_water']};硬={pol['hard_water']};"
        f"背压={pol['backpressure']};稀样每{pol['downsample_n']}条;"
        f"在线端={online};断线积压={pending};回执数={acked};"
        f"回执深度口径={ack_mode(conn)};当前端={cur['device_name']};端深度[{seg}]"
    )
    conn.execute("DELETE FROM verify_proj")
    conn.execute(
        "INSERT INTO verify_proj(kind, projection, at) VALUES (?,?,?)",
        ("综合", proj, now()),
    )


def should_downsample(conn: sqlite3.Connection, device_id: int, seq: int) -> bool:
    pol = get_policy(conn)
    n = max(1, int(pol["downsample_n"]))
    if pol["backpressure"] != "降采样":
        return False
    return seq % n != 1


def admit_sample(conn: sqlite3.Connection, device_id: int, payload: str) -> dict:
    pol = get_policy(conn)
    if pol["frozen"] == "是":
        return {"ok": False, "reason": "策略冻结", "status": "拒收"}
    depth = active_depth(conn)
    seq = next_seq(conn, device_id)
    disc = conn.execute(
        "SELECT since FROM disconnects WHERE device_id=?", (device_id,)
    ).fetchone()
    offline = disc and disc["since"]

    if depth >= int(pol["hard_water"]):
        mode = pol["backpressure"]
        if mode == "丢弃":
            add_event(conn, device_id, "背压丢弃", f"seq={seq}|depth={depth}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位丢弃", "status": "丢弃", "seq": seq}
        if mode == "降采样" and should_downsample(conn, device_id, seq):
            add_event(conn, device_id, "稀样跳过", f"seq={seq}")
            refresh_verify(conn)
            return {"ok": False, "reason": "稀样跳过", "status": "稀样", "seq": seq}
        if mode == "拒收":
            add_event(conn, device_id, "背压拒收", f"seq={seq}|depth={depth}")
            refresh_verify(conn)
            return {"ok": False, "reason": "硬水位拒收", "status": "拒收", "seq": seq}

    status = "待补" if offline else "在缓"
    conn.execute(
        "INSERT INTO buffer_rows(device_id, seq, payload, status, at) VALUES (?,?,?,?,?)",
        (device_id, seq, payload, status, now()),
    )
    if offline:
        conn.execute(
            "UPDATE disconnects SET pending=pending+1 WHERE device_id=?",
            (device_id,),
        )
    add_event(conn, device_id, "入缓", f"seq={seq}|{status}")
    refresh_verify(conn)
    return {
        "ok": True,
        "reason": "已入缓",
        "status": status,
        "seq": seq,
        "depth": active_depth(conn),
    }


def _ack_target(conn: sqlite3.Connection, device_id: int, seq: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM buffer_rows WHERE device_id=? AND seq=?", (device_id, seq)
    ).fetchone()
    if row is None:
        raise AckRejected(404, "无此缓冲序")
    if row["status"] == "待补":
        raise AckRejected(400, "待补回执须走补传窗，不得冒充在缓回执")
    if row["status"] != "在缓":
        raise AckRejected(400, "该序不属在缓集合")
    if row["ack_state"] != "未回执":
        raise AckRejected(409, "该序已登记过回执")
    return row


def register_ack(
    conn: sqlite3.Connection,
    device_id: int,
    seq: int,
    cloud_ref: str,
    mode: str | None = None,
    source: str = "在缓",
) -> dict:
    """登记一笔在缓回执并按当日口径收口深度。

    成功返回审计字段；任何不成立都抛 AckRejected，且不写回执、不改深度。
    """
    if source != "在缓":
        raise AckRejected(400, "此路径只登记在缓回执")
    row = _ack_target(conn, device_id, seq)
    mode = mode or ack_mode(conn)
    if mode not in ACK_MODES:
        raise AckRejected(400, "回执深度口径无效")

    depth_before = active_depth(conn)
    if mode == ACK_RELEASE:
        conn.execute(
            "UPDATE buffer_rows SET status='已发', ack_state='已回执', ack_ref=? "
            "WHERE device_id=? AND seq=?",
            (cloud_ref, device_id, seq),
        )
    else:
        conn.execute(
            "UPDATE buffer_rows SET ack_state='已回执', ack_ref=? "
            "WHERE device_id=? AND seq=?",
            (cloud_ref, device_id, seq),
        )
    depth_after = active_depth(conn)

    expect = depth_before - 1 if mode == ACK_RELEASE else depth_before
    if depth_after != expect:
        raise AckRejected(500, f"深度错账：期望{expect}，实得{depth_after}")

    conn.execute(
        "INSERT INTO acks(device_id, seq, cloud_ref, at, source, mode, depth_before, depth_after) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (device_id, seq, cloud_ref, now(), source, mode, depth_before, depth_after),
    )
    add_event(
        conn,
        device_id,
        "回执",
        f"seq={seq}|{mode}|深度{depth_before}->{depth_after}|{cloud_ref}",
    )
    refresh_verify(conn)
    row_after = conn.execute(
        "SELECT seq, status, ack_state FROM buffer_rows WHERE device_id=? AND seq=?",
        (device_id, seq),
    ).fetchone()
    return {
        "ok": True,
        "seq": int(row_after["seq"]),
        "status": row_after["status"],
        "ack_state": row_after["ack_state"],
        "mode": mode,
        "depth_before": depth_before,
        "depth_after": depth_after,
        "released": depth_before - depth_after,
    }


def release_held(conn: sqlite3.Connection, device_id: int, seq: int) -> dict:
    """占位侧另行释放：把已回执仍在缓的序离缓，并留审计。"""
    row = conn.execute(
        "SELECT * FROM buffer_rows WHERE device_id=? AND seq=?", (device_id, seq)
    ).fetchone()
    if row is None:
        raise AckRejected(404, "无此缓冲序")
    if row["status"] != "在缓" or row["ack_state"] != "已回执":
        raise AckRejected(400, "该序不属占位待释放")
    depth_before = active_depth(conn)
    conn.execute(
        "UPDATE buffer_rows SET status='已发' WHERE device_id=? AND seq=?",
        (device_id, seq),
    )
    depth_after = active_depth(conn)
    if depth_after != depth_before - 1:
        raise AckRejected(500, f"深度错账：期望{depth_before - 1}，实得{depth_after}")
    add_event(conn, device_id, "释放占位", f"seq={seq}|深度{depth_before}->{depth_after}")
    refresh_verify(conn)
    return {
        "ok": True,
        "seq": seq,
        "status": "已发",
        "mode": ACK_HOLD,
        "depth_before": depth_before,
        "depth_after": depth_after,
    }
