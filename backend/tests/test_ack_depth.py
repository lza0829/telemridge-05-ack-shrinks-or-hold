"""回执减戊 / 深度分叉验收：立刻释放 vs 占位保留，两面结论必须相反。"""
from __future__ import annotations
import os
import sys
import tempfile

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["TELEMRIDGE_DB"] = _tmp.name

from app import db as appdb  # noqa: E402
from app.main import app  # noqa: E402
from app.services import telem  # noqa: E402


@pytest.fixture()
def client():
    appdb.init_schema(appdb.connect())
    with appdb.db() as conn:
        for t in ("buffer_rows", "acks", "half_ack", "half_ingest", "events", "verify_proj", "disconnects"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("DELETE FROM devices")
        conn.execute("UPDATE policy SET buffer_cap=40, soft_water=20, hard_water=30,"
                     " backpressure='丢弃', downsample_n=3, replay_window_sec=120,"
                     " frozen='否', ack_depth_mode='立刻释放', current_device_id=1 WHERE id=1")
        conn.execute("INSERT INTO devices(id,name,online,last_seen) VALUES (1,'脊端甲','是','T'),(2,'脊端乙','是','T')")
        conn.execute("INSERT INTO disconnects(device_id,since,pending) VALUES (1,NULL,0),(2,NULL,0)")
        telem.refresh_verify(conn)
    with TestClient(app) as c:
        yield c


def depth(c):
    return c.get("/api/水位读").json()["depth"]


def ingest(c, dev=1, payload="温"):
    return c.post("/api/入缓条", json={"device_id": dev, "payload": payload}).json()


def set_mode(c, mode):
    return c.post("/api/策略页", json={"ack_depth_mode": mode}).json()


def rows_for(c, dev=1):
    return [r for r in c.get("/api/入缓条").json() if r["device_id"] == dev]


def row(c, dev, seq):
    return next((r for r in rows_for(c, dev) if r["seq"] == seq), None)


# --- 立刻释放侧 ---

def test_release_depth_drops_and_row_leaves(client):
    set_mode(client, "立刻释放")
    entries = [ingest(client, payload=f"温{i}") for i in range(3)]
    bd = depth(client)
    r = client.post("/api/回执核", json={"device_id": 1, "seq": 2, "cloud_ref": "云-2"}).json()
    assert r["mode"] == "立刻释放"
    assert r["depth_before"] == bd and r["depth_after"] == bd - 1
    assert r["released"] == 1
    assert row(client, 1, 2)["status"] == "已发"
    assert depth(client) == bd - 1

    proj = client.get("/api/对读脊").json()
    assert proj["watermark"]["depth"] == bd - 1
    assert "深度=" + str(bd - 1) in proj["projection"]["projection"]


def test_release_frees_a_slot_for_next_ingest_at_hard_water(client):
    set_mode(client, "立刻释放")
    client.post("/api/策略页", json={"hard_water": 3})
    for i in range(3):
        assert ingest(client)["ok"] is True
    assert depth(client) == 3
    assert ingest(client)["ok"] is False  # 贴硬水位，占满
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    assert depth(client) == 2
    after = ingest(client)
    assert after["ok"] is True and after["depth"] == 3  # 名额按下降后深度算


# --- 占位保留侧 ---

def test_hold_depth_stays_and_row_stays_in_buffer(client):
    set_mode(client, "占位保留")
    for i in range(3):
        ingest(client)
    bd = depth(client)
    r = client.post("/api/回执核", json={"device_id": 1, "seq": 2}).json()
    assert r["mode"] == "占位保留"
    assert r["depth_before"] == bd and r["depth_after"] == bd
    assert r["status"] == "在缓" and r["ack_state"] == "已回执"
    assert row(client, 1, 2)["status"] == "在缓"
    assert depth(client) == bd

    proj = client.get("/api/对读脊").json()
    assert proj["watermark"]["depth"] == bd
    assert proj["watermark"]["acked_in_buffer"] == 1


def test_hold_does_not_free_slot_at_hard_water(client):
    set_mode(client, "占位保留")
    client.post("/api/策略页", json={"hard_water": 3})
    for i in range(3):
        assert ingest(client)["ok"] is True
    assert depth(client) == 3
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    assert depth(client) == 3
    probe = ingest(client)  # 占位后仍贴硬水位
    assert probe["ok"] is False and probe["reason"] == "硬水位丢弃"


def test_hold_then_explicit_release(client):
    set_mode(client, "占位保留")
    for i in range(2):
        ingest(client)
    bd = depth(client)
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    assert depth(client) == bd
    r = client.post("/api/回执核/释放", json={"device_id": 1, "seq": 1}).json()
    assert r["depth_before"] == bd and r["depth_after"] == bd - 1
    assert row(client, 1, 1)["status"] == "已发"


def test_release_mode_second_release_is_rejected(client):
    set_mode(client, "立刻释放")
    ingest(client)
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    r = client.post("/api/回执核/释放", json={"device_id": 1, "seq": 1})
    assert r.status_code == 400


# --- 错账 ---

def test_ack_on_missing_seq_fails_and_depth_unchanged_both_arms(client):
    ingest(client)
    bd = depth(client)
    for mode in ("立刻释放", "占位保留"):
        set_mode(client, mode)
        r = client.post("/api/回执核", json={"device_id": 1, "seq": 999})
        assert r.status_code == 404
        assert depth(client) == bd


def test_ack_requires_seq_already_in_buffer(client):
    # 序必须先在在缓集合：凭空回执未入缓序应失败
    r = client.post("/api/回执核", json={"device_id": 1, "seq": 7})
    assert r.status_code == 404
    assert depth(client) == 0


def test_pending_ack_cannot_masquerade_as_in_buffer_ack(client):
    client.post("/api/端名册/离线", json={"device_id": 1})
    ing = ingest(client)
    assert ing["status"] == "待补"
    r = client.post("/api/回执核", json={"device_id": 1, "seq": ing["seq"]})
    assert r.status_code == 400
    r = client.post("/api/补传窗/推送", json={"device_id": 1}).json()
    assert r["source"] == "补传" and r["sent"] == 1
    ack = client.get("/api/回执核").json()[0]
    assert ack["source"] == "补传"


def test_double_ack_same_seq_rejected(client):
    set_mode(client, "占位保留")
    ingest(client)
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    r = client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    assert r.status_code == 409


def test_ack_does_not_touch_hard_water(client):
    pol_before = client.get("/api/策略页").json()
    ingest(client)
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    pol_after = client.get("/api/策略页").json()
    assert pol_before["hard_water"] == pol_after["hard_water"]
    assert pol_after["ack_depth_mode"] == pol_before["ack_depth_mode"]


def test_other_device_untouched_by_ack(client, monkeypatch):
    monkeypatch.setattr("app.services.telem.ack_mode", lambda conn: "占位保留")
    ingest(client, dev=1)
    ingest(client, dev=2)
    before = {d["device_id"]: d["depth"] for d in client.get("/api/水位读").json()["devices"]}
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    after = {d["device_id"]: d["depth"] for d in client.get("/api/水位读").json()["devices"]}
    # 甲被回执占位，乙行不被甲带回
    assert after[1] == before[1]
    assert after[2] == before[2]


# --- 半截回执 ---

def test_half_ack_unconfirmed_keeps_depth_and_no_ack(client):
    ingest(client)
    bd = depth(client)
    r = client.post("/api/回执半", json={"device_id": 1, "seq": 1, "confirm": False}).json()
    assert r["confirmed"] is False and r["depth"] == bd
    assert len(client.get("/api/回执核").json()) == 0
    assert client.get("/api/回执半").json()[0]["status"] == "进行中"


def test_half_ack_confirmed_follows_mode(client):
    set_mode(client, "立刻释放")
    ingest(client)
    bd = depth(client)
    r = client.post("/api/回执半", json={"device_id": 1, "seq": 1, "confirm": True}).json()
    assert r["confirmed"] is True and r["depth_after"] == bd - 1
    assert client.get("/api/回执半").json()[0]["status"] == "已回执"


# --- 端名册切换 ---

def test_switch_device_keeps_per_side_depth_conclusion(client):
    set_mode(client, "占位保留")
    ingest(client, dev=1)
    ingest(client, dev=2)
    client.post("/api/当前端", json={"device_id": 1})
    d1_before = client.get("/api/水位读").json()
    client.post("/api/回执核", json={"device_id": 1, "seq": 1})
    client.post("/api/当前端", json={"device_id": 2})
    w2 = client.get("/api/水位读").json()
    assert w2["current_device_id"] == 2 and w2["current_device_name"] == "脊端乙"
    client.post("/api/当前端", json={"device_id": 1})
    w1 = client.get("/api/水位读").json()
    assert w1["current_device_id"] == 1 and w1["current_device_name"] == "脊端甲"
    assert w1["current_device_depth"] == d1_before["current_device_depth"]
    assert w1["ack_depth_mode"] == "占位保留"


# --- 急抛 ---

def test_force_drop_is_not_ack_depth_divergence(client):
    set_mode(client, "占位保留")
    for i in range(2):
        ingest(client)
    r = client.post("/api/急抛钮", json={}).json()
    assert r["fake_ack"] is False and r["kind"] == "急抛"
    assert r["depth_after"] == 0
    assert len(client.get("/api/回执核").json()) == 0
    proj = client.get("/api/对读脊").json()
    assert proj["watermark"]["acked_in_buffer"] == 0
