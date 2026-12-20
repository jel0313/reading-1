# API エンドポイント一覧

> FastAPI の OpenAPI 定義から自動生成（全 103 本）。詳細は起動後の `/docs`（Swagger UI）で試せます。

## admin

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/admin/audit-logs` | Audit Logs |
| POST | `/api/v1/admin/categories` | Create Category |
| DELETE | `/api/v1/admin/categories/{category_id}` | Delete Category |
| GET | `/api/v1/admin/dashboard` | Dashboard |
| GET | `/api/v1/admin/feature-flags` | Get Flags |
| PUT | `/api/v1/admin/feature-flags/{key}` | Put Flag |
| GET | `/api/v1/admin/jobs` | List Jobs |
| POST | `/api/v1/admin/jobs/{job_id}/retry` | 原因を直した後に、失敗したジョブをもう一度キューに戻す。 |
| GET | `/api/v1/admin/shops` | List Shops |
| POST | `/api/v1/admin/shops/{shop_id}/status` | Set Shop Status |
| GET | `/api/v1/admin/users` | List Users |
| PATCH | `/api/v1/admin/users/{user_id}` | Update User |

## analytics

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/shops/{shop_id}/analytics/sales` | Sales |

## auth

| メソッド | パス | 説明 |
|---|---|---|
| POST | `/api/v1/auth/forgot-password` | Forgot Password |
| POST | `/api/v1/auth/login` | Login |
| POST | `/api/v1/auth/login/mfa` | Login Mfa |
| POST | `/api/v1/auth/logout` | Logout |
| GET | `/api/v1/auth/me` | Me |
| POST | `/api/v1/auth/mfa/disable` | Mfa Disable |
| POST | `/api/v1/auth/mfa/enable` | Mfa Enable |
| POST | `/api/v1/auth/mfa/setup` | Mfa Setup |
| POST | `/api/v1/auth/oauth/{provider}/callback` | Oauth Callback |
| GET | `/api/v1/auth/oauth/{provider}/start` | Oauth Start |
| PUT | `/api/v1/auth/password` | Change Password |
| POST | `/api/v1/auth/refresh` | Refresh |
| POST | `/api/v1/auth/register` | 登録すると確認メールが送られる（開発環境では Mailpit で確認できる）。 |
| POST | `/api/v1/auth/resend-verification` | Resend Verification |
| POST | `/api/v1/auth/reset-password` | Reset Password |
| GET | `/api/v1/auth/sessions` | List Sessions |
| DELETE | `/api/v1/auth/sessions/{session_id}` | Revoke Session |
| POST | `/api/v1/auth/verify-email` | Verify Email |

## cart

| メソッド | パス | 説明 |
|---|---|---|
| DELETE | `/api/v1/cart` | Clear Cart |
| GET | `/api/v1/cart` | Get Cart |
| DELETE | `/api/v1/cart/items/{variant_id}` | Remove Item |
| PUT | `/api/v1/cart/items/{variant_id}` | Set Item |

## catalog

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/categories` | Categories |
| GET | `/api/v1/products` | Search Products |
| GET | `/api/v1/products/{product_id}` | Product Detail |
| GET | `/api/v1/shops/{shop_id}/products` | Shop Products |
| POST | `/api/v1/shops/{shop_id}/products` | Create Product |
| DELETE | `/api/v1/shops/{shop_id}/products/{product_id}` | Delete Product |
| GET | `/api/v1/shops/{shop_id}/products/{product_id}` | Get Shop Product |
| PATCH | `/api/v1/shops/{shop_id}/products/{product_id}` | Update Product |
| POST | `/api/v1/shops/{shop_id}/products/{product_id}/images` | multipart/form-data で画像をアップロード（PNG / JPEG / WebP / GIF, 5MB まで）。 |
| DELETE | `/api/v1/shops/{shop_id}/products/{product_id}/images/{image_id}` | Delete Image |
| POST | `/api/v1/shops/{shop_id}/products/{product_id}/variants` | Add Variant |
| PATCH | `/api/v1/shops/{shop_id}/variants/{variant_id}` | Update Variant |

## coupons

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/shops/{shop_id}/coupons` | List Coupons |
| POST | `/api/v1/shops/{shop_id}/coupons` | Create Coupon |
| PATCH | `/api/v1/shops/{shop_id}/coupons/{coupon_id}` | Update Coupon |

## inventory

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/shops/{shop_id}/inventory` | List Inventory |
| PUT | `/api/v1/shops/{shop_id}/inventory` | 外部の在庫管理システムから API キーで一括同期する想定（X-API-Key ヘッダー）。 |
| POST | `/api/v1/shops/{shop_id}/inventory/{variant_id}/adjust` | Adjust |
| GET | `/api/v1/shops/{shop_id}/inventory/{variant_id}/movements` | Movements |

## notifications

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/notifications` | List Notifications |
| POST | `/api/v1/notifications/read-all` | Mark All Read |
| POST | `/api/v1/notifications/ws-ticket` | Ws Ticket |
| POST | `/api/v1/notifications/{notification_id}/read` | Mark Read |

