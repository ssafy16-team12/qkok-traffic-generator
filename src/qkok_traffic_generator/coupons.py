"""교환 가치가 없는 촬영 전용 PNG와 수기 업로드용 코드 목록."""

import argparse
import csv
import io
import re
import secrets
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

STYLES = {
    "coffee": ("COFFEE", "#075b50", "#aff3ce"),
    "chicken": ("CHICKEN", "#8f2f12", "#ffd2a1"),
    "gift": ("GIFT CARD", "#423386", "#e0d8ff"),
}


def new_code() -> str:
    return "DEMO" + secrets.token_hex(8).upper()


def render(style: str, code: str) -> bytes:
    name, ink, light = STYLES[style]
    image = Image.new("RGB", (800, 440), "#f7f6f2")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 24, 776, 416), radius=30, fill=ink)
    draw.rounded_rectangle((48, 52, 734, 275), radius=20, fill=light)
    for x in (24, 776):
        draw.ellipse((x - 16, 283, x + 16, 315), fill="#f7f6f2")
    for x in range(56, 750, 22):
        draw.line((x, 299, x + 10, 299), fill=light, width=2)

    def label(x, y, text, size, color):
        draw.text((x, y), text, fill=color, font=ImageFont.load_default(size=size), anchor="lm")

    label(80, 98, "QKOK   /   EVENT REHEARSAL", 23, ink)
    label(76, 173, name, 64, ink)
    label(80, 236, "DEMO ONLY    /    NOT REDEEMABLE", 23, ink)
    label(77, 359, code, 36, "white")
    label(610, 359, "TEST", 30, light)
    with io.BytesIO() as buf:
        image.save(buf, format="PNG")
        return buf.getvalue()


def generate(take: str, style: str, count: int) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", take) or not 1 <= count <= 1000:
        raise ValueError(
            "회차는 영문 소문자·숫자로 시작하는 1~40자(-, _ 허용), 수량은 1~1000입니다."
        )
    root = Path("demo-output")
    if root.is_symlink():
        raise ValueError("출력 경로에 심볼릭 링크를 사용할 수 없습니다.")
    root.mkdir(mode=0o700, exist_ok=True)
    directory = root / take
    directory.mkdir(mode=0o700)
    seen = set()
    with (directory / "codes.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["file", "code"])
        for _ in range(count):
            code = new_code()
            if code in seen:
                raise ValueError("코드 충돌로 중단했습니다. 새 회차에서 다시 실행하세요.")
            seen.add(code)
            filename = f"{uuid.uuid4()}.png"
            with (directory / filename).open("xb") as out:
                out.write(render(style, code))
            writer.writerow([filename, code])
    (directory / "COMPLETE").touch(exist_ok=False)
    return directory


def main() -> int:
    parser = argparse.ArgumentParser(description="시연 전용 쿠폰 생성", allow_abbrev=False)
    parser.add_argument("--take", required=True, help="새 출력 폴더 이름")
    parser.add_argument("--style", choices=STYLES, default="coffee")
    parser.add_argument("--count", type=int, default=10)
    args = parser.parse_args()
    try:
        directory = generate(args.take, args.style, args.count)
    except FileExistsError:
        parser.error("이미 존재하는 경로입니다. 새 회차를 선택하세요.")
    except OSError:
        parser.error("쿠폰 생성 실패. 저장 공간과 권한을 확인하고 새 회차를 선택하세요.")
    except ValueError as exc:
        parser.error(str(exc))
    print(f"시연용 {args.count}장 생성 | {directory} | 서버 등록 없음")
    return 0
