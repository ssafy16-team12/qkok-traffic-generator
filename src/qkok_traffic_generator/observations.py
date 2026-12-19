"""한 행사에서 발화자별로 받은 내 질문 응답을 검증용 그룹 번호로 변환한다."""

from collections import Counter, defaultdict
from datetime import datetime

from .schedule import Chat


async def fetch_questions(session, event_id: int) -> list:
    async with session.get(
        "/api/me/questions", params={"eventId": str(event_id)}, allow_redirects=False
    ) as response:
        rows = await response.json() if response.status == 200 else None
        if not isinstance(rows, list):
            raise ValueError("내 질문 조회 실패")  # noqa: TRY004
        return rows


def positive_id(value):
    return type(value) is int and 0 < value < 2**63


def validate(row, seen):
    try:
        number = row["questionId"]
        text = row["text"]
        group = row["groupId"]
        status = row["groupStatus"]
        title = row["representativeText"]
        at = datetime.fromisoformat(str(row["askedAt"]))
    except (TypeError, KeyError, ValueError, OverflowError):
        raise ValueError("내 질문 응답 필드 오류") from None
    if (
        not positive_id(number)
        or number in seen
        or not isinstance(text, str)
        or not text.strip()
        or at.tzinfo is None
    ):
        raise ValueError("내 질문 식별자·내용·시각 오류")
    seen.add(number)
    if group is None and status is None and title is None:
        return None
    if (
        not positive_id(group)
        or status not in ("OPEN", "ANSWERING", "ANSWERED")
        or not isinstance(title, str)
        or not title.strip()
    ):
        raise ValueError("내 질문 그룹 정보 오류")
    return group


def observe(plan: list[Chat], responses: dict) -> dict:
    # 응답에는 clientMsgId가 없다. 일반 채팅까지 포함해 일대일로 대조되는 경우만 쓴다.
    counts = Counter((item.participant, item.text) for item in plan)
    seen = set()
    matches = defaultdict(list)
    for participant, rows in responses.items():
        if not positive_id(participant) or not isinstance(rows, list):
            raise ValueError("참여자 순번과 내 질문 응답 배열을 확인하세요.")
        for row in rows:
            group = validate(row, seen)
            matches[participant, row["text"]].append(group)
    groups = {}
    for item in plan:
        if item.question_id:
            key = (item.participant, item.text)
            ids = matches[key]
            groups[item.question_id] = ids[0] if counts[key] == len(ids) == 1 else None
    return {"groups": groups}
