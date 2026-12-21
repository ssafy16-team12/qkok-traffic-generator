import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import lan, lan_server


class LanServerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "output"
        self.server, self.client = "192.168.50.10", "192.168.50.11"

    def test_setup(self):
        lan_server.prepare(self.path, self.server, self.client)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o700)
        key = self.path / "qkok-load.key"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        public = self.path / "qkok-load.crt"
        lan.select_target("lan", self.server, public, {})
        subprocess.run(
            [
                "openssl",
                "verify",
                "-CAfile",
                str(public),
                "-verify_hostname",
                lan.HOST,
                str(public),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        nginx = (self.path / "nginx.conf").read_text()
        self.assertIn("listen 192.168.50.10:58443 ssl", nginx)
        self.assertIn("allow 192.168.50.11;\n        deny all;", nginx)
        self.assertIn("access_log off;", nginx)
        self.assertIn("location = /ws", nginx)
        self.assertNotIn("location /api/", nginx)
        with self.assertRaises(FileExistsError):
            lan_server.prepare(self.path, self.server, self.client)

    def test_reject_before_write(self):
        for server, client in [
            (self.server, self.server),
            ("0.0.0.0", self.client),
            (self.server, "8.8.8.8"),
            (self.server, self.client + "; allow all;"),
        ]:
            with self.assertRaises(ValueError):
                lan_server.prepare(self.path, server, client)
        (self.path.parent / ".git").write_text("gitdir: elsewhere")
        with self.assertRaises(ValueError):
            lan_server.prepare(self.path, self.server, self.client)
        self.assertFalse(self.path.exists())

    def test_server_report(self):
        with (
            patch.object(lan_server, "traffic", side_effect=[(1, 2), (10, 22), (20, 42)]),
            patch.object(lan_server.time, "sleep"),
        ):
            lan_server.monitor("enp1s0", 2, {"chat": os.getpid()}, self.path)
        rows = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual([(row["rx_bytes"], row["tx_bytes"]) for row in rows], [(9, 20), (19, 40)])
        self.assertEqual(rows[1]["host"], "server")
        self.assertEqual(set(rows[1]["processes"]), {"monitor", "chat"})
        self.assertNotIn("loopback_tx_bytes", rows[0])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with (
            patch.object(lan_server, "traffic", return_value=(0, 0)),
            self.assertRaises(FileExistsError),
        ):
            lan_server.monitor("enp1s0", 2, {"chat": os.getpid()}, self.path)

    def test_monitor_input(self):
        for interface in ("lo", "no-such-lan-interface"):
            with self.assertRaises(ValueError):
                lan_server.traffic(interface)
        for seconds, pids in [(0, {"chat": 1}), (1, {"chat": -1}), (1, {"api": 1, "chat": 1})]:
            with self.assertRaises(ValueError):
                lan_server.monitor("enp1s0", seconds, pids, self.path)
        self.assertFalse(self.path.exists())
