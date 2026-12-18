import argparse
import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import MagicMock, patch

import psycopg

from qkok_traffic_generator import seed


class SeedTest(unittest.TestCase):
    def test_count_limits(self):
        self.assertEqual(seed.count_arg("20000"), 20000)
        for value in ("0", "-1", "20001", "1.5", ""):
            with self.assertRaises(argparse.ArgumentTypeError):
                seed.count_arg(value)

    def test_db_is_local_and_fixed(self):
        with (
            patch.dict(os.environ, {"QKOK_DEMO_PGPASSWORD": "test-only"}, clear=True),
            patch.object(psycopg, "connect") as connect,
        ):
            seed.connect()
            args = connect.call_args.kwargs
            self.assertEqual(args["hostaddr"], "127.0.0.1")
            self.assertEqual(args["dbname"], "qkok_demo")
            self.assertEqual(args["user"], "qkok_seed")
            os.environ["QKOK_DEMO_PGPORT"] = "111,password"
            with self.assertRaises(seed.SetupError):
                seed.connect()

    @patch.object(seed, "connect")
    def test_reject_privileged_role_or_missing_marker(self, connect):
        db = connect.return_value.__enter__.return_value
        for rows in [[(False,)], [(True,), None]]:
            db.execute.return_value.fetchone.side_effect = rows
            with self.assertRaises(seed.SetupError), seed.database(True):
                self.fail("쓰기 경로 진입")

    @patch.object(seed, "inspect_users")
    def test_only_insert_difference(self, inspect):
        db = MagicMock()
        inspect.return_value = 10
        self.assertEqual(seed.ensure_users(db, 20, False), (10, 10))
        self.assertEqual(seed.ensure_users(db, 10, True), (10, 0))
        self.assertEqual(seed.ensure_users(db, 5, True), (10, 0))
        db.execute.assert_not_called()
        inspect.side_effect = [10, 20]
        self.assertEqual(seed.ensure_users(db, 20, True), (10, 10))
        self.assertEqual(db.execute.call_args.args[1], (11, 20))
        inspect.side_effect = [10, 15]
        with self.assertRaises(seed.SetupError):
            seed.ensure_users(db, 20, True)

    def test_cli_default_readonly_and_no_leak(self):
        with (
            patch("sys.argv", ["qkok-seed", "users", "--count", "10"]),
            patch.object(seed, "database") as database,
            patch.object(seed, "inspect_users", return_value=0),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(seed.main(), 0)
            database.assert_called_once_with(False)
            err = io.StringIO()
            database.side_effect = psycopg.OperationalError("credential-must-not-leak")
            with self.assertRaises(SystemExit), redirect_stderr(err):
                seed.main()
            self.assertNotIn("credential-must-not-leak", err.getvalue())
