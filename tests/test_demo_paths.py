"""서비스에 시연 디렉터리가 없는 구성과 LAN 교차 실행 회귀 검사."""

import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import demo


class LauncherPathsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.service = self.root / "external service"
        self.service.mkdir()
        self.compose = self.service / "compose.yml"
        self.compose.touch()
        self.jar = self.root / "other build.jar"
        self.jar.touch()
        self.home = self.root / ".qkok-demo/load"
        demo.initialize(self.home, "load")
        self.enterContext(
            patch.dict(
                os.environ,
                HOME=str(self.root),
                QKOK=str(self.service),
                QKOK_BOOT_JAR=str(self.jar),
                COMPOSE_PROJECT_NAME="foreign",
                SPRING_PROFILES_ACTIVE="local",
            )
        )

    def test_up_uses_only_external_compose_and_jar(self):
        with patch.object(demo.subprocess, "run") as run, patch.object(demo, "ensure_ports_free"):
            run.return_value.stdout = ""
            demo.execute("load", self.home, "up")
        status, up, migrate = run.call_args_list
        self.assertIn("ps", status.args[0])
        command = up.args[0]
        self.assertEqual(command[command.index("-f") + 1], str(self.compose))
        self.assertEqual(command[-2:], ["postgres", "redis"])
        self.assertNotIn("COMPOSE_PROJECT_NAME", up.kwargs["env"])
        self.assertEqual(migrate.args[0], ["java", "-jar", str(self.jar)])
        self.assertEqual(migrate.kwargs["cwd"], self.home)
        self.assertEqual(migrate.kwargs["env"]["SPRING_PROFILES_ACTIVE"], "api")
        self.assertNotIn("MINIO_ROOT_PASSWORD", migrate.kwargs["env"])
        self.assertFalse((self.service / "infra/demo").exists())

    def test_missing_jar_or_root_fails_before_compose(self):
        with patch.object(demo.subprocess, "run") as run:
            for name in ("QKOK", "QKOK_BOOT_JAR"):
                with (
                    patch.dict(os.environ, {name: "relative"}),
                    self.assertRaisesRegex(ValueError, name),
                ):
                    demo.execute("load", self.home, "up")
            self.compose.unlink()
            with self.assertRaises(ValueError):
                demo.execute("load", self.home, "up")
            run.assert_not_called()

    def test_down_does_not_require_jar(self):
        self.jar.unlink()
        with patch.object(demo.subprocess, "run") as run:
            demo.execute("load", self.home, "down")
        self.assertEqual(run.call_args.args[0][-1], "down")

    def test_load_rejects_storage(self):
        with (
            patch("os.umask"),
            patch.object(demo.subprocess, "run") as run,
            self.assertRaises(ValueError),
        ):
            demo.main(["load", "storage"])
        run.assert_not_called()

    def test_existing_services_only_check_unoccupied_ports(self):
        with (
            patch.object(demo, "compose", return_value="postgres"),
            patch.object(demo, "ensure_ports_free", side_effect=ValueError) as ports,
            self.assertRaises(ValueError),
        ):
            demo.execute("load", self.home, "up")
        ports.assert_called_once_with(6379)

    def test_bound_loopback_rejected(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            with self.assertRaises(ValueError):
                demo.ensure_ports_free(other.getsockname()[1])
