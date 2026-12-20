# API エンドポイント一覧

> FastAPI のルート定義から自動生成（全 70 本）。起動後の http://localhost:8000/docs（Swagger UI）で実際に試せます。
> 「処理する関数」から、そのリクエストを受けるコードへたどれます。

## admin

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/admin/api-keys` | `app/controllers/admin_controller.py` `list_keys()` | API キーの一覧（キーそのものは表示できない）。 |
| POST | `/api/v1/admin/api-keys` | `app/controllers/admin_controller.py` `create_key()` | API キーを発行する。平文のキー（key）はこのレスポンスの 1 回だけ。 |
| DELETE | `/api/v1/admin/api-keys/{key_id}` | `app/controllers/admin_controller.py` `revoke_key()` | API キーを失効させる。以後このキーのリクエストは 401。 |
| GET | `/api/v1/admin/audit-logs` | `app/controllers/admin_controller.py` `audit_logs()` | 監査ログ（新しい順・カーソル方式のページング）。 |
| GET | `/api/v1/admin/users` | `app/controllers/admin_controller.py` `list_users()` | 利用者の一覧。 |
| POST | `/api/v1/admin/users` | `app/controllers/admin_controller.py` `create_user()` | 利用者を作る（パスワードの強さも検査する）。 |
| PATCH | `/api/v1/admin/users/{user_id}` | `app/controllers/admin_controller.py` `update_user()` | 名前・ロール・有効/無効を変える。無効にすると、その人のログインはすぐ切れる。 |
| GET | `/api/v1/thresholds` | `app/controllers/admin_controller.py` `list_thresholds()` | しきい値の一覧。 |
| PUT | `/api/v1/thresholds/{metric}` | `app/controllers/admin_controller.py` `put_threshold()` | PUT = 「この値で丸ごと置き換える」。同じリクエストを何回送っても結果は同じ（冪等）。 |

## alarms

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/alarm-types` | `app/controllers/alarm_controller.py` `alarm_types()` | アラーム種別の一覧（既定の重要度・ノード用かリンク用か・根本原因になる種別か）。 |
| GET | `/api/v1/alarms` | `app/controllers/alarm_controller.py` `list_alarms()` | アラームの一覧（カーソル方式のページング）。次のページは next_cursor を cursor に付けて呼ぶ。 |
| POST | `/api/v1/alarms` | `app/controllers/alarm_controller.py` `raise_alarm()` | アラームを発報する。新規なら 201 + Location、既存に集約されたなら 200（同じものを何度送っても行が増えない）。 |
| POST | `/api/v1/alarms/ack` | `app/controllers/alarm_controller.py` `bulk_ack()` | まとめて確認（ACK）する。確認＝「担当者が把握した」印で、障害が直ったわけではない。 |
| POST | `/api/v1/alarms/batch` | `app/controllers/alarm_controller.py` `batch()` | EMS がまとめて送る用。1 件ごとの結果を返す（全部成功なら 200、失敗があれば 207）。 |
| POST | `/api/v1/alarms/clear` | `app/controllers/alarm_controller.py` `clear_by_source()` | 設備＋種別で発生中のアラームを復旧させる（EMS からの復旧通知）。 |
| GET | `/api/v1/alarms/export.csv` | `app/controllers/alarm_controller.py` `export_csv()` | 同じ検索条件で CSV を返す（Content-Type が JSON ではなく text/csv のレスポンスの例）。 |
| GET | `/api/v1/alarms/{alarm_id}` | `app/controllers/alarm_controller.py` `get_alarm()` | アラームの詳細（履歴・根本原因・このアラームが原因の派生アラーム）。 |
| POST | `/api/v1/alarms/{alarm_id}/ack` | `app/controllers/alarm_controller.py` `ack()` | 確認（ACK）する。 |
| POST | `/api/v1/alarms/{alarm_id}/clear` | `app/controllers/alarm_controller.py` `manual_clear()` | 手動復旧（装置からの復旧通知が来ない場合など）。復旧済みなら 409。 |
| POST | `/api/v1/alarms/{alarm_id}/comments` | `app/controllers/alarm_controller.py` `comment()` | 対応メモを履歴に残す。 |
| POST | `/api/v1/alarms/{alarm_id}/unack` | `app/controllers/alarm_controller.py` `unack()` | 確認を取り消す。 |

