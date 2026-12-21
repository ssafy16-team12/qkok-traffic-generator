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
    # 시스템 CA와 환경변수는 읽지 않는다. 연결 시 SAN·기간도 검증한다.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.hostname_checks_common_name = False
    context.load_verify_locations(cadata=pem)
    if context.cert_store_stats() != {"x509": 1, "x509_ca": 0, "crl": 0}:
        raise ValueError("서버 전용 인증서를 확인하세요.")
    return LanTarget(ip, pem, context)
