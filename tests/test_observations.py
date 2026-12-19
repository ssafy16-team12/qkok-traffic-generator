import unittest
from unittest.mock import AsyncMock, MagicMock

from qkok_traffic_generator.observations import fetch_questions, observe
from qkok_traffic_generator.schedule import Chat


def row(number=1, **fields):
    return dict(
        {
            "questionId": number,
            "text": "자료?",
            "groupId": 9,
            "representativeText": "자료 공유?",
            "groupStatus": "OPEN",
            "askedAt": "2026-12-24T09:30:01+09:00",
        },
        **fields,
    )


class ObservationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.items = [Chat(1, 1, "자료?", "q1"), Chat(3, 2, "자료?", "q2")]

    def test_only_unique_matches_per_person(self):
        for status in ("OPEN", "ANSWERING", "ANSWERED"):
            self.assertEqual(
                observe(self.items, {2: [row(groupStatus=status)]}),
                {"groups": {"q1": None, "q2": 9}},
            )
        pending = row(3, groupId=None, groupStatus=None, representativeText=None)
        self.assertEqual(
            observe(self.items, {1: [row(), row(2)], 2: [pending]}),
            {"groups": {"q1": None, "q2": None}},
        )
        self.assertIsNone(observe(self.items + [Chat(7, 1, "자료?")], {1: [row()]})["groups"]["q1"])

    def test_contract(self):
        for rows in (
            [row(), row()],
            [row(groupStatus="EXCLUDED")],
            [row(groupId=True)],
            [row(groupId=None)],
            [row(askedAt="2026-12-24")],
            [{}],
            None,
        ):
            with self.assertRaises(ValueError):
                observe(self.items, {1: rows})

    async def test_read_only(self):
        session = MagicMock()
        response = AsyncMock(status=200)
        response.json.return_value = [row()]
        session.get.return_value.__aenter__.return_value = response
        self.assertEqual(await fetch_questions(session, 3), [row()])
        session.get.assert_called_once_with(
            "/api/me/questions", params={"eventId": "3"}, allow_redirects=False
        )
        response.status = 403
        with self.assertRaises(ValueError):
            await fetch_questions(session, 3)
