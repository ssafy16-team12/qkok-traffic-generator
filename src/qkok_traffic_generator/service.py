"""큐콕 REST 입장 및 사용자별 인증 세션."""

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
async def session_for(base_url: str, person: Participant, *, resolver=None, ssl_context=True):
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

    options = (
        {}
        if resolver is None
        else {"connector": aiohttp.TCPConnector(resolver=resolver, ssl=ssl_context)}
    )
    async with aiohttp.ClientSession(
        **options,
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


async def event_by_code(session, join_code: str) -> tuple[int, str]:
    if not re.fullmatch("[A-Za-z0-9]{1,20}", join_code):
        raise ValueError("참여 코드를 확인하세요.")
    path = f"/api/events/by-code/{join_code}"
    async with session.get(path, allow_redirects=False) as response:
        if response.status != 200:
            raise ValueError("행사 조회 실패")
        data = await response.json()
        if (
            not isinstance(data, dict)
            or data.get("status") not in ("SCHEDULED", "LIVE", "ENDED")
            or type(data.get("id")) is not int
            or data["id"] < 1
        ):
            raise ValueError("행사 번호와 상태를 확인하세요.")
        return data["id"], data["status"]


CSRF_HEADER = "X-XSRF-TOKEN"
CSRF_COOKIE = "__Host-qkok-csrf"


def valid_csrf(headers):
    return (
        isinstance(headers, dict)
        and set(headers) == {CSRF_HEADER}
        and isinstance(headers[CSRF_HEADER], str)
        and re.fullmatch("[a-zA-Z0-9_-]{1,256}", headers[CSRF_HEADER]) is not None
    )


async def csrf_headers(session) -> dict[str, str]:
    async with session.get("/api/csrf", allow_redirects=False) as response:
        data = await response.json() if response.status == 200 else None
        if not isinstance(data, dict) or data.get("headerName") != CSRF_HEADER:
            raise PermissionError("CSRF 발급 응답 오류")
        headers = {CSRF_HEADER: data.get("token")}
        cookie = session.cookie_jar.filter_cookies(response.url).get(CSRF_COOKIE)
        if not valid_csrf(headers) or cookie is None or cookie.value != headers[CSRF_HEADER]:
            raise PermissionError("참여자 CSRF 쿠키와 응답이 일치하지 않습니다.")
        return headers


def validate_visit(data, event_id, *, allow_scheduled=False):
    if (
        not isinstance(data, dict)
        or type(data.get("id")) is not int
        or data["id"] != event_id
        or data.get("status") not in (("SCHEDULED", "LIVE") if allow_scheduled else ("LIVE",))
        or data.get("myRole") != "PARTICIPANT"
    ):
        raise PermissionError("행사 상태와 참여자 역할을 확인할 수 없습니다.")


async def join(session, event_id: int, csrf: dict[str, str], *, allow_scheduled=False) -> dict:
    if type(event_id) is not int or event_id < 1 or not valid_csrf(csrf):
        raise ValueError("입장할 행사 번호와 CSRF 헤더를 확인하세요.")
    path = f"/api/events/{event_id}"
    async with session.post(path + "/join", headers=csrf, allow_redirects=False) as response:
        data = await response.json() if response.status == 200 else None
        validate_visit(data, event_id, allow_scheduled=allow_scheduled)
    return await verify_visit(session, event_id, allow_scheduled=data["status"] == "SCHEDULED")


async def verify_visit(session, event_id: int, *, allow_scheduled=False) -> dict:
    async with session.get(f"/api/events/{event_id}", allow_redirects=False) as response:
        data = await response.json() if response.status == 200 else None
        validate_visit(data, event_id, allow_scheduled=allow_scheduled)
        return data


async def enter(session, person: Participant, join_code: str, expected_id: int):
    """리허설 대상 행사와 일치할 때에만 입장을 요청한다. 구독 승인은 별도다."""
    await identify(session, person)
    event_id, status = await event_by_code(session, join_code)
    if status == "ENDED":
        raise PermissionError("종료된 행사에는 입장할 수 없습니다.")
    if type(expected_id) is not int or event_id != expected_id:
        raise PermissionError("지정한 시연 행사와 조회 결과가 다릅니다.")
    headers = await csrf_headers(session)
    await join(session, event_id, headers, allow_scheduled=status == "SCHEDULED")
    return headers
