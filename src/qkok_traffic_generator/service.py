"""계약이 확정된 뒤 연결할 큐콕 REST·WebSocket 클라이언트 구성 요소."""

import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from http.cookies import SimpleCookie

import aiohttp
from yarl import URL


@dataclass(frozen=True)
class Participant:
    user_id: int
    cookie: str = field(repr=False)


def check_participants(people: list[Participant], count: int) -> None:
    if (
        len(people) != count
        or len({p.user_id for p in people}) != count
        or len({p.cookie for p in people}) != count
        or any(
            type(p.user_id) is not int
            or p.user_id < 1
            or not re.fullmatch(r"[a-zA-Z0-9_.-]+", p.cookie)
            for p in people
        )
    ):
        raise ValueError("참여자 수, 중복 ID와 쿠키를 확인하세요.")


class OriginGuard(aiohttp.TraceConfig):
    """검증한 출처의 세션만 사용하고 WebSocket 업그레이드 전 주소 변경을 거부한다."""

    def __init__(self, origin: URL):
        super().__init__()
        self.origin = origin
        self.socket_url = origin.with_scheme("wss") / "ws"
        self.on_request_redirect.append(self.reject_redirect)
        self.on_request_end.append(self.verify_response)

    async def reject_redirect(self, *_):
        raise PermissionError("리다이렉트를 허용하지 않습니다.")

    async def verify_response(self, session, context, params):
        response = params.response
        if response.status == 101 and (response.history or response.url != self.socket_url):
            response.close()
            raise PermissionError("WebSocket 연결 주소가 일치하지 않습니다.")


@asynccontextmanager
async def session_for(base_url: str, person: Participant):
    origin = URL(base_url)
    if origin.scheme != "https" or not origin.host or origin != origin.origin():
        raise ValueError("HTTPS 출처를 확인하세요.")
    check_participants([person], 1)
    jar = aiohttp.CookieJar()
    # 로그인 쿠키의 발급 호스트만 허용한다. 서명 키는 취급하지 않는다.
    cookies = SimpleCookie()
    cookies["__Host-qkok-access"] = person.cookie
    cookie = cookies["__Host-qkok-access"]
    cookie["secure"] = cookie["httponly"] = True
    cookie["path"] = "/"
    cookie["samesite"] = "Lax"
    jar.update_cookies(cookies, response_url=origin)

    async with aiohttp.ClientSession(
        trace_configs=[OriginGuard(origin)],
        base_url=origin,
        cookie_jar=jar,
        timeout=aiohttp.ClientTimeout(total=10),
    ) as session:
        yield session


async def identify(session, person: Participant):
    async with session.get("/api/me", allow_redirects=False) as response:
        data = await response.json() if response.status == 200 else None
        if (
            not isinstance(data, dict)
            or type(data.get("id")) is not int
            or data["id"] != person.user_id
        ):
            raise PermissionError("참여자 인증 실패")


async def live_event(session, join_code: str) -> int:
    if not re.fullmatch("[A-Za-z0-9]{1,20}", join_code):
        raise ValueError("참여 코드를 확인하세요.")
    path = f"/api/events/by-code/{join_code}"
    async with session.get(path, allow_redirects=False) as response:
        if response.status != 200:
            raise ValueError("행사 조회 실패")
        data = await response.json()
        if data.get("status") != "LIVE" or type(data.get("id")) is not int or data["id"] < 1:
            raise ValueError("진행 중인 행사가 아닙니다.")
        return data["id"]


async def join(session, event_id: int, csrf: dict[str, str]) -> dict:
    if type(event_id) is not int or event_id < 1:
        raise ValueError("행사 번호를 확인하세요.")
    if (
        len(csrf) != 1
        or not all(csrf.values())
        or any(
            not re.fullmatch(r"[A-Za-z0-9_-]+", name)
            or name.lower()
            in {"host", "cookie", "authorization", "content-length", "transfer-encoding"}
            or re.search(r"[\r\n\0]", value)
            for name, value in csrf.items()
        )
    ):
        raise ValueError("입장용 CSRF 헤더가 필요합니다.")
    async with session.post(
        f"/api/events/{event_id}/join", headers=csrf, allow_redirects=False
    ) as response:
        if response.status != 200:
            raise PermissionError("행사 입장 실패")
        # ROOM-05 응답의 역할과 상태 확인 전에는 전송을 허용하지 않는다.
        return await response.json()
