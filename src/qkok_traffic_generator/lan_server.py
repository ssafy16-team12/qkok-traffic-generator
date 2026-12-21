"""LAN 전용 프록시 준비와 서버 자원 관측. 백엔드와 부하 실행을 직접 시작하지 않는다."""

import argparse
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from . import lan
from .resources import Resources


def prepare(directory, server, client):
    lan.private_ip(server)
    lan.private_ip(client)
    if server == client:
        raise ValueError("서버와 생성기의 사설 IP를 구분하세요.")
    directory = directory.resolve()
    if any((p / ".git").is_file() or (p / ".git" / "HEAD").exists() for p in directory.parents):
        raise ValueError("Git 밖의 새 폴더를 지정하세요.")
    template = Path(__file__).with_name("nginx-lan.conf").read_text(encoding="utf-8")
    directory.mkdir(mode=0o700)
    (directory / "temp").mkdir(mode=0o700)
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "7",
            "-subj",
            f"/CN={lan.HOST}",
            "-addext",
            f"subjectAltName=DNS:{lan.HOST}",
            "-addext",
            "basicConstraints=critical,CA:FALSE",
            "-addext",
            "extendedKeyUsage=serverAuth",
            "-keyout",
            "qkok-load.key",
            "-out",
            "qkok-load.crt",
        ],
        cwd=directory,
        check=True,
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        umask=0o077,
    )
    lan.select_target("lan", server, directory / "qkok-load.crt", {})
    (directory / "nginx.conf").write_text(
        template.replace("@SERVER@", server).replace("@CLIENT@", client), encoding="utf-8"
    )


def traffic(interface):
    for line in Path("/proc/net/dev").read_text().splitlines():
        device, _, data = line.strip().partition(":")
        if device == interface and device != "lo" and data:
            fields = data.split()
            return int(fields[0]), int(fields[8])
    raise ValueError("LAN 인터페이스를 확인하세요.")


def monitor(interface, seconds, pids, report):
    if (
        not 1 <= seconds <= 3600
        or len(set(pids.values())) != len(pids)
        or any(pid <= 0 for pid in pids.values())
    ):
        raise ValueError("관측 시간과 프로세스를 확인하세요.")
    initial = previous = traffic(interface)
    resources = Resources(pids)
    with os.fdopen(
        os.open(report, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
    ) as stream:
        for _ in range(seconds):
            time.sleep(1)
            resources.sample()
            rx, tx = traffic(interface)
            if rx < previous[0] or tx < previous[1]:
                raise OSError("LAN 누적량 초기화")
            previous = rx, tx
            row = resources.report()
            row.pop("loopback_tx_bytes")
            row["processes"]["monitor"] = row["processes"].pop("generator")
            row.update(
                host="server",
                utc=datetime.now(UTC).isoformat(timespec="milliseconds"),
                interface=interface,
                rx_bytes=rx - initial[0],
                tx_bytes=tx - initial[1],
            )
            print(json.dumps(row), file=stream, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("prepare", allow_abbrev=False)
    setup.add_argument("--server-ip", required=True)
    setup.add_argument("--client-ip", required=True)
    setup.add_argument("--out", type=Path, required=True)
    watch = commands.add_parser("monitor", allow_abbrev=False)
    watch.add_argument("--interface", required=True)
    watch.add_argument("--seconds", type=int, required=True)
    watch.add_argument("--report", type=Path, required=True)
    for name in ("chat", "api", "persister", "classifier"):
        watch.add_argument(f"--{name}-pid", type=int, required=name == "chat")
    watch.add_argument("--proxy-pid", type=int, action="append", default=[])
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.out, args.server_ip, args.client_ip)
            print("프록시 설정 준비 완료. 서버 키는 이 컴퓨터에만 보관하세요.")
        else:
            pids = {
                name: pid
                for name in ("chat", "api", "persister", "classifier")
                if (pid := getattr(args, name + "_pid")) is not None
            }
            pids.update({f"proxy_{i}": pid for i, pid in enumerate(args.proxy_pid, 1)})
            monitor(args.interface, args.seconds, pids, args.report)
    except KeyboardInterrupt:
        return 130
    except MemoryError:
        parser.error("관측기 메모리 한도 도달. 생성기 PC에서 부하를 중단하세요.")
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.error("사설 주소·OpenSSL·새 출력 경로 또는 관측 인터페이스·PID를 확인하세요.")
    return 0
