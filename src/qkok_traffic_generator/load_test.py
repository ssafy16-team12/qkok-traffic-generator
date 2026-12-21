"""승인된 로컬·LAN 큐콕 한 방에서만 SPEC 4장의 실제 단계를 실행한다."""

import argparse
import asyncio
import json
import os
import re
import socket
import time
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from aiohttp.abc import AbstractResolver

from . import config, go_load, lan, scale
from .live import Run
from .measure import StageResults, distribution
from .resources import Resources
from .session_check import read_batch


class PinnedResolver(AbstractResolver):
    def __init__(self, target: lan.LanTarget | None = None):
        self.target = target

    async def resolve(self, host, port=0, family=socket.AF_INET):
        if self.target:
            if (host, port) != (lan.HOST, lan.PORT):
                raise PermissionError("LAN 시험 대상 불일치")
        elif host != "localhost":
            raise PermissionError("루프백 전용")
        return [
            {
                "hostname": host,
                "host": self.target.ip if self.target else "127.0.0.1",
                "port": port,
                "family": socket.AF_INET,
                "proto": socket.IPPROTO_TCP,
                "flags": socket.AI_NUMERICHOST,
            }
        ]

    async def close(self):
        pass


def validate(settings, spec, last, target=None):
    if target:
        if settings.base_url != lan.ORIGIN:
            raise ValueError("LAN 전용 출처를 확인하세요.")
    elif not re.fullmatch(r"https://localhost:[1-9][0-9]{0,4}", settings.base_url):
        raise ValueError("로컬 부하는 https://localhost:포트 전용입니다.")
    if spec.rooms != 1 or spec.connections_per_second > 100:
        raise ValueError("한 번에 한 방, 초당 최대 100명까지 연결하세요.")
    if (
        not spec.stage <= last <= len(spec.stages)
        or spec.stages[last - 1] > settings.participant_count
    ):
        raise ValueError("시작·종료 단계와 발급 인원을 확인하세요.")


def enough_files(pid, required):
    # HTTPS 프록시는 WebSocket 양쪽 소켓이 필요하다. 진행 중인 REST 등을 위해 여유를 둔다.
    directory = Path(f"/proc/{pid}")
    limits = (directory / "limits").read_text().splitlines()
    maximum = next(line.split()[3] for line in limits if line.startswith("Max open files"))
    return maximum == "unlimited" or len(
        list((directory / "fd").iterdir())
    ) + required + 128 <= int(maximum)


def burst_offset(at):
    """3초 선착순 기준 12개 묶음으로 나눈다."""
    return int(at * 4) / 4


def verdict(data, participants, expected, reason):
    if reason:
        return reason
    if data["approved"] != participants or data["sent"] != expected:
        return "missed_window"
    if data["accepted"] != expected or data["missing"] or data["unmatched_sequences"]:
        return "incomplete"
    if data["duplicates"] or data["out_of_order"]:
        return "delivery_order"
    return "passed"


class Stage(Run):
    # 10초 주기 브로커의 두 번째 검사 시각 직후까지 수신 여유를 둔다.
    heartbeat_tolerance = 3

    def __init__(self, settings, event, people, expiry, resources, target=None):
        super().__init__(settings, event, people, expiry)
        self.resolver = PinnedResolver(target)
        if target:
            self.ssl_context = target.context
        self.room.results = StageResults()
        self.room.batches = {}
        self.resources = resources
        self.started = time.monotonic()
        self.window = None
        self.lags = []
        self.send_lags = []

    async def participant(self, person):
        self.room.results.starts[person.user_id] = time.monotonic()
        await super().participant(person)

    async def sample(self):
        while True:
            self.resources.sample()
            before = time.monotonic()
            await asyncio.sleep(0.25)
            self.lags.append(max(0, time.monotonic() - before - 0.25))

    async def play(self, items):
        results = self.room.results
        self.window = time.monotonic()
        duration = self.settings.duration_seconds
        # 3초 선착순은 250ms씩 12개 묶음으로 나눈다. 평시에는 원래 시각을 지킨다.
        burst = duration == 3
        slot = 0.25 if burst else duration / len(items)
        for item in items:
            due = self.window + (burst_offset(item.at) if burst else item.at)
            delay = due - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            now = time.monotonic()
            if now >= self.window + duration:
                break
            # 슬롯이 지난 발화는 버린다. 지연 뒤에 누적된 요청을 한꺼번에 보내지 않는다.
            if now >= due + slot:
                continue
            user = self.people[item.participant - 1].user_id
            self.send_lags.append(now - due)
            await results.send(partial(self.send, user), user, item.text, now)
        await asyncio.sleep(max(0, self.window + duration - time.monotonic()))

    def report(self, index, profile, expected, reason):
        metrics = self.room.results
        data = metrics.report()
        window = self.window
        reason = verdict(data, len(self.people), expected, reason)
        last = max(
            (metrics.last[seq] for seq in metrics.accepted if seq in metrics.last), default=None
        )
        return {
            "stage": index,
            "profile": profile,
            "participants": len(self.people),
            "started": len(metrics.starts),
            "joined": self.joined,
            "connection_rate": self.settings.connections_per_second,
            "window_s": self.settings.duration_seconds,
            "planned": expected,
            "phase": self.phase,
            "batch_ms": 250 if profile == "first-come" else None,
            "last_send_ms": round((max(metrics.sent_at.values()) - window) * 1000, 3)
            if metrics.sent_at and window is not None
            else None,
            "entry_s": round(window - self.started, 3) if window is not None else None,
            "send_lag_ms": distribution(self.send_lags),
            "loop_lag_ms": distribution(self.lags),
            "tail_ms": round(max(0, last - window - self.settings.duration_seconds) * 1000, 3)
            if last is not None and window is not None and data["missing"] == 0
            else None,
            **data,
            **self.resources.report(),
            "status": reason,
        }


