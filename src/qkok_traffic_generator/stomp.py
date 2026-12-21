"""순수 WebSocket 위에서 사용하는 STOMP 1.2 일부."""

import asyncio
import json
import re
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from uuid import UUID

from aiohttp import ClientWebSocketResponse, WSMsgType
from yarl import URL

from .config import validate_text
from .service import OriginGuard, valid_csrf


@dataclass(frozen=True)
class Frame:
    command: str
    headers: dict[str, str] = field(default_factory=dict, repr=False)
    body: bytes = field(default=b"", repr=False)

    def encode(self) -> str:
        if not re.fullmatch("[A-Z]+", self.command):
            raise ValueError("잘못된 STOMP 명령")
        headers = dict(self.headers)
        if self.body:
            headers["content-length"] = str(len(self.body))
        lines = [self.command]
        for name, value in headers.items():
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or re.search(r"[\r\n\0]", value):
                raise ValueError("잘못된 STOMP 헤더")
            if self.command not in ("CONNECT", "CONNECTED"):
                value = value.replace("\\", "\\\\").replace(":", "\\c")
            lines.append(f"{name}:{value}")
        return "\n".join(lines) + "\n\n" + self.body.decode("utf-8") + "\0"


def unescape(text: str) -> str:
    mapping = {"r": "\r", "n": "\n", "c": ":", "\\": "\\"}
    if re.search(r"\\(?![rnc\\])", text.replace("\\\\", "")):
        raise ValueError("잘못된 STOMP 이스케이프")
    return re.sub(r"\\([rnc\\])", lambda match: mapping[match[1]], text)


class Decoder:
    """하트비트, 분할 전송과 한 번에 도착한 여러 프레임을 처리한다."""

    def __init__(self):
        self.buffer = b""

    def feed(self, chunk: bytes) -> list[Frame]:
        self.buffer += chunk
        frames = []
        while self.buffer:
            self.buffer = self.buffer.lstrip(b"\r\n")
            if len(self.buffer) > 1_048_576:
                raise ValueError("STOMP 수신 버퍼 초과")
            boundary = re.search(rb"\r?\n\r?\n", self.buffer)
            if not boundary:
                break
            command, *lines = self.buffer[: boundary.start()].decode().splitlines()
            if not command.isupper():
                raise ValueError("잘못된 STOMP 명령")
            headers = {}
            for line in lines:
                name, sep, value = line.partition(":")
                if not sep or not name:
                    raise ValueError("잘못된 STOMP 헤더")
                if command not in ("CONNECT", "CONNECTED"):
                    name, value = unescape(name), unescape(value)
                headers.setdefault(name, value)
            start = boundary.end()
            if "content-length" in headers:
                length = headers["content-length"]
                if not re.fullmatch(r"[0-9]{1,7}", length) or int(length) > 1_048_576:
                    raise ValueError("잘못된 STOMP 길이")
                end = start + int(length)
                if len(self.buffer) <= end:
                    break
                if self.buffer[end] != 0:
                    raise ValueError("STOMP 종료 문자 누락")
            else:
                end = self.buffer.find(b"\0", start)
                if end < 0:
                    break
            frames.append(Frame(command, headers, self.buffer[start:end]))
            self.buffer = self.buffer[end + 1 :]
        return frames


class SessionExpired(ConnectionError):
    """큐콕 WebSocket 종료 코드 4401. 재전송 없이 세션을 닫는다."""


async def receive(ws: ClientWebSocketResponse, *, tolerance=2):
    timeout = 10.0
    decoder = Decoder()
    while True:
        async with asyncio.timeout(timeout):
            message = await ws.receive()
        if (message.type == WSMsgType.CLOSE and message.data == 4401) or getattr(
            ws, "close_code", None
        ) == 4401:
            raise SessionExpired("로그인 만료 또는 로그아웃으로 연결이 종료됐습니다.")
        if message.type == WSMsgType.TEXT:
            chunk = message.data.encode()
        elif message.type == WSMsgType.BINARY:
            chunk = message.data
        else:
            raise ConnectionError("WebSocket 연결 종료")
        for frame in decoder.feed(chunk):
            if frame.command == "ERROR":
                raise ConnectionError("STOMP 오류 응답")
            if frame.command == "CONNECTED":
                send_ms, _ = heartbeat_settings(frame)
                timeout = tolerance * max(10, send_ms / 1000) if send_ms else None
            yield frame


def heartbeat_settings(reply: Frame) -> tuple[int, int]:
    beats = reply.headers.get("heart-beat", "0,0")
    if not re.fullmatch(r"\d{1,9},\d{1,9}", beats):
        raise ValueError("하트비트 설정 오류")
    send_ms, want_ms = map(int, beats.split(","))
    return send_ms, want_ms


