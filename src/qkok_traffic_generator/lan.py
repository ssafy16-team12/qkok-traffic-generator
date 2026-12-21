"""격리 LAN 부하 시험의 단일 HTTPS·WSS 대상."""

import re
import ssl
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

HOST = "qkok-load.test"
PORT = 58443
ORIGIN = f"https://{HOST}:{PORT}"
NETWORKS = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def private_ip(value: str) -> str:
    ip = IPv4Address(value)
    if str(ip) != value or not any(ip in network for network in NETWORKS):
        raise ValueError("RFC 1918 사설 IPv4 주소가 필요합니다.")
    return value


@dataclass(frozen=True)
class LanTarget:
    ip: str
    certificate: str
    context: ssl.SSLContext


def select_target(mode: str, ip: str | None, cert: Path | None, pids: dict) -> LanTarget | None:
    if mode == "local" and ip is None and cert is None:
        return None
    if mode != "lan" or not ip or cert is None or pids:
        raise ValueError("LAN에는 서버 IP와 공개 인증서만 지정하세요.")
    private_ip(ip)
    if not cert.is_file() or cert.stat().st_size > 65536:
        raise ValueError("공개 인증서 파일을 확인하세요.")
    pem = cert.read_text(encoding="ascii").strip()
    if not re.fullmatch(
        r"-----BEGIN CERTIFICATE-----\n[A-Za-z0-9+/=\n]+\n-----END CERTIFICATE-----", pem
    ):
        raise ValueError("서버의 공개 인증서 한 장만 사용하세요.")
    # 일반 TLS 검증 직후, HTTP 헤더를 쓰기 전에 서버가 제시한 인증서 자체도 확인한다.
    # 환경에 별도 신뢰 루트가 이미 주입돼 있어도 다른 인증서에 로그인 쿠키를 보내지 않는다.
    expected = ssl.PEM_cert_to_DER_cert(pem)

    class PinnedSocket(ssl.SSLObject):
        def do_handshake(self):
            super().do_handshake()
            if self.getpeercert(binary_form=True) != expected:
                raise ssl.SSLCertVerificationError("LAN 서버 인증서 불일치")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.hostname_checks_common_name = False
    context.sslobject_class = PinnedSocket
    before = context.cert_store_stats()
    context.load_verify_locations(cadata=pem)
    if context.cert_store_stats() != {**before, "x509": before["x509"] + 1}:
        raise ValueError("서버 전용 인증서를 확인하세요.")
    return LanTarget(ip, pem, context)
