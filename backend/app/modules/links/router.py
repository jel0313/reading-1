"""
リンク（ノード間の接続）API。

リンク登録時の検証（どれもエラーコードを分けて返す）:
  ① 両端のインターフェースが存在するか            → 404 INTERFACE_NOT_FOUND
  ② 同じノード同士ではないか                      → 422 VALIDATION_ERROR
  ③ リンク種別とノード種別の組み合わせが正しいか  → 422 LINK_TYPE_NOT_ALLOWED（許可される組み合わせを details で返す）
     例) fronthaul は RU(a) → DU(z) だけ。gNB → AMF を fronthaul では登録できない
  ④ 容量がインターフェース速度以下か              → 422 LINK_CAPACITY_EXCEEDS_INTERFACE
  ⑤ インターフェースが他のリンクで使われていないか → 409 INTERFACE_IN_USE（DB のトリガーが判定）
"""
from datetime import datetime
from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Header, Path, Query, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import Conn, Engineer, Reader
from app.api.http import created, not_modified, parse_if_match, set_etag
from app.api.schemas import InputModel, OffsetPage, errors
from app.api.sql import Where, build_update_set
from app.core.errors import AppError, ErrorCode
from app.infra.audit import audit

router = APIRouter(tags=["links"])
Id = Annotated[int, Path(ge=1)]
LinkType = Literal["fronthaul", "midhaul", "backhaul", "aggregation", "core", "n2", "n3", "n4", "s1_mme", "s1_u", "x2", "xn", "bus"]
AdminState = Literal["in_service", "maintenance", "out_of_service"]
LinkOper = Literal["up", "degraded", "impacted", "down"]


class LinkIn(InputModel):
    link_type: LinkType
    a_interface_id: int = Field(ge=1, description="下流（無線側）のインターフェース")
    z_interface_id: int = Field(ge=1, description="上流（コア側）のインターフェース")
    capacity_mbps: int | None = Field(default=None, gt=0, description="省略時は両端の速度の小さい方")
    name: str | None = Field(default=None, min_length=1, max_length=120, description="省略時は自動生成")
    admin_state: AdminState = "in_service"
    redundancy_group: str | None = Field(default=None, max_length=50)
    description: str = Field(default="", max_length=200)


class LinkUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    capacity_mbps: int | None = Field(default=None, gt=0)
    admin_state: AdminState | None = None
    redundancy_group: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=200)


class LinkOut(BaseModel):
    id: int
    name: str
    link_type: LinkType
    a_node_id: int
    a_hostname: str
    a_interface: str
    z_node_id: int
    z_hostname: str
    z_interface: str
    capacity_mbps: int
    admin_state: AdminState
    oper_state: LinkOper
    redundancy_group: str | None
    description: str
    in_bps: int | None          # 最新の観測値
    out_bps: int | None
    utilization_pct: float | None
    last_sample_at: datetime | None
    active_alarm_count: int
    version: int
    created_at: datetime
    updated_at: datetime


class LinkTypeRule(BaseModel):
    link_type: str
    a_node_types: list[str]
    z_node_types: list[str]


# 最新サンプルは LATERAL サブクエリで「リンクごとに 1 行」だけ取る（主キー (link_id, ts) のインデックスが効く）
LINK_SELECT = """
    SELECT l.id, l.name, l.link_type, l.a_node_id, an.hostname AS a_hostname, ai.name AS a_interface,
           l.z_node_id, zn.hostname AS z_hostname, zi.name AS z_interface, l.capacity_mbps, l.admin_state,
           ls.oper_state, l.redundancy_group, l.description, l.version, l.created_at, l.updated_at,
           last.in_bps, last.out_bps, last.ts AS last_sample_at,
           ROUND(GREATEST(last.in_bps, last.out_bps) * 100.0 / (l.capacity_mbps * 1000000.0), 2)::float AS utilization_pct,
           (SELECT COUNT(*) FROM alarms al WHERE al.link_id = l.id AND al.state = 'active') AS active_alarm_count
    FROM links l
    JOIN nodes an ON an.id = l.a_node_id JOIN interfaces ai ON ai.id = l.a_interface_id
    JOIN nodes zn ON zn.id = l.z_node_id JOIN interfaces zi ON zi.id = l.z_interface_id
    JOIN link_status ls ON ls.link_id = l.id
    LEFT JOIN LATERAL (
        SELECT ts, in_bps, out_bps FROM traffic_samples t WHERE t.link_id = l.id ORDER BY ts DESC LIMIT 1
    ) last ON TRUE
"""


