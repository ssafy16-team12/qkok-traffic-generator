"""터미널에서만 화면을 갱신한다. 파일과 CI에서는 일반 텍스트를 출력한다."""

import os
import shutil
import sys
import time
import unicodedata


def fit(text, columns):
    result = []
    for ch in text:
        if not ch.isprintable():
            continue
        columns -= 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if columns < 0:
            break
        result.append(ch)
    return "".join(result)


class Dashboard:
    def __init__(self):
        self.screen = (
            sys.stdout.isatty()
            and os.getenv("TERM") != "dumb"
            and (os.name == "posix" or "WT_SESSION" in os.environ)
        )
        self.keys = self.screen and sys.stdin.isatty()
        self.original = None
        self.excluded = 0.0
        self.lines = []

    def __enter__(self):
        if self.keys and os.name == "posix":
            import termios
            import tty

            self.original = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin, termios.TCSANOW)
        return self

    def __exit__(self, *exc):
        if self.original is not None:
            import termios

            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self.original)

    def monotonic(self):
        return time.monotonic() - self.excluded

    def read_key(self, timeout):
        if os.name == "nt":
            import msvcrt

            if msvcrt.kbhit():
                return msvcrt.getwch().lower()
            time.sleep(timeout)
            return ""
        import select

        if not select.select([sys.stdin], [], [], timeout)[0]:
            return ""
        token = os.read(sys.stdin.fileno(), 1)
        if not token:
            raise KeyboardInterrupt
        return token.decode("ascii", "ignore").lower()

    def paint(self, hint=""):
        if self.screen:
            width, height = shutil.get_terminal_size()
            lines = [*self.lines, hint or ("P 일시정지 / Q 종료" if self.keys else "Ctrl+C 종료")]
            if height < len(lines) + 1:
                lines = [*self.lines[: max(0, height - 2)], lines[-1]]
            print("\033[H\033[2J" + "\n".join(fit(s, max(1, width - 1)) for s in lines), flush=True)
        else:
            print(" | ".join(self.lines), flush=True)

    def draw(self, title, elapsed, total, details, latest):
        filled = min(24, int(elapsed * 24 / total))
        bar = "━" * filled + "·" * (24 - filled)
        self.lines = [
            "QKOK  /  오프라인  ·  실제 전송 0건",
            title,
            f"[{bar}]  {elapsed:.1f} / {total:.1f}초",
            *details,
            latest,
            "서버 접수·수신·AI·당첨 미검증",
        ]
        self.paint()

    def hold(self, host=False):
        started = time.monotonic()
        try:
            self.paint(
                "호스트 확인  /  Enter 계속  /  Q 종료"
                if host
                else "일시정지  /  P 재개  /  Q 종료"
            )
            while True:
                key = self.read_key(0.1)
                if key == "q":
                    raise KeyboardInterrupt
                if key in (("\r", "\n") if host else ("p",)):
                    break
            self.paint()
        finally:
            self.excluded += time.monotonic() - started

    def sleep(self, seconds):
        if not self.keys:
            time.sleep(seconds)
            return
        deadline = self.monotonic() + seconds
        while (remaining := deadline - self.monotonic()) > 1e-9:
            key = self.read_key(min(remaining, 0.1))
            if key == "q":
                raise KeyboardInterrupt
            if key == "p":
                self.hold()

    def ramp(self, row, seconds):
        status = {
            "running": "실행 중",
            "late": "시간 초과",
            "failed": "대조 실패",
            "interrupted": "중단",
            "completed": "완료",
        }
        self.draw(
            f"로컬 부하  /  {row.stage}단계  /  {row.profile}  /  {status[row.status]}",
            row.elapsed_seconds,
            seconds,
            [
                f"방 {row.rooms}개  ·  준비 {row.prepared}/{row.people_per_room * row.rooms}명",
                f"목표 {row.planned}건  ·  프레임 {row.frames}건  ·  조회 시점 {row.read_cues}건",
            ],
            f"인코딩 {row.encoded_bytes:,} B  ·  최대 지연 {row.max_lag_ms:.1f} ms",
        )
