"""
開発用のサンプルデータを入れる。  python -m scripts.seed

作るもの（関東・関西の 2 エリア。各エリアとも同じ形）:

  [コアDC]  AMF/SMF/UPF/UDM（5GC）, MME/SGW/PGW/HSS（EPC）… バスリンク(bus)で相互接続
            CR01 ═ CR02（コアルーター。core リンクで相互接続）
  [収容局]  AGR01, AGR02 … 両方の CR に上がる（冗長）
            CU01 → AGR01 / CU02 → AGR02
  [基地局]  BS0001: DU0001 ← RU0001, RU0002（fronthaul）、DU → CU01（midhaul）
            BS0002: GNB0002 → AGR01         BS0003: ENB0003 → AGR01
            BS0004: DU0004 ← RU0004、DU → CU02
            BS0005: GNB0005 → AGR01 と AGR02（2 本の上りで冗長）
            BS0006: ENB0006 → AGR02
  論理リンク: N2/N3（CU・gNB → AMF/UPF は CR 経由の論理接続として CR から張る）, S1, X2/Xn

  ユーザー:  admin / engineer / operator / viewer @example.com（パスワード Password123）
  API キー:  シミュレーター用（環境変数 SIMULATOR_API_KEY。開発環境専用）
  データ:    直近 24 時間のトラフィック・KPI（5 分間隔。昼に多く夜に少ない波形）
  アラーム:  デモ用に数件（根本原因と派生の抑止が見えるもの、障害マスク中のもの）

SQL を直接実行して高速に作る。（API 経由の「リクエスト → レスポンス」はシミュレーター側で体験できる）
"""
import asyncio
import math
import os
import random
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core.config import get_settings
from app.core.security import hash_password, hash_token
from app.services import alarm_engine as engine

DEFAULT_SIM_KEY = "nk_devsim01_local-development-only-simulator-key"
PASSWORD = "Password123"
random.seed(42)

AREAS = [
    {"code": "KANTO", "name": "関東", "pref": "東京都", "p": "TKY", "lat": 35.68, "lon": 139.76},
    {"code": "KANSAI", "name": "関西", "pref": "大阪府", "p": "OSK", "lat": 34.69, "lon": 135.50},
]
VENDORS = {"core": ("VendorA", "CNF-9000"), "router": ("VendorB", "XR-8800"), "ran": ("VendorC", "RAN-5500")}


class Builder:
    def __init__(self, conn: asyncpg.Connection):
        self.conn = conn
        self.ip = 0
        self.ifcount: dict[int, int] = {}
        self.nodes: dict[str, dict] = {}

    async def node(self, site_id: int, hostname: str, node_type: str, technology: str, attrs: dict | None = None) -> dict:
        self.ip += 1
        kind = "core" if node_type in ("amf", "smf", "upf", "udm", "mme", "sgw", "pgw", "hss") else (
            "router" if node_type.endswith("router") else "ran")
        vendor, model = VENDORS[kind]
        row = await self.conn.fetchrow(
            """INSERT INTO nodes (site_id, hostname, node_type, technology, vendor, model, software_version, mgmt_ip, attributes)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8::inet, $9::jsonb) RETURNING id, hostname, node_type""",
            site_id, hostname, node_type, technology, vendor, model, "24.1.0",
            f"10.{self.ip // 250}.{self.ip % 250}.1", __import__("json").dumps(attrs or {}))
        self.nodes[hostname] = dict(row)
        return dict(row)

    async def iface(self, node_id: int, speed: int) -> int:
        n = self.ifcount.get(node_id, 0)
        self.ifcount[node_id] = n + 1
        return await self.conn.fetchval(
            "INSERT INTO interfaces (node_id, name, speed_mbps) VALUES ($1, $2, $3) RETURNING id", node_id, f"xe-0/0/{n}", speed)

    async def link(self, a: str, z: str, link_type: str, speed: int, group: str | None = None) -> int:
        an, zn = self.nodes[a], self.nodes[z]
        ai, zi = await self.iface(an["id"], speed), await self.iface(zn["id"], speed)
        a_if = await self.conn.fetchval("SELECT name FROM interfaces WHERE id = $1", ai)
        z_if = await self.conn.fetchval("SELECT name FROM interfaces WHERE id = $1", zi)
        return await self.conn.fetchval(
            """INSERT INTO links (name, link_type, a_node_id, a_interface_id, z_node_id, z_interface_id, capacity_mbps, redundancy_group)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id""",
            f"{a}:{a_if}--{z}:{z_if}", link_type, an["id"], ai, zn["id"], zi, speed, group)


