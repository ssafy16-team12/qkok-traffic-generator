"""녹화가 끝난 한 회차를 원본 시각 기준으로 합성한다."""

import argparse
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .film_plan import ORDER

TICK = 10_000_000  # ASS의 1/100초
FIELDS = (
    "target",
    "joined",
    "approved",
    "sent",
    "accepted",
    "received",
    "rejected",
    "unconfirmed",
    "tracked",
    "grouped",
    "groups",
)
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Base,Noto Sans CJK KR,36,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,4,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
MINT = "72EAD5"
SKY = "9ABEFF"
WHITE = "F3F7FF"
GRAY = "B0BFD7"


def clock(tick):
    minutes, rest = divmod(tick, 6000)
    return f"{minutes // 60}:{minutes % 60:02}:{rest // 100:02}.{rest % 100:02}"


def label(start, end, x, y, size, color, text):
    bgr = color[4:] + color[2:4] + color[:2]
    style = rf"{{\an4\pos({x},{y})\fs{size}\c&H{bgr}&}}"
    return f"Dialogue: 0,{clock(start)},{clock(end)},Base,,0,0,0,,{style}{text}\n"


def dashboard(row):
    scene = row["scene"]
    if row["paused"]:
        return None
    if scene == "entry":
        return "입장", (("목표 인원", "target"), ("입장", "joined"), ("구독 승인", "approved"))
    if scene in ("questions", "clusters") and row["tracked"]:
        return "질문", (
            ("추적한 질문", "tracked"),
            ("묶음에 편입", "grouped"),
            ("관측한 묶음", "groups"),
        )
    if scene in ("chat", "first") and not row["waiting"]:
        return "채팅" if scene == "chat" else "선착순", (
            ("가상 발화", "sent"),
            ("개인 접수", "accepted"),
            ("거절", "rejected"),
            ("미확인", "unconfirmed"),
            ("방 수신 합계", "received"),
        )
    return None


def samples(path, meta, duration):
    previous = meta["start_ns"] - 1
    rows = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if (
                row["version"] != 1
                or row["id"] != meta["id"]
                or row["scene"] not in ORDER
                or row["engine"] not in ("go", "python")
                or type(row["mono_ns"]) is not int
                or row["mono_ns"] <= previous
                or type(row["paused"]) is not bool
                or type(row["waiting"]) is not bool
                or any(type(row[k]) is not int or not 0 <= row[k] < 10**12 for k in FIELDS)
                or not 0 < row["target"] <= 10000
                or (
                    rows
                    and (
                        rows[-1][1]["status"] is not None
                        or rows[-1][1]["engine"] != row["engine"]
                        or rows[-1][1]["target"] != row["target"]
                    )
                )
            ):
                raise ValueError
            previous = row["mono_ns"]
            # 어느 프레임에도 미래 관측값이 먼저 나타나지 않도록 올림한다.
            tick = (previous - meta["start_ns"] + TICK - 1) // TICK
            rows.append((tick, row))
    if len(rows) < 2 or rows[-1][1]["status"] != "finished" or rows[-1][0] >= duration:
        raise ValueError
    return rows


