import asyncio
import io
import json
import os
import time
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from qkok_traffic_generator import config, film
from qkok_traffic_generator.film_control import Control, Stop
from qkok_traffic_generator.film_plan import ORDER, Segment, load_script, prepare
from qkok_traffic_generator.schedule import Chat
from qkok_traffic_generator.service import Participant

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "film.example.yaml"


class ControlTest(unittest.IsolatedAsyncioTestCase):
    async def test_pause_freezes_only_scene_clock(self):
        ctl = Control()
        ctl.command("n")
        with redirect_stdout(io.StringIO()):
            gate = asyncio.create_task(ctl.gate("준비"))
            await asyncio.sleep(0)
            ctl.command("p")
            tick = ctl.now()
            ctl.command("n")
            await asyncio.sleep(0.02)
            self.assertEqual(ctl.now(), tick)
            ctl.command("r")
            await asyncio.sleep(0)
            self.assertFalse(gate.done())
            ctl.command("n")
            await asyncio.wait_for(gate, 1)
        self.assertEqual(ctl.generation, 1)

    async def test_pipe_partial_read_pause_and_quit(self):
        ctl = Control()
        read, write = os.pipe()
        with (
            os.fdopen(read, "r") as stdin,
            os.fdopen(write, "wb", buffering=0) as sender,
            patch("sys.stdin", stdin),
            redirect_stdout(io.StringIO()),
        ):
            listener = asyncio.create_task(ctl.listen())
            try:
                await asyncio.sleep(0)
                self.assertFalse(os.get_blocking(read))
                sender.write(b"p")
                await asyncio.sleep(0.01)
                self.assertIsNone(ctl.paused)
                sender.write(b"\n")
                await asyncio.sleep(0.02)
                self.assertIsNotNone(ctl.paused)
                sender.write(b"r\nq\n")
                with self.assertRaises(Stop):
                    await asyncio.wait_for(listener, 1)
                self.assertTrue(os.get_blocking(read))
            finally:
                listener.cancel()


class FilmTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        cfg, self.scenario, _ = config.load(ROOT / "config.example.yaml")
        self.cfg = replace(cfg, participant_count=12, base_url="https://localhost:58443")
        self.spec = load_script(SCRIPT)
        self.people = [Participant(i, f"private{i}") for i in range(1, 13)]
        batch = (42, self.people, time.time() + 850)
        resources = Mock()
        resources.report.return_value = {}
        self.f = film.Film(self.cfg, batch, SCRIPT, self.spec, resources, {"first": 8, "random": 9})
        self.f.segments, self.f.reads = self.plan()
        self.output = io.StringIO()
        out = redirect_stdout(self.output)
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def plan(self):
        return prepare(SCRIPT, self.spec, self.cfg, self.scenario, self.f.questions, ORDER)

    def test_plan_mixed_and_first_slots(self):
        segments = self.f.segments
        self.assertEqual(
            [
                sum(bool(x.question_id) for x in segments[s].messages)
                for s in ("questions", "answer", "encore")
            ],
            [24, 6, 4],
        )
        burst = segments["first"]
        self.assertEqual((burst.delay, burst.seconds), (5, 3))
        self.assertEqual(len({x.participant for x in burst.messages}), 6)
        self.assertTrue(all(0 <= x.at < 3 and not x.question_id for x in burst.messages))
        self.assertEqual(self.f.reads, (6, 3))
        self.spec["chat"]["speakers"] = 1
        with self.assertRaises(ValueError):
            self.plan()

    def test_limits_before_network(self):
        args = SimpleNamespace(
            config=ROOT / "config.example.yaml",
            script=SCRIPT,
            scene=["first"],
            first_id=8,
            random_id=9,
        )
        with (
            patch.object(film.config, "load", return_value=(self.cfg, self.scenario, None)) as load,
            patch.object(film, "enough_files", return_value=True),
            patch.object(film, "read_batch") as read,
        ):
            for address in (
                "https://localhost:9000",
                "https://remote.invalid",
                "https://localhost:58443.example",
            ):
                load.return_value = (replace(self.cfg, base_url=address), self.scenario, None)
                with self.assertRaises(ValueError):
                    film.build(args)
            load.return_value = (self.cfg, self.scenario, None)
            args.first_id = None
            with self.assertRaises(ValueError):
                film.build(args)
            read.assert_not_called()
            args.first_id = 8
            read.return_value = (42, self.people, time.time() + 4)
            with self.assertRaises(ValueError):
                film.build(args)

    async def test_first_cannot_start_before_open_or_after_close(self):
        run = self.f
        run.send = AsyncMock()
        run.prizes = AsyncMock()
        gate = asyncio.Event()

        async def wait_open(gid, kind):
            return await gate.wait()

        run.prizes.wait_open.side_effect = wait_open
        run.prizes.is_open.return_value = False
        part = Segment(1, [Chat(0, 1, "손!")], 0.01)
        step = {}
        task = asyncio.create_task(run.speak(part, step, "first"))
        await asyncio.sleep(0)
        run.send.assert_not_awaited()
        run.prizes.is_open.assert_not_awaited()
        gate.set()
        await task
        run.send.assert_not_awaited()
        self.assertEqual(step["skipped_closed"], 1)

    async def test_pause_rechecks_card_before_more_chat(self):
        run = self.f
        run.prizes = AsyncMock()
        run.prizes.wait_open.return_value = True
        run.prizes.is_open.side_effect = [True, False]
        run.room.results.send = AsyncMock()
        part = Segment(1, [Chat(0, 1, "손!"), Chat(0.25, 2, "저도")])
        step = {}
        task = asyncio.create_task(run.speak(part, step, "first"))
        await asyncio.sleep(0.03)
        run.control.command("p")
        await asyncio.sleep(0.02)
        run.control.command("r")
        await task
        self.assertEqual(run.room.results.send.await_count, 1)
        self.assertEqual(step["skipped_closed"], 1)

    async def test_concurrent_board_and_remaining_burst(self):
        run = self.f
        run.prizes = AsyncMock()
        run.prizes.wait_open.return_value = True
        run.prizes.is_open.return_value = True
        run.segments["first"] = Segment(1, [Chat(0, 1, "저요!")], 0.1)
        run.control.gate = AsyncMock()
        run.room.results.send = AsyncMock()
        run.prizes.announcement.return_value = True
        with patch.object(film.service, "verify_visit", AsyncMock()):
            task = asyncio.create_task(run.play(("first", "announcement")))
            await asyncio.sleep(0.03)
            run.prizes.announcement.assert_awaited_once_with(8, "first", 6, 3)
            run.room.results.send.assert_not_awaited()
            await task
        self.assertEqual([s["scene"] for s in run.steps], ["first", "announcement"])
        self.assertTrue(all(s["completed"] for s in run.steps))

    async def test_no_unconfirmed_question_observation(self):
        run = self.f
        qid, text = run.questions.samples("questions")[0]
        run.sessions[1] = Mock()
        run.question_keys["private"] = (qid, 1, text, 4.0)
        run.register_questions()
        self.assertEqual(run.questions.report()["tracked"], 0)
        run.room.results.accepted_details["private"] = (1, "2026-12-19T01:01:10Z")
        run.register_questions()
        row = run.report_film("")
        self.assertEqual(row["questions"]["tracked"], 1)
        self.assertEqual(row["questions"]["grouped"], 0)
        self.assertNotIn(text, str(row))
        self.assertNotIn("private", str(row))

    async def test_entire_flow_order_and_manual_gates(self):
        run = self.f
        run.control.gate = AsyncMock()
        run.speak = AsyncMock()
        run.prizes.announcement = AsyncMock(return_value=True)
        run.questions.snapshot = AsyncMock(return_value={})
        run.finish = AsyncMock()
        with patch.object(film.service, "verify_visit", AsyncMock()):
            await run.play(ORDER)
        run.finish.assert_awaited_once()
        self.assertEqual(run.control.gate.await_count, len(ORDER) - 1)
        self.assertEqual([step["scene"] for step in run.steps], list(ORDER))
        run.prizes.announcement.assert_awaited_with(9, "random", 6, 3)

    async def test_abort_report_redacts_error(self):
        run = self.f
        run.control.listen = AsyncMock(side_effect=Stop("private"))
        stream = io.StringIO()

        async def wait(items):
            await asyncio.Event().wait()

        run.execute = wait
        self.assertEqual(await asyncio.wait_for(film.capture(run, ORDER, stream), 1), 130)
        self.assertEqual(json.loads(stream.getvalue())["status"], "stopped")
        self.assertNotIn("private", stream.getvalue() + self.output.getvalue())

    async def test_timeline_tracks_pause_and_stop_without_personal_fields(self):
        from tempfile import TemporaryDirectory

        from qkok_traffic_generator.film_timeline import boot_tag, open_timeline

        with TemporaryDirectory() as folder:
            take = Path(folder)
            meta = {
                "version": 1,
                "boot": boot_tag(),
                "state": "recording",
                "id": "a" * 32,
                "start_ns": 1,
            }
            (take / "record.json").write_text(json.dumps(meta))
            self.f.control.listen = AsyncMock(side_effect=Stop("private"))
            self.f.control.command("p")
            self.f.room.results.starts[1] = time.monotonic()
            self.f.room.results.approve(1, 0)
            self.f.joined = 1
            with open_timeline(take) as timeline:
                code = await film.capture(self.f, ORDER, io.StringIO(), timeline)
            self.assertEqual(code, 130)
            path = take / "timeline.jsonl"
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("private", path.read_text())
            start, end = map(json.loads, path.read_text().splitlines())
            self.assertIsNone(start["status"])
            self.assertTrue(start["paused"])
            self.assertEqual(end["approved"], 1)
            self.assertEqual(end["status"], "stopped")
            self.assertGreater(end["mono_ns"], start["mono_ns"])
            with self.assertRaises(FileExistsError), open_timeline(take):
                pass
            for field, value in (("boot", "other"), ("state", "finished"), ("id", "private")):
                (take / "record.json").write_text(json.dumps({**meta, field: value}))
                with self.assertRaises(ValueError), open_timeline(take):
                    pass
