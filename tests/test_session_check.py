import io
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import session_check as check
from qkok_traffic_generator.config import load


class SessionCheckTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        config = Path(__file__).resolve().parents[1] / "config.example.yaml"
        settings, self.scenario, self.labels = load(config)
        self.settings = replace(settings, participant_count=1, base_url="https://demo.invalid")
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "batch"
        self.data = f"https://demo.invalid\t23\n1\t{int(time.time()) + 600}\tlocal.fixture.only\n"
        self.path.write_text(self.data)
        self.path.chmod(0o600)
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    async def execute(self, mode):
        return await check.run(self.settings, self.scenario, self.labels, self.path, mode)

    @patch.object(check, "session_for")
    async def test_reject_before_network(self, session):
        self.path.chmod(0o644)
        self.assertEqual(await self.execute("join"), 2)
        self.path.chmod(0o600)
        for data in (
            self.data.replace("demo", "other"),
            self.data.replace("23", "-1", 1),
            self.data + "1\t1\tlocal.fixture.only\n",
            "local.fixture.only",
        ):
            self.path.write_text(data)
            self.assertEqual(await self.execute("join"), 2)
        self.path.write_text(self.data)
        with patch.object(time, "time", return_value=time.time() + 900):
            self.assertEqual(await self.execute("join"), 2)
        link = self.path.with_suffix(".link")
        link.symlink_to(self.path)
        self.path = link
        self.assertEqual(await self.execute("join"), 2)
        session.assert_not_called()
        self.assertNotIn("fixture", self.output.getvalue())

    @patch.object(check, "session_for")
    @patch.object(check, "enter")
    @patch.object(check, "identify")
    @patch.object(check, "event_by_code", return_value=(23, "LIVE"))
    @patch.object(check, "fetch_questions", return_value=[])
    async def test_read_and_write_are_separate(self, fetch, event, identify, enter, session):
        self.assertEqual(await self.execute("check"), 0)
        identify.assert_awaited_once()
        event.assert_awaited_once()
        self.assertEqual(await self.execute("questions"), 1)
        fetch.assert_awaited_once()
        enter.assert_not_called()
        self.assertEqual(await self.execute("join"), 0)
        self.assertEqual(enter.await_args.args[-1], 23)
        enter.side_effect = PermissionError("local.fixture.only")
        self.assertEqual(await self.execute("join"), 1)
        self.assertNotIn("fixture", self.output.getvalue())
        self.assertEqual(session.return_value.__aexit__.await_count, 4)
