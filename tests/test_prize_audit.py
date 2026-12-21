import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from unittest.mock import MagicMock, patch

import psycopg

from qkok_traffic_generator import prize_audit as audit
from qkok_traffic_generator import seed

FIRST = audit.Prize(20, "FIRST_COME", "CLOSED", 3, 2, 7, None, None, True)
RANDOM = audit.Prize(21, "RANDOM", "DRAWN", 3, 2, None, 9, "100-2", True)


def result(rows):
    cursor = MagicMock()
    cursor.fetchone.return_value = rows
    cursor.fetchall.return_value = rows
    return cursor


class PrizeAuditTest(unittest.TestCase):
    def test_first_come_order_after_start_and_stock_limit(self):
        db = MagicMock()
        db.execute.side_effect = [
            result((2, 0, 2)),
            result([(43,), (15,), (61,)]),
            result([(1, 43, True), (2, 15, True)]),
        ]
        ok, summary = audit.audit(db, 10, 99, FIRST, 2)
        self.assertTrue(ok)
        self.assertNotIn("43", summary)
        sql, params = db.execute.call_args_list[1].args
        self.assertIn("chat_seq>%s", sql)
        self.assertIn("user_id<>%s", sql)
        self.assertIn("GROUP BY user_id ORDER BY min(chat_seq)", sql)
        self.assertEqual(params, (10, 99, 7))
        for call in db.execute.call_args_list:
            self.assertTrue(call.args[0].lstrip().startswith("SELECT"))

    def test_rank_assignment_and_count_mismatch(self):
        for winners in (
            [(1, 2, True), (2, 1, True)],  # 순위 뒤바뀜
            [(1, 1, True), (2, 1, True)],  # 중복 당첨
            [(1, 1, True), (3, 2, True)],
            [(1, 1, True), (2, 2, False)],  # 쿠폰 없음
            [(1, 1, True)],
        ):
            self.assertIsNotNone(audit.verify(FIRST, [1, 2], winners, 2))
        valid = [(1, 1, True), (2, 2, True)]
        for prize in (FIRST, RANDOM):
            self.assertIsNotNone(audit.verify(prize, [1, 2], valid, 1))
            self.assertIsNotNone(audit.verify(replace(prize, capacity=1), [1, 2], valid, 2))
        self.assertIsNotNone(audit.verify(FIRST, [1, 2, 3], valid, 3))

    def test_random_snapshot_is_all_speakers_through_cutoff(self):
        db = MagicMock()
        db.execute.side_effect = [
            result(("100-10",)),
            result([(5,), (9,)]),
            result([(0, 5), (1, 9)]),
        ]
        users = audit.candidates(db, 10, 99, RANDOM)
        self.assertEqual(users, [5, 9])
        sql, params = db.execute.call_args_list[1].args
        self.assertIn("chat_seq<=%s", sql)
        self.assertIn("DISTINCT user_id", sql)
        self.assertIn("user_id<>%s", sql)
        self.assertEqual(params, (10, 99, 9))
        self.assertIsNone(audit.verify(RANDOM, users, [(1, 9, True), (2, 5, True)], 4))
        self.assertIsNotNone(audit.verify(RANDOM, users, [(1, 9, True), (2, 4, True)], 4))

    def test_zero_candidates_and_empty_stream_are_possible(self):
        db = MagicMock()
        db.execute.side_effect = [result(None), result([]), result([])]
        prize = replace(RANDOM, count=0, cutoff=0, stream="0-0")
        self.assertEqual(audit.candidates(db, 10, 99, prize), [])
        self.assertIsNone(audit.verify(prize, [], [], 10))
        self.assertIsNone(audit.verify(prize, [1, 2], [], 0))

    def test_missing_or_invalid_boundaries_cannot_pass(self):
        db = MagicMock()
        db.execute.return_value = result(("99-10000",))
        for prize in (replace(FIRST, opens=None), RANDOM, replace(RANDOM, cutoff=None)):
            with self.assertRaises(seed.SetupError):
                audit.candidates(db, 10, 99, prize)
        for stream in (None, "abc", "0-1-2", f"{2**64}-1"):
            with self.assertRaises(seed.SetupError):
                audit.stream_position(stream)
        db.execute.side_effect = [result(("101-0",)), result([(1,)]), result([(0, 2)])]
        with self.assertRaises(seed.SetupError):
            audit.candidates(db, 10, 99, RANDOM)

    def test_pending_and_inventory_changes_are_inconclusive(self):
        db = MagicMock()
        for prize in [replace(FIRST, status="OPEN"), replace(RANDOM, status="CLOSED")]:
            self.assertFalse(audit.audit(db, 1, 2, prize, 2)[0])
        db.execute.assert_not_called()
        for row in [(2, 1, 0), (3, 0, 0)]:
            db.execute.return_value = result(row)
            self.assertFalse(audit.audit(db, 1, 2, FIRST, 2)[0])

    def test_fail_when_original_prizes_missing(self):
        with patch.object(audit, "lookup", return_value=(10,)):
            db = MagicMock()
            db.execute.side_effect = [result(([20],)), result([])]
            with self.assertRaises(seed.SetupError):
                audit.check_prizes(db, "film", {"giveaways": [{}]})

    def test_read_only_snapshot_and_sanitized_database_error(self):
        err = io.StringIO()
        with (
            patch("sys.argv", ["audit", "--take", "film"]),
            patch.object(audit, "read_take", return_value={"giveaways": []}),
            patch.object(seed, "connect") as connect,
            redirect_stderr(err),
            redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit) as failed,
        ):
            db = connect.return_value.__enter__.return_value
            db.execute.side_effect = psycopg.Error("must-not-leak")
            audit.main()
        self.assertEqual(failed.exception.code, 2)
        db.execute.assert_called_once_with(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        self.assertNotIn("must-not-leak", err.getvalue())

    def test_provisional_result_causes_nonzero_exit(self):
        cfg = {"giveaways": [{"type": "FIRST_COME"}, {"type": "RANDOM"}]}
        with (
            patch("sys.argv", ["audit", "--take", "film"]),
            patch.object(audit, "read_take", return_value=cfg),
            patch.object(audit, "database") as database,
            patch.object(audit, "check_prizes", return_value=[(True, "확인"), (False, "보류")]),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(audit.main(), 1)
            database.assert_called_once_with(False, snapshot=True)