## ops

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/health/live` | プロセスが生きているか（依存先は見ない）。失敗したらコンテナを再起動する判断に使う。 |
| GET | `/health/ready` | リクエストを受けられるか（DB・Redis に繋がるか）。失敗したらロードバランサが振り分けを止める。 |

## orders

| メソッド | パス | 説明 |
|---|---|---|
| POST | `/api/v1/checkout` | 注文確定。**Idempotency-Key ヘッダー必須**（例: crypto.randomUUID() の値）。 |
| POST | `/api/v1/checkout/preview` | 注文確定前の金額確認（在庫は確保しない）。 |
| GET | `/api/v1/checkouts/{checkout_id}` | Get Checkout |
| GET | `/api/v1/orders` | My Orders |
| GET | `/api/v1/orders/{order_id}` | My Order |
| POST | `/api/v1/orders/{order_id}/cancel` | Cancel Order |
| GET | `/api/v1/shops/{shop_id}/orders` | Shop Orders |
| GET | `/api/v1/shops/{shop_id}/orders/export.csv` | CSV エクスポート（ストリーミング）。 |
| GET | `/api/v1/shops/{shop_id}/orders/{order_id}` | Shop Order |
| POST | `/api/v1/shops/{shop_id}/orders/{order_id}/deliver` | Deliver Order |
| POST | `/api/v1/shops/{shop_id}/orders/{order_id}/process` | Process Order |
| POST | `/api/v1/shops/{shop_id}/orders/{order_id}/refund` | Refund Order |
| POST | `/api/v1/shops/{shop_id}/orders/{order_id}/ship` | Ship Order |

## payments

| メソッド | パス | 説明 |
|---|---|---|
| POST | `/api/v1/checkouts/{checkout_id}/pay` | 決済を開始し、決済ページ（MockPay）の URL を返す。 |
| GET | `/api/v1/mockpay/{ref}` | Mockpay Page |
| POST | `/api/v1/mockpay/{ref}/complete` | 決済ページで「支払う」ボタンを押した、を再現する。数秒後に Webhook が届く。 |
| POST | `/api/v1/payments/webhooks/mockpay` | 決済サービスからの通知を受け取る。ログインは不要だが、HMAC 署名で「本物の決済サービスからか」を検証する。 |

## reviews

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/products/{product_id}/reviews` | List Reviews |
| POST | `/api/v1/products/{product_id}/reviews` | Create Review |
| DELETE | `/api/v1/reviews/{review_id}` | Delete Review |

## shops

| メソッド | パス | 説明 |
|---|---|---|
| POST | `/api/v1/shops` | 出店申請。作成直後は status=pending で、管理者の承認後に active になる。 |
| GET | `/api/v1/shops/by-slug/{slug}` | Public Shop |
| GET | `/api/v1/shops/mine` | My Shops |
| GET | `/api/v1/shops/{shop_id}` | Get Shop |
| PATCH | `/api/v1/shops/{shop_id}` | Update Shop |
| GET | `/api/v1/shops/{shop_id}/api-keys` | List Api Keys |
| POST | `/api/v1/shops/{shop_id}/api-keys` | Create Api Key |
| DELETE | `/api/v1/shops/{shop_id}/api-keys/{key_id}` | Revoke Api Key |
| GET | `/api/v1/shops/{shop_id}/members` | List Members |
| POST | `/api/v1/shops/{shop_id}/members` | Add Member |
| DELETE | `/api/v1/shops/{shop_id}/members/{user_id}` | Remove Member |
| PATCH | `/api/v1/shops/{shop_id}/members/{user_id}` | Update Member |

## users

| メソッド | パス | 説明 |
|---|---|---|
| PATCH | `/api/v1/users/me` | Update Me |
| GET | `/api/v1/users/me/addresses` | List Addresses |
| POST | `/api/v1/users/me/addresses` | Create Address |
| DELETE | `/api/v1/users/me/addresses/{address_id}` | Delete Address |
| PATCH | `/api/v1/users/me/addresses/{address_id}` | Update Address |

## webhooks

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/v1/shops/{shop_id}/webhooks` | List Endpoints |
| POST | `/api/v1/shops/{shop_id}/webhooks` | Create Endpoint |
| DELETE | `/api/v1/shops/{shop_id}/webhooks/{endpoint_id}` | Delete Endpoint |
| PATCH | `/api/v1/shops/{shop_id}/webhooks/{endpoint_id}` | Update Endpoint |
| GET | `/api/v1/shops/{shop_id}/webhooks/{endpoint_id}/deliveries` | Deliveries |
| POST | `/api/v1/shops/{shop_id}/webhooks/{endpoint_id}/test` | 疎通確認用の ping イベントを送る。 |
