"""
収集装置・EMS のシミュレーター（API の「クライアント側」）。  python -m scripts.simulate

実際のオペレーションセンターでは、装置のカウンターを集める「収集装置」と、装置からの障害通知を受ける
「EMS（装置管理システム）」が、監視システムの API に定期的にデータを送ってくる。ここではそれを真似る。

  1 周（既定 60 秒ごと）にやること:
    ① GET  /api/v1/links         リンク一覧を取る（初回だけ）
    ② POST /api/v1/telemetry/traffic     全リンクのトラフィックを 1 リクエストで送る
    ③ POST /api/v1/telemetry/node-kpis   全ノードの KPI を 1 リクエストで送る
    ④ ときどき POST /api/v1/alarms（障害発生）→ 数周後に POST /api/v1/alarms/clear（復旧）

  リクエストとレスポンスを毎回 1 行で表示するので、HTTP のやり取りを目で追える。
  --verbose を付けると、送ったボディと返ってきたボディも表示する。

  認証は API キー（X-API-Key ヘッダー）。人ではなく機械なので、ログインもトークンの更新もしない。
"""
import argparse
import asyncio
import json
import math
import os
import random
import time
from datetime import datetime, timezone

import httpx

from scripts.seed import DEFAULT_SIM_KEY

# 温度・CPU などはしきい値判定（KPI の送信）で自動発報・自動復旧されるので、ここでは送らない
FAULTS = [("NODE_DOWN", "監視応答なし"), ("POWER_FAILURE", "商用電源断"), ("SYNC_LOSS", "GPS 同期外れ"),
          ("FAN_FAILURE", "FAN 回転数低下")]


