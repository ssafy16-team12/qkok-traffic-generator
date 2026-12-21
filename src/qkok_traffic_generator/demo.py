"""큐콕 로컬 전용 실행기. 외부 큐콕의 공통 Compose와 JAR을 사용한다."""

import argparse
import fcntl
import json
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

ORIGIN = "https://localhost:58443"
GOOGLE = ("QKOK_AUTH_GOOGLE_CLIENTID", "QKOK_AUTH_GOOGLE_CLIENTSECRET")
VAPID = ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT")
STORAGE = ("S3_ACCESS_KEY", "S3_SECRET_KEY")
SHOW = (*GOOGLE, *VAPID, "GMS_KEY", "HTTPS_PROXY")
INFRA = ("DB_PASSWORD", "REDIS_PASSWORD", "MINIO_ROOT_USER", "MINIO_ROOT_PASSWORD")


def configured_path(name, *, directory=False):
    path = Path(os.environ.get(name, ""))
    if not path.is_absolute() or not (path.is_dir() if directory else path.is_file()):
        raise ValueError(f"{name}에 존재하는 절대 경로를 지정하세요.")
    return path


def compose_file():
    path = configured_path("QKOK", directory=True) / "compose.yml"
    if not path.is_file():
        raise ValueError("QKOK 루트에 공통 compose.yml이 없습니다.")
    return path


def check_home(home):
    info = home.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("시연 디렉터리 소유자와 권한(700)을 확인하세요.")


def initialize(home, mode):
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    check_home(home)
    with (home / "settings.env").open("x", encoding="utf-8") as out:
        os.fchmod(out.fileno(), 0o600)
        for key in INFRA:
            print(f"{key}={secrets.token_hex(16)}", file=out)
        if mode == "show":
            for key in SHOW:
                print(f"{key}=", file=out)


def private_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(f"{path.name} 소유자와 권한(600)을 확인하세요.")
    return path


def settings(home):
    check_home(home)
    values = {}
    for line in private_file(home / "settings.env").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in INFRA + SHOW or key in values:
            raise ValueError("settings.env에 중복되거나 지원하지 않는 항목이 있습니다.")
        values[key] = value.strip()
    return values


def selected(values, fields):
    missing = [key for key in fields if not values.get(key)]
    if missing:
        raise ValueError("설정 누락: " + ", ".join(missing))
    return {key: values[key] for key in fields}


def environment():
    # 셸의 Spring 설정, AWS·GMS 자격 증명, JVM 인자를 자식 프로세스에 상속하지 않는다.
    return {
        key: os.environ[key] for key in ("PATH", "HOME", "JAVA_HOME", "LANG") if key in os.environ
    }


def compose(mode, values, *args, capture=False):
    env = environment() | selected(values, INFRA)
    env.update(DB_NAME="qkok_demo", DB_USERNAME="platform", MINIO_CONSOLE_PORT="58446")
    result = subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            os.devnull,
            "-p",
            f"qkok-demo-{mode}",
            "-f",
            str(compose_file()),
            *args,
        ],
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else None


def database(values):
    return {
        "DB_URL": "jdbc:postgresql://127.0.0.1:5432/qkok_demo",
        "DB_USERNAME": "platform",
        "DB_PASSWORD": values["DB_PASSWORD"],
    }


