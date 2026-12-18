"""촬영용 진행표. 호스트 대기와 실제 서비스 상태를 구분한다."""

import argparse
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .config import load, read_yaml, validate_text
from .scale import build, check, load_scale
from .schedule import Chat, plan


@dataclass(frozen=True)
class Scene:
    title: str
    seconds: int
    gates: dict[int, str]
    chats: list[Chat]
    reads: Counter


def load_show(path, stage):
    data = read_yaml(path)
    if (
        set(data) != {"scale", "scenes"}
        or not isinstance(data["scale"], str)
        or not isinstance(data["scenes"], list)
        or not data["scenes"]
    ):
        raise ValueError("presentation.yaml의 설정 구조를 확인하세요.")
    scale = load_scale(path.parent / data["scale"], stage, 1)
    scenes = []
    last = {}
    offset = 0
    ids = set()
    for item in data["scenes"]:
        if (
            not isinstance(item, dict)
            or set(item) - {"title", "seconds", "source", "lines", "gates"}
            or ("source" in item) == ("lines" in item)
        ):
            raise ValueError("장면에는 source 또는 lines 하나가 필요합니다.")
        title = item.get("title")
        validate_text(title)
        seconds = item.get("seconds")
        gates = item.get("gates", {})
        if type(seconds) is not int or not 1 <= seconds <= 1800 or not isinstance(gates, dict):
            raise ValueError("장면 길이와 진행 대기를 확인하세요.")
        for at, cue in gates.items():
            if type(at) is not int or not 0 <= at < seconds:
                raise ValueError("진행 대기는 해당 장면 안의 정수 초로 지정하세요.")
            validate_text(cue)
        chats = []
        reads = Counter()
        if "lines" in item:
            lines = item["lines"]
            if not isinstance(lines, list) or not 1 <= len(lines) <= seconds:
                raise ValueError("대본은 초당 최대 한 줄씩 지정하세요.")
            for i, text in enumerate(lines):
                validate_text(text)
                chats.append(Chat(i * seconds // len(lines), 1 + (i + offset) % scale.people, text))
        else:
            source = item["source"]
            if not isinstance(source, str) or not source:
                raise ValueError("장면 설정 파일 또는 규모별 상황을 입력하세요.")
            if source in ("first-come", "announcement"):
                if seconds < 3:
                    raise ValueError("선착순과 조회 장면은 최소 3초입니다.")
                actions = build(scale, source)
                check(scale, source, actions)
                for action in actions:
                    if action.text is None:
                        reads[int(action.at)] += 1
                    else:
                        chats.append(Chat(action.at, action.participant, action.text))
            else:
                settings, scenario, _ = load(path.parent / source)
                if settings.duration_seconds > seconds or settings.participant_count > scale.people:
                    raise ValueError("채팅 설정의 시간이나 인원이 장면 범위를 초과합니다.")
                chats = list(plan(settings, scenario))
        for chat in chats:
            if chat.question_id:
                if chat.question_id in ids:
                    raise ValueError("시연 내 질문 ID가 중복됩니다.")
                ids.add(chat.question_id)
            at = offset + chat.at
            if at - last.get(chat.participant, -10) < 1.3 - 1e-9:
                raise ValueError("장면 사이의 사용자별 발화 간격을 더 확보하세요.")
            last[chat.participant] = at
        scenes.append(Scene(title, seconds, gates, chats, reads))
        offset += seconds
    return scale, scenes


def confirm():
    while True:
        try:
            answer = input("[Enter] 계속  [q] 종료 > ").strip().lower()
        except EOFError:
            return False
        if answer in ("", "q"):
            return answer == ""


def play(scale, scenes, realtime, auto):
    duration = sum(s.seconds for s in scenes)
    prep = (scale.people - 1) / scale.connections_per_second
    print(
        f"오프라인 촬영 | {scale.stage}단계 {scale.people}명 | 준비 {prep:.2f}초 + 본편 {duration}초 | 실제 전송 0건 | AI·당첨 미검증",
        flush=True,
    )
    start = time.monotonic()
    if realtime:
        time.sleep(prep)
    start += prep
    offset = 0
    messages = questions = reads = 0
    for number, scene in enumerate(scenes, 1):
        print(
            f"\n[{number}/{len(scenes)}] {offset:03}초 {scene.title} ({scene.seconds}초)",
            flush=True,
        )
        buckets = Counter(int(c.at) for c in scene.chats)
        index = 0
        for second in range(scene.seconds):
            tick = offset + second
            if realtime:
                time.sleep(max(0, start + tick - time.monotonic()))
            if second in scene.gates:
                print(f"{tick:03}초 | 호스트 확인 | {scene.gates[second]}", flush=True)
                if realtime and not auto:
                    paused = time.monotonic()
                    if not confirm():
                        print("진행 중단 | 실제 전송 0건")
                        return 130
                    start += time.monotonic() - paused
            size = buckets[second]
            group = scene.chats[index : index + size]
            index += size
            messages += size
            questions += sum(c.question_id is not None for c in group)
            reads += scene.reads[second]
            if size > 10:
                print(f"{tick:03}초 | 채팅 {size}건 예정 | 예시 {group[0].text}", flush=True)
            else:
                for c in group:
                    if realtime and c.at > second:
                        time.sleep(max(0, start + offset + c.at - time.monotonic()))
                    print(
                        f"{offset + c.at:06.2f}초 | 참여자 {c.participant} | {c.question_id or '일반'} | {c.text}",
                        flush=True,
                    )
            if scene.reads[second]:
                print(f"{tick:03}초 | 조회 {scene.reads[second]}명 예정", flush=True)
        offset += scene.seconds
        if realtime:
            time.sleep(max(0, start + offset - time.monotonic()))
    print(
        f"진행표 완료 | 일반 {messages - questions}건 | 질문 {questions}건 | 조회 {reads}명 예정 | 실제 전송 0건"
    )
    return 0


def main():
    parser = argparse.ArgumentParser(description="큐콕 통합 촬영 리허설", allow_abbrev=False)
    parser.add_argument("mode", choices=["preview", "rehearse"], default="preview", nargs="?")
    parser.add_argument("-c", "--config", type=Path, default=Path("presentation.yaml"))
    parser.add_argument("--stage", type=int)
    parser.add_argument(
        "--auto", action="store_true", help="호스트 확인에서 대기하지 않고 시간표만 재생"
    )
    args = parser.parse_args()
    try:
        return play(*load_show(args.config, args.stage), args.mode == "rehearse", args.auto)
    except ValueError as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        print("촬영 중단 | 실제 전송 0건")
        return 130