async def _get(conn: asyncpg.Connection, link_id: int) -> dict:
    row = await conn.fetchrow(LINK_SELECT + " WHERE l.id = $1", link_id)
    if row is None:
        raise AppError(ErrorCode.LINK_NOT_FOUND)
    return dict(row)


@router.get("/link-types", response_model=list[LinkTypeRule])
async def link_types(_: Reader, conn: Conn):
    """どのリンク種別でどのノード種別をつなげるか（画面のプルダウン用）。"""
    rows = await conn.fetch("""SELECT link_type, array_agg(DISTINCT a_node_type) AS a_node_types, array_agg(DISTINCT z_node_type) AS z_node_types
                               FROM link_type_rules GROUP BY link_type ORDER BY link_type""")
    return [dict(r) for r in rows]


@router.get("/links", response_model=OffsetPage[LinkOut])
async def list_links(
    _: Reader, conn: Conn, response: Response,
    link_type: LinkType | None = None,
    node_id: Annotated[int | None, Query(ge=1, description="このノードにつながるリンク")] = None,
    area_id: Annotated[int | None, Query(ge=1)] = None,
    oper_state: LinkOper | None = None,
    min_utilization: Annotated[float | None, Query(ge=0, le=100, description="使用率がこれ以上のリンク")] = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    sort: Literal["name", "-utilization"] = "name",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    w = Where()
    if link_type:
        w.add("l.link_type = {}", link_type)
    if node_id:
        w.add("{} IN (l.a_node_id, l.z_node_id)", node_id)
    if area_id:
        w.add("EXISTS (SELECT 1 FROM sites s WHERE s.id IN (an.site_id, zn.site_id) AND s.area_id = {})", area_id)
    if oper_state:
        w.add("ls.oper_state = {}", oper_state)
    if q:
        w.add("l.name ILIKE {}", f"%{q}%")
    base = f"SELECT * FROM ({LINK_SELECT} WHERE {w.sql}) x"
    outer = Where()
    outer.params = list(w.params)
    if min_utilization is not None:
        outer.add("x.utilization_pct >= {}", min_utilization)
    order = "x.name" if sort == "name" else "x.utilization_pct DESC NULLS LAST, x.id"
    total = await conn.fetchval(f"SELECT COUNT(*) FROM ({base} WHERE {outer.sql}) c", *outer.params)
    lim, off = outer.param(limit), outer.param(offset)
    rows = await conn.fetch(f"{base} WHERE {outer.sql} ORDER BY {order} LIMIT {lim} OFFSET {off}", *outer.params)
    response.headers["X-Total-Count"] = str(total)
    return OffsetPage(items=[dict(r) for r in rows], total=total, limit=limit, offset=offset)


async def _validate_and_insert(conn: asyncpg.Connection, data: LinkIn) -> int:
    ends = {r["id"]: r for r in await conn.fetch(
        """SELECT i.id, i.name, i.speed_mbps, n.id AS node_id, n.hostname, n.node_type
           FROM interfaces i JOIN nodes n ON n.id = i.node_id WHERE i.id = ANY($1::bigint[])""",
        [data.a_interface_id, data.z_interface_id])}
    missing = [i for i in (data.a_interface_id, data.z_interface_id) if i not in ends]
    if missing:
        raise AppError(ErrorCode.INTERFACE_NOT_FOUND, details=[{"interface_id": i} for i in missing])
    a, z = ends[data.a_interface_id], ends[data.z_interface_id]
    if a["node_id"] == z["node_id"]:
        raise AppError(ErrorCode.VALIDATION_ERROR, "同じノードどうしはリンクで接続できません。")
    allowed = await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM link_type_rules WHERE link_type = $1 AND a_node_type = $2 AND z_node_type = $3)",
        data.link_type, a["node_type"], z["node_type"])
    if not allowed:
        rule = await conn.fetchrow(
            "SELECT array_agg(DISTINCT a_node_type) AS a, array_agg(DISTINCT z_node_type) AS z FROM link_type_rules WHERE link_type = $1",
            data.link_type)
        raise AppError(ErrorCode.LINK_TYPE_NOT_ALLOWED, details=[{
            "link_type": data.link_type, "given": f"{a['node_type']} → {z['node_type']}",
            "allowed_a": sorted(rule["a"]), "allowed_z": sorted(rule["z"])}])
    max_speed = min(a["speed_mbps"], z["speed_mbps"])
    capacity = data.capacity_mbps or max_speed
    if capacity > max_speed:
        raise AppError(ErrorCode.LINK_CAPACITY_EXCEEDS_INTERFACE, details=[{"capacity_mbps": capacity, "max_mbps": max_speed}])
    name = data.name or f"{a['hostname']}:{a['name']}--{z['hostname']}:{z['name']}"
    try:
        return await conn.fetchval(
            """INSERT INTO links (name, link_type, a_node_id, a_interface_id, z_node_id, z_interface_id, capacity_mbps,
                                  admin_state, redundancy_group, description)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING id""",
            name, data.link_type, a["node_id"], a["id"], z["node_id"], z["id"], capacity, data.admin_state,
            data.redundancy_group, data.description)
    except asyncpg.UniqueViolationError as e:
        if e.constraint_name == "links_interface_in_use":   # トリガーが投げたエラー
            raise AppError(ErrorCode.INTERFACE_IN_USE)
        raise AppError(ErrorCode.LINK_NAME_ALREADY_EXISTS)
    except asyncpg.CheckViolationError:
        raise AppError(ErrorCode.VALIDATION_ERROR, "両端に同じインターフェースは指定できません。")


