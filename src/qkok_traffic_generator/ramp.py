"""제너레이터 자체의 단계별 실행. 소켓과 실제 접수 응답은 사용하지 않는다."""

import json
import time
from contextlib import nullcontext
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .chat import outgoing
from .scale import PROFILES, Scale, build, check, target
from .stomp import Decoder, chat_frame


@dataclass
class Result:
    stage: int
    rooms: int
    people_per_room: int
    profile: str
    planned: int
    mode: str = "local"
    status: str = "running"
    prepared: int = 0
    frames: int = 0
    read_cues: int = 0
    encoded_bytes: int = 0
    max_lag_ms: float = 0.0
    elapsed_seconds: float = 0.0


def roundtrip(decoder, room, text):
    _, body = outgoing(text)
    frame = chat_frame(room, body)
    raw = frame.encode().encode("utf-8")
    decoded = decoder.feed(raw)
    if (
        len(decoded) != 1
        or decoded[0].command != "SEND"
        or decoded[0].body != frame.body
        or decoded[0].headers.get("destination") != frame.headers["destination"]
        or decoder.buffer
    ):
        raise ValueError("로컬 STOMP 대조 실패")
    return len(raw)


def progress(row):
    print(
        f"{row.stage}단계 | 준비 {row.prepared}/{row.rooms * row.people_per_room}명 | "
        f"로컬 프레임 {row.frames}건 | 조회 시점 {row.read_cues}건 | "
        f"최대 지연 {row.max_lag_ms:.1f}ms | {row.status}",
        flush=True,
    )


def run_stage(scale, row, update=progress, clock=time):
    actions = build(scale, row.profile)
    check(scale, row.profile, actions)
    _, duration = target(scale.people, row.profile)
    start = clock.monotonic()
    last_update = -1.0
    decoders = []

    def wait_until(at):
        nonlocal last_update
        while True:
            row.elapsed_seconds = clock.monotonic() - start
            if row.elapsed_seconds - last_update >= 1:
                update(row)
                last_update = row.elapsed_seconds
                continue
            remaining = at - row.elapsed_seconds
            if remaining <= 1e-9:
                return
            clock.sleep(min(remaining, 0.25))

    try:
        for index in range(scale.rooms * scale.people):
            at = index / scale.connections_per_second
            wait_until(at)
            if row.elapsed_seconds - at >= 0.1:
                row.max_lag_ms = (row.elapsed_seconds - at) * 1000
                row.status = "late"
                return
            decoders.append(Decoder())
            row.prepared += 1
        # 준비 지연이 채팅 구간의 몰아 처리로 이어지지 않게 시작점을 새로 잡는다.
        base = clock.monotonic() - start
        for item in actions:
            at = base + item.at
            wait_until(at)
            lag = row.elapsed_seconds - at
            row.max_lag_ms = max(row.max_lag_ms, lag * 1000)
            if lag >= 0.1 or row.elapsed_seconds >= base + duration:
                row.status = "late"
                return
            if item.text is None:
                row.read_cues += 1
            else:
                row.encoded_bytes += roundtrip(decoders[item.participant - 1], item.room, item.text)
                row.frames += 1
        row.status = "completed" if clock.monotonic() - start <= base + duration else "late"
        if row.status == "completed":
            wait_until(base + duration)
    except KeyboardInterrupt:
        row.status = "interrupted"
        raise
    except ValueError:
        row.status = "failed"
        raise
    finally:
        row.elapsed_seconds = clock.monotonic() - start


def run_ramp(scale: Scale, profile: str, end: int | None, report: Path | None, board=None) -> int:
    last = scale.stage if end is None else end
    if not scale.stage <= last <= len(scale.stages):
        raise ValueError("끝 단계는 시작 단계 이상, 마지막 단계 이하여야 합니다.")
    print(
        f"로컬 부하 | {PROFILES[profile]} | {scale.stage}~{last}단계 | 실제 전송 0건 | 서버 성능 미검증",
        flush=True,
    )
    with report.open("x", encoding="utf-8") if report else nullcontext() as stream:
        for stage in range(scale.stage, last + 1):
            current = replace(scale, stage=stage)
            planned = target(current.people, profile)[0] * current.rooms
            row = Result(stage, current.rooms, current.people, profile, planned)
            duration = (
                current.people * current.rooms - 1
            ) / current.connections_per_second + target(current.people, profile)[1]

            def update(result, seconds=duration):
                if board:
                    board.ramp(result, seconds)
                else:
                    progress(result)

            try:
                run_stage(current, row, update, board or time)
            finally:
                if stream is not None:
                    stream.write(json.dumps(asdict(row)) + "\n")
                    stream.flush()
                update(row)
            if row.status != "completed":
                print(f"다음 단계 중단 | 시작 단계 권장값 --stage {max(1, stage - 1)}")
                return 1
    return 0
