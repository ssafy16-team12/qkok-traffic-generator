import unittest
from unittest.mock import MagicMock

from qkok_traffic_generator.readiness import COLUMNS, PROFILE, check_profile, check_schema
from qkok_traffic_generator.seed import SetupError


class ReadinessTests(unittest.TestCase):
    def test_columns_and_dimension(self):
        db = MagicMock()
        rows = [(t, c, k) for t, cols in COLUMNS.items() for c, k in cols.items()]
        for invalid in (rows[1:], rows + [("questions", "embedding", "vector(16)")]):
            db.execute.return_value.fetchall.return_value = invalid
            with self.assertRaises(SetupError):
                check_schema(db)
        db.execute.return_value.fetchall.return_value = rows
        check_schema(db)

    def test_only_selected_take(self):
        db = MagicMock()
        db.execute.return_value.fetchone.side_effect = [
            None,
            ("other",),
            (PROFILE,),
            ("oai-te3s-1536-sym-v1",),
        ]
        for _ in range(2):
            with self.assertRaises(SetupError):
                check_profile(db, "day-1")
        check_profile(db, "day-1")
        check_profile(db, "day-1")
        self.assertEqual(PROFILE, "oai-te3l-1536-sym-v1")
