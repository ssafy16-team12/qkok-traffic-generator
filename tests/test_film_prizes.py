import asyncio
import json
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from qkok_traffic_generator import film_prizes as prizes

CARDS = "/api/events/7/giveaways"
BOARD = "/api/events/7/board"
WINS = "/api/me/wins?eventId=7"
WIN = {"winnerId": 37, "winRank": 1, "status": "ASSIGNED", "prizeName": "노출 금지"}
WINNER = {"maskedNickname": "노출 금지", "deliveryStatus": "DELIVERED", "claimStatus": "UNCLAIMED"}


def cards(state="CLOSED", kind="FIRST_COME", count=1, limit=1):
    return [
        {
            "id": 8,
            "type": kind,
            "status": state,
            "capacity": 2,
            "effectiveCapacity": limit,
            "winnerCount": count,
            "prizeName": "노출 금지",
        }
    ]


def board(state="CLOSED", winners=(WINNER,)):
    return {
        "giveaways": [
            {"giveawayId": 8, "type": "FIRST_COME", "status": state, "winners": list(winners)}
        ]
    }


class Session:
    def __init__(self, *, polls=(), boards=(), wins=()):
        self.paths = []
        self.responses = {CARDS: iter(polls), BOARD: iter(boards), WINS: iter(wins)}

    @asynccontextmanager
    async def get(self, path, *, allow_redirects):
        if allow_redirects:
            raise AssertionError("리다이렉트 금지")
        self.paths.append(path)
        result = next(self.responses[path])
        if isinstance(result, BaseException):
            raise result
        code = result if type(result) is int else 200
        yield SimpleNamespace(status=code, json=AsyncMock(return_value=result))


class Control:
    def __init__(self):
        self.t = 0
        self.generation = 0

    def now(self):
        return self.t

    async def until(self, due):
        if due > self.t:
            await asyncio.sleep(0)
            self.t = due


