import unittest
from datetime import datetime, timedelta

from app.services.billing import (
    can_purchase,
    compute_next_subscription,
    format_rub,
    parse_invoice_payload,
    validate_pre_checkout,
)


NOW = datetime(2026, 12, 7, 12, 0, 0)
PRICES = {"standard": 29900, "premium": 49900}


class FormatRubTests(unittest.TestCase):
    def test_whole_rubles(self):
        self.assertEqual(format_rub(29900), "299")
        self.assertEqual(format_rub(49900), "499")

    def test_fractional(self):
        self.assertEqual(format_rub(29950), "299,50")


class PayloadTests(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(parse_invoice_payload("sub:premium:30"), ("premium", 30))

    def test_rejects_garbage(self):
        self.assertIsNone(parse_invoice_payload("nope"))
        self.assertIsNone(parse_invoice_payload("sub:gold:30"))
        self.assertIsNone(parse_invoice_payload("sub:standard:0"))
        self.assertIsNone(parse_invoice_payload(""))


class SubscriptionMathTests(unittest.TestCase):
    def test_new_purchase_from_now(self):
        plan, expires = compute_next_subscription(None, "standard", 30, now=NOW)
        self.assertEqual(plan, "standard")
        self.assertEqual(expires, (NOW + timedelta(days=30)).isoformat())

    def test_extend_from_remaining_term(self):
        current = {"plan": "standard", "expires_at": (NOW + timedelta(days=10)).isoformat()}
        plan, expires = compute_next_subscription(current, "standard", 30, now=NOW)
        self.assertEqual(plan, "standard")
        self.assertEqual(expires, (NOW + timedelta(days=40)).isoformat())

    def test_upgrade_keeps_remaining_time(self):
        current = {"plan": "standard", "expires_at": (NOW + timedelta(days=10)).isoformat()}
        plan, expires = compute_next_subscription(current, "premium", 30, now=NOW)
        self.assertEqual(plan, "premium")
        self.assertEqual(expires, (NOW + timedelta(days=40)).isoformat())

    def test_paid_standard_does_not_downgrade_premium(self):
        current = {"plan": "premium", "expires_at": (NOW + timedelta(days=5)).isoformat()}
        plan, expires = compute_next_subscription(current, "standard", 30, now=NOW)
        self.assertEqual(plan, "premium")
        self.assertEqual(expires, (NOW + timedelta(days=35)).isoformat())

    def test_expired_premium_can_buy_standard(self):
        current = {"plan": "premium", "expires_at": (NOW - timedelta(days=1)).isoformat()}
        self.assertTrue(can_purchase(current, "standard", now=NOW))
        plan, _ = compute_next_subscription(current, "standard", 30, now=NOW)
        self.assertEqual(plan, "standard")

    def test_active_premium_cannot_buy_standard(self):
        current = {"plan": "premium", "expires_at": (NOW + timedelta(days=5)).isoformat()}
        self.assertFalse(can_purchase(current, "standard", now=NOW))
        self.assertTrue(can_purchase(current, "premium", now=NOW))


class PreCheckoutTests(unittest.TestCase):
    def test_amount_mismatch(self):
        ok, err = validate_pre_checkout(
            "sub:standard:30", "RUB", 1, PRICES, None, now=NOW,
        )
        self.assertFalse(ok)
        self.assertIn("Сумма", err)

    def test_ok_new_standard(self):
        ok, err = validate_pre_checkout(
            "sub:standard:30", "RUB", 29900, PRICES, None, now=NOW,
        )
        self.assertTrue(ok)
        self.assertEqual(err, "")

    def test_blocks_standard_while_premium(self):
        current = {"plan": "premium", "expires_at": (NOW + timedelta(days=5)).isoformat()}
        ok, err = validate_pre_checkout(
            "sub:standard:30", "RUB", 29900, PRICES, current, now=NOW,
        )
        self.assertFalse(ok)
        self.assertIn("Премиум", err)


if __name__ == "__main__":
    unittest.main()
