"""큐콕 촬영 리허설 명령행 도구."""

import argparse
import asyncio
from pathlib import Path

from .config import Scenario, Settings, load
from .dashboard import Dashboard
from .ramp import run_ramp
from .scale import PROFILES, list_stages, load_scale, run_scale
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
        "mode",
        choices=["preview", "rehearse", "stages", "ramp", "live"],
        nargs="?",
        default="preview",
    )
    parser.add_argument("-c", "--config", type=Path)
    parser.add_argument(
        "--profile", choices=PROFILES, help="규모별 상황 (기본값은 개별 채팅 시나리오)"
    )
    parser.add_argument("--stage", type=int, help="규모 설정의 단계 번호 (1부터)")
    parser.add_argument("--rooms", type=int, choices=(1, 2), help="동시에 진행할 방 수")
    parser.add_argument(
        "--to-stage", type=int, help="ramp에서 실행할 마지막 단계 (기본은 단일 단계)"
    )
    parser.add_argument("--report", type=Path, help="ramp 결과를 저장할 새 JSONL 파일")
    parser.add_argument(
        "--dashboard", action="store_true", help="ramp의 단계별 처리 현황을 한 화면에서 확인"
    )
    args = parser.parse_args()
    try:
        if args.mode == "live":
            from .live import live

            if (
                args.config is None
                or any(
                    x is not None
                    for x in (args.profile, args.stage, args.rooms, args.to_stage, args.report)
                )
                or args.dashboard
            ):
                parser.error("live는 격리 시연용 -c 설정 파일만 지정하세요.")
            settings, scenario, _ = load(args.config)
            return asyncio.run(live(settings, scenario))
        if args.mode == "ramp":
            if not args.profile:
                parser.error("ramp는 --profile로 상황을 지정하세요.")
            scale = load_scale(args.config or Path("scale.example.yaml"), args.stage, args.rooms)
            try:
                if args.dashboard:
                    with Dashboard() as board:
                        return run_ramp(scale, args.profile, args.to_stage, args.report, board)
                return run_ramp(scale, args.profile, args.to_stage, args.report)
            except OSError:
                parser.error("실행 또는 기록 실패. 새 결과 파일 경로와 쓰기 권한을 확인하세요.")
        if args.to_stage is not None or args.report or args.dashboard:
            parser.error("--to-stage, --report, --dashboard는 ramp 전용입니다.")
        if args.mode == "stages" or args.profile:
            if args.mode == "stages" and (args.profile or args.stage is not None):
                parser.error("stages는 모든 단계와 상황을 표시합니다. --rooms만 지정하세요.")
            scale = load_scale(args.config or Path("scale.example.yaml"), args.stage, args.rooms)
            if args.mode == "stages":
                list_stages(scale)
            else:
                asyncio.run(run_scale(scale, args.profile, args.mode == "rehearse"))
            return 0
        if args.stage is not None or args.rooms is not None:
            parser.error("규모 단계를 사용하려면 --profile을 함께 지정하세요.")
        settings, scenario, _ = load(args.config or Path("config.example.yaml"))
        asyncio.run(rehearse(settings, scenario, args.mode == "rehearse"))
    except ValueError as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        print("리허설 중단")
        return 130
    return 0
