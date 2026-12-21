"""시연 설정과 전송 데이터, 검증용 정답을 읽는다."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yaml


@dataclass(frozen=True)
class Settings:
    base_url: str = field(repr=False)
    join_code: str = field(repr=False)
    participant_count: int
    connections_per_second: float
    messages_per_second: float
    question_ratio: float
    duration_seconds: int
    seed: int


@dataclass(frozen=True)
class Scenario:
    chat: tuple[str, ...]
    questions: dict[str, str]


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("중복된 YAML 키")
        return result


def read_yaml(path: Path) -> dict:
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
    except (OSError, UnicodeError, yaml.YAMLError, ValueError, RecursionError):
        # YAML 파서 오류에는 설정 원문이 들어갈 수 있다.
        raise ValueError("YAML 파일 경로와 문법을 확인하세요.") from None
    if not isinstance(data, dict):
        raise ValueError("설정 파일 구조 오류")  # noqa: TRY004
    return data


def validate_text(text: str) -> None:
    if (
        not isinstance(text, str)
        or not text.strip()
        or len(text) > 500
        or not text.isprintable()
        or re.search(r"[\ud800-\udfff]", text)
    ):
        raise ValueError("채팅은 제어 문자를 제외한 1~500자의 한 줄이어야 합니다.")


def load(path: Path, *, connection_limit: int = 10) -> tuple[Settings, Scenario, dict[str, str]]:
    data = read_yaml(path)
    if set(data) != set(Settings.__annotations__) | {"scenario", "expected_clusters"}:
        raise ValueError("필수 설정과 알 수 없는 항목을 예시 YAML과 대조하세요.")
    for key in ("scenario", "expected_clusters", "join_code", "base_url"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"{key} 문자열이 필요합니다.")
    source = read_yaml(path.parent / data.pop("scenario"))
    expected = read_yaml(path.parent / data.pop("expected_clusters"))
    data["base_url"] = os.environ.get("QKOK_BASE_URL") or data["base_url"]
    try:
        url = urlsplit(data["base_url"])
        valid = (
            url.scheme == "https"
            and url.hostname
            and url.username is None
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
            and url.port != 0
            and not re.search(r"[\s\\]", data["base_url"])
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("base_url에는 HTTPS 출처만 지정하세요.")
    data["base_url"] = data["base_url"].rstrip("/")
    if not re.fullmatch(r"[A-Za-z0-9]{1,20}", data["join_code"]):
        raise ValueError("join_code 형식을 확인하세요.")
    for key, high in (("participant_count", 10000), ("duration_seconds", 1800)):
        if type(data[key]) is not int or not 1 <= data[key] <= high:
            raise ValueError(f"{key} 범위는 1~{high} 정수입니다.")
    if type(data["seed"]) is not int:
        raise ValueError("seed는 정수여야 합니다.")
    for key in ("connections_per_second", "messages_per_second", "question_ratio"):
        value = data[key]
        low, high = (0, 1) if key == "question_ratio" else (0.1, 10)
        if key == "connections_per_second":
            high = connection_limit
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"{key} 범위는 {low}~{high}입니다.")
    if set(source) != {"chat", "questions"}:
        raise ValueError("시나리오에는 chat과 questions가 필요합니다.")
    chat, questions = source["chat"], source["questions"]
    if not isinstance(chat, list) or not chat or not isinstance(questions, dict) or not questions:
        raise ValueError("일반 채팅 목록과 질문 ID별 문장을 입력하세요.")
    texts = [*chat, *questions.values()]
    for text in texts:
        validate_text(text)
    if len(texts) != len(set(texts)):
        raise ValueError("시나리오에 같은 문장이 두 번 들어 있습니다.")
    if expected.keys() != questions.keys() or not all(
        isinstance(v, str) and v.strip() and v.isprintable()
        for v in [*questions, *expected.values()]
    ):
        raise ValueError("질문 ID와 기대 군집 파일을 대조하세요.")
    return Settings(**data), Scenario(tuple(chat), questions), expected
