import os
import tempfile
import unittest
from pathlib import Path

from app.services.storage_path import (
    REPO_DATA_DIR,
    get_db_path,
    missing_persistent_storage,
    running_on_railway,
)


class GetDbPathTests(unittest.TestCase):
    def setUp(self):
        self._saved = {
            key: os.environ.get(key)
            for key in (
                "DATABASE_PATH",
                "DATA_DIR",
                "RAILWAY_VOLUME_MOUNT_PATH",
                "RAILWAY_ENVIRONMENT",
                "RAILWAY_PROJECT_ID",
                "RAILWAY_SERVICE_ID",
            )
        }
        for key in self._saved:
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_explicit_file(self):
        os.environ["DATABASE_PATH"] = "/data/forma.db"
        self.assertEqual(get_db_path(), Path("/data/forma.db"))

    def test_explicit_directory(self):
        os.environ["DATABASE_PATH"] = "/mnt/vol"
        self.assertEqual(get_db_path(), Path("/mnt/vol/forma.db"))

    def test_data_dir(self):
        os.environ["DATA_DIR"] = "/var/lib/forma"
        self.assertEqual(get_db_path(), Path("/var/lib/forma/forma.db"))

    def test_railway_volume_env(self):
        os.environ["RAILWAY_VOLUME_MOUNT_PATH"] = "/data"
        self.assertEqual(get_db_path(), Path("/data/forma.db"))

    def test_default_is_repo_data(self):
        self.assertEqual(get_db_path(), REPO_DATA_DIR / "forma.db")

    def test_railway_without_volume_is_missing(self):
        os.environ["RAILWAY_ENVIRONMENT"] = "production"
        self.assertTrue(running_on_railway())
        self.assertTrue(missing_persistent_storage())

    def test_railway_with_database_path_is_ok(self):
        os.environ["RAILWAY_ENVIRONMENT"] = "production"
        os.environ["DATABASE_PATH"] = "/data/forma.db"
        self.assertFalse(missing_persistent_storage())

    def test_railway_volume_mount_env_is_ok(self):
        os.environ["RAILWAY_ENVIRONMENT"] = "production"
        os.environ["RAILWAY_VOLUME_MOUNT_PATH"] = "/data"
        self.assertFalse(missing_persistent_storage())

    def test_local_dev_is_not_missing(self):
        self.assertFalse(running_on_railway())
        self.assertFalse(missing_persistent_storage())

    def test_timeweb_database_path_is_not_missing(self):
        os.environ["DATABASE_PATH"] = "/var/lib/forma/forma.db"
        self.assertFalse(running_on_railway())
        self.assertFalse(missing_persistent_storage())
        self.assertEqual(get_db_path(), Path("/var/lib/forma/forma.db"))


class PaymentIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._prev = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(Path(self.tmp.name) / "forma.db")
        from app.services import database as db
        db.init_db()
        self.db = db

    def tearDown(self):
        if self._prev is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._prev
        self.tmp.cleanup()

    def test_retry_same_charge_does_not_extend_twice(self):
        kwargs = dict(
            user_id=42,
            telegram_charge_id="chg_1",
            provider_charge_id="prov_1",
            paid_plan="standard",
            days=30,
            amount=29900,
            currency="RUB",
            payload="sub:standard:30",
        )
        first = self.db.apply_processed_payment(**kwargs)
        second = self.db.apply_processed_payment(**kwargs)
        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["expires_at"], second["expires_at"])
        sub = self.db.get_subscription(42)
        self.assertEqual(sub["plan"], "standard")
        self.assertEqual(sub["expires_at"], first["expires_at"])

    def test_upgrade_to_premium_extends_from_standard(self):
        self.db.apply_processed_payment(
            user_id=7,
            telegram_charge_id="chg_std",
            provider_charge_id="p1",
            paid_plan="standard",
            days=30,
            amount=29900,
            currency="RUB",
            payload="sub:standard:30",
        )
        upgraded = self.db.apply_processed_payment(
            user_id=7,
            telegram_charge_id="chg_prem",
            provider_charge_id="p2",
            paid_plan="premium",
            days=30,
            amount=49900,
            currency="RUB",
            payload="sub:premium:30",
        )
        self.assertEqual(upgraded["plan"], "premium")
        self.assertFalse(upgraded["duplicate"])
        sub = self.db.get_subscription(7)
        self.assertEqual(sub["plan"], "premium")
        self.assertEqual(sub["expires_at"], upgraded["expires_at"])


if __name__ == "__main__":
    unittest.main()