class PrizesTest(unittest.IsolatedAsyncioTestCase):
    async def test_scheduled_open_and_early_close(self):
        session = Session(polls=[cards("SCHEDULED", count=0, limit=None), cards("OPEN"), cards()])
        p = prizes.Prizes(7, {1: session})
        with patch.object(asyncio, "sleep", AsyncMock()) as delay:
            self.assertTrue(await p.wait_open(8, "first"))
            delay.assert_awaited_once_with(0.25)
        self.assertFalse(await p.is_open(8, "first"))
        self.assertEqual(session.paths, [CARDS] * 3)
        closed = prizes.Prizes(7, {1: Session(polls=[cards()])})
        self.assertFalse(await closed.wait_open(8, "first"))

    async def test_random_must_draw_even_after_reopening(self):
        polls = [cards(s, "RANDOM", 0, None) for s in ("OPEN", "CLOSED", "OPEN", "CLOSED")] + [
            cards("DRAWN", "RANDOM", 0, 0)
        ]
        p = prizes.Prizes(7, {1: Session(polls=polls)})
        with patch.object(asyncio, "sleep", AsyncMock()):
            self.assertTrue(await p.wait_open(8, "random"))
            await p.wait_result(8, "random")
        row = p.report()["random"]
        self.assertEqual(row["reads"]["cards"]["requests"], 5)
        self.assertEqual(row["state"], "DRAWN")
        self.assertEqual(row["winners"], 0)

    async def test_pause_during_read_discards_old_open(self):
        ctl = Control()

        def responses():
            ctl.generation += 1
            yield cards("OPEN")
            yield cards()

        p = prizes.Prizes(7, {1: Session(polls=responses())}, pause=ctl)
        self.assertFalse(await p.wait_open(8, "first"))
        self.assertEqual(p.report()["first"]["state"], "CLOSED")

    async def test_rejects_invalid_cards_and_wrong_giveaway(self):
        for data in (
            [],
            cards("OPEN", "RANDOM"),
            cards("OPEN") * 2,
            cards("CANCELED"),
            cards("OPEN", count=2, limit=1),
            cards("OPEN", count=True),
            cards("OPEN", limit=3),
            [{**cards("OPEN")[0], "id": 9}],
            302,
            503,
        ):
            with self.subTest(response=data):
                p = prizes.Prizes(7, {1: Session(polls=[data])})
                with self.assertRaises(ValueError):
                    await p.wait_open(8, "first")
        p = prizes.Prizes(7, {1: Session(polls=[401])})
        with self.assertRaises(PermissionError):
            await p.wait_open(8, "first")

    async def test_both_endpoints_are_observed_per_participant_without_identity_data(self):
        first = Session(polls=[cards()], boards=[board()], wins=[[WIN]])
        other = Session(boards=[board()], wins=[[]])
        p = prizes.Prizes(7, {1: first, 2: other}, pause=Control())
        self.assertTrue(await p.announcement(8, "first", 2, 1))
        self.assertEqual(first.paths, [CARDS, BOARD, WINS])
        self.assertEqual(other.paths, [BOARD, WINS])
        row = p.report()["first"]
        self.assertEqual(row["event_wins"], 1)
        self.assertEqual(row["board_delivered"], 1)
        for endpoint in ("board", "wins"):
            self.assertEqual(row["reads"][endpoint]["success_ms"]["n"], 2)
        self.assertNotIn("노출 금지", json.dumps(row, ensure_ascii=False) + p.status)

    async def test_stale_board_is_rechecked_separately(self):
        session = Session(polls=[cards()], boards=[board("OPEN", []), board()], wins=[[]])
        p = prizes.Prizes(7, {1: session})
        with patch.object(asyncio, "sleep", AsyncMock()):
            self.assertTrue(await p.announcement(8, "first", 1, 1))
        row = p.report()["first"]
        self.assertEqual(row["stale"], 1)
        self.assertEqual(row["reads"]["board"]["requests"], 1)
        self.assertEqual(row["reads"]["recheck"]["requests"], 1)
        self.assertEqual(row["event_wins"], 0)

    async def test_announcement_failures_remain_distinct_from_wins(self):
        first = Session(polls=[cards()], boards=[503], wins=[[WIN]])
        second = Session(boards=[board(winners=[])], wins=[[WIN]])
        third = Session(boards=[board()], wins=[TimeoutError("노출 금지")])
        p = prizes.Prizes(7, {1: first, 2: second, 3: third}, pause=Control())
        self.assertFalse(await p.announcement(8, "first", 3, 1))
        row = p.report()["first"]
        self.assertEqual(row["reads"]["board"]["errors"], {"http_503": 1, "invalid_response": 1})
        self.assertEqual(row["reads"]["wins"]["errors"], {"invalid_response": 1, "timeout": 1})
        self.assertNotIn("노출 금지", json.dumps(row, ensure_ascii=False))

    async def test_missed_slot_is_not_replayed_and_rate_is_bounded(self):
        class Late(Control):
            async def until(self, due):
                if due == 1:
                    await asyncio.sleep(0)
                    self.t = 2.1
                await super().until(due)

        first = Session(polls=[cards()], boards=[board()], wins=[[]])
        second = Session()
        p = prizes.Prizes(7, {1: first, 2: second}, pause=Late())
        for count, seconds in ((3, 1), (1, 0), (2, 0.01), (0, 1), (1, float("nan"))):
            with self.assertRaises(ValueError):
                await p.announcement(8, "first", count, seconds)
        self.assertFalse(await p.announcement(8, "first", 2, 2))
        self.assertEqual(p.report()["first"]["launched"], 1)
        self.assertEqual(second.paths, [])

    async def test_cancellation_propagates(self):
        p = prizes.Prizes(7, {1: Session(polls=[asyncio.CancelledError()])})
        with self.assertRaises(asyncio.CancelledError):
            await p.wait_result(8, "first")

    async def test_delivery_pending_is_not_rewarded_as_a_success(self):
        pending = {**WINNER, "deliveryStatus": "PENDING"}
        first = Session(polls=[cards()], boards=[board(winners=[pending])], wins=[[]])
        second = Session(boards=[board()], wins=[[]])
        p = prizes.Prizes(7, {1: first, 2: second}, pause=Control())
        self.assertFalse(await p.announcement(8, "first", 2, 1))
        self.assertEqual(p.report()["first"]["board_delivered"], 0)

    async def test_empty_draw_does_not_fabricate_wins(self):
        result = board("DRAWN", [])
        result["giveaways"][0]["type"] = "RANDOM"
        session = Session(polls=[cards("DRAWN", "RANDOM", 0, 0)], boards=[result], wins=[[]])
        p = prizes.Prizes(7, {1: session})
        self.assertTrue(await p.announcement(8, "random", 1, 1))
        row = p.report()["random"]
        self.assertEqual(row["winners"], 0)
        self.assertEqual(row["event_wins"], 0)
        self.assertEqual(row["board_delivered"], 0)