async def build_area(b: Builder, area: dict) -> None:
    c = b.conn
    p = area["p"]
    area_id = await c.fetchval("INSERT INTO areas (code, name) VALUES ($1, $2) RETURNING id", area["code"], area["name"])

    async def site(code: str, name: str, typ: str, dlat: float, dlon: float) -> int:
        return await c.fetchval(
            """INSERT INTO sites (area_id, code, name, site_type, prefecture, latitude, longitude)
               VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id""",
            area_id, f"{p}-{code}", name, typ, area["pref"], round(area["lat"] + dlat, 6), round(area["lon"] + dlon, 6))

    dc = await site("DC01", f"{area['name']}コアDC", "core_dc", 0, 0)
    co = [await site(f"CO0{i}", f"{area['name']}収容局{i}", "central_office", 0.05 * i, -0.04 * i) for i in (1, 2)]
    bs = [await site(f"BS000{i}", f"{area['name']}基地局{i}", "base_station", random.uniform(-0.2, 0.2), random.uniform(-0.2, 0.2))
          for i in range(1, 7)]

    for t, tech in (("AMF", "5G"), ("SMF", "5G"), ("UPF", "5G"), ("UDM", "5G"),
                    ("MME", "LTE"), ("SGW", "LTE"), ("PGW", "LTE"), ("HSS", "LTE")):
        await b.node(dc, f"{p}-{t}01", t.lower(), tech)
    for i in (1, 2):
        await b.node(dc, f"{p}-CR0{i}", "core_router", "common")
        await b.node(co[i - 1], f"{p}-AGR0{i}", "agg_router", "common")
        await b.node(co[i - 1], f"{p}-CU0{i}", "cu", "5G", {"nr_cells": 12})
    await b.node(bs[0], f"{p}-DU0001", "du", "5G", {"band": "n78"})
    await b.node(bs[0], f"{p}-RU0001", "ru", "5G", {"band": "n78", "sector": 1})
    await b.node(bs[0], f"{p}-RU0002", "ru", "5G", {"band": "n78", "sector": 2})
    await b.node(bs[1], f"{p}-GNB0002", "gnb", "5G", {"band": "n77", "cells": 3})
    await b.node(bs[2], f"{p}-ENB0003", "enb", "LTE", {"band": "B1", "cells": 3})
    await b.node(bs[3], f"{p}-DU0004", "du", "5G", {"band": "n78"})
    await b.node(bs[3], f"{p}-RU0004", "ru", "5G", {"band": "n78", "sector": 1})
    await b.node(bs[4], f"{p}-GNB0005", "gnb", "5G/LTE", {"band": "n78", "cells": 6})
    await b.node(bs[5], f"{p}-ENB0006", "enb", "LTE", {"band": "B3", "cells": 3})

    L = b.link
    # コア: バスリンク（局内のサービス用ネットワーク）
    for a, z in (("AMF01", "SMF01"), ("AMF01", "UDM01"), ("SMF01", "CR01"), ("UPF01", "CR01"), ("UPF01", "CR02"),
                 ("MME01", "HSS01"), ("MME01", "SGW01"), ("SGW01", "PGW01"), ("PGW01", "CR02"), ("AMF01", "CR01")):
        await L(f"{p}-{a}", f"{p}-{z}", "bus", 100000)
    await L(f"{p}-UPF01", f"{p}-SMF01", "n4", 10000)
    await L(f"{p}-CR01", f"{p}-CR02", "core", 400000)
    # 伝送: 収容ルーターは 2 台の CR に冗長接続
    for i in (1, 2):
        await L(f"{p}-AGR0{i}", f"{p}-CR01", "aggregation", 100000, f"AGR0{i}-UP")
        await L(f"{p}-AGR0{i}", f"{p}-CR02", "aggregation", 100000, f"AGR0{i}-UP")
        await L(f"{p}-CU0{i}", f"{p}-AGR0{i}", "backhaul", 25000)
    # 無線
    await L(f"{p}-RU0001", f"{p}-DU0001", "fronthaul", 25000)
    await L(f"{p}-RU0002", f"{p}-DU0001", "fronthaul", 25000)
    await L(f"{p}-DU0001", f"{p}-CU01", "midhaul", 10000)
    await L(f"{p}-RU0004", f"{p}-DU0004", "fronthaul", 25000)
    await L(f"{p}-DU0004", f"{p}-CU02", "midhaul", 10000)
    await L(f"{p}-GNB0002", f"{p}-AGR01", "backhaul", 10000)
    await L(f"{p}-ENB0003", f"{p}-AGR01", "backhaul", 1000)
    await L(f"{p}-GNB0005", f"{p}-AGR01", "backhaul", 10000, "GNB0005-UP")
    await L(f"{p}-GNB0005", f"{p}-AGR02", "backhaul", 10000, "GNB0005-UP")
    await L(f"{p}-ENB0006", f"{p}-AGR02", "backhaul", 1000)
    # 論理リンク（制御・ユーザープレーンの論理的な接続）
    for i in (1, 2):
        await L(f"{p}-CU0{i}", f"{p}-AMF01", "n2", 1000)
        await L(f"{p}-CU0{i}", f"{p}-UPF01", "n3", 10000)
    await L(f"{p}-GNB0002", f"{p}-AMF01", "n2", 1000)
    await L(f"{p}-GNB0005", f"{p}-UPF01", "n3", 10000)
    await L(f"{p}-ENB0003", f"{p}-MME01", "s1_mme", 1000)
    await L(f"{p}-ENB0006", f"{p}-SGW01", "s1_u", 1000)
    await L(f"{p}-GNB0002", f"{p}-GNB0005", "xn", 1000)
    await L(f"{p}-ENB0003", f"{p}-ENB0006", "x2", 1000)


