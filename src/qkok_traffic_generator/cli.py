"""큐콕 촬영 리허설 명령행 도구."""

import argparse
import asyncio
from pathlib import Path

from .config import Scenario, Settings, load
from .schedule import plan


async def rehearse(settings: Settings, scenario: Scenario, realtime: bool) -> None:
    print("오프라인 리허설 | 네트워크 전송 없음 | 접수·수신·AI 미검증")
    count = settings.participant_count
    interval = 1 / settings.connections_per_second
    for index in range(count):
        if realtime and index:
            await asyncio.sleep(interval)
        print(f"준비 {index * interval:6.2f}초 | 참여자 {index + 1:03} 연결 예정")

    chats = questions = 0
    last = 0.0
    active = set()
    try:
        for item in plan(settings, scenario):
            if realtime:
                await asyncio.sleep(item.at - last)
            last = item.at
            active.add(item.participant)
            if item.question_id:
                questions += 1
            else:
                chats += 1
            print(
                f"{item.at:6.2f}초 | 참여자 {item.participant:03} | "
                f"{item.question_id or '일반'} | {item.text}",
                flush=True,
            )
        if realtime:
            await asyncio.sleep(settings.duration_seconds - last)
    finally:
        total = chats + questions
        print(
            f"발화자 {len(active)}/{count}명 | 계획 {total}건 | 일반 {chats}건 | "
            f"질문 {questions}건 ({questions / max(total, 1):.1%}) | 실제 전송 0건"
        )
        if questions == len(scenario.questions):
            print("질문 목록을 모두 사용했습니다. 같은 질문은 반복하지 않습니다.")


def main() -> int:
    parser = argparse.ArgumentParser(description="큐콕 행사 채팅 시연 리허설", allow_abbrev=False)
    parser.add_argument(
        "mode", choices=["preview", "rehearse", "live"], nargs="?", default="preview"
    )
    parser.add_argument("-c", "--config", type=Path, default=Path("config.example.yaml"))
    args = parser.parse_args()
    if args.mode == "live":
        parser.error("실제 연결 차단 — 일괄 발급, CSRF, 입장, 구독 승인과 배치 계약 확인 필요")
    try:
        settings, scenario, _ = load(args.config)
        asyncio.run(rehearse(settings, scenario, args.mode == "rehearse"))
    except ValueError as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        print("리허설 중단")
        return 130
    return 0
