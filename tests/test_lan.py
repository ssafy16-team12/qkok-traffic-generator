import asyncio
import json
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from qkok_traffic_generator import go_load, lan, load_test


def certificate(root, name, ca=False):
    path = root / f"{name}.crt"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-days",
            "1",
            "-subj",
            f"/CN={lan.HOST}",
            "-addext",
            f"subjectAltName=DNS:{lan.HOST}",
            "-addext",
            f"basicConstraints=critical,CA:{str(ca).upper()}",
            "-keyout",
            str(path.with_suffix(".key")),
            "-out",
            str(path),
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    return path


class LanTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.cert = certificate(self.root, "server")
        self.ip = "192.168.50.10"
        self.target = lan.select_target("lan", self.ip, self.cert, {})

    def test_mode_and_origin(self):
        self.assertIsNone(lan.select_target("local", None, None, {}))
        for args in [
            ("local", self.ip, None, {}),
            ("local", None, self.cert, {}),
            ("lan", self.ip, None, {}),
            ("lan", None, self.cert, {}),
            ("lan", self.ip, self.cert, {"chat": 42}),
        ]:
            with self.assertRaises(ValueError):
                lan.select_target(*args)
        settings = SimpleNamespace(
            base_url=lan.ORIGIN, participant_count=100, join_code="TEST", connections_per_second=10
        )
        spec = SimpleNamespace(rooms=1, stage=1, stages=[100], connections_per_second=10)
        load_test.validate(settings, spec, 1, self.target)
        with self.assertRaises(ValueError):
            load_test.validate(settings, spec, 1)
        plan = json.loads(go_load.payload(settings, "normal", (1, [], 2**35), [], self.target))
        self.assertEqual(
            (plan["Mode"], plan["ServerIP"], plan["Certificate"]),
            ("lan", self.ip, self.cert.read_text().strip()),
        )
        settings.base_url = "https://localhost:58443"
        with self.assertRaises(ValueError):
            load_test.validate(settings, spec, 1, self.target)

    async def test_address_is_pinned(self):
        for ip in ("10.0.0.1", "172.16.0.1", "172.31.255.254", self.ip):
            self.assertEqual(lan.private_ip(ip), ip)
        for bad in (
            "127.0.0.1",
            "localhost",
            "169.254.169.254",
            "8.8.8.8",
            "172.32.0.1",
            "100.64.0.1",
            "::ffff:10.0.0.1",
            "0.0.0.0",
            "10.0.0.01",
        ):
            with self.assertRaises(ValueError):
                lan.private_ip(bad)
        resolver = load_test.PinnedResolver(self.target)
        self.assertEqual((await resolver.resolve(lan.HOST, lan.PORT))[0]["host"], self.ip)
        for pair in (("localhost", lan.PORT), (lan.HOST, 443)):
            with self.assertRaises(PermissionError):
                await resolver.resolve(*pair)

    def test_rejects_keys_chains_and_ca(self):
        invalid = self.root / "invalid"
        for other in (self.cert, self.cert.with_suffix(".key")):
            invalid.write_bytes(self.cert.read_bytes() + other.read_bytes())
            with self.assertRaises(ValueError):
                lan.select_target("lan", self.ip, invalid, {})
        with self.assertRaises(ValueError):
            lan.select_target("lan", self.ip, certificate(self.root, "ca", True), {})

    async def test_tls_only_accepts_exact_certificate(self):
        # 의도한 TLS 종료를 서버 쪽 디버그 예외로 중복 출력하지 않는다.
        asyncio.get_running_loop().set_debug(False)
        received = []

        async def handle(reader, writer):
            received.append(await reader.read())
            writer.close()

        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.load_cert_chain(self.cert, self.cert.with_suffix(".key"))
        async with await asyncio.start_server(handle, "127.0.0.1", 0, ssl=server) as listener:
            port = listener.sockets[0].getsockname()[1]

            async def connect(context):
                _, writer = await asyncio.open_connection(
                    "127.0.0.1", port, ssl=context, server_hostname=lan.HOST
                )
                writer.write(b"ok")
                writer.close()
                await writer.wait_closed()

            await connect(self.target.context)
            alternate = lan.select_target("lan", self.ip, certificate(self.root, "alternate"), {})
            # 같은 이름의 서버가 시스템에서도 신뢰되는 상황을 재현한다.
            alternate.context.load_verify_locations(cafile=self.cert)
            with self.assertRaises(ssl.SSLCertVerificationError):
                await connect(alternate.context)
            self.assertEqual(received, [b"ok"])