async def run_stages(
    settings, spec, last, profile, batch, pids, stream, *, binary=None, target=None
):
    event, people, expiry = batch
    for index in range(spec.stage, last + 1):
        step = replace(spec, stage=index)
        actions = scale.build(step, profile)
        scale.check(step, profile, actions)
        expected, seconds = scale.target(step.people, profile)
        cfg = replace(
            settings,
            participant_count=step.people,
            connections_per_second=spec.connections_per_second,
            duration_seconds=seconds,
        )
        stage = Stage(cfg, event, people[: step.people], expiry, Resources(pids), target)
        started_utc = datetime.now(UTC)
        mode = "lan" if target else "local"
        print(f"{mode} {index}단계 | {step.people}명 | {expected}건/{seconds}초", flush=True)
        reason = "interrupted"
        row = None
        try:
            stage.resources.sample()
            if not enough_files(os.getpid(), step.people) or (
                "proxy" in pids and not enough_files(pids["proxy"], step.people * 2)
            ):
                reason = "file_limit"
            elif binary:
                row = {
                    "engine": "go",
                    "stage": index,
                    "profile": profile,
                    "participants": step.people,
                    "connection_rate": spec.connections_per_second,
                    "window_s": seconds,
                    "batch_ms": 250 if profile == "first-come" else None,
                    "planned": expected,
                }
                await go_load.launch(
                    row, cfg, (event, stage.people, expiry), actions, pids, binary, target
                )
                status = row.pop("status")
                reason = verdict(row, step.people, expected, "" if status == "done" else status)
            else:
                async with asyncio.TaskGroup() as group:
                    sampler = group.create_task(stage.sample())
                    await stage.execute(actions)
                    sampler.cancel()
                stage.resources.sample()
                reason = ""
        except (ExceptionGroup, OSError, MemoryError, ValueError) as exc:
            reason = "aborted"
            for error, label in ((MemoryError, "memory"), (TimeoutError, "timeout")):
                if isinstance(exc, error) or (
                    isinstance(exc, ExceptionGroup) and exc.subgroup(error)
                ):
                    reason = label
                    break
        finally:
            if row is None:
                row = stage.report(index, profile, expected, reason)
                row["engine"] = "go" if binary else "python"
            else:
                row["status"] = reason
            row["mode"] = mode
            if target:
                row.pop("loopback_tx_bytes", None)
                row["started_utc"] = started_utc.isoformat(timespec="milliseconds")
                row["ended_utc"] = datetime.now(UTC).isoformat(timespec="milliseconds")
            print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
            print(
                f"{row['status']} | 승인 {row.get('approved', '-')} | 발화 {row.get('sent', '-')} | 접수 {row.get('accepted', '-')} | 수신 {row.get('received', '-')} | 미수신 {row.get('missing', '-')}",
                flush=True,
            )
        if row["status"] != "passed":
            return 1
        if index < last:
            await asyncio.sleep(3)
    return 0


def main():
    parser = argparse.ArgumentParser(description="격리된 로컬·LAN 큐콕 실부하", allow_abbrev=False)
    parser.add_argument("-c", "--config", type=Path, required=True)
    parser.add_argument("--mode", choices=("local", "lan"), default="local")
    parser.add_argument("--server-ip", help="LAN 서버의 사설 IPv4")
    parser.add_argument("--lan-cert", type=Path, help="LAN 서버의 공개 인증서")
    parser.add_argument("--engine", choices=("python", "go"), default="python")
    parser.add_argument("--scale", type=Path, default=Path("scale.example.yaml"))
    parser.add_argument("--stage", type=int, required=True)
    parser.add_argument("--to-stage", type=int)
    parser.add_argument("--profile", choices=("normal", "first-come"), required=True)
    parser.add_argument("--report", type=Path, required=True)
    for name in ("api", "chat", "persister", "classifier", "proxy"):
        parser.add_argument(f"--{name}-pid", type=int)
    args = parser.parse_args()
    binary = None
    if args.engine == "go":
        try:
            binary = go_load.executable()
        except ValueError:
            parser.error("가상환경 bin에 qkok-go-worker를 먼저 빌드하세요.")
    try:
        cfg, _, _ = config.load(args.config)
        spec = scale.load_scale(args.scale, args.stage, None)
        last = args.stage if args.to_stage is None else args.to_stage
        pids = {
            k.removesuffix("_pid"): v
            for k, v in vars(args).items()
            if k.endswith("_pid") and v is not None
        }
        target = lan.select_target(args.mode, args.server_ip, args.lan_cert, pids)
        validate(cfg, spec, last, target)
        if any(pid <= 0 for pid in pids.values()):
            raise ValueError
        # 전체 파일과 설정은 정확히 일치해야 한다. 이번 단계의 앞 N명만 사용한다.
        batch = read_batch(
            Path.home() / ".qkok-demo-cookies.tsv",
            replace(cfg, connections_per_second=spec.connections_per_second),
        )
        with os.fdopen(
            os.open(args.report, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
        ) as stream:
            return asyncio.run(
                run_stages(
                    cfg, spec, last, args.profile, batch, pids, stream, binary=binary, target=target
                )
            )
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, OverflowError, AttributeError):
        parser.error("모드·주소·인증서·설정·발급 파일·단계·프로세스·새 보고서 경로를 확인하세요.")


if __name__ == "__main__":
    raise SystemExit(main())
