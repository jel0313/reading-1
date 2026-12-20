"""CRUD と認可（誰が何をできるか）のテスト。"""
import pytest

from tests.conftest import make_admin, make_user

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _setup(client):
    """alice(オーナー) / bob(メンバー) / eve(部外者) とプロジェクトを用意する。"""
    alice, ah = await make_user(client, "alice@example.com", "Alice")
    bob, bh = await make_user(client, "bob@example.com", "Bob")
    _, eh = await make_user(client, "eve@example.com", "Eve")
    p = (await client.post("/api/projects", headers=ah, json={"name": "P1", "description": "d"})).json()
    r = await client.post(f"/api/projects/{p['id']}/members", headers=ah, json={"email": "bob@example.com"})
    assert r.status_code == 201
    return p, (alice, ah), (bob, bh), eh


async def test_project_crud(client):
    _, h = await make_user(client, "o@example.com")
    r = await client.post("/api/projects", headers=h, json={"name": "New"})
    assert r.status_code == 201
    p = r.json()
    assert p["my_role"] == "owner" and p["task_count"] == 0

    r = await client.patch(f"/api/projects/{p['id']}", headers=h, json={"name": "Renamed"})
    assert r.json()["name"] == "Renamed"

    r = await client.get("/api/projects", headers=h)
    assert r.json()["total"] == 1

    assert (await client.delete(f"/api/projects/{p['id']}", headers=h)).status_code == 204
    r = await client.get(f"/api/projects/{p['id']}", headers=h)
    assert r.json()["error"]["code"] == "PROJECT_NOT_FOUND"


async def test_outsider_gets_404_not_403(client):
    p, _, _, eh = await _setup(client)
    r = await client.get(f"/api/projects/{p['id']}", headers=eh)
    assert r.status_code == 404  # 存在自体を隠す
    assert r.json()["error"]["code"] == "PROJECT_NOT_FOUND"


async def test_member_cannot_delete_project(client):
    p, _, (_, bh), _ = await _setup(client)
    r = await client.delete(f"/api/projects/{p['id']}", headers=bh)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PROJECT_OWNER_REQUIRED"


async def test_duplicate_member(client):
    p, (_, ah), _, _ = await _setup(client)
    r = await client.post(f"/api/projects/{p['id']}/members", headers=ah, json={"email": "bob@example.com"})
    assert r.json()["error"]["code"] == "PROJECT_MEMBER_ALREADY_EXISTS"


async def test_task_crud_filter_sort_and_stats(client):
    p, (alice, ah), (bob, bh), _ = await _setup(client)
    url = f"/api/projects/{p['id']}/tasks"
    for title, prio, status in [("A", 3, "todo"), ("B", 1, "doing"), ("C", 2, "done")]:
        r = await client.post(url, headers=ah, json={"title": title, "priority": prio, "status": status})
        assert r.status_code == 201
    await client.post(url, headers=bh, json={"title": "Bob task", "assignee_id": bob["id"]})

    r = await client.get(url, headers=bh, params={"sort": "priority"})
    assert [t["title"] for t in r.json()["items"]][0] == "B"

    r = await client.get(url, headers=bh, params={"status": "todo"})
    assert {t["title"] for t in r.json()["items"]} == {"A", "Bob task"}

    r = await client.get(url, headers=bh, params={"assignee_id": bob["id"]})
    assert r.json()["items"][0]["assignee_name"] == "Bob"

    r = await client.get(url, headers=bh, params={"limit": 2, "offset": 0})
    assert r.json()["total"] == 4 and len(r.json()["items"]) == 2

    r = await client.get(f"/api/projects/{p['id']}/stats", headers=bh)
    assert r.json() == {"todo": 2, "doing": 1, "done": 1, "overdue": 0}


async def test_optimistic_lock_conflict(client):
    p, (_, ah), (_, bh), _ = await _setup(client)
    t = (await client.post(f"/api/projects/{p['id']}/tasks", headers=ah, json={"title": "T"})).json()
    assert t["version"] == 1

    # alice と bob が同じ version=1 を読んでいて、alice が先に更新
    r = await client.patch(f"/api/tasks/{t['id']}", headers=ah, json={"version": 1, "status": "doing"})
    assert r.json()["version"] == 2

    # bob は古い version で更新しようとする → 409
    r = await client.patch(f"/api/tasks/{t['id']}", headers=bh, json={"version": 1, "title": "overwrite"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "TASK_VERSION_CONFLICT"


async def test_assignee_must_be_member(client):
    p, (_, ah), _, _ = await _setup(client)
    outsider, _ = await make_user(client, "x@example.com")
    r = await client.post(
        f"/api/projects/{p['id']}/tasks", headers=ah, json={"title": "T", "assignee_id": outsider["id"]}
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "TASK_ASSIGNEE_NOT_MEMBER"


async def test_task_delete_permission(client):
    p, (_, ah), (_, bh), eh = await _setup(client)
    t = (await client.post(f"/api/projects/{p['id']}/tasks", headers=ah, json={"title": "T"})).json()
    assert (await client.delete(f"/api/tasks/{t['id']}", headers=eh)).status_code == 404  # 部外者
    r = await client.delete(f"/api/tasks/{t['id']}", headers=bh)  # 作成者でもオーナーでもない
    assert r.json()["error"]["code"] == "PERMISSION_DENIED"
    assert (await client.delete(f"/api/tasks/{t['id']}", headers=ah)).status_code == 204


async def test_comments(client):
    p, (_, ah), (_, bh), _ = await _setup(client)
    t = (await client.post(f"/api/projects/{p['id']}/tasks", headers=ah, json={"title": "T"})).json()
    c = (await client.post(f"/api/tasks/{t['id']}/comments", headers=bh, json={"body": "hi"})).json()
    assert c["author_name"] == "Bob"
    r = await client.get(f"/api/tasks/{t['id']}/comments", headers=ah)
    assert len(r.json()) == 1
    # オーナーは他人のコメントも消せる
    assert (await client.delete(f"/api/comments/{c['id']}", headers=ah)).status_code == 204


async def test_admin_only_user_list(client):
    _, h = await make_user(client, "u@example.com")
    r = await client.get("/api/users", headers=h)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ADMIN_REQUIRED"
    admin = await make_admin(client)
    r = await client.get("/api/users", headers=admin)
    assert r.json()["total"] == 2


async def test_admin_disables_user_and_they_are_locked_out(client):
    u, h = await make_user(client, "bad@example.com")
    admin = await make_admin(client)
    r = await client.patch(f"/api/users/{u['id']}", headers=admin, json={"is_active": False})
    assert r.json()["is_active"] is False
    # 発行済みのアクセストークンでも、次のリクエストから拒否される
    r = await client.get("/api/auth/me", headers=h)
    assert r.json()["error"]["code"] == "AUTH_ACCOUNT_DISABLED"


async def test_user_cannot_view_other_user(client):
    a, ah = await make_user(client, "a1@example.com")
    b, _ = await make_user(client, "b1@example.com")
    assert (await client.get(f"/api/users/{a['id']}", headers=ah)).status_code == 200
    assert (await client.get(f"/api/users/{b['id']}", headers=ah)).json()["error"]["code"] == "USER_NOT_FOUND"
