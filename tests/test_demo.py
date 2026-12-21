"""외부 서비스와 Docker 없이 실행하는 시연 실행기 회귀 테스트."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import demo


class DemoTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.home = self.root / "show"
        (self.root / "compose.yml").touch()
        jar = self.root / "external.jar"
        jar.touch()
        paths = patch.dict(os.environ, QKOK=str(self.root), QKOK_BOOT_JAR=str(jar))
        paths.start()
        self.addCleanup(paths.stop)
        demo.initialize(self.home, "show")
        self.home.chmod(0o700)
        self.values = demo.settings(self.home)
        self.values.update({name: f"demo-{name}" for name in demo.SHOW if name != "HTTPS_PROXY"})
        self.issuer = self.home / ".qkok-demo-issuer"
        self.issuer.mkdir()
        for name in ("public.json", "private.pem", "verify.properties", "api-sign.properties"):
            self.file(self.issuer / name, "test")
        self.file(self.issuer / "binding", f"instance\n{demo.ORIGIN}\nkey\n")
        self.file(self.home / "storage.json", json.dumps({x: f"demo-{x}" for x in demo.STORAGE}))

    def file(self, path, data):
        path.write_text(data)
        path.chmod(0o600)

    def roles(self, mode="show"):
        return demo.roles(mode, self.home, self.values, "instance")

    def test_init_preserves_existing_secrets(self):
        old = demo.settings(self.home)
        with self.assertRaises(FileExistsError):
            demo.initialize(self.home, "show")
        self.assertEqual(old, demo.settings(self.home))

    def test_untrusted_file_and_duplicate_fields_fail(self):
        path = self.home / "settings.env"
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            demo.settings(self.home)
        self.file(path, "DB_PASSWORD=x\nDB_PASSWORD=y\n")
        with self.assertRaises(ValueError):
            demo.settings(self.home)

    def test_issuer_must_match_database_and_origin(self):
        for binding in ("other\n" + demo.ORIGIN, "instance\nhttps://localhost:8888"):
            self.file(self.issuer / "binding", binding)
            with self.assertRaises(ValueError):
                self.roles("load")

    def test_role_boundaries(self):
        roles = self.roles()
        self.assertEqual(set(roles), {"api", "chat", "persister", "classifier", "push"})
        for name, env in roles.items():
            self.assertEqual("GMS_KEY" in env, name == "classifier")
            self.assertEqual("S3_SECRET_KEY" in env, name in {"api", "persister"})
            self.assertEqual("VAPID_PRIVATE_KEY" in env, name in {"api", "push"})
            self.assertEqual("api-sign.properties" in str(env), name == "api")
            self.assertEqual("QKOK_AUTH_GOOGLE_CLIENTSECRET" in env, name == "api")
            self.assertNotIn("MINIO_ROOT_PASSWORD", env)
            self.assertEqual(env["FLYWAY_ENABLED"], "false")
        self.assertEqual(roles["chat"]["QKOK_CHAT_ALLOWEDORIGINS"], demo.ORIGIN)
        self.assertEqual(roles["push"]["SPRING_MAIN_KEEP_ALIVE"], "true")
        self.assertEqual(roles["api"]["S3_ENDPOINT"], "http://127.0.0.1:9000")
        self.assertEqual(roles["api"]["S3_BUCKET"], "qkok-demo-coupons")

    def test_load_ignores_shell_secrets_and_show_settings(self):
        with patch.dict(
            os.environ,
            {
                "GMS_KEY": "secret",
                "SPRING_APPLICATION_JSON": "other",
                "JAVA_TOOL_OPTIONS": "extra",
                "AWS_PROFILE": "production",
            },
        ):
            (self.home / "storage.json").unlink()
            roles = self.roles("load")
            self.assertNotIn("push", roles)
            for config in roles.values():
                env = demo.environment() | config
                self.assertEqual(env["GMS_ENABLED"], "false")
                self.assertEqual(env["COUPON_STORAGE_ENABLED"], "false")
                for key in (
                    "GMS_KEY",
                    "VAPID_PRIVATE_KEY",
                    "SPRING_APPLICATION_JSON",
                    "JAVA_TOOL_OPTIONS",
                    "AWS_PROFILE",
                    "S3_ACCESS_KEY",
                ):
                    self.assertNotIn(key, env)

    def test_show_requires_real_configuration(self):
        for field in (*demo.GOOGLE, *demo.VAPID, "GMS_KEY"):
            with (
                self.subTest(field),
                patch.dict(self.values, {field: ""}),
                self.assertRaisesRegex(ValueError, field),
            ):
                self.roles()

    def test_proxy_and_external_key_must_be_explicit(self):
        self.values.update(GMS_KEY="@env", HTTPS_PROXY="http://proxy:8080")
        with patch.dict(os.environ, {"GMS_KEY": "external"}):
            roles = self.roles()
            self.assertEqual(roles["classifier"]["GMS_KEY"], "external")
            self.assertNotIn("JAVA_TOOL_OPTIONS", roles["chat"])
            self.values["HTTPS_PROXY"] = "http://user:secret@proxy:8080"
            with self.assertRaisesRegex(ValueError, "HTTPS_PROXY"):
                self.roles()

    def test_infra_separate_projects_and_no_volume_deletion(self):
        with patch("qkok_traffic_generator.demo.subprocess.run") as run:
            for mode in ("load", "show"):
                demo.execute(mode, self.home, "down")
                cmd = run.call_args.args[0]
                self.assertIn(f"qkok-demo-{mode}", cmd)
                self.assertEqual(cmd[-1], "down")
                self.assertNotIn("-v", cmd)
                self.assertNotIn("GMS_KEY", run.call_args.kwargs["env"])

    def test_modes_cannot_swap_infra_while_running(self):
        with (
            demo.exclusive(self.home),
            self.assertRaises(RuntimeError),
            demo.exclusive(self.home.parent / "load"),
        ):
            self.fail("동시에 실행됨")

    def test_worker_failure_stops_siblings(self):
        with patch("qkok_traffic_generator.demo.subprocess.Popen") as spawn:
            from unittest.mock import Mock

            api, worker = Mock(), Mock()
            api.poll.return_value = None
            worker.poll.return_value = 1
            spawn.side_effect = [api, worker]
            with (
                self.assertRaisesRegex(RuntimeError, "push"),
                demo.running(self.home, {"api": {}, "push": {}}),
            ):
                self.fail("실패한 워커가 준비 상태로 보고됨")
            api.terminate.assert_called_once()
            api.wait.assert_called_once()
            worker.wait.assert_called_once()
