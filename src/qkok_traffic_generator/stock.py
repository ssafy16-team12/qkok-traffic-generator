"""실제 호스트가 시작한 시연 회차의 최초 경품과 비공개 쿠폰 재고만 준비한다."""

import hashlib
import os
import uuid
from contextlib import closing

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .coupons import render
from .seed import SetupError
from .takes import digest, lookup

BUCKET = "qkok-demo-coupons"


def storage():
    port = os.getenv("QKOK_DEMO_MINIO_PORT", "9000")
    access = os.getenv("QKOK_DEMO_MINIO_ACCESS")
    secret = os.getenv("QKOK_DEMO_MINIO_SECRET")
    if (
        not access
        or not secret
        or not port.isascii()
        or not port.isdecimal()
        or len(port) > 5
        or not 1 <= int(port) <= 65535
    ):
        raise SetupError("격리 MinIO의 전용 접근 정보와 로컬 포트를 확인하세요.")
    return boto3.session.Session().client(
        "s3",
        endpoint_url=f"http://127.0.0.1:{int(port)}",
        region_name="us-east-1",
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        config=Config(
            proxies={},
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=10,
            retries={"total_max_attempts": 2},
        ),
    )


def check_bucket(client):
    client.head_bucket(Bucket=BUCKET)
    try:
        client.get_bucket_policy(Bucket=BUCKET)
    except ClientError as error:
        if error.response["Error"]["Code"] == "NoSuchBucketPolicy":
            return
        raise
    raise SetupError("시연 전용 비공개 MinIO 버킷만 지원합니다. 버킷 정책을 확인하세요.")


def store_image(client, key, data):
    try:
        client.put_object(
            Bucket=BUCKET, Key=key, Body=data, ContentType="image/png", IfNoneMatch="*"
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "PreconditionFailed":
            raise
        # DB 롤백 뒤 같은 설정으로 재실행한 경우에만 같은 이미지를 재사용한다.
        response = client.get_object(Bucket=BUCKET, Key=key)
        with closing(response["Body"]) as body:
            if response.get("ContentType") != "image/png" or body.read(len(data) + 1) != data:
                raise SetupError("기존 이미지가 다릅니다. 덮어쓰지 않고 중단합니다.") from None


def prepare_images(instance, name, cfg, apply):
    assets = [[] for _ in cfg["giveaways"]]
    if not any(p["stock"] for p in cfg["giveaways"]):
        return assets
    try:
        with closing(storage()) as client:
            check_bucket(client)
            if apply:
                prefix = f"{name}/{digest(cfg)}"
                for i, prize in enumerate(cfg["giveaways"]):
                    for j in range(prize["stock"]):
                        key = str(uuid.uuid5(instance, f"{prefix}/{i}/{j}"))
                        code = "DEMO" + hashlib.sha256(key.encode()).hexdigest()[:16].upper()
                        store_image(client, key, render(prize["style"], code))
                        assets[i].append((hashlib.sha256(code.encode()).hexdigest(), key))
    except (ClientError, BotoCoreError, OSError, ValueError):
        raise SetupError(
            "MinIO 점검 또는 업로드 실패. 설정 확인 후 같은 회차로 다시 시도하세요."
        ) from None
    return assets


def prepare_prizes(db, name, cfg, apply):
    take = lookup(db, name, cfg)
    if not take:
        raise SetupError("먼저 같은 회차의 demo를 실행하세요.")
    room = take[0]
    prizes = cfg["giveaways"]
    if not prizes:
        raise SetupError("이 회차는 경품 없는 시연입니다.")
    existing = db.execute(
        "SELECT giveaway_ids FROM qkok_rehearsal.batches WHERE take_name=%s", (name,)
    ).fetchone()
    if existing:
        available = db.execute(
            """SELECT count(*) FROM public.coupons
            WHERE giveaway_id=ANY(%s) AND status='AVAILABLE'
            AND (expires_at IS NULL OR expires_at>now())""",
            (existing[0],),
        ).fetchone()[0]
        return f"행사 {room} 기존 경품 유지 | DB 가용 재고 {available}장 | 이미지 재검증 없음"
    if take[2] != "LIVE":
        raise SetupError("호스트가 행사를 LIVE로 시작한 후에만 경품을 등록할 수 있습니다.")
    if db.execute("SELECT 1 FROM public.giveaways WHERE chat_room_id=%s", (room,)).fetchone():
        raise SetupError("이미 다른 경품이 있는 회차입니다. 새 회차를 사용하세요.")
    instance = db.execute("SELECT instance FROM qkok_rehearsal.marker WHERE id").fetchone()[0]
    assets = prepare_images(instance, name, cfg, apply)
    summary = " | ".join(f"{p['type']} 정원 {p['capacity']}명·재고 {p['stock']}장" for p in prizes)
    if not apply:
        return f"행사 {room} 등록 예정 | {summary} | 업로드 권한 미검증"
    if db.execute("SELECT qkok_rehearsal.lock_live(%s)", (room,)).fetchone() != (True,):
        raise SetupError(
            "행사 상태 변경으로 중단했습니다. 업로드한 시연 이미지는 남을 수 있습니다."
        )
    if db.execute("SELECT 1 FROM public.giveaways WHERE chat_room_id=%s", (room,)).fetchone():
        raise SetupError("경품이 추가되어 중단했습니다. 업로드한 시연 이미지는 남을 수 있습니다.")
    ids = []
    for prize, images in zip(prizes, assets, strict=True):
        status = "OPEN" if prize["type"] == "RANDOM" else "SCHEDULED"
        giveaway = db.execute(
            """
            INSERT INTO public.giveaways(chat_room_id,type,prize_name,capacity,status)
            VALUES (%s,%s,%s,%s,%s) RETURNING id
        """,
            (room, prize["type"], prize["prize_name"], prize["capacity"], status),
        ).fetchone()[0]
        ids.append(giveaway)
        if images:
            with db.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO public.coupons(giveaway_id,code,image_key,status)
                    VALUES (%s,%s,%s,'AVAILABLE')
                """,
                    [(giveaway, code, key) for code, key in images],
                )
    db.execute(
        "INSERT INTO qkok_rehearsal.batches(take_name,giveaway_ids) VALUES (%s,%s)", (name, ids)
    )
    return f"행사 {room} 최초 경품 구성 | {summary}"
