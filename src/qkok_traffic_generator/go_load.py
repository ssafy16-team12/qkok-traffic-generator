"""로컬·LAN Go 부하 실행기를 시작하고, 종료 전까지 자원을 표본 조사한다."""

import asyncio
import json
import os
import stat
import sys
from pathlib import Path

from .resources import Resources


def payload(settings, profile, batch, actions, target=None):
    event, people, expiry = batch
    # 명령 인자·환경 변수·임시 파일을 거치지 않고 자식에게 한 단계만 전달한다.
    return (
        json.dumps(
            {
                "Mode": "lan" if target else "local",
                "ServerIP": target.ip if target else "",
                "Certificate": target.certificate if target else "",
                "Origin": settings.base_url,
                "JoinCode": settings.join_code,
                "Event": event,
                "Expiry": expiry,
                "Rate": settings.connections_per_second,
                "Profile": profile,
                "People": [{"User": x.user_id, "Token": x.cookie} for x in people],
                "Actions": [{"Participant": x.participant, "Text": x.text} for x in actions],
            },
            ensure_ascii=False,
        ).encode()
        + b"\n"
    )


async def measure(worker, resources, data):
    # 완료 후 부모가 마지막 표본을 읽고 stdin을 닫을 때까지 자식이 대기한다.
    worker.stdin.write(data)
    await worker.stdin.drain()
    while True:
        resources.sample()
        try:
            line = await asyncio.wait_for(worker.stdout.readline(), 0.25)
        except TimeoutError:
            continue
        if not line:
            raise OSError
        result = json.loads(line)
        if isinstance(result, list) and len(result) == 4 and all(type(x) is int for x in result):
            joined, approved, sent, accepted = result
            print(
                f"Go | 입장 {joined} | 구독 승인 {approved} | 발화 {sent} | 접수 {accepted}",
                flush=True,
            )
            continue
        if not isinstance(result, dict) or not isinstance(result.get("status"), str):
            raise OSError
        resources.sample()
        return result


async def launch(row, settings, batch, actions, pids, binary, target=None):
    env = {k: os.environ[k] for k in ("SSL_CERT_FILE", "SSL_CERT_DIR") if k in os.environ}
    worker = await asyncio.create_subprocess_exec(
        binary,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={} if target else env,
    )
    resources = None
    try:
        resources = Resources({**pids, "worker": worker.pid})
        resources.sample()
        data = payload(settings, row["profile"], batch, actions, target)
        try:
            result = await measure(worker, resources, data)
        except (ValueError, KeyError):
            raise OSError from None
        row.update(result)
    finally:
        worker.stdin.close()
        try:
            await asyncio.wait_for(worker.wait(), 5)
        except TimeoutError:
            worker.kill()
            await worker.wait()
        if resources:
            row.update(resources.report())
    if worker.returncode:
        raise OSError


def executable():
    # PATH 또는 현재 디렉터리의 동명 파일에 로그인 정보를 넘기지 않는다.
    path = Path(sys.executable).with_name("qkok-go-worker")
    try:
        info = path.lstat()
    except OSError:
        raise ValueError from None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o022
        or not os.access(path, os.X_OK)
    ):
        raise ValueError
    return path