## auth

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| POST | `/api/v1/auth/login` | `app/controllers/auth_controller.py` `login()` | フォーム形式（username=メール, password）。/docs の Authorize ボタンからも使える。 |
| POST | `/api/v1/auth/logout` | `app/controllers/auth_controller.py` `logout()` | このログインの系列を無効化し、Cookie を消す。 |
| GET | `/api/v1/auth/me` | `app/controllers/auth_controller.py` `me()` | ログイン中の利用者と、その人が持つ権限の一覧。 |
| PUT | `/api/v1/auth/password` | `app/controllers/auth_controller.py` `change_password()` | パスワード変更。他の端末のログインもすべて無効になる。 |
| POST | `/api/v1/auth/refresh` | `app/controllers/auth_controller.py` `refresh()` | Cookie のリフレッシュトークンを、新しいアクセストークン＋リフレッシュトークンに交換する。 |

## dashboard

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/dashboard` | `app/controllers/dashboard_controller.py` `dashboard()` | トップ画面に必要な集計をまとめて返す（画面の部品ごとに API を分けると、毎回何往復も必要になる）。 |

## facilities

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/areas` | `app/controllers/facility_controller.py` `list_areas()` | エリアの一覧（局舎数・ノード数つき）。 |
| POST | `/api/v1/areas` | `app/controllers/facility_controller.py` `create_area()` | エリアを作る。コードが重複していれば 409 DUPLICATE_CODE。 |
| DELETE | `/api/v1/areas/{area_id}` | `app/controllers/facility_controller.py` `delete_area()` | エリアを消す。局舎が残っていれば 409 AREA_HAS_SITES。 |
| PATCH | `/api/v1/areas/{area_id}` | `app/controllers/facility_controller.py` `update_area()` | エリアの名前を変える。 |
| GET | `/api/v1/sites` | `app/controllers/facility_controller.py` `list_sites()` | 局舎の一覧。全件数は本文の total と X-Total-Count ヘッダーの両方で返す。 |
| POST | `/api/v1/sites` | `app/controllers/facility_controller.py` `create_site()` | 局舎を作る。存在しないエリアなら 404 AREA_NOT_FOUND。 |
| DELETE | `/api/v1/sites/{site_id}` | `app/controllers/facility_controller.py` `delete_site()` | 局舎を消す。ノードが残っていれば 409 SITE_HAS_NODES。 |
| GET | `/api/v1/sites/{site_id}` | `app/controllers/facility_controller.py` `get_site()` | 局舎を 1 件。 |
| PATCH | `/api/v1/sites/{site_id}` | `app/controllers/facility_controller.py` `update_site()` | 局舎の一部の項目を変える（送った項目だけ変わる）。 |

## links

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/link-types` | `app/controllers/link_controller.py` `link_types()` | どのリンク種別でどのノード種別をつなげるか（画面のプルダウン用）。 |
| GET | `/api/v1/links` | `app/controllers/link_controller.py` `list_links()` | リンクの一覧（最新の使用率つき）。 |
| POST | `/api/v1/links` | `app/controllers/link_controller.py` `create_link()` | リンクを登録する（種別と装置の組み合わせ・容量・インターフェースの空きを検証）。 |
| DELETE | `/api/v1/links/{link_id}` | `app/controllers/link_controller.py` `delete_link()` | リンクを消す。 |
| GET | `/api/v1/links/{link_id}` | `app/controllers/link_controller.py` `get_link()` | リンクの詳細（ETag つき。変わっていなければ 304）。 |
| PATCH | `/api/v1/links/{link_id}` | `app/controllers/link_controller.py` `update_link()` | リンクの一部を変える。If-Match（取得時の ETag）が必須（楽観ロック）。 |

## masks

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/masks` | `app/controllers/mask_controller.py` `list_masks()` | マスクの一覧。status=current（既定）は「実施中 + 予定」。 |
| POST | `/api/v1/masks` | `app/controllers/mask_controller.py` `create_mask()` | マスクを登録する。 |
| POST | `/api/v1/masks/preview` | `app/controllers/mask_controller.py` `preview()` | 登録したら何が隠れるかを確認する（お試し実行。何も保存しない）。 |
| GET | `/api/v1/masks/{mask_id}` | `app/controllers/mask_controller.py` `get_mask()` | マスクを 1 件。 |
| PATCH | `/api/v1/masks/{mask_id}` | `app/controllers/mask_controller.py` `update_mask()` | 終了時刻・理由を変える。終わったマスクは 409 MASK_ALREADY_ENDED。 |
| POST | `/api/v1/masks/{mask_id}/cancel` | `app/controllers/mask_controller.py` `cancel_mask()` | マスクを取り消す（隠れていたアラームがすぐ一覧に出る）。 |

