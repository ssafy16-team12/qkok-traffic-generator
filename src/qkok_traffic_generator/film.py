"""인증된 로컬 참여자 세션으로 호스트 조작에 맞춰 촬영한다."""

import argparse
import asyncio
import json
import os
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

from . import config, service
from .film_control import Control, Stop
from .film_metrics import FilmResults
from .film_plan import ORDER, load_script, prepare
from .film_prizes import Prizes
from .film_questions import Questions
from .film_timeline import open_timeline
from .load_test import Stage, enough_files
from .measure import distribution
from .resources import Resources
from .session_check import read_batch

CUES = {
    "entry": "전원 구독 완료. 실제 참여자 입장과 화면을 확인하세요.",
    "chat": "채팅 화면을 준비하세요. 실제 참여자도 채팅할 수 있습니다.",
    "questions": "실제 참여자가 소스 코드 공개 계획을 질문한 후 가상 질문을 시작하세요.",
    "clusters": "호스트 화면에서 질문 묶음과 실제 참여자 질문 편입을 확인하세요.",
    "answer": "호스트가 답변을 시작하고 실제 참여자 기기에서 알림을 확인하세요.",
    "encore": "답변 완료 후 같은 주제의 질문을 다시 보냅니다.",
    "first": "먼저 n을 누르고 대기 안내가 뜨면 호스트가 선착순을 시작하세요.",
    "celebrate": "현황판과 실제 당첨자의 수신함·기프티콘을 확인한 뒤 반응을 보냅니다.",
    "random": "랜덤 경품의 응모를 확인합니다. 안내 전까지 마감하지 마세요.",
    "closing": "마지막 인사를 보냅니다. 종료 안내가 뜬 뒤 호스트가 행사를 종료하세요.",
}


def failures(stats):
    return any(
        stats[k]
        for k in (
            "missing",
            "unmatched_sequences",
            "duplicates",
            "out_of_order",
            "unconfirmed",
            "rejected",
        )
    )


def percentiles(data):
    return "/".join(str(data[k]) if data[k] is not None else "-" for k in ("p50", "p95", "p99"))


