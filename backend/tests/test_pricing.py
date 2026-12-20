"""金額計算の単体テスト（DB 不要・一瞬で終わる）。純粋関数に切り出した恩恵。"""
from datetime import datetime, timedelta, timezone

import pytest

from app.core.errors import AppError
from app.modules.orders import pricing

CFG = dict(free_shipping_threshold=5000, shipping_fee=500, tax_rate_percent=10)
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def coupon(**kw):
    base = dict(code="SALE", shop_id=1, kind="percent", value=10, max_discount=None, min_subtotal=0, is_active=True,
                starts_at=NOW - timedelta(days=1), ends_at=None, usage_limit=None, used_count=0, per_user_limit=1)
    return {**base, **kw}


def test_shipping_fee_applies_below_threshold():
    a = pricing.calculate(3000, None, **CFG)
    assert (a.subtotal, a.discount, a.shipping_fee, a.tax, a.total) == (3000, 0, 500, 350, 3850)


def test_free_shipping_at_threshold():
    assert pricing.calculate(5000, None, **CFG).shipping_fee == 0


def test_free_shipping_is_judged_after_discount():
    # 5000円 - 10% = 4500円 → 送料がかかる
    assert pricing.calculate(5000, coupon(), **CFG).shipping_fee == 500


def test_percent_discount_rounds_down_and_is_capped():
    assert pricing.coupon_discount(coupon(value=15), 999) == 149  # 149.85 → 149
    assert pricing.coupon_discount(coupon(value=50, max_discount=300), 10000) == 300


def test_fixed_discount_never_exceeds_subtotal():
    assert pricing.coupon_discount(coupon(kind="fixed", value=5000), 1200) == 1200


def test_validate_coupon_reports_all_reasons():
    c = coupon(is_active=False, ends_at=NOW - timedelta(hours=1), min_subtotal=3000)
    with pytest.raises(AppError) as e:
        pricing.validate_coupon(c, shop_id=2, subtotal=1000, user_redemptions=1, now=NOW)
    reasons = {d["reason"] for d in e.value.details}
    assert reasons == {"wrong_shop", "inactive", "expired", "per_user_limit", "min_subtotal"}


def test_validate_coupon_ok():
    pricing.validate_coupon(coupon(), shop_id=1, subtotal=100, user_redemptions=0, now=NOW)