## nodes

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| DELETE | `/api/v1/interfaces/{interface_id}` | `app/controllers/node_controller.py` `delete_interface()` | インターフェースを消す。リンクがつながっていれば 409 INTERFACE_IN_USE。 |
| PATCH | `/api/v1/interfaces/{interface_id}` | `app/controllers/node_controller.py` `update_interface()` | 速度・説明を変える。リンクの容量より遅くはできない（422 INTERFACE_SPEED_TOO_LOW）。 |
| GET | `/api/v1/nodes` | `app/controllers/node_controller.py` `list_nodes()` | ノードの一覧（絞り込み・並び替え・ページング）。 |
| POST | `/api/v1/nodes` | `app/controllers/node_controller.py` `create_node()` | ノードを登録する（インターフェースも同時に登録できる）。 |
| POST | `/api/v1/nodes/bulk` | `app/controllers/node_controller.py` `bulk_create()` | まとめて登録する。全件成功なら 201、一部失敗なら 207（Multi-Status: 「行ごとに結果が違う」ことを表す）。 |
| DELETE | `/api/v1/nodes/{node_id}` | `app/controllers/node_controller.py` `delete_node()` | ノードを消す。リンクがつながっていれば 409 NODE_HAS_LINKS。 |
| GET | `/api/v1/nodes/{node_id}` | `app/controllers/node_controller.py` `get_node()` | ノードの詳細。If-None-Match が今の ETag と同じなら 304（本文なし）。 |
| PATCH | `/api/v1/nodes/{node_id}` | `app/controllers/node_controller.py` `update_node()` | ノードの一部を変える。If-Match（取得時の ETag）が必須（楽観ロック）。 |
| GET | `/api/v1/nodes/{node_id}/interfaces` | `app/controllers/node_controller.py` `list_interfaces()` | ノードのインターフェース一覧（つながっているリンク・対向ノードつき）。 |
| POST | `/api/v1/nodes/{node_id}/interfaces` | `app/controllers/node_controller.py` `add_interface()` | インターフェースを追加する。 |

## ops

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/health/live` | `app/main.py` `live()` | プロセスが生きているか（依存先は見ない）。 |
| GET | `/health/ready` | `app/main.py` `ready()` | リクエストを処理できるか（DB に繋がるか）。 |
| GET | `/metrics` | `app/main.py` `metrics()` | Prometheus 形式のメトリクス（監視システム自体の監視）。 |

## telemetry

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/links/{link_id}/traffic` | `app/controllers/telemetry_controller.py` `link_traffic()` | リンクのトラフィックの時系列と、期間の集計（最大・平均・95 パーセンタイル）。 |
| GET | `/api/v1/nodes/{node_id}/kpis` | `app/controllers/telemetry_controller.py` `node_kpis()` | ノードの KPI の時系列。 |
| POST | `/api/v1/telemetry/node-kpis` | `app/controllers/telemetry_controller.py` `ingest_kpis()` | ノードの KPI をまとめて取り込む。 |
| GET | `/api/v1/telemetry/top-links` | `app/controllers/telemetry_controller.py` `top_links()` | 直近 N 分の平均使用率が高いリンクのランキング（輻輳の早期発見）。 |
| POST | `/api/v1/telemetry/traffic` | `app/controllers/telemetry_controller.py` `ingest_traffic()` | リンクのトラフィックをまとめて取り込む（再送しても重複しない）。しきい値を超えたらアラームを発報する。 |

## topology

| メソッド | パス | 処理する関数 | 説明 |
|---|---|---|---|
| GET | `/api/v1/nodes/{node_id}/impact` | `app/controllers/topology_controller.py` `impact()` | 「もしこのノードが止まったら」をシミュレーションする（実際には何も止めない）。 |
| GET | `/api/v1/nodes/{node_id}/upstream` | `app/controllers/topology_controller.py` `upstream()` | 上流（z 方向）へ物理リンクをたどる。冗長構成なら複数の経路が出る。 |
| GET | `/api/v1/topology` | `app/controllers/topology_controller.py` `topology()` | ネットワーク図用のノードとリンク。include_logical=false で論理リンク（N2/N3/S1/X2/Xn）を除く。 |
| GET | `/api/v1/topology/path` | `app/controllers/topology_controller.py` `path()` | 2 ノード間の最短経路（幅優先探索）。つながっていなければ 404 NO_PATH。 |