class Film(Stage):
    def __init__(self, settings, batch, path, spec, resources, ids):
        event, people, expiry = batch
        super().__init__(settings, event, people, expiry, resources)
        self.room.results = FilmResults(self.room, {p.user_id for p in people})
        self.control = Control()
        self.ids = ids
        self.prizes = Prizes(event, self.sessions, pause=self.control)
        self.questions = Questions(event, self.sessions, path.parent / spec["questions_file"])
        self.refresh_seconds = spec["refresh_seconds"]
        self.question_keys = {}
        self.question_lock = asyncio.Lock()
        self.snapshot = None
        self.scene = "entry"
        self.steps = []
        self.last_send = {}
        self.last_display = self.started
        self.prev_sent = 0
        self.prize_error = False
        self.confirmed_end = False

    async def before_entry(self):
        await self.control.until(self.control.now())

    def register_questions(self):
        for key in list(self.question_keys):
            ack = self.room.results.accepted_details.get(key)
            if ack:
                self.questions.track(*self.question_keys.pop(key), ack[1])

    async def poll_questions(self):
        while True:
            await asyncio.sleep(self.refresh_seconds)
            self.register_questions()
            if not self.closing:
                async with self.question_lock:
                    await self.questions.refresh()

    engine = "python"

    def stats(self):
        return self.room.results.report()

    async def refresh_stats(self):
        return self.stats()

    def progress(self):
        now = time.monotonic()
        stats = self.stats()
        ai = self.questions.report()
        ttl = max(0, int(self.expiry - time.time()))
        rates = (stats["sent"] - self.prev_sent) / max(0.001, now - self.last_display)
        self.prev_sent, self.last_display = stats["sent"], now
        processes = self.resources.report()["processes"]
        usage = processes.get("worker", processes["generator"])
        state = (
            "정지"
            if self.control.paused is not None
            else "대기"
            if self.control.waiting
            else self.phase
        )
        sockets = f"WS {len(self.sessions)}" if self.engine == "python" else "Go"
        print(
            f"[혼합 실측 +{int(now - self.started)}초] {self.scene} · {state} | 로그인 {ttl}초"
            f"{' ⚠ 장면을 마치고 재발급하세요' if ttl <= 120 else ''}\n"
            f"목표 {len(self.people)} 입장 {self.joined} {sockets} 구독 {stats['approved']} | "
            f"가상 {stats['sent']} ({rates:.1f}건/s) 접수 {stats['accepted']} 거절 {sum(stats['rejected'].values())} 미확인 {stats['unconfirmed']} | 외부 {stats['external']}건\n"
            f"가상 수신 {stats['received']} 미도착 {stats['missing']} 중복 {stats['duplicates']} 역순 {stats['out_of_order']} | "
            f"p50/95/99 ms 접수 {percentiles(stats['ack_ms'])} 전원 {percentiles(stats['all_ms'])} 발화 지연 {percentiles(distribution(self.send_lags))}\n"
            f"{self.engine} 평균 CPU {usage['mean_cpu_cores']}코어 최대 RSS {usage['peak_rss_mib']}MiB | "
            f"질문 편입 {ai['grouped']}/{ai['tracked']} 미노출 {ai['unseen']} 대기·실패 미구분 {ai['pending_or_failed']} | {self.prizes.status}"
            + (f"\n{self.control.cue} [n 다음]" if self.control.waiting else ""),
            flush=True,
        )

    async def monitor(self):
        while True:
            await asyncio.sleep(2)
            self.check_time(5)
            self.progress()

    async def watch_room(self):
        while True:
            await asyncio.sleep(5)
            if self.observer and not self.closing:
                await service.verify_visit(self.observer, self.room.event)

    async def speak(self, segment, step, kind=None, on_start=None):
        ctl = self.control
        step.update(planned=len(segment.messages), sent=0, missed=0)
        # 다음 장면 시작 직후에도 직전 발화자의 제한을 지킨다.
        if self.last_send:
            remaining = max(self.last_send.values()) + 1.3 - time.monotonic()
            await ctl.until(ctl.now() + max(remaining, 0))
        if kind:
            print(f"{kind} | 서버 OPEN 확인 대기", flush=True)
            opened = await self.prizes.wait_open(self.ids[kind], kind)
            if on_start:
                on_start()
            if not opened:
                step["skipped_closed"] = len(segment.messages)
                return
        # 경품 개시를 기다리는 동안 서버의 실제 시계는 멈추지 않는다.
        self.check_time(segment.seconds + segment.delay + 8)
        if segment.delay:
            print(f"OPEN 확인 | 실제 참여자 우선 {segment.delay}초", flush=True)
            await ctl.until(ctl.now() + segment.delay)
        generation = ctl.generation
        if kind and not await self.prizes.is_open(self.ids[kind], kind):
            step["skipped_closed"] = len(segment.messages)
            return
        start = ctl.now()
        slot = 0.25 if kind == "first" else segment.seconds / len(segment.messages)
        i = 0
        while i < len(segment.messages):
            item = segment.messages[i]
            due = start + item.at
            await ctl.until(due)
            if kind and generation != ctl.generation:
                if not await self.prizes.is_open(self.ids[kind], kind):
                    step["skipped_closed"] = len(segment.messages) - i
                    return
                generation = ctl.generation
            end = i + 1
            if kind == "first" and self.engine == "go":
                while end < len(segment.messages) and segment.messages[end].at == item.at:
                    end += 1
            await self.dispatch(segment.messages[i:end], due, slot, step, kind == "first")
            i = end
        await ctl.until(start + segment.seconds)

    async def dispatch(self, items, due, slot, step, burst):
        for item in items:
            user = self.people[item.participant - 1].user_id
            now = time.monotonic()
            lag = self.control.now() - due
            if lag >= slot or now - self.last_send.get(user, -10) < 1.3:
                step["missed"] += 1
                continue
            self.check_time(5)
            self.send_lags.append(lag)
            self.last_send[user] = now
            key = await self.room.results.send(partial(self.send, user), user, item.text, now)
            step["sent"] += 1
            if item.question_id:
                self.question_keys[key] = (item.question_id, user, item.text, now)

    async def announce(self, kind):
        print(
            "선착순 마감 대기"
            if kind == "first"
            else "호스트가 응모를 마감하세요. 실제 추첨 완료 대기",
            flush=True,
        )
        complete = await self.prizes.announcement(self.ids[kind], kind, *self.reads)
        if not complete:
            self.prize_error = True
        print(
            "발표 조회 완료 | 실기기 알림·내 당첨·쿠폰은 직접 확인하세요."
            if complete
            else "발표 조회 불완전 | 보고서 확인",
            flush=True,
        )

    async def finish(self):
        self.closing = True
        print("마무리 수신 확인 완료 | 호스트가 행사 종료 후 서버 상태를 기다리세요.", flush=True)
        while not self.room.results.ended:
            try:
                event, status = await service.event_by_code(self.observer, self.settings.join_code)
            except (OSError, RuntimeError, ValueError):
                if self.room.results.ended:
                    break
                raise
            if event != self.room.event:
                raise PermissionError
            if status == "ENDED":
                break
            await asyncio.sleep(1)
        self.confirmed_end = True

    async def settle(self):
        # 방 전파와 개인 응답은 서로 다른 순서로 도착할 수 있다.
        deadline = time.monotonic() + (15 if self.engine == "go" else 3)
        while failures(await self.refresh_stats()):
            if time.monotonic() >= deadline:
                raise ConnectionError("가상 채팅 대조 실패")
            await asyncio.sleep(0.2)
        self.register_questions()

    async def first_and_board(self, step):
        # 발표를 미리 대기해야 첫 묶음 도중 정원이 찰 때도 조회 시작이 늦지 않는다.
        async with asyncio.TaskGroup() as group:

            def observe():
                group.create_task(self.announce("first"))

            await self.speak(self.segments["first"], step, "first", observe)
            await self.settle()
            if step.get("missed"):
                raise TimeoutError("촬영 발화 시간창 미달")
            step["completed"] = True
            self.scene = "announcement"
            self.steps.append({"scene": "announcement", "completed": False})
        self.steps[-1]["completed"] = True

    async def play(self, items):
        for index, name in enumerate(items):
            if name == "announcement" and index and items[index - 1] == "first":
                continue
            self.scene = name
            step = {"scene": name, "completed": False}
            self.steps.append(step)
            if name == "clusters" and not self.questions.report()["tracked"]:
                self.snapshot = await self.questions.snapshot()
                print("행사 누적 내 질문", self.snapshot, flush=True)
            if name in CUES:
                await self.control.gate(CUES[name])
            self.check_time(8)
            await service.verify_visit(self.observer, self.room.event)
            if name == "first" and items[index + 1 : index + 2] == ("announcement",):
                await self.first_and_board(step)
                continue
            if name in self.segments:
                await self.speak(self.segments[name], step, name if name in self.ids else None)
            if name in ("announcement", "random"):
                await self.announce("first" if name == "announcement" else "random")
            await self.settle()
            if step.get("missed"):
                raise TimeoutError("촬영 발화 시간창 미달")
            if name in ("questions", "answer", "encore"):
                async with self.question_lock:
                    await self.questions.refresh()
            if name == "closing":
                await self.finish()
            step["completed"] = True

    def report_film(self, reason):
        self.register_questions()
        stats = self.stats()
        if not reason:
            if failures(stats) or any(
                stats[k]
                for k in ("external_duplicates", "external_out_of_order", "missing_external")
            ):
                reason = "delivery_error"
            elif (
                self.prize_error
                or self.questions.report()["errors"]
                or (self.snapshot or {}).get("errors")
            ):
                reason = "observation_error"
        return {
            "mode": "mixed_film",
            "engine": self.engine,
            "status": reason or "finished",
            "elapsed_s": round(time.monotonic() - self.started, 2),
            "target": len(self.people),
            "joined": self.joined,
            "connected": len(self.sessions),
            "scenes": self.steps,
            "event_end_observed": self.confirmed_end,
            "push": "not_measured",
            "pauses": self.control.generation,
            "jwt_seconds_left": max(0, int(self.expiry - time.time())),
            "questions": self.questions.report(),
            "snapshot": self.snapshot,
            "prizes": self.prizes.report(),
            "send_lag_ms": distribution(self.send_lags),
            "loop_lag_ms": distribution(self.lags),
            **stats,
            **self.resources.report(),
        }


