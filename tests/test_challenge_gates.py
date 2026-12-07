import unittest

from app.services.challenge_gates import has_required_menu, missing_menu_alert


class ChallengeMenuGateTests(unittest.TestCase):
    def test_day2_accepts_menu_from_day1(self):
        menu = "2026-12-01T10:00:00"
        day2_started = "2026-12-01T18:00:00"
        self.assertTrue(has_required_menu("d2_menu_pending", menu, day2_started))

    def test_day3_accepts_same_three_day_menu(self):
        menu = "2026-12-01T10:00:00"
        day3_started = "2026-12-03T09:00:00"
        self.assertTrue(has_required_menu("d3_menu_pending", menu, day3_started))

    def test_day1_requires_menu_after_step_start(self):
        self.assertFalse(
            has_required_menu(
                "d1_menu_pending",
                "2026-12-01T10:00:00",
                "2026-12-01T12:00:00",
            )
        )
        self.assertTrue(
            has_required_menu(
                "d1_menu_pending",
                "2026-12-01T12:01:00",
                "2026-12-01T12:00:00",
            )
        )

    def test_no_menu_blocks_every_day(self):
        self.assertFalse(has_required_menu("d1_menu_pending", None, "2026-12-01T12:00:00"))
        self.assertFalse(has_required_menu("d2_menu_pending", None, "2026-12-02T12:00:00"))
        self.assertFalse(has_required_menu("d3_menu_pending", None, "2026-12-03T12:00:00"))

    def test_day2_alert_does_not_ask_for_new_generation(self):
        text = missing_menu_alert("d2_menu_pending")
        self.assertNotIn("текущего шага", text)


if __name__ == "__main__":
    unittest.main()