def roles(mode, home, values, marker):
    issuer = home / ".qkok-demo-issuer"
    binding = private_file(issuer / "binding").read_text().splitlines()
    if not marker or binding[:2] != [marker, ORIGIN]:
        raise ValueError("발급기의 시연 DB 또는 HTTPS 주소가 다릅니다.")
    for name in ("public.json", "private.pem"):
        private_file(issuer / name)
    verify = private_file(issuer / "verify.properties").as_uri()
    sign = private_file(issuer / "api-sign.properties").as_uri()
    base = database(values) | {
        "REDIS_HOST": "127.0.0.1",
        "REDIS_PASSWORD": values["REDIS_PASSWORD"],
        "FLYWAY_ENABLED": "false",
        "GMS_ENABLED": "false",
        "COUPON_STORAGE_ENABLED": "false",
        "SERVER_ADDRESS": "127.0.0.1",
    }
    worker = base | {"SPRING_MAIN_WEB_APPLICATION_TYPE": "none", "SPRING_MAIN_KEEP_ALIVE": "true"}
    api = base | {"SERVER_PORT": "58441", "SPRING_CONFIG_ADDITIONAL_LOCATION": f"{verify},{sign}"}
    chat = base | {
        "SERVER_PORT": "58442",
        "SERVER_TOMCAT_MAX_CONNECTIONS": "13000",
        "SPRING_CONFIG_ADDITIONAL_LOCATION": verify,
        "QKOK_CHAT_ALLOWEDORIGINS": ORIGIN,
    }
    result = {"api": api, "chat": chat, "persister": worker.copy(), "classifier": worker.copy()}
    if mode == "show":
        keys = json.loads(private_file(home / "storage.json").read_text())
        storage = selected(keys, STORAGE) | {
            "COUPON_STORAGE_ENABLED": "true",
            "S3_ENDPOINT": "http://127.0.0.1:9000",
            "AWS_REGION": "us-east-1",
            "S3_BUCKET": "qkok-demo-coupons",
        }
        if storage["S3_ACCESS_KEY"] == values["MINIO_ROOT_USER"]:
            raise ValueError("시연 버킷 전용 MinIO 계정을 사용하세요.")
        api.update(storage | selected(values, GOOGLE + VAPID))
        result["persister"].update(storage)
        gms = os.environ if values.get("GMS_KEY") == "@env" else values
        result["classifier"].update(selected(gms, ("GMS_KEY",)), GMS_ENABLED="true")
        result["push"] = worker | selected(values, VAPID)
        if proxy := values.get("HTTPS_PROXY"):
            match = re.fullmatch(r"http://([a-zA-Z0-9.-]+):([0-9]{1,5})/?", proxy)
            if not match or not 0 < int(match[2]) <= 65535:
                raise ValueError("HTTPS_PROXY에는 인증 정보 없이 http://호스트:포트만 지정하세요.")
            for name in ("api", "classifier", "push"):
                result[name]["JAVA_TOOL_OPTIONS"] = (
                    f"-Dhttps.proxyHost={match[1]} -Dhttps.proxyPort={match[2]}"
                )
    else:
        # 같은 인증 필터와 CSRF를 유지한다. 부하 시험은 발급기 쿠키만 사용한다.
        api.update(dict.fromkeys(GOOGLE, "unused-for-local-load"))
    return result


def ensure_ports_free(*ports):
    for port in ports:
        with socket.socket() as sock:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
            except OSError as error:
                raise ValueError(f"로컬 {port} 포트를 먼저 비워 주세요.") from error


def migrate(home, values):
    env = (
        environment()
        | database(values)
        | {
            "SPRING_PROFILES_ACTIVE": "api",
            "SPRING_MAIN_WEB_APPLICATION_TYPE": "none",
            "SPRING_CONFIG_LOCATION": "classpath:/application.yml",
            "FLYWAY_ENABLED": "true",
        }
    )
    with (home / "migrate.log").open("wb") as log:
        subprocess.run(
            ["java", "-jar", str(configured_path("QKOK_BOOT_JAR"))],
            cwd=home,
            env=env,
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=120,
        )


