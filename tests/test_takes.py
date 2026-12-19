import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import yaml
from botocore.exceptions import ClientError

from qkok_traffic_generator import stock, takes
from qkok_traffic_generator.seed import SetupError

SAMPLE = Path(__file__).resolve().parents[1] / "demo.example.yaml"


def failure(code):
    return ClientError({"Error": {"Code": code, "Message": "private data"}}, "S3")


class TakeTest(unittest.TestCase):
    def setUp(self):
        self.cfg = yaml.safe_load(SAMPLE.read_text(encoding="utf-8"))
        self.cfg["host_id"] = 3
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "demo.yaml"

    def read(self, cfg):
        self.path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        return takes.read_take(self.path, "day-1")

    def test_limits_and_stock_scenarios(self):
        with self.assertRaises(SetupError):
            takes.read_take(SAMPLE, "day-1")
        for values in (
            {"host_id": True},
            {"participants": 10001},
            {"title": " "},
            {"giveaways": self.cfg["giveaways"] * 2},
        ):
            with self.assertRaises(SetupError):
                self.read(self.cfg | values)
        for value in (0, 3, 10):
            self.cfg["giveaways"][0]["stock"] = value
            self.assertEqual(self.read(self.cfg), self.cfg)
        self.cfg["giveaways"][0]["stock"] = 1000
        with self.assertRaises(SetupError):
            self.read(self.cfg)

    def test_missing_host_or_changed_take(self):
        db = MagicMock()
        db.execute.return_value.fetchone.side_effect = [
            None,
            (1,),
            (7, "changed", "LIVE", 3, self.cfg["title"], 3),
        ]
        for _ in range(2):
            with self.assertRaises(SetupError):
                takes.lookup(db, "day-1", self.cfg)

    @patch.object(takes, "ensure_users", return_value=(0, 100))
    @patch.object(takes, "lookup", return_value=None)
    @patch.object(takes, "check_schema")
    def test_room_dry_run_then_apply(self, schema, lookup, users):
        db = MagicMock()
        takes.prepare_room(db, "day-1", self.cfg, False)
        db.execute.assert_not_called()
        db.execute.return_value.fetchone.side_effect = [None, (9, takes.PROFILE)]
        message = takes.prepare_room(db, "day-1", self.cfg, True)
        self.assertEqual(db.execute.call_count, 4)
        code = db.execute.call_args_list[1].args[1][2]
        self.assertRegex(code, "^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{8}$")
        self.assertNotIn(code, message)
        self.assertEqual(db.execute.call_args_list[2].args[1], (9, 3))
        lookup.return_value = (9, "ignored", "LIVE")
        takes.prepare_room(db, "day-1", self.cfg, True)
        self.assertEqual(db.execute.call_count, 4)

    @patch.object(stock, "storage")
    def test_no_images_on_dry_run_or_no_stock(self, storage):
        client = storage.return_value
        client.get_bucket_policy.side_effect = failure("NoSuchBucketPolicy")
        stock.prepare_images(uuid4(), "day-1", self.cfg, False)
        client.put_object.assert_not_called()
        for p in self.cfg["giveaways"]:
            p["stock"] = 0
        self.assertEqual(stock.prepare_images(uuid4(), "day-1", self.cfg, True), [[], []])
        storage.assert_called_once()

    @patch.object(stock, "storage")
    def test_no_overwrite_on_retry(self, storage):
        client = storage.return_value
        client.get_bucket_policy.side_effect = failure("NoSuchBucketPolicy")
        self.cfg["giveaways"] = self.cfg["giveaways"][:1]
        self.cfg["giveaways"][0]["stock"] = 1
        instance = uuid4()
        assets = stock.prepare_images(instance, "day-1", self.cfg, True)
        self.assertRegex(assets[0][0][0], r"^[a-f0-9]{64}$")
        args = client.put_object.call_args.kwargs
        self.assertEqual(args["IfNoneMatch"], "*")
        self.assertEqual(args["Key"], assets[0][0][1])
        client.put_object.side_effect = failure("PreconditionFailed")
        for data in (args["Body"], b"other"):
            client.get_object.return_value = {"ContentType": "image/png", "Body": io.BytesIO(data)}
            if data == b"other":
                with self.assertRaises(SetupError):
                    stock.prepare_images(instance, "day-1", self.cfg, True)
            else:
                self.assertEqual(stock.prepare_images(instance, "day-1", self.cfg, True), assets)

    @patch.object(stock, "storage")
    def test_policy_and_storage_error(self, storage):
        client = storage.return_value
        with self.assertRaises(SetupError):
            stock.prepare_images(uuid4(), "day-1", self.cfg, True)
        client.get_bucket_policy.side_effect = failure("NoSuchBucketPolicy")
        client.put_object.side_effect = failure("AccessDenied")
        with self.assertRaises(SetupError) as ctx:
            stock.prepare_images(uuid4(), "day-1", self.cfg, True)
        self.assertNotIn("private data", str(ctx.exception))

    @patch.object(stock, "prepare_images", return_value=[[], []])
    @patch.object(stock, "lookup")
    def test_live_transition_and_repeated_batch(self, lookup, images):
        db = MagicMock()
        lookup.return_value = (1, "hash", "SCHEDULED")
        db.execute.return_value.fetchone.side_effect = [None]
        with self.assertRaises(SetupError):
            stock.prepare_prizes(db, "day-1", self.cfg, True)
        images.assert_not_called()
        lookup.return_value = (1, "hash", "LIVE")
        db.execute.return_value.fetchone.side_effect = [None, None, (uuid4(),), (False,)]
        with self.assertRaises(SetupError):
            stock.prepare_prizes(db, "day-1", self.cfg, True)
        db.execute.return_value.fetchone.side_effect = [
            None,
            None,
            (uuid4(),),
            (True,),
            None,
            (11,),
            (12,),
        ]
        stock.prepare_prizes(db, "day-1", self.cfg, True)
        calls = db.execute.call_args_list
        self.assertEqual([c.args[1][-1] for c in calls[-3:-1]], ["SCHEDULED", "OPEN"])
        db.execute.return_value.fetchone.side_effect = [([11, 12],), (0,)]
        result = stock.prepare_prizes(db, "day-1", self.cfg, True)
        self.assertIn("기존 경품 유지", result)
        self.assertEqual(images.call_count, 2)
