"""격리된 show 인프라에서만 사용하는 MinIO 최초 준비 도구."""

import json
import secrets

from minio import Minio, MinioAdmin
from minio.credentials import StaticProvider
from minio.error import MinioAdminException, MinioException, S3Error
from urllib3.exceptions import HTTPError

from .demo import compose, private_file, settings

BUCKET = "qkok-demo-coupons"
ENDPOINT = "127.0.0.1:9000"


def provision(admin, role, access, secret):
    bucket = f"arn:aws:s3:::{BUCKET}"
    objects = ["s3:GetObject", "s3:PutObject"]
    if role == "server":
        objects.append("s3:DeleteObject")
    name = f"qkok-demo-{role}"
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": ["s3:ListBucket", "s3:GetBucketPolicy"],
                "Resource": [bucket],
            },
            {"Effect": "Allow", "Action": objects, "Resource": [bucket + "/*"]},
        ],
    }
    admin.policy_add(name, policy=policy)
    admin.user_add(access, secret)
    if name not in json.loads(admin.user_info(access)).get("policyName", "").split(","):
        admin.attach_policy([name], user=access)


def setup(home):
    try:
        _setup(home)
    except (
        MinioAdminException,
        MinioException,
        HTTPError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
    ):
        raise RuntimeError("MinIO 준비 실패. 비공개 버킷과 전용 설정을 확인하세요.") from None


def _setup(home):
    values = settings(home)
    if not compose("show", values, "ps", "--status", "running", "-q", "minio", capture=True):
        raise SystemExit("show up으로 시연 인프라를 먼저 시작하세요.")
    user, password = values["MINIO_ROOT_USER"], values["MINIO_ROOT_PASSWORD"]
    store = Minio(ENDPOINT, access_key=user, secret_key=password, secure=False)
    if not store.bucket_exists(BUCKET):
        store.make_bucket(BUCKET)
    try:
        store.get_bucket_policy(BUCKET)
    except S3Error as error:
        if error.code != "NoSuchBucketPolicy":
            raise
    else:
        raise SystemExit("버킷 정책을 확인하세요. 비공개 버킷만 사용합니다.")
    admin = MinioAdmin(endpoint=ENDPOINT, credentials=StaticProvider(user, password), secure=False)
    # 실패 후 재실행할 때에도 같은 전용 계정만 사용한다.
    keys = home / "storage.json"
    if not keys.exists():
        with keys.open("x") as out:
            json.dump(
                {
                    name: secrets.token_hex(16)
                    for name in (
                        "S3_ACCESS_KEY",
                        "S3_SECRET_KEY",
                        "QKOK_DEMO_MINIO_ACCESS",
                        "QKOK_DEMO_MINIO_SECRET",
                    )
                },
                out,
            )
    data = json.loads(private_file(keys).read_text())
    provision(admin, "server", data["S3_ACCESS_KEY"], data["S3_SECRET_KEY"])
    provision(admin, "seed", data["QKOK_DEMO_MINIO_ACCESS"], data["QKOK_DEMO_MINIO_SECRET"])
    print("비공개 시연 버킷과 서버·데이터 준비용 계정 설정 완료")
