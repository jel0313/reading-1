"""
権限（パーミッション）の定義。

【RBAC（Role-Based Access Control）】
  ユーザー ──(所属)──> ロール ──(持つ)──> パーミッション
- コードでは「ロール名」ではなく「パーミッション」でチェックする。
  例) if role == "manager"  ❌ → ロールが増えるたびに全箇所の修正が必要
      require("product:write") ✅ → ロールと権限の対応表だけ直せばよい
- API キーは「scopes」として、パーミッションの一部だけを持たせる（最小権限の原則）。
"""
from enum import Enum


class Perm(str, Enum):
    SHOP_UPDATE = "shop:update"
    MEMBER_MANAGE = "member:manage"
    PRODUCT_READ = "product:read"
    PRODUCT_WRITE = "product:write"
    INVENTORY_WRITE = "inventory:write"
    ORDER_READ = "order:read"
    ORDER_FULFILL = "order:fulfill"
    ORDER_REFUND = "order:refund"
    COUPON_MANAGE = "coupon:manage"
    WEBHOOK_MANAGE = "webhook:manage"
    APIKEY_MANAGE = "apikey:manage"
    ANALYTICS_READ = "analytics:read"


ALL = set(Perm)

# ショップ内ロール → パーミッション
SHOP_ROLE_PERMISSIONS: dict[str, set[Perm]] = {
    "owner": ALL,
    "manager": ALL - {Perm.MEMBER_MANAGE, Perm.APIKEY_MANAGE, Perm.SHOP_UPDATE},
    "staff": {Perm.PRODUCT_READ, Perm.PRODUCT_WRITE, Perm.INVENTORY_WRITE, Perm.ORDER_READ, Perm.ORDER_FULFILL},
}

# API キーに付与してよい scope（返金やメンバー管理など危険な操作は API キーには許可しない）
API_KEY_ALLOWED_SCOPES: set[Perm] = {
    Perm.PRODUCT_READ, Perm.PRODUCT_WRITE, Perm.INVENTORY_WRITE, Perm.ORDER_READ, Perm.ORDER_FULFILL,
}


def permissions_for_shop_role(role: str | None) -> set[Perm]:
    return SHOP_ROLE_PERMISSIONS.get(role or "", set())