async def capture(film, selected, stream, timeline=None):
    reason = "interrupted"
    try:
        film.resources.sample()
        if timeline:
            timeline.sample(film)
        async with asyncio.TaskGroup() as group:
            tasks = [
                group.create_task(coro())
                for coro in (film.control.listen, film.sample, film.poll_questions)
            ]
            if film.engine == "python":
                tasks.append(group.create_task(film.watch_room()))
            if timeline:
                tasks.append(group.create_task(timeline.follow(film)))
            await film.execute(selected)
            for task in tasks:
                task.cancel()
        film.resources.sample()
        reason = ""
    except (ExceptionGroup, OSError, ValueError, MemoryError) as exc:
        reason = "aborted"
        for error, code in (
            (MemoryError, "memory"),
            (Stop, "stopped"),
            (PermissionError, "access"),
            (TimeoutError, "timeout"),
        ):
            if isinstance(exc, error) or (isinstance(exc, ExceptionGroup) and exc.subgroup(error)):
                reason = code
                break
    finally:
        row = film.report_film(reason)
        print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
        if timeline:
            timeline.sample(film, row["status"])
        print(
            f"혼합 촬영 {row['status']} | 가상 발화 {row['sent']} 접수 {row['accepted']} 미확인 {row['unconfirmed']} 외부 {row['external']} | 실제 AI·알림·당첨은 별도 확인",
            flush=True,
        )
    return 130 if reason == "stopped" else int(row["status"] != "finished")


