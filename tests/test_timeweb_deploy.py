import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TimewebDeployFilesTests(unittest.TestCase):
    def test_systemd_unit_uses_persistent_sqlite(self):
        unit = (ROOT / "deploy" / "forma-bot.service").read_text(encoding="utf-8")
        self.assertIn("DATABASE_PATH=/var/lib/forma/forma.db", unit)
        self.assertIn("Restart=always", unit)
        self.assertIn("WorkingDirectory=/opt/forma-bot", unit)
        self.assertIn("python -m app.main", unit)

    def test_backup_script_copies_sqlite(self):
        script = (ROOT / "deploy" / "backup-db.sh").read_text(encoding="utf-8")
        self.assertIn("/var/lib/forma/forma.db", script)
        self.assertIn("/var/lib/forma/backup", script)

    def test_readme_documents_railway_volume_and_health(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("/data/forma.db", readme)
        self.assertIn("8080", readme)
        self.assertIn("/health", readme)
        self.assertIn("python -m app.main", readme)
        self.assertIn("python -m unittest discover -s tests -v", readme)
        self.assertNotIn("systemctl enable --now forma-bot", readme)
        self.assertNotIn("Stop на Railway", readme)


if __name__ == "__main__":
    unittest.main()
