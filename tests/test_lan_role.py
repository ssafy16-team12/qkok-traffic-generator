import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from qkok_traffic_generator import lan

SCRIPT = Path(__file__).resolve().parents[1] / "tools/lan-role.sh"


class LanRoleTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        demo = root / ".qkok-demo/load"
        issuer = demo / ".qkok-demo-issuer"
        demo.mkdir(parents=True, mode=0o700)
        issuer.mkdir(mode=0o700)
        self.binding = issuer / "binding"
        self.binding.write_text(f"instance\n{lan.ORIGIN}\nkid\n")
        for name in ("verify.properties", "public.json", "api-sign.properties", "private.pem"):
            (issuer / name).touch(mode=0o600)
        settings = demo / "settings.env"
        settings.write_text("DB_PASSWORD=" + "a" * 32 + "\nREDIS_PASSWORD=" + "b" * 32 + "\n")
        for file in (self.binding, settings):
            file.chmod(0o600)
        (root / "platform.jar").touch()
        self.env = {
            "HOME": str(root),
            "PATH": f"{root}:{os.environ['PATH']}",
            "QKOK_BOOT_JAR": str(root / "platform.jar"),
            "GMS_KEY": "unwanted",
            "JAVA_TOOL_OPTIONS": "unwanted",
            "GMS_ENABLED": "true",
            "REDIS_PASSWORD": "unwanted",
        }
        (root / "docker").write_text("#!/bin/sh\necho instance\n")
        (root / "java").write_text("""#!/bin/bash
set -eu
[[ -z ${GMS_KEY:-} && -z ${JAVA_TOOL_OPTIONS:-} && $GMS_ENABLED == false ]]
[[ $SERVER_ADDRESS == 127.0.0.1 && $REDIS_PASSWORD == b* && $DB_PASSWORD == a* ]]
[[ "$*" != *"$DB_PASSWORD"* && "$*" != *"$REDIS_PASSWORD"* ]]
case "$SPRING_PROFILES_ACTIVE" in
    api) [[ "$SPRING_CONFIG_ADDITIONAL_LOCATION" == *api-sign.properties && $SERVER_PORT == 58441 ]] ;;
    chat) [[ "$SPRING_CONFIG_ADDITIONAL_LOCATION" == *verify.properties && $SERVER_PORT == 58442 && $QKOK_CHAT_ALLOWEDORIGINS == https://qkok-load.test:58443 ]] ;;
    *) [[ -z ${SPRING_CONFIG_ADDITIONAL_LOCATION:-} && $SPRING_MAIN_WEB_APPLICATION_TYPE == none ]] ;;
esac
echo started
""")
        for name in ("docker", "java"):
            (root / name).chmod(0o700)

    def invoke(self, role):
        return subprocess.run(
            ["bash", str(SCRIPT), role], check=False, env=self.env, capture_output=True, text=True
        )

    def test_roles(self):
        for role in ("api", "chat", "persister", "classifier"):
            result = self.invoke(role)
            self.assertEqual(result.returncode, 0)
            self.assertTrue(result.stdout.endswith("started\n"))
            self.assertNotIn("a" * 32, result.stdout + result.stderr)

    def test_invalid_binding(self):
        self.assertNotEqual(self.invoke("push").returncode, 0)
        for binding in ("other\n" + lan.ORIGIN, "instance\nhttps://localhost:58443"):
            self.binding.write_text(binding)
            self.assertNotEqual(self.invoke("api").returncode, 0)

    def test_lan_shared_lock_and_separate_issuer(self):
        import fcntl

        home = self.binding.parents[1]
        self.env["QKOK_LAN_ISSUER_HOME"] = str(home / "lan")
        self.assertNotEqual(self.invoke("api").returncode, 0)
        (home / "lan").mkdir(mode=0o700)
        self.binding.parent.rename(home / "lan/.qkok-demo-issuer")
        with (home.parent / "launcher.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertNotEqual(self.invoke("api").returncode, 0)
            fcntl.flock(lock, fcntl.LOCK_SH)
            self.assertEqual(self.invoke("api").returncode, 0)