def build(args):
    go = getattr(args, "engine", "python") == "go"
    cfg, scenario, _ = config.load(args.config, connection_limit=100 if go else 10)
    if cfg.base_url != "https://localhost:58443" or (not go and cfg.participant_count > 1000):
        raise ValueError
    selected = tuple(args.scene or ORDER)
    if len(set(selected)) != len(selected) or ("closing" in selected and selected[-1] != "closing"):
        raise ValueError
    if (
        cfg.participant_count > 1000
        and "clusters" in selected
        and "questions" not in selected[: selected.index("clusters")]
    ):
        raise ValueError("대규모 질문 조회는 같은 회차에서 질문을 먼저 전송하세요.")
    ids = {"first": args.first_id, "random": args.random_id}
    for name, gid in ids.items():
        required = name in selected or (name == "first" and "announcement" in selected)
        if required and (gid is None or not 0 < gid < 2**63):
            raise ValueError
    if args.first_id and args.first_id == args.random_id:
        raise ValueError
    if not enough_files(os.getpid(), cfg.participant_count * (1 if go else 2)):
        raise ValueError
    pids = {
        k.removesuffix("_pid"): v
        for k, v in vars(args).items()
        if k.endswith("_pid") and v is not None
    }
    if any(pid <= 0 for pid in pids.values()) or (
        "proxy" in pids and not enough_files(pids["proxy"], cfg.participant_count * 3)
    ):
        raise ValueError
    batch = read_batch(Path.home() / ".qkok-demo-cookies.tsv", cfg)
    spec = load_script(args.script)
    cls = Film
    if go:
        from .film_go import GoFilm

        cls = GoFilm
    film = cls(cfg, batch, args.script, spec, Resources(pids), ids)
    film.segments, film.reads = prepare(
        args.script, spec, cfg, scenario, film.questions, selected, go=go
    )
    if (
        cfg.participant_count > 1000
        and "clusters" in selected
        and not any(m.question_id for m in film.segments["questions"].messages)
    ):
        raise ValueError
    minimum = sum(
        seg.seconds + seg.delay for name, seg in film.segments.items() if name in selected
    )
    minimum += sum(film.reads[1] for name in selected if name in ("announcement", "random"))
    # Run은 입장 최소 시간과 3초 수신 여유를 별도로 검사한다.
    film.settings = replace(cfg, duration_seconds=minimum + 5)
    left = int(film.expiry - time.time())
    needed = int(minimum + cfg.participant_count / cfg.connections_per_second + 9)
    print(
        f"혼합 촬영 | 로그인 {left}초 | 대기 제외 최소 약 {needed}초 | p 정지 · r 재개 · n 확인 · q 중단 (Enter)",
        flush=True,
    )
    if left <= needed:
        raise ValueError
    if left - needed < 120:
        print("⚠ 호스트 대기 여유 2분 미만 | 재발급 또는 장면 분할 권장", flush=True)
    return film, selected


def main():
    parser = argparse.ArgumentParser(
        description="로컬 큐콕 혼합 촬영 (기본 전체 장면)", allow_abbrev=False
    )
    parser.add_argument("-c", "--config", type=Path, required=True)
    parser.add_argument("--engine", choices=("python", "go"), default="python")
    parser.add_argument("--script", type=Path, default=Path("film.example.yaml"))
    parser.add_argument(
        "--scene", choices=ORDER, action="append", help="선택한 장면만 지정 순서로 실행 (반복 지정)"
    )
    parser.add_argument("--first-id", type=int)
    parser.add_argument("--random-id", type=int)
    parser.add_argument("--take", type=Path, help="녹화 중인 회차 디렉터리에 편집용 실측 기록 추가")
    parser.add_argument("--report", required=True, type=Path)
    for name in ("api", "chat", "persister", "classifier", "proxy"):
        parser.add_argument(f"--{name}-pid", type=int)
    args = parser.parse_args()
    try:
        film, selected = build(args)
        with (
            os.fdopen(
                os.open(args.report, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
                "w",
                encoding="utf-8",
            ) as stream,
            open_timeline(args.take) as timeline,
        ):
            return asyncio.run(capture(film, selected, stream, timeline))
    except KeyboardInterrupt:
        return 130
    except (OSError, TypeError, KeyError, ValueError, OverflowError, AttributeError):
        parser.error(
            "로컬 HTTPS·설정·발급 파일/잔여 시간·장면/경품 번호·자원·새 보고서 경로·녹화 회차를 확인하세요."
        )


if __name__ == "__main__":
    raise SystemExit(main())
