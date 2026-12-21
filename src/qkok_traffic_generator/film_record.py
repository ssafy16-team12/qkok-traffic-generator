"""전용 로컬 X11의 호스트(왼쪽)와 참여자(오른쪽)를 한 프레임으로 보존한다."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path


def command(display, x, y, side, seconds, take_id):
    if (
        not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?", display)
        or not (0 <= x <= 16384 and 0 <= y <= 16384)
        or not 320 <= side <= 2160
        or side % 2
        or not 1 <= seconds <= 3600
    ):
        raise ValueError
    # X11의 마이크로초 단위 첫 PTS를 읽은 뒤 영상은 0부터 시작한다.
    filters = f"showinfo=checksum=0,setpts=PTS-STARTPTS,trim=duration={seconds}"
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-n",
        "-xerror",
        "-copyts",
        "-f",
        "x11grab",
        "-framerate",
        "25",
        "-video_size",
        f"{side * 2}x{side}",
        "-i",
        f"{display}+{x},{y}",
        "-an",
        "-vf",
        filters,
        "-c:v",
        "libx264",
        "-threads",
        "4",
        "-preset",
        "ultrafast",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-fps_mode",
        "vfr",
        "-metadata",
        f"QKOK_TAKE={take_id}",
        "screen.mkv",
    ]


def publish(take, meta, state):
    data = json.dumps({**meta, "state": state})
    temp = take / "record.tmp"
    with temp.open("x", encoding="utf-8") as f:
        f.write(data)
    temp.replace(take / "record.json")


def stop(proc):
    try:
        proc.communicate(b"q", timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raise


def record(take, display, x, y, side, seconds):
    take_id = uuid.uuid4().hex
    cmd = command(display, x, y, side, seconds, take_id)
    boot = hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes()).hexdigest()[:16]
    take.mkdir(mode=0o700)
    offset = time.monotonic_ns() - time.time_ns()
    before = time.monotonic_ns()
    meta = None
    with subprocess.Popen(
        cmd,
        cwd=take,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env={k: v for k, v in os.environ.items() if k != "FFREPORT"},
    ) as proc:
        try:
            try:
                for line in proc.stderr:
                    if meta is None and b"Parsed_showinfo_" in line:
                        match = re.search(rb"\bn:\s*0\s+pts:\s*(\d+)\s", line)
                        if match:
                            start = int(match[1]) * 1000 + offset
                            if not before <= start <= time.monotonic_ns():
                                raise ValueError
                            meta = {
                                "version": 1,
                                "id": take_id,
                                "boot": boot,
                                "start_ns": start,
                                "side": side,
                            }
                            publish(take, meta, "recording")
                            print(
                                "양쪽 화면 녹화 중 · qkok-film을 시작하세요 · Ctrl+C로 저장",
                                flush=True,
                            )
                proc.wait(timeout=10)
            except KeyboardInterrupt:
                stop(proc)
            if (
                proc.returncode
                or not meta
                or abs(time.monotonic_ns() - time.time_ns() - offset) > 100_000_000
            ):
                raise ValueError
            publish(take, meta, "finished")
        except BaseException:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if meta:
                publish(take, meta, "failed")
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("take", type=Path, help="새로 만들 회차 디렉터리")
    parser.add_argument("--x", type=int, default=0)
    parser.add_argument("--y", type=int, default=0)
    parser.add_argument("--side", type=int, default=900, help="각 정사각형 한 변의 픽셀 수")
    parser.add_argument("--seconds", type=int, default=900, help="자동 종료 상한 (기본 900초)")
    args = parser.parse_args()
    try:
        record(
            args.take.absolute(), os.getenv("DISPLAY", ""), args.x, args.y, args.side, args.seconds
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        parser.error("전용 로컬 X11 화면·좌표·새 회차 경로·FFmpeg와 녹화 상태를 확인하세요.")
    print("녹화 종료 · 외부 공유 전에 계정·코드·알림 노출을 확인하세요.")


if __name__ == "__main__":
    main()
