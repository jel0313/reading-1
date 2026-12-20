# API エンドポイント一覧

> FastAPI のルート定義から自動生成（全 70 本）。起動後の http://localhost:8000/docs（Swagger UI）で実際に試せます。
> 「処理する関数」から、そのリクエストを受けるコードへたどれます。

## admin

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/admin/api-keys` | `app/modules/admin/router.py` `list_keys()` |  |
| POST | `/api/v1/admin/api-keys` | `app/modules/admin/router.py` `create_key()` |  |
| DELETE | `/api/v1/admin/api-keys/{key_id}` | `app/modules/admin/router.py` `revoke_key()` |  |
| GET | `/api/v1/admin/audit-logs` | `app/modules/admin/router.py` `audit_logs()` |  |
| GET | `/api/v1/admin/users` | `app/modules/admin/router.py` `list_users()` |  |
| POST | `/api/v1/admin/users` | `app/modules/admin/router.py` `create_user()` |  |
| PATCH | `/api/v1/admin/users/{user_id}` | `app/modules/admin/router.py` `update_user()` |  |
| GET | `/api/v1/thresholds` | `app/modules/admin/router.py` `list_thresholds()` |  |
| PUT | `/api/v1/thresholds/{metric}` | `app/modules/admin/router.py` `put_threshold()` | PUT = 「この値で丸ごと置き換える」。同じリクエストを何回送っても結果は同じ（冪等）。 |

## alarms

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/alarm-types` | `app/modules/alarms/router.py` `alarm_types()` |  |
| GET | `/api/v1/alarms` | `app/modules/alarms/router.py` `list_alarms()` | 並び順「severity」= 重要度の高い順 → 新しい順。カーソルは (重要度, 最終検知時刻, id) の 3 つの値。 |
| POST | `/api/v1/alarms` | `app/modules/alarms/router.py` `raise_alarm()` |  |
| POST | `/api/v1/alarms/ack` | `app/modules/alarms/router.py` `bulk_ack()` | 確認（ACK）= 「担当者が把握した」という印。障害そのものは直っていないので state は active のまま。 |
| POST | `/api/v1/alarms/batch` | `app/modules/alarms/router.py` `batch()` | EMS がまとめて送る用。1 件ごとに SAVEPOINT を切り、失敗した 1 件だけを取り消す。 |
| POST | `/api/v1/alarms/clear` | `app/modules/alarms/router.py` `clear_by_source()` |  |
| GET | `/api/v1/alarms/export.csv` | `app/modules/alarms/router.py` `export_csv()` | 同じ検索条件で CSV を返す（Content-Type が JSON ではなく text/csv のレスポンスの例）。 |
| GET | `/api/v1/alarms/{alarm_id}` | `app/modules/alarms/router.py` `get_alarm()` |  |
| POST | `/api/v1/alarms/{alarm_id}/ack` | `app/modules/alarms/router.py` `ack()` |  |
| POST | `/api/v1/alarms/{alarm_id}/clear` | `app/modules/alarms/router.py` `manual_clear()` | 手動復旧（装置からの復旧通知が来ない場合など）。 |
| POST | `/api/v1/alarms/{alarm_id}/comments` | `app/modules/alarms/router.py` `comment()` |  |
| POST | `/api/v1/alarms/{alarm_id}/unack` | `app/modules/alarms/router.py` `unack()` |  |

## auth

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| POST | `/api/v1/auth/login` | `app/modules/auth/router.py` `login()` | フォーム形式（username=メール, password）。/docs の Authorize ボタンからも使える。 |
| POST | `/api/v1/auth/logout` | `app/modules/auth/router.py` `logout()` |  |
| GET | `/api/v1/auth/me` | `app/modules/auth/router.py` `me()` |  |
| PUT | `/api/v1/auth/password` | `app/modules/auth/router.py` `change_password()` |  |
| POST | `/api/v1/auth/refresh` | `app/modules/auth/router.py` `refresh()` |  |

## dashboard

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/dashboard` | `app/modules/dashboard/router.py` `dashboard()` |  |

## facilities

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/areas` | `app/modules/facilities/router.py` `list_areas()` |  |
| POST | `/api/v1/areas` | `app/modules/facilities/router.py` `create_area()` |  |
| DELETE | `/api/v1/areas/{area_id}` | `app/modules/facilities/router.py` `delete_area()` |  |
| PATCH | `/api/v1/areas/{area_id}` | `app/modules/facilities/router.py` `update_area()` |  |
| GET | `/api/v1/sites` | `app/modules/facilities/router.py` `list_sites()` |  |
| POST | `/api/v1/sites` | `app/modules/facilities/router.py` `create_site()` |  |
| DELETE | `/api/v1/sites/{site_id}` | `app/modules/facilities/router.py` `delete_site()` |  |
| GET | `/api/v1/sites/{site_id}` | `app/modules/facilities/router.py` `get_site()` |  |
| PATCH | `/api/v1/sites/{site_id}` | `app/modules/facilities/router.py` `update_site()` |  |

