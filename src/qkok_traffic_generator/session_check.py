"""시연 전용 단기 쿠키로 큐콕 REST 경로를 점검한다."""

import argparse
import asyncio
import os
import re
import stat
import time
from pathlib import Path

import aiohttp

from .config import load
from .observations import fetch_questions, observe
from .schedule import plan
from .service import (
    Participant,
    check_participants,
    csrf_headers,
    enter,
    event_by_code,
    identify,
    session_for,
    verify_visit,
)
from .stomp import SessionExpired, check_connection
from .verification import compare


def read_batch(path, settings):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="ascii") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
            or info.st_size > 32_000_000
        ):
            raise ValueError("로그인 파일 권한 오류")
        origin, event = stream.readline().rstrip("\n").split("\t")
        if (
            origin != settings.base_url
            or not re.fullmatch(r"https://[a-z][a-z0-9.-]*(?::[0-9]{1,5})?", origin)
            or not 0 < int(event) < 2**63
        ):
            raise ValueError("발급 대상 불일치")
        people = []
        expiry = float("inf")
        for line in stream:
            user, expires, token = line.rstrip("\n").split("\t")
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+\.[a-zA-Z0-9_-]+", token):
                raise ValueError("쿠키 형식 오류")
            people.append(Participant(int(user), token))
            expiry = min(expiry, int(expires))
    check_participants(people, settings.participant_count)
    if expiry <= time.time() + (len(people) - 1) / settings.connections_per_second:
        raise ValueError("남은 로그인 시간이 부족합니다.")
    return int(event), people, expiry


async def run(settings, scenario, labels, path, mode):
    try:
        event, people, expiry = read_batch(path, settings)
    except (ValueError, OSError, OverflowError):
        print("로그인 파일의 소유자·권한·출처·인원·만료 시간과 연결 속도를 확인하세요.")
        return 2
    responses = {}
    statuses = set()
    interval = 1 / settings.connections_per_second
    next_start = time.monotonic()
    completed = 0
    try:
        for ordinal, person in enumerate(people, 1):
            await asyncio.sleep(max(0, next_start - time.monotonic()))
            if time.time() >= expiry:
                raise PermissionError("로그인 만료")
            next_start = time.monotonic() + interval
            async with session_for(settings.base_url, person) as session:
                if mode == "join":
                    await enter(session, person, settings.join_code, event)
                else:
                    await identify(session, person)
                    found, status = await event_by_code(session, settings.join_code)
                    if found != event:
                        raise PermissionError("행사 번호 불일치")
                    statuses.add(status)
                    if mode == "ws-check":
                        if status != "LIVE":
                            raise PermissionError("진행 중인 행사에서만 연결할 수 있습니다.")
                        await verify_visit(session, event)
                        headers = await csrf_headers(session)
                        await check_connection(session, settings.base_url, headers)
                    elif mode == "questions":
                        responses[ordinal] = await fetch_questions(session, event)
            completed += 1
            if completed % 50 == 0:
                print(f"확인 중 | {completed}/{len(people)}명", flush=True)
        if mode == "check":
            print("조회한 행사 상태 | " + ", ".join(sorted(statuses)))
        print(f"{mode} | 확인 {completed}명 | 채팅 전송 0건")
        if mode == "ws-check":
            print("STOMP 1.2 연결 확인 | 구독 승인·접수·전파·AI 미검증")
        if mode == "questions":
            items = list(plan(settings, scenario))
            expected = {i.question_id: labels[i.question_id] for i in items if i.question_id}
            return 0 if compare(expected, observe(items, responses)) else 1
        return 0
    except SessionExpired:
        print(f"WebSocket 로그인 만료·로그아웃(4401) | 확인 {completed}명 | 중단")
        return 1
    except (aiohttp.ClientError, OSError, ValueError, RecursionError, OverflowError):
        # 응답 원문과 예외에는 인증 정보가 들어갈 수 있다. 입장 요청은 재시도하지 않는다.
        print(f"{mode} 중단 | 확인 {completed}명 | 인증·행사 상태·응답을 확인하세요.")
        return 1


def main():
    parser = argparse.ArgumentParser(
        description="격리 시연 행사에서 로그인 확인 또는 입장·내 질문 검사", allow_abbrev=False
    )
    parser.add_argument("-c", "--config", type=Path, required=True)
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--ws-check",
        action="store_const",
        dest="mode",
        const="ws-check",
        help="입장 후 STOMP 연결만 확인",
    )
    options.add_argument(
        "--join", action="store_const", dest="mode", const="join", help="실제 행사 입장 요청"
    )
    options.add_argument(
        "--questions",
        action="store_const",
        dest="mode",
        const="questions",
        help="입장한 사용자의 내 질문 대조",
    )
    args = parser.parse_args()
    mode = args.mode or "check"
    try:
        settings, scenario, labels = load(args.config)
        return asyncio.run(
            run(settings, scenario, labels, Path.home() / ".qkok-demo-cookies.tsv", mode)
        )
    except ValueError as error:
        parser.error(str(error))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