async def heartbeat(ws, seconds):
    while True:
        await asyncio.sleep(seconds)
        await ws.send_str("\n")


async def connect(ws, host, csrf, *, tolerance=2):
    if not valid_csrf(csrf):
        raise ValueError("CONNECT용 CSRF 헤더를 확인하세요.")
    request = Frame(
        "CONNECT", {"host": host, "accept-version": "1.2", "heart-beat": "10000,10000", **csrf}
    )
    await ws.send_str(request.encode())
    stream = receive(ws, tolerance=tolerance)
    async with asyncio.timeout(10):
        reply = await anext(stream)
    if reply.command != "CONNECTED" or reply.headers.get("version") != "1.2":
        raise ConnectionError("STOMP 연결 실패")
    _, want_ms = heartbeat_settings(reply)
    return stream, want_ms


@asynccontextmanager
async def subscribed(
    ws: ClientWebSocketResponse, host: str, event_id: int, csrf: dict[str, str], *, tolerance=2
):
    """구독 요청까지만 수행한다. 승인 판정은 큐콕 계약 확정 후 호출자가 처리한다."""
    if type(event_id) is not int or event_id < 1:
        raise ValueError("행사 번호를 확인하세요.")
    stream, want_ms = await connect(ws, host, csrf, tolerance=tolerance)
    destinations = {"ack": "/user/queue/events", "room": f"/topic/events/{event_id}"}
    async with asyncio.TaskGroup() as group:
        pulse = None
        if want_ms:
            pulse = group.create_task(heartbeat(ws, max(10, want_ms / 1000)))
        try:
            for key, destination in destinations.items():
                await ws.send_str(
                    Frame("SUBSCRIBE", {"id": key, "destination": destination}).encode()
                )
            yield stream
        finally:
            if pulse:
                pulse.cancel()
            with suppress(ConnectionError, TimeoutError):
                async with asyncio.timeout(2):
                    for key in destinations:
                        await ws.send_str(Frame("UNSUBSCRIBE", {"id": key}).encode())
                    await ws.send_str(Frame("DISCONNECT").encode())
            await stream.aclose()


@asynccontextmanager
async def open_socket(session, base_url: str):
    origin = URL(base_url)
    if origin.scheme != "https" or not origin.host or origin != origin.origin():
        raise ValueError("HTTPS 출처가 필요합니다.")
    if not any(
        isinstance(trace, OriginGuard) and trace.origin == origin for trace in session.trace_configs
    ):
        raise PermissionError("같은 출처에 고정된 참여자 세션이 필요합니다.")
    async with session.ws_connect(
        origin.with_scheme("wss") / "ws", protocols=("v12.stomp",), origin=str(origin.origin())
    ) as socket:
        if socket.protocol != "v12.stomp":
            raise ConnectionError("STOMP 1.2 하위 프로토콜 협상 실패")
        yield socket, origin.host_port_subcomponent


async def check_connection(session, base_url, csrf):
    """CONNECT 응답만 확인한다. 구독이나 메시지 전송은 요청하지 않는다."""
    async with asyncio.timeout(15), open_socket(session, base_url) as (socket, host):
        stream, _ = await connect(socket, host, csrf)
        try:
            await socket.send_str(Frame("DISCONNECT").encode())
        finally:
            await stream.aclose()


@asynccontextmanager
async def channel(session, base_url: str, event_id: int, csrf: dict[str, str], *, tolerance=2):
    """참여자 전용 세션을 소유한 호출자가 행사 입장 후 연다."""
    async with (
        open_socket(session, base_url) as (socket, host),
        subscribed(socket, host, event_id, csrf, tolerance=tolerance) as stream,
    ):
        yield socket, stream


def chat_frame(event_id: int, body: bytes) -> Frame:
    if type(event_id) is not int or event_id < 1:
        raise ValueError("잘못된 행사 번호")
    try:
        payload = json.loads(body.decode("utf-8"))
        if not isinstance(payload, dict) or set(payload) != {"clientMsgId", "text"}:
            raise ValueError
        key = payload["clientMsgId"]
        if not isinstance(key, str) or str(UUID(key)) != key:
            raise ValueError
        validate_text(payload["text"])
    except (ValueError, RecursionError):
        raise ValueError("채팅 본문의 UUID와 텍스트만 허용합니다.") from None
    # 전달받은 원문 대신 검증한 필드로 재구성해 중복 키도 전송하지 않는다.
    return Frame(
        "SEND",
        {"destination": f"/app/events/{event_id}/chat", "content-type": "application/json"},
        json.dumps(payload, ensure_ascii=False).encode(),
    )