@contextmanager
def running(home, configs):
    processes = {}
    try:
        for name, config in configs.items():
            env = (
                environment()
                | config
                | {
                    "SPRING_PROFILES_ACTIVE": name,
                    "SPRING_CONFIG_LOCATION": "classpath:/application.yml",
                    "AWS_EC2_METADATA_DISABLED": "true",
                }
            )
            # 출력에 환경 변수나 명령행 비밀값을 넣지 않는다.
            with (home / f"{name}.log").open("wb") as log:
                process = subprocess.Popen(
                    [
                        "java",
                        "-XX:ActiveProcessorCount=2",
                        "-Xmx3072m" if name == "chat" else "-Xmx768m",
                        "-jar",
                        str(configured_path("QKOK_BOOT_JAR")),
                    ],
                    cwd=home,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            processes[name] = process
            print(f"{name} PID {process.pid}", flush=True)
        deadline = time.monotonic() + 120
        pending = set(processes)
        while pending:
            check_processes(processes)
            for name in pending.copy():
                if b"Started PlatformApplication in " in (home / f"{name}.log").read_bytes():
                    pending.remove(name)
            if time.monotonic() >= deadline:
                raise RuntimeError(f"시작 시간 초과. {home}의 로그를 확인하세요.")
            time.sleep(0.3)
        yield processes
    finally:
        for proc in processes.values():
            if proc.poll() is None:
                proc.terminate()
        for proc in processes.values():
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def check_processes(processes):
    for name, proc in processes.items():
        if proc.poll() is not None:
            raise RuntimeError(f"{name} 프로세스 종료. {name}.log를 확인하세요.")


def check_api(mode):
    # 인증 필터가 실제로 등록됐는지와 모드별 Push 설정 적용을 확인한다.
    checks = {"/api/me": 401, "/api/push/vapid-public-key": 200 if mode == "show" else 503}
    for path, expected in checks.items():
        client = HTTPConnection("127.0.0.1", 58441, timeout=5)
        try:
            client.request("GET", path)
            status = client.getresponse().status
            if status != expected:
                raise RuntimeError(f"{path} 확인 실패. 예상 {expected}, 실제 {status}")
        finally:
            client.close()


@contextmanager
def exclusive(home):
    # 두 모드가 같은 호스트 포트를 사용한다. 실행 중 DB가 교체되지 않게 한다.
    with (home.parent / "launcher.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("실행 중인 시연 명령을 먼저 종료하세요.") from None
        yield


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("show", "load"))
    parser.add_argument("action", choices=("init", "up", "storage", "check", "run", "down"))
    args = parser.parse_args(argv)
    mode = args.mode
    home = Path.home() / ".qkok-demo" / mode
    os.umask(0o077)
    if args.action == "init":
        initialize(home, mode)
        print(f"{home}/settings.env 생성 완료")
        return
    with exclusive(home):
        if args.action == "storage":
            if mode != "show":
                raise ValueError("MinIO는 show 전용입니다.")
            from .storage import setup

            setup(home)
        else:
            execute(mode, home, args.action)


def execute(mode, home, action):
    values = settings(home)
    if action == "down":
        compose(mode, values, "down")
        return
    configured_path("QKOK_BOOT_JAR")
    services = ["postgres", "redis"] + (["minio"] if mode == "show" else [])
    if action == "up":
        # 같은 프로젝트의 재실행은 허용하고 타 프로젝트의 포트는 건드리지 않는다.
        active = compose(mode, values, "ps", "--status", "running", "--services", capture=True)
        ports = {"postgres": (5432,), "redis": (6379,), "minio": (9000, 58446)}
        for service in services:
            if service not in active.splitlines():
                ensure_ports_free(*ports[service])
        compose(mode, values, "up", "-d", "--wait", "--wait-timeout", "120", *services)
        migrate(home, values)
        print("시연 DB 마이그레이션 완료")
        return

    active = compose(mode, values, "ps", "--status", "running", "--services", capture=True)
    if not set(services).issubset(active.splitlines()):
        raise ValueError(f"{mode} up으로 전용 인프라를 먼저 시작하세요.")
    marker = compose(
        mode,
        values,
        "exec",
        "-T",
        "postgres",
        "psql",
        "-U",
        "platform",
        "-d",
        "qkok_demo",
        "-Atc",
        "SELECT instance FROM qkok_rehearsal.marker",
        capture=True,
    )
    configs = roles(mode, home, values, marker)
    ensure_ports_free(58441, 58442)
    print(f"{mode} 설정 확인 완료 → {', '.join(configs)}", flush=True)
    if action == "run":
        with running(home, configs) as processes:
            check_api(mode)
            check_processes(processes)
            print("백엔드 시작 완료. Ctrl+C로 종료합니다.", flush=True)
            while True:
                check_processes(processes)
                time.sleep(1)


def cli():
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(cli())