def diurnal(t: datetime) -> float:
    """日本時間の 1 日の波形（深夜 4 時が最小、21 時ごろが最大）。0.15〜1.0"""
    h = (t.hour + 9) % 24 + t.minute / 60
    return 0.575 + 0.425 * math.sin((h - 10.5) / 24 * 2 * math.pi)


async def backfill(conn: asyncpg.Connection, hours: int = 24) -> None:
    links = await conn.fetch("SELECT id, capacity_mbps, link_type FROM links")
    nodes = await conn.fetch("SELECT id, node_type, layer FROM nodes")
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = now - timedelta(hours=hours)
    base = {lk["id"]: random.uniform(0.15, 0.55) for lk in links}   # リンクごとの混み具合
    base[links[0]["id"]] = 0.9                                     # 1 本だけ混雑ぎみ
    traffic, kpis = [], []
    t = start
    while t <= now:
        d = diurnal(t)
        for lk in links:
            cap = lk["capacity_mbps"] * 1_000_000
            u = min(0.99, base[lk["id"]] * d * random.uniform(0.9, 1.1))
            pk = int(cap * u / 8 / 900)
            traffic.append((lk["id"], t, int(cap * u), int(cap * u * random.uniform(0.2, 0.5)),
                            random.randint(0, 3), random.randint(0, 3), pk * 300))
        for n in nodes:
            ran = n["layer"] == "ran"
            kpis.append((n["id"], t, round(20 + 50 * d * random.uniform(0.8, 1.1), 2), round(40 + 20 * random.random(), 2),
                         round(38 + 12 * d, 2), int(400 * d * random.uniform(0.8, 1.2)) if n["node_type"] in ("gnb", "enb", "du") else None,
                         round(70 * d * random.uniform(0.8, 1.1), 2) if ran else None))
        t += timedelta(minutes=5)
    await conn.copy_records_to_table("traffic_samples", records=traffic,
                                     columns=["link_id", "ts", "in_bps", "out_bps", "in_errors", "out_errors", "packets"])
    await conn.copy_records_to_table("node_kpi_samples", records=kpis,
                                     columns=["node_id", "ts", "cpu_pct", "mem_pct", "temperature_c", "active_ues", "prb_util_pct"])
    print(f"  traffic_samples: {len(traffic)} 行 / node_kpi_samples: {len(kpis)} 行（COPY で一括投入）")


