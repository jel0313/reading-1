"use client";
/**
 * エリアと局舎（設備の置き場所）の CRUD。
 * 削除の制約は DB の外部キー（ON DELETE RESTRICT）が守る: 局舎があるエリア・ノードがある局舎は 409 で消せない。
 */
import Link from "next/link";
import { useState } from "react";
import { api, type Area, type OffsetPage, type Site } from "@/lib/api";
import { useAuth, useRequireAuth } from "@/lib/auth-context";
import { ErrorMessage, useAction, useFetch } from "@/components/ui";

const SITE_TYPE: Record<string, string> = { core_dc: "コアDC", central_office: "収容局", base_station: "基地局" };

export default function FacilitiesPage() {
  const user = useRequireAuth();
  const { can } = useAuth();
  const [areaId, setAreaId] = useState("");
  const { data: areas, reload: reloadAreas } = useFetch(() => api<Area[]>("/areas"), []);
  const { data: sites, reload: reloadSites } = useFetch(() => api<OffsetPage<Site>>("/sites", { query: { area_id: areaId, limit: 500 } }), [areaId]);
  const [area, setArea] = useState({ code: "", name: "" });
  const [site, setSite] = useState({ area_id: "", code: "", name: "", site_type: "base_station", prefecture: "", latitude: "", longitude: "" });
  const act = useAction();
  if (!user) return null;
  const w = can("facility:write");

  const del = (path: string, after: () => void) => act.run(async () => { await api(path, { method: "DELETE" }); after(); });

  return (
    <>
      <h1>エリア・局舎</h1>
      <ErrorMessage error={act.error} />
      <div className="wide-narrow">
        <div className="card">
          <div className="row between">
            <h2 style={{ margin: 0 }}>局舎 {sites && <span className="muted small">{sites.total} 件</span>}</h2>
            <select value={areaId} onChange={(e) => setAreaId(e.target.value)}>
              <option value="">全エリア</option>
              {areas?.map((a) => <option key={a.id} value={a.id}>{a.code}</option>)}
            </select>
          </div>
          <table>
            <thead><tr><th>コード</th><th>名前</th><th>種別</th><th>エリア</th><th>所在地</th><th className="num">ノード</th>{w && <th />}</tr></thead>
            <tbody>
              {sites?.items.map((s) => (
                <tr key={s.id}>
                  <td className="mono"><Link href={`/nodes?site_id=${s.id}`}>{s.code}</Link></td><td>{s.name}</td><td>{SITE_TYPE[s.site_type]}</td>
                  <td>{s.area_code}</td><td className="small">{s.prefecture}{s.latitude !== null && <span className="muted"> ({s.latitude}, {s.longitude})</span>}</td>
                  <td className="num">{s.node_count}</td>
                  {w && <td><button className="link small" onClick={() => confirm(`${s.code} を削除しますか？`) && del(`/sites/${s.id}`, reloadSites)}>削除</button></td>}
                </tr>
              ))}
            </tbody>
          </table>
          {w && (
            <form className="grid-form" style={{ marginTop: 12 }} onSubmit={async (e) => {
              e.preventDefault();
              const body = { ...site, area_id: Number(site.area_id), latitude: site.latitude || null, longitude: site.longitude || null };
              if (await act.run(() => api("/sites", { method: "POST", body }))) { setSite({ ...site, code: "", name: "" }); reloadSites(); reloadAreas(); }
            }}>
              <label>エリア<select value={site.area_id} onChange={(e) => setSite({ ...site, area_id: e.target.value })} required>
                <option value="">選択…</option>{areas?.map((a) => <option key={a.id} value={a.id}>{a.code}</option>)}
              </select></label>
              <label>コード<input value={site.code} onChange={(e) => setSite({ ...site, code: e.target.value })} placeholder="TKY-BS0101" required /></label>
              <label>名前<input value={site.name} onChange={(e) => setSite({ ...site, name: e.target.value })} required /></label>
              <label>種別<select value={site.site_type} onChange={(e) => setSite({ ...site, site_type: e.target.value })}>
                {Object.entries(SITE_TYPE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select></label>
              <label>都道府県<input value={site.prefecture} onChange={(e) => setSite({ ...site, prefecture: e.target.value })} required /></label>
              <label>緯度<input value={site.latitude} onChange={(e) => setSite({ ...site, latitude: e.target.value })} /></label>
              <label>経度<input value={site.longitude} onChange={(e) => setSite({ ...site, longitude: e.target.value })} /></label>
              <button disabled={act.busy}>局舎を追加</button>
            </form>
          )}
        </div>
        <div className="card">
          <h2>エリア</h2>
          <table>
            <thead><tr><th>コード</th><th>名前</th><th className="num">局舎</th><th className="num">ノード</th>{w && <th />}</tr></thead>
            <tbody>
              {areas?.map((a) => (
                <tr key={a.id}>
                  <td className="mono">{a.code}</td><td>{a.name}</td><td className="num">{a.site_count}</td><td className="num">{a.node_count}</td>
                  {w && <td><button className="link small" onClick={() => confirm(`${a.code} を削除しますか？`) && del(`/areas/${a.id}`, reloadAreas)}>削除</button></td>}
                </tr>
              ))}
            </tbody>
          </table>
          {w && (
            <form className="row" style={{ marginTop: 12 }} onSubmit={async (e) => {
              e.preventDefault();
              if (await act.run(() => api("/areas", { method: "POST", body: area }))) { setArea({ code: "", name: "" }); reloadAreas(); }
            }}>
              <input value={area.code} onChange={(e) => setArea({ ...area, code: e.target.value })} placeholder="TOHOKU" required />
              <input value={area.name} onChange={(e) => setArea({ ...area, name: e.target.value })} placeholder="東北" required />
              <button className="small" disabled={act.busy}>追加</button>
            </form>
          )}
        </div>
      </div>
    </>
  );
}