## links

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/link-types` | `app/modules/links/router.py` `link_types()` | どのリンク種別でどのノード種別をつなげるか（画面のプルダウン用）。 |
| GET | `/api/v1/links` | `app/modules/links/router.py` `list_links()` |  |
| POST | `/api/v1/links` | `app/modules/links/router.py` `create_link()` |  |
| DELETE | `/api/v1/links/{link_id}` | `app/modules/links/router.py` `delete_link()` |  |
| GET | `/api/v1/links/{link_id}` | `app/modules/links/router.py` `get_link()` |  |
| PATCH | `/api/v1/links/{link_id}` | `app/modules/links/router.py` `update_link()` |  |

## masks

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/masks` | `app/modules/masks/router.py` `list_masks()` | status=current（既定）は「実施中 + 予定」。 |
| POST | `/api/v1/masks` | `app/modules/masks/router.py` `create_mask()` |  |
| POST | `/api/v1/masks/preview` | `app/modules/masks/router.py` `preview()` | 「仮に登録したら」をそのまま DB で計算し、最後にロールバックして何も残さない（ドライラン）。 |
| GET | `/api/v1/masks/{mask_id}` | `app/modules/masks/router.py` `get_mask()` |  |
| PATCH | `/api/v1/masks/{mask_id}` | `app/modules/masks/router.py` `update_mask()` |  |
| POST | `/api/v1/masks/{mask_id}/cancel` | `app/modules/masks/router.py` `cancel_mask()` |  |

## nodes

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| DELETE | `/api/v1/interfaces/{interface_id}` | `app/modules/nodes/router.py` `delete_interface()` |  |
| PATCH | `/api/v1/interfaces/{interface_id}` | `app/modules/nodes/router.py` `update_interface()` |  |
| GET | `/api/v1/nodes` | `app/modules/nodes/router.py` `list_nodes()` |  |
| POST | `/api/v1/nodes` | `app/modules/nodes/router.py` `create_node()` |  |
| POST | `/api/v1/nodes/bulk` | `app/modules/nodes/router.py` `bulk_create()` |  |
| DELETE | `/api/v1/nodes/{node_id}` | `app/modules/nodes/router.py` `delete_node()` |  |
| GET | `/api/v1/nodes/{node_id}` | `app/modules/nodes/router.py` `get_node()` |  |
| PATCH | `/api/v1/nodes/{node_id}` | `app/modules/nodes/router.py` `update_node()` |  |
| GET | `/api/v1/nodes/{node_id}/interfaces` | `app/modules/nodes/router.py` `list_interfaces()` |  |
| POST | `/api/v1/nodes/{node_id}/interfaces` | `app/modules/nodes/router.py` `add_interface()` |  |

## ops

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/health/live` | `app/main.py` `live()` | プロセスが生きているか（依存先は見ない）。 |
| GET | `/health/ready` | `app/main.py` `ready()` | リクエストを処理できるか（DB に繋がるか）。 |
| GET | `/metrics` | `app/main.py` `metrics()` | Prometheus 形式のメトリクス（監視システム自体の監視）。 |

## telemetry

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/links/{link_id}/traffic` | `app/modules/telemetry/router.py` `link_traffic()` |  |
| GET | `/api/v1/nodes/{node_id}/kpis` | `app/modules/telemetry/router.py` `node_kpis()` |  |
| POST | `/api/v1/telemetry/node-kpis` | `app/modules/telemetry/router.py` `ingest_kpis()` |  |
| GET | `/api/v1/telemetry/top-links` | `app/modules/telemetry/router.py` `top_links()` | 直近 N 分の平均使用率が高いリンクのランキング（輻輳の早期発見）。 |
| POST | `/api/v1/telemetry/traffic` | `app/modules/telemetry/router.py` `ingest_traffic()` |  |

## topology

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/nodes/{node_id}/impact` | `app/modules/topology/router.py` `impact()` | 「もしこのノードが止まったら」をシミュレーションする。 |
| GET | `/api/v1/nodes/{node_id}/upstream` | `app/modules/topology/router.py` `upstream()` | 上流（z 方向）へ物理リンクをたどる。冗長構成なら複数の経路が出る。 |
| GET | `/api/v1/topology` | `app/modules/topology/router.py` `topology()` |  |
| GET | `/api/v1/topology/path` | `app/modules/topology/router.py` `path()` | 幅優先探索（BFS）で最短経路を探す。リンクは向きを無視して両方向にたどる。 |
