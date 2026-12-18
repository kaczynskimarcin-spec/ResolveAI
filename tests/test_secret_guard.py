import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.check_secrets import is_env_file

CHECKER = Path(__file__).resolve().parents[1] / "scripts" / "check_secrets.py"


class SecretGuardTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.run_git("init", "-q")
        self.environment = dict(os.environ, OPENAI_API_KEY="")

    def run_git(self, *arguments):
        subprocess.run(["git", *arguments], cwd=self.root, check=True, capture_output=True)

    def stage(self, name, contents):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        self.run_git("add", "-f", "--", name)

    def check(self):
        return subprocess.run(
            [sys.executable, str(CHECKER)], cwd=self.root, env=self.environment,
            capture_output=True, text=True, timeout=10,
        )

    def test_environment_paths_and_backups_are_protected(self):
        for name in (".env", ".env.local", ".env.bak", "config/.env.production"):
            with self.subTest(name=name):
                self.assertTrue(is_env_file(name))
        self.assertFalse(is_env_file(".env.example"))

    def test_force_added_env_is_blocked(self):
        self.stage(".env", "OPENAI_API_KEY=\n")
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("protected environment file", result.stderr)

    def test_api_key_in_any_file_is_blocked_without_echoing_it(self):
        secret = "sk-" + "x" * 40
        self.stage("notes.txt", secret)
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(secret, result.stdout + result.stderr)

    def test_exact_local_key_is_blocked_even_without_standard_prefix(self):
        secret = "custom-" + "credential" * 4
        (self.root / ".env").write_text(f'OPENAI_API_KEY="{secret}"\n', encoding="utf-8")
        self.stage("notes.txt", secret)
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(secret, result.stdout + result.stderr)

    def test_empty_example_is_allowed(self):
        self.stage(".env.example", "OPENAI_API_KEY=\nOPENAI_MODEL=\n")
        self.assertEqual(self.check().returncode, 0)

    def test_automation_credentials_are_blocked_without_echoing_them(self):
        for name in ("AUTOMATION_TOKEN", "DEMO_AUTOMATION_TOKEN"):
            with self.subTest(name=name):
                secret = "fake-" + name.lower() + "-" + "credential" * 4
                (self.root / ".env").write_text(f'{name}="{secret}"\n', encoding="utf-8")
                self.stage("workflow.json", secret)
                result = self.check()
                self.assertEqual(result.returncode, 1)
                self.assertNotIn(secret, result.stdout + result.stderr)

    def test_invalid_key_assignment_blocks_commit_without_echoing_it(self):
        secret = "custom-" + "credential" * 4
        (self.root / ".env").write_text(f'OPENAI_API_KEY="{secret}\n', encoding="utf-8")
        self.stage("notes.txt", "Safe staged content")
        result = self.check()
        self.assertEqual(result.returncode, 2)
        self.assertIn("validation could not be completed", result.stderr)
        self.assertNotIn(secret, result.stdout + result.stderr)

    def test_key_from_environment_is_blocked_without_echoing_it(self):
        secret = "environment-" + "credential" * 4
        self.environment["OPENAI_API_KEY"] = secret
        self.stage("notes.txt", secret)
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(secret, result.stdout + result.stderr)

    def test_scans_index_instead_of_working_tree(self):
        self.stage("notes.txt", "Safe staged content")
        secret = "sk-" + "y" * 40
        (self.root / "notes.txt").write_text(secret, encoding="utf-8")
        self.assertEqual(self.check().returncode, 0)
        self.run_git("add", "notes.txt")
        self.assertEqual(self.check().returncode, 1)


if __name__ == "__main__":
    unittest.main()