class Simulator:
    def __init__(self, base_url: str, api_key: str, verbose: bool):
        # クライアントは 1 つを使い回す（接続を再利用＝毎回 TCP/TLS の接続をやり直さない）
        self.http = httpx.AsyncClient(base_url=base_url, headers={"X-API-Key": api_key, "User-Agent": "noc-simulator/1.0"},
                                      timeout=httpx.Timeout(10.0))
        self.verbose = verbose
        self.links: list[dict] = []
        self.nodes: list[dict] = []
        self.open_faults: dict[str, int] = {}   # "hostname/alarm_type" → 復旧までの残り周回数
        self.base = {}

    async def call(self, method: str, url: str, **kw) -> httpx.Response:
        """リクエストを送り、結果を 1 行で表示する。失敗しても止まらない（次の周回で再送すればよい）。"""
        start = time.perf_counter()
        for attempt in range(3):
            try:
                r = await self.http.request(method, url, **kw)
            except httpx.TransportError as e:   # 接続できない・タイムアウト → 少し待って再試行
                print(f"  !! {method} {url} 通信エラー: {e!r}（{attempt + 1} 回目）")
                await asyncio.sleep(2 ** attempt)
                continue
            if r.status_code == 429:            # レート制限 → Retry-After 秒待って再試行
                await asyncio.sleep(int(r.headers.get("retry-after", "1")))
                continue
            ms = (time.perf_counter() - start) * 1000
            print(f"  → {method:4} {url:32} ← {r.status_code} {r.reason_phrase:20} {ms:6.1f}ms  request_id={r.headers.get('x-request-id')}")
            if self.verbose:
                if "json" in kw:
                    print("     送信:", json.dumps(kw["json"], ensure_ascii=False)[:300])
                print("     受信:", r.text[:300])
            if r.status_code >= 400:
                print(f"     エラー: {r.json().get('error')}")
            return r
        raise RuntimeError("再試行しても送れませんでした")

    async def load(self) -> None:
        r = await self.call("GET", "/api/v1/links", params={"limit": 500})
        self.links = r.json()["items"]
        r = await self.call("GET", "/api/v1/nodes", params={"limit": 500})
        self.nodes = r.json()["items"]
        self.base = {link["id"]: random.uniform(0.15, 0.6) for link in self.links}

    async def tick(self) -> None:
        now = datetime.now(timezone.utc).replace(microsecond=0)
        hour = (now.hour + 9) % 24 + now.minute / 60
        d = 0.575 + 0.425 * math.sin((hour - 10.5) / 24 * 2 * math.pi)   # 時間帯による増減
        traffic = []
        for link in self.links:
            cap = link["capacity_mbps"] * 1_000_000
            # たまに急増（バースト）させて、しきい値アラームの発報・自動復旧を起こす
            burst = 1.9 if random.random() < 0.02 else 1.0
            u = min(0.995, self.base[link["id"]] * d * burst * random.uniform(0.9, 1.1))
            traffic.append({"link_id": link["id"], "ts": now.isoformat(), "in_bps": int(cap * u),
                            "out_bps": int(cap * u * 0.35), "in_errors": random.randint(0, 2), "out_errors": 0,
                            "packets": int(cap * u / 8 / 900) * 60})
        r = await self.call("POST", "/api/v1/telemetry/traffic", json={"samples": traffic})
        if r.status_code == 200:
            b = r.json()
            print(f"     取り込み {b['accepted']} 件（新規 {b['inserted']} / 上書き {b['updated']}）"
                  f" 発報 {b['alarms_raised']} 復旧 {b['alarms_cleared']}")

        kpis = [{"hostname": n["hostname"], "ts": now.isoformat(), "cpu_pct": round(min(99, 25 + 55 * d * random.uniform(0.8, 1.2)), 1),
                 "mem_pct": round(45 + 15 * random.random(), 1), "temperature_c": round(38 + 14 * d, 1),
                 **({"active_ues": int(400 * d * random.uniform(0.8, 1.2)), "prb_util_pct": round(min(99, 70 * d * random.uniform(0.8, 1.3)), 1)}
                    if n["layer"] == "ran" else {})} for n in self.nodes]
        await self.call("POST", "/api/v1/telemetry/node-kpis", json={"samples": kpis})

        # 障害の発生と復旧（EMS からの通知）
        for key in list(self.open_faults):
            self.open_faults[key] -= 1
            if self.open_faults[key] <= 0:
                host, typ = key.split("/")
                await self.call("POST", "/api/v1/alarms/clear", json={"hostname": host, "alarm_type": typ, "note": "装置から復旧通知"})
                del self.open_faults[key]
        if random.random() < 0.3:
            n = random.choice(self.nodes)
            typ, msg = random.choice(FAULTS)
            r = await self.call("POST", "/api/v1/alarms", json={"hostname": n["hostname"], "alarm_type": typ, "message": msg})
            if r.status_code in (200, 201):
                # 201 = 新しいアラーム / 200 = 同じアラームが発生中なので回数だけ増えた（集約）
                print(f"     {'新規発報' if r.status_code == 201 else '集約（再発）'}: {n['hostname']} {typ}"
                      f" 抑止={r.json()['suppressed_by']} マスク={r.json()['masked']}")
                self.open_faults[f"{n['hostname']}/{typ}"] = random.randint(2, 6)


async def main() -> None:
    ap = argparse.ArgumentParser(description="収集装置・EMS のシミュレーター")
    ap.add_argument("--url", default=os.getenv("API_URL", "http://localhost:8000"))
    ap.add_argument("--interval", type=float, default=60.0, help="送信間隔（秒）")
    ap.add_argument("--count", type=int, default=0, help="この回数送ったら終了（0 = ずっと）")
    ap.add_argument("--verbose", action="store_true", help="送受信したボディも表示する")
    args = ap.parse_args()
    sim = Simulator(args.url, os.getenv("SIMULATOR_API_KEY", DEFAULT_SIM_KEY), args.verbose)
    await sim.load()
    n = 0
    try:
        while True:
            n += 1
            print(f"[{datetime.now():%H:%M:%S}] 第 {n} 周")
            await sim.tick()
            if args.count and n >= args.count:
                break
            await asyncio.sleep(args.interval)
    finally:
        await sim.http.aclose()


if __name__ == "__main__":
    asyncio.run(main())