async def demo_alarms(conn: asyncpg.Connection, admin_id: int) -> None:
    async def node(h: str) -> int:
        return await conn.fetchval("SELECT id FROM nodes WHERE hostname = $1", h)

    async def link(a: str, z: str) -> int:
        return await conn.fetchval("SELECT l.id FROM links l JOIN nodes a ON a.id = l.a_node_id JOIN nodes z ON z.id = l.z_node_id "
                                   "WHERE a.hostname = $1 AND z.hostname = $2 LIMIT 1", a, z)
    now = datetime.now(timezone.utc)
    async with conn.transaction():
        # 関西: CU01 の上りリンク断 → 配下の DU/RU のアラームは派生として抑止される
        await engine.raise_alarm(conn, node_id=None, link_id=await link("OSK-CU01", "OSK-AGR01"), alarm_type="LINK_DOWN", severity=None,
                                 message="光入力断（LOS）", origin="ems", observed_at=now - timedelta(minutes=12), actor_id=None)
        for h in ("OSK-DU0001", "OSK-RU0001", "OSK-RU0002"):
            await engine.raise_alarm(conn, node_id=await node(h), link_id=None, alarm_type="NODE_DOWN", severity=None,
                                     message="監視応答なし", origin="ems", observed_at=now - timedelta(minutes=11), actor_id=None)
        # 関東: 単独の障害
        await engine.raise_alarm(conn, node_id=await node("TKY-ENB0003"), link_id=None, alarm_type="SYNC_LOSS", severity=None,
                                 message="GPS 同期外れ", origin="ems", observed_at=now - timedelta(minutes=40), actor_id=None)
        await engine.raise_alarm(conn, node_id=await node("TKY-GNB0005"), link_id=None, alarm_type="FAN_FAILURE", severity=None,
                                 message="FAN#2 回転数低下", origin="ems", observed_at=now - timedelta(hours=2), actor_id=None)
        # 障害マスク: 工事中の基地局。マスク中のアラームは一覧に出ない
        await conn.execute(
            """INSERT INTO masks (name, scope_type, scope_id, starts_at, ends_at, reason, ticket_no, created_by)
               VALUES ('TKY-BS0006 アンテナ交換', 'site', (SELECT id FROM sites WHERE code = 'TKY-BS0006'),
                       now() - interval '30 minutes', now() + interval '3 hours', '計画工事', 'CHG-0001', $1)""", admin_id)
        await engine.raise_alarm(conn, node_id=await node("TKY-ENB0006"), link_id=None, alarm_type="CELL_OUTAGE", severity=None,
                                 message="工事による停波", origin="ems", observed_at=now - timedelta(minutes=20), actor_id=None)


async def main() -> None:
    s = get_settings()
    if s.env == "production":
        raise SystemExit("本番環境ではシードを実行できません。")
    conn = await asyncpg.connect(s.database_url)
    try:
        if await conn.fetchval("SELECT COUNT(*) FROM nodes"):
            if os.getenv("SEED_RESET") != "1":
                raise SystemExit("すでにデータがあります。作り直すには SEED_RESET=1 を付けて実行してください。")
            await conn.execute("TRUNCATE areas, sites, nodes, interfaces, links, traffic_samples, node_kpi_samples, alarms, "
                               "alarm_events, masks, users, refresh_tokens, api_keys, audit_logs RESTART IDENTITY CASCADE")
        pw = hash_password(PASSWORD)
        ids = {}
        for role in ("admin", "engineer", "operator", "viewer"):
            ids[role] = await conn.fetchval(
                "INSERT INTO users (email, password_hash, display_name, role) VALUES ($1, $2, $3, $4) RETURNING id",
                f"{role}@example.com", pw, {"admin": "管理者", "engineer": "設備担当", "operator": "監視オペレーター",
                                           "viewer": "閲覧者"}[role], role)
        key = os.getenv("SIMULATOR_API_KEY", DEFAULT_SIM_KEY)
        await conn.execute("INSERT INTO api_keys (name, prefix, key_hash, scopes, created_by) VALUES ($1, $2, $3, $4, $5)",
                           "simulator", key.split("_", 2)[1], hash_token(key), ["telemetry:ingest", "alarm:ingest", "read"], ids["admin"])
        b = Builder(conn)
        async with conn.transaction():
            for a in AREAS:
                await build_area(b, a)
        print(f"  ノード {len(b.nodes)} 台 / リンク {await conn.fetchval('SELECT COUNT(*) FROM links')} 本")
        await backfill(conn)
        await demo_alarms(conn, ids["admin"])
        print("シード完了: admin@example.com / Password123 でログインできます")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