@router.post("/links", response_model=LinkOut, status_code=201, responses=errors(404, 409, 422))
async def create_link(data: LinkIn, actor: Engineer, conn: Conn, response: Response):
    async with conn.transaction():
        link_id = await _validate_and_insert(conn, data)
        await audit(conn, "link.created", actor_id=actor.id, target_type="link", target_id=link_id, ip=actor.ip)
    link = await _get(conn, link_id)
    created(response, f"/api/v1/links/{link_id}", link["version"])
    return link


@router.get("/links/{link_id}", response_model=LinkOut, responses=errors(404))
async def get_link(link_id: Id, request: Request, response: Response, _: Reader, conn: Conn):
    link = await _get(conn, link_id)
    if (resp := not_modified(request, link["version"])) is not None:
        return resp
    set_etag(response, link["version"])
    return link


@router.patch("/links/{link_id}", response_model=LinkOut, responses=errors(404, 412, 422, 428))
async def update_link(link_id: Id, data: LinkUpdate, actor: Engineer, conn: Conn, response: Response,
                      if_match: Annotated[str | None, Header(alias="If-Match")] = None):
    expected = parse_if_match(if_match)
    fields = data.model_dump(exclude_unset=True)
    if "capacity_mbps" in fields:
        max_speed = await conn.fetchval(
            "SELECT LEAST(ai.speed_mbps, zi.speed_mbps) FROM links l JOIN interfaces ai ON ai.id = l.a_interface_id "
            "JOIN interfaces zi ON zi.id = l.z_interface_id WHERE l.id = $1", link_id)
        if max_speed is not None and fields["capacity_mbps"] > max_speed:
            raise AppError(ErrorCode.LINK_CAPACITY_EXCEEDS_INTERFACE, details=[{"max_mbps": max_speed}])
    set_sql, values = build_update_set(fields, {"name", "capacity_mbps", "admin_state", "redundancy_group", "description"}, start=3)
    extra = f"{set_sql}, " if set_sql else ""
    try:
        result = await conn.execute(f"UPDATE links SET {extra}version = version + 1 WHERE id = $1 AND version = $2",
                                    link_id, expected, *values)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.LINK_NAME_ALREADY_EXISTS)
    if result != "UPDATE 1":
        current = await _get(conn, link_id)  # 存在しなければ 404
        raise AppError(ErrorCode.PRECONDITION_FAILED, details=[{"current_etag": f'"v{current["version"]}"'}])
    await audit(conn, "link.updated", actor_id=actor.id, target_type="link", target_id=link_id, detail=fields, ip=actor.ip)
    link = await _get(conn, link_id)
    set_etag(response, link["version"])
    return link


@router.delete("/links/{link_id}", status_code=204, responses=errors(404))
async def delete_link(link_id: Id, actor: Engineer, conn: Conn):
    if await conn.execute("DELETE FROM links WHERE id = $1", link_id) == "DELETE 0":
        raise AppError(ErrorCode.LINK_NOT_FOUND)
    await audit(conn, "link.deleted", actor_id=actor.id, target_type="link", target_id=link_id, ip=actor.ip)