def captions(rows, duration):
    lines = [
        HEADER,
        label(0, duration, 40, 31, 38, MINT, "01    호스트"),
        label(0, duration, 980, 31, 38, SKY, "02    참여자"),
    ]
    for i, (start, row) in enumerate(rows):
        end = min(start + 200, rows[i + 1][0] if i + 1 < len(rows) else duration)
        panel = dashboard(row)
        if not panel or end <= start:
            continue
        title, metrics = panel
        lines.append(label(start, end, 40, 1000, 30, MINT, f"Qkok    /    {title}"))
        lines.append(label(start, end, 40, 1043, 30, GRAY, "가상 참여자 누적 실측"))
        for j, (name, key) in enumerate(metrics):
            x = 400 + j * (1500 // len(metrics))
            lines.append(label(start, end, x, 998, 30, GRAY, name))
            lines.append(
                label(
                    start,
                    end,
                    x,
                    1040,
                    36 if row[key] >= 1000000000 else 46,
                    WHITE,
                    f"{row[key]:,}",
                )
            )
    return "".join(lines)


def media(take, env):
    meta = json.loads((take / "record.json").read_text(encoding="utf-8"))
    if (
        meta["version"] != 1
        or meta["state"] != "finished"
        or not re.fullmatch("[a-f0-9]{32}", meta["id"])
        or type(meta["side"]) is not int
        or not 320 <= meta["side"] <= 2160
        or meta["side"] % 2
        or type(meta["start_ns"]) is not int
        or meta["start_ns"] <= 0
    ):
        raise ValueError
    video = take / "screen.mkv"
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-f",
                "matroska",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                video,
            ],
            stderr=subprocess.DEVNULL,
            env=env,
        )
    )
    (stream,) = info["streams"]
    fmt = info["format"]
    duration = float(fmt["duration"])
    if (
        fmt["tags"]["QKOK_TAKE"] != meta["id"]
        or stream["codec_name"] != "h264"
        or (stream["width"], stream["height"]) != (2 * meta["side"], meta["side"])
        or float(stream["start_time"]) != 0
        or not 0 < duration <= 3601
    ):
        raise ValueError
    return meta, video, duration


def render(take, output, start=0, end=None, overlay=True):
    env = {k: v for k, v in os.environ.items() if k != "FFREPORT"}
    meta, video, duration = media(take.resolve(), env)
    end = duration if end is None else end
    if (
        not 0 <= start < end <= duration
        or end - start < 0.1
        or output.suffix != ".mp4"
        or output.exists()
    ):
        raise ValueError
    ticks = math.ceil(duration * 100)
    rows = samples(take / "timeline.jsonl", meta, ticks) if overlay else []
    with tempfile.TemporaryDirectory(dir=output.absolute().parent) as folder:
        root = Path(folder)
        (root / "overlay.ass").write_text(captions(rows, ticks), encoding="utf-8")
        # 나란히 찍힌 두 화면을 자르지 않고 여백을 벌린다. 자막 처리 뒤 원본 시간으로 자른다.
        filters = (
            "scale=1800:900,setsar=1,split[l][r];"
            "[l]crop=900:900:0:0,pad=940:900:0:0:0x101A30[host];"
            "[r]crop=900:900:900:0[guest];"
            "[host][guest]hstack,pad=1920:1080:40:64:0x101A30,ass=overlay.ass,"
            f"trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-abort_on",
                "empty_output",
                "-n",
                "-protocol_whitelist",
                "file",
                "-f",
                "matroska",
                "-i",
                video,
                "-an",
                "-map_metadata",
                "-1",
                "-filter_complex",
                filters,
                "-c:v",
                "libx264",
                "-crf",
                "17",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-fps_mode",
                "vfr",
                "-movflags",
                "+faststart",
                "cut.mp4",
            ],
            cwd=root,
            check=True,
            env=env,
            stderr=subprocess.DEVNULL,
        )
        cut = root / "cut.mp4"
        cut.chmod(0o600)
        os.link(cut, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("take", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=float, default=0, help="원본 시작 기준 초")
    parser.add_argument("--end", type=float, help="원본 시작 기준 종료 초")
    parser.add_argument("--dashboard", choices=("auto", "off"), default="auto")
    args = parser.parse_args()
    try:
        render(args.take, args.output, args.start, args.end, args.dashboard == "auto")
    except (OSError, ValueError, TypeError, KeyError, OverflowError, subprocess.SubprocessError):
        parser.error(
            "녹화·측정 완료와 회차 일치, 편집 구간, 새 MP4 경로, FFmpeg와 한글 글꼴을 확인하세요."
        )
    print("합성 완료 · 원본과 최종 집계를 대조한 후 사용하세요.")


if __name__ == "__main__":
    main()
