"""
金額計算（純粋関数）。

【なぜ分けるのか】
DB にも HTTP にも依存しない「入力 → 出力」だけの関数にしておくと、
- 単体テストが一瞬で書ける（tests/test_pricing.py）
- 計算ルール（送料・税率・端数処理）の変更箇所が 1 か所に集まる

【お金の扱いのルール】
- float は使わない（0.1 + 0.2 = 0.30000000000000004 になる）。日本円は整数で持つ。
- 端数処理（切り捨て/四捨五入）を明示的に決める。ここでは割引・税とも切り捨て。
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.errors import AppError, ErrorCode


@dataclass(frozen=True)
class Amounts:
    subtotal: int
    discount: int
    shipping_fee: int
    tax: int

    @property
    def total(self) -> int:
        return self.subtotal - self.discount + self.shipping_fee + self.tax


def coupon_discount(coupon: dict[str, Any] | None, subtotal: int) -> int:
    if coupon is None:
        return 0
    if coupon["kind"] == "percent":
        d = subtotal * coupon["value"] // 100  # 整数演算で切り捨て
        if coupon.get("max_discount") is not None:
            d = min(d, coupon["max_discount"])
    else:
        d = coupon["value"]
    return min(d, subtotal)  # 割引で小計がマイナスにならないように


def calculate(subtotal: int, coupon: dict[str, Any] | None, *, free_shipping_threshold: int,
              shipping_fee: int, tax_rate_percent: int) -> Amounts:
    discount = coupon_discount(coupon, subtotal)
    after_discount = subtotal - discount
    shipping = 0 if after_discount >= free_shipping_threshold else shipping_fee
    tax = (after_discount + shipping) * tax_rate_percent // 100
    return Amounts(subtotal=subtotal, discount=discount, shipping_fee=shipping, tax=tax)


def validate_coupon(coupon: dict[str, Any], *, shop_id: int, subtotal: int, user_redemptions: int,
                    now: datetime | None = None) -> None:
    """使えない理由を details に入れて返す（ユーザーに「あと○円で使えます」等を表示できる）。"""
    now = now or datetime.now(timezone.utc)
    reasons = []
    if coupon["shop_id"] != shop_id:
        reasons.append({"reason": "wrong_shop", "message": "このショップの商品には使えないクーポンです。"})
    if not coupon["is_active"]:
        reasons.append({"reason": "inactive", "message": "このクーポンは無効です。"})
    if coupon["starts_at"] > now:
        reasons.append({"reason": "not_started", "message": "クーポンの利用期間前です。"})
    if coupon["ends_at"] is not None and coupon["ends_at"] <= now:
        reasons.append({"reason": "expired", "message": "クーポンの有効期限が切れています。"})
    if coupon["usage_limit"] is not None and coupon["used_count"] >= coupon["usage_limit"]:
        reasons.append({"reason": "usage_limit", "message": "クーポンの利用上限に達しました。"})
    if user_redemptions >= coupon["per_user_limit"]:
        reasons.append({"reason": "per_user_limit", "message": "このクーポンは既に利用済みです。"})
    if subtotal < coupon["min_subtotal"]:
        reasons.append({"reason": "min_subtotal", "message": f"あと{coupon['min_subtotal'] - subtotal}円以上の購入で利用できます。"})
    if reasons:
        raise AppError(ErrorCode.COUPON_INVALID, details=[{"code": coupon["code"], **r} for r in reasons])
