"""시연 계획과 별도로 기록한 질문별 관측 그룹을 대조한다."""

import argparse
from collections import defaultdict
from pathlib import Path

import yaml

from .config import load, read_yaml
from .observations import observe
from .schedule import Chat, plan


def compare(expected: dict[str, str], observed: dict) -> bool:
    if set(observed) != {"groups"} or not isinstance(observed["groups"], dict):
        raise ValueError("관측 파일은 --template 형식을 사용하세요.")
    values = observed["groups"]
    if values.keys() - expected.keys():
        raise ValueError("계획에 없는 질문 ID가 있습니다. 같은 설정의 기록인지 확인하세요.")
    actual_by_group = defaultdict(set)
    expected_by_id = defaultdict(set)
    incomplete = defaultdict(list)
    for key, group in expected.items():
        value = values.get(key)
        if value is None:
            incomplete["미관측"].append(key)
        elif type(value) is int and 1 <= value < 2**63:
            actual_by_group[group].add(value)
            expected_by_id[value].add(group)
        elif isinstance(value, str) and value in ("PENDING", "FAILED", "REJECTED"):
            incomplete[value].append(key)
        else:
            raise ValueError("그룹 ID는 양의 BIGINT, 미확정은 null 또는 상태 문자열로 기록하세요.")
    for status, keys in incomplete.items():
        print(f"{status} {len(keys)}건 | {', '.join(keys)}")
    split = {group for group, ids in actual_by_group.items() if len(ids) > 1}
    merged = {number for number, labels in expected_by_id.items() if len(labels) > 1}
    if split:
        keys = [
            key
            for key, group in expected.items()
            if group in split and type(values.get(key)) is int
        ]
        print(f"분리 | {', '.join(keys)}")
    if merged:
        keys = [key for key in expected if values.get(key) in merged]
        print(f"잘못된 병합 | {', '.join(keys)}")
    success = bool(expected) and not (incomplete or split or merged)
    result = "일치" if success else "미검증 또는 불일치"
    print(f"기록한 질문 간 군집 관계 {result} | 실제 모델 구동 여부와 품질 지표는 별도 확인")
    return success


def summarize(items: list[Chat], expected: dict[str, str]) -> None:
    groups = defaultdict(list)
    for item in items:
        groups[expected[item.question_id]].append(item)
    print(f"오프라인 계획 | 질문 {len(items)}건 | 기대 그룹 {len(groups)}개 | 실제 전송 0건")
    for members in groups.values():
        people = len({m.participant for m in members})
        kind = "단독" if len(members) == 1 else "유사"
        order = ", ".join(f"{m.question_id}({m.at:.2f}초)" for m in members)
        print(f"{kind} | 고유 질문자 {people}명 | {order}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="촬영 질문 계획과 관측 결과 대조", allow_abbrev=False
    )
    parser.add_argument("-c", "--config", type=Path, default=Path("config.example.yaml"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--observed", type=Path, help="실제 관측을 별도로 기록한 로컬 YAML")
    mode.add_argument("--responses", type=Path, help="참여자 순번별 내 질문 응답 YAML")
    mode.add_argument(
        "--template", action="store_true", help="빈 관측 양식을 표준 출력으로 내보내기"
    )
    args = parser.parse_args()
    try:
        settings, scenario, labels = load(args.config)
        items = [item for item in plan(settings, scenario) if item.question_id]
        if not items:
            raise ValueError("시간표에 질문이 없습니다. 질문 비율과 시연 시간을 확인하세요.")
        expected = {item.question_id: labels[item.question_id] for item in items}
        if args.template:
            print(
                yaml.safe_dump(
                    {"groups": dict.fromkeys(expected)}, sort_keys=False, allow_unicode=True
                ),
                end="",
            )
            return 0
        summarize(items, expected)
        if args.responses:
            actual = observe(list(plan(settings, scenario)), read_yaml(args.responses))
            return 0 if compare(expected, actual) else 1
        if args.observed is None:
            print("관측 기록 없음 | AI 군집 미검증")
            return 0
        return 0 if compare(expected, read_yaml(args.observed)) else 1
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
