# 큐콕 시연 환경 설치와 실행

[촬영 대본](../../docs/film-storyboard.md) · [로컬 촬영 명령](../../README.md#go로-대규모-촬영하기) · [한 PC 부하 시험](../../README.md#로컬-큐콕에-실제-단계별-부하-보내기) · [두 PC LAN 절차](../../README.md#두-컴퓨터에서-lan-부하-시험하기)

전용 Linux 또는 WSL2 환경에서 제너레이터의 [qkok-demo](../../src/qkok_traffic_generator/demo.py)가 서버 준비와 기동을 담당합니다. 서비스 저장소에서 참조하는 파일은 공통 `compose.yml`과 그 MinIO 빌드 경로, 지정한 실행 JAR입니다. 별도 시연 디렉터리는 필요 없습니다. 화면은 큐콕의 프런트엔드를 사용합니다. 서비스의 AI 품질 개선 기록은 큐콕에서 관리합니다.

| 모드 | 용도 | 실행 역할 | 외부 서비스 |
| --- | --- | --- | --- |
| `show` | 실제 기능 촬영 | API, Chat, Persister, Classifier, Push | Google OAuth, GMS, 브라우저 Push 서비스. 쿠폰은 로컬 MinIO |
| `load` | 격리된 채팅 부하 측정 | API, Chat, Persister, Classifier | 발급기 쿠키 전용. GMS·Push·쿠폰 저장소 비활성화 |

**시연과 부하를 섞지 않는다.** GMS를 끄더라도 분류 후보가 DB에 남는다. 같은 DB로 모델을 다시 켜면 이전 후보까지 처리해 대기 시간과 크레딧 사용량에 영향을 준다. 모드마다 Compose 프로젝트·볼륨·DB 표식·JWT 키를 분리한다. 포트가 같아 한 번에 하나만 실행한다.

## 1. 기존 환경 확인과 설치

**이미 쓰던 시연 환경이라면 같은 서버 OS 계정, 홈, Docker 데몬을 사용하세요.** 아래 식별자와 보관 파일을 확인하고 `init`, 최초 DB SQL, 저장소 계정 생성, 발급기 초기화는 건너뜁니다. 이름이 같은 볼륨만 있고 설정이 없다면 새 설정을 만들기 전에 해당 환경의 백업과 소유자를 확인합니다. 기존 키를 덮어쓰거나 볼륨을 지우지 않습니다.

| 대상 | 기능 촬영 | 로컬 부하 시험 |
| --- | --- | --- |
| Compose 프로젝트 | `qkok-demo-show` | `qkok-demo-load` |
| 설정·로그 | `~/.qkok-demo/show/` | `~/.qkok-demo/load/` |
| 보존 대상 | `settings.env`, `.qkok-demo-issuer/`, `storage.json`, PostgreSQL·Redis·MinIO 볼륨 | `settings.env`, `.qkok-demo-issuer/`, PostgreSQL·Redis 볼륨, 별도 LAN 발급기 사용 시 `lan/` |

이전 수동 구성 `qkok-film`·`qkok-load`는 별도 프로젝트입니다. 새 명령이 이 볼륨이나 사용자 홈의 기존 단독 발급기를 자동으로 이전하지 않습니다. 수동 구성은 원래 설정으로 중지한 뒤 별도로 유지하세요. 같은 PC에서 이 절차와 겹쳐 실행하지 않습니다.

서버에 Docker Compose v2, JDK 21, Python 3.12, Caddy 2, mkcert를 설치합니다. 화면에는 Node.js 24와 npm, Go 엔진에는 Go 1.25 이상 및 C 컴파일러가 필요합니다. 리눅스 홈 경로에는 영문·숫자·점·밑줄·하이픈과 경로 구분자를 사용합니다. 제너레이터와 큐콕을 이웃 디렉터리에 둔 예시입니다.

```bash
# 제너레이터 루트에서 실행
umask 077
export TG="$PWD"
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
export QKOK="$(cd ../qkok && pwd)"
(cd "$QKOK/backend" && bash gradlew bootJar)
export QKOK_BOOT_JAR="$QKOK/backend/build/libs/platform.jar"
qkok-demo --help
```

`QKOK`은 큐콕 루트, `QKOK_BOOT_JAR`는 신뢰하는 JAR의 절대 경로입니다. 별도 빌드라면 마지막 경로를 교체합니다. **새 터미널마다** 가상환경을 활성화하고 위의 경로와 아래 모드 변수를 다시 지정합니다. 로컬 서버와 발급기는 같은 JAR을 사용합니다.

```bash
export MODE=show   # 별도 채팅 시험은 load
export DEMO="$HOME/.qkok-demo/$MODE"
export PG_CONTAINER="qkok-demo-$MODE-postgres-1"
docker compose ls -a
docker volume ls --filter "label=com.docker.compose.project=qkok-demo-$MODE"
```

## 2. 인프라와 DB

```bash
qkok-demo "$MODE" init  # 새 환경 최초 한 번
qkok-demo "$MODE" up
```

- `init`은 모드별 디렉터리(700)에 전용 비밀번호가 든 `settings.env`(600)를 만들고 기존 파일이 있으면 중단합니다. `up`은 외부 공통 Compose에서 지정한 서비스가 건강해질 때까지 기다린 다음 임시 API 프로세스로 Flyway를 실행합니다. 기존 데이터가 있는 환경의 버전 변경 전에는 백업과 마이그레이션을 검토하세요.
- show와 load는 127.0.0.1의 PostgreSQL 5432, Redis 6379, API 58441, Chat 58442를 공유합니다. 한 모드씩 실행합니다. show만 MinIO 9000과 콘솔 58446을 사용합니다. Push를 포함한 워커는 웹 포트를 열지 않습니다. 개발용 `.env`, `local` 프로필, 셸의 Spring 설정은 실행기에 적용되지 않습니다.
- 최초 show 빌드는 Docker에서 MinIO 소스와 Go 모듈에 접근할 수 있어야 합니다. 실패하면 네트워크와 빌드 환경의 CA 신뢰를 확인하고 같은 설정으로 `up`을 재실행합니다. TLS 검증은 유지합니다.
- **새 show에서만** `qkok-demo show storage`로 [비공개 버킷과 전용 계정](../../src/qkok_traffic_generator/storage.py)을 만듭니다. 중단됐다면 기존 `storage.json`을 그대로 두고 다시 실행합니다. 서버와 시드용 계정을 분리하며 관리자 키는 Java에 전달하지 않습니다.

각 모드의 **새 DB에서 한 번만** 실행한다. SQL은 신뢰하는 제너레이터 체크아웃에서 확인한 뒤 적용한다. 두 SQL은 각각 전용 권한과 회차 관리 정보를 만든다. `\password` 프롬프트에 시드 계정 전용 비밀번호를 지정한다.

```bash
docker exec -i "$PG_CONTAINER" psql -X -v ON_ERROR_STOP=1 -U platform -d qkok_demo < "$TG/tools/bootstrap.sql"
docker exec -i "$PG_CONTAINER" psql -X -v ON_ERROR_STOP=1 -U platform -d qkok_demo < "$TG/tools/takes.sql"
docker exec -it "$PG_CONTAINER" psql -U platform -d qkok_demo -c '\password qkok_seed'
read -rsp 'qkok_seed 비밀번호 ' QKOK_DEMO_PGPASSWORD; echo
export QKOK_DEMO_PGPASSWORD
export QKOK_DEMO_PGPORT=5432
JDK_JAVA_OPTIONS="-Duser.home=$DEMO" bash "$TG/tools/issuer/run.sh" init https://localhost:58443
qkok-seed doctor
```

위 명령은 로컬 HTTPS용입니다. LAN은 [LAN 절차](../../README.md#두-컴퓨터에서-lan-부하-시험하기)에서 지정한 출처를 사용합니다. 발급기는 해당 DB 표식과 HTTPS 출처에 묶입니다. `init`과 `issue`에 반드시 같은 `-Duser.home`을 지정합니다. 새 셸에서는 비밀번호를 다시 읽되 명령행 인수나 기록에 남기지 않습니다.

## 3. 외부 서비스와 역할 설정

`show`의 `$DEMO/settings.env`를 안전한 편집기로 연다. 한 줄에 `이름=값`을 적는다. 따옴표·`export`·셸 치환은 사용하지 않는다. `load`는 이 단계가 필요 없다.

| 이름 | 설정 |
| --- | --- |
| `QKOK_AUTH_GOOGLE_CLIENTID`, `QKOK_AUTH_GOOGLE_CLIENTSECRET` | 시연용 OAuth 앱. 승인된 리디렉션 URI는 `https://localhost:58443/login/oauth2/code/google` |
| `GMS_KEY` | 분류기에만 주입한다. `@env`로 적으면 실행 셸의 `GMS_KEY`를 사용한다. `classifier`에 `local`을 함께 켜면 실제 모델 스케줄러가 꺼진다 |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | 같은 쌍의 Base64URL 키와 연락처(`mailto:...`). 필요 시 비공개 터미널에서 `npx web-push generate-vapid-keys`로 생성한다. 공개키 API와 발송기가 같은 쌍을 사용한다 |
| `HTTPS_PROXY` | 보통 빈 값. 외부 통신에 프록시가 필요한 경우에만 신뢰하는 `http://호스트:포트`를 명시한다. Java가 해당 CA를 신뢰해야 한다. 인증서 검증은 유지한다 |

API와 Chat은 같은 공개키와 Redis를 사용한다. 로그인 서명 설정은 API에만 전달한다. 각 역할에 넘기는 환경 변수를 제한하지만 같은 OS 계정의 프로세스끼리 파일 접근을 격리하지는 않는다. 비밀 파일, 쿠키, 로그를 Git·영상·보고서에 넣지 않는다.

자세한 설정과 브라우저별 알림 요건은 [촬영 환경 점검](../../docs/film-setup.md)을 참고하세요. 외부 키는 제너레이터 클라이언트에 전달하지 않습니다.

## 4. 서버와 화면 시작

최초 준비를 마친 뒤 다시 사용할 때는 1절 환경 변수와 `qkok-demo "$MODE" up`부터 시작합니다. 아래 명령은 **로컬 한 대 전용**입니다.

```bash
qkok-demo "$MODE" check
qkok-demo "$MODE" run
```

`check`는 서비스 기동 상태, 설정, DB와 발급기의 연결, API·Chat 포트를 확인합니다. `run`은 전경에서 PID를 출력하고 한 역할이 실패하면 함께 시작한 역할도 정리합니다. **백엔드 시작 완료**까지 기다립니다. 비로그인 `/api/me`는 401, `/api/push/vapid-public-key`는 show 200, load 503을 검사합니다. Google·GMS·기기 알림은 별도 확인합니다.

별도 터미널에서 로컬 CA를 신뢰하고 Git 밖의 전용 디렉터리에서 `mkcert -cert-file localhost.crt -key-file localhost.key localhost`를 실행합니다. `QKOK_LOCAL_CERT`, `QKOK_LOCAL_KEY`에 각각 인증서와 키의 절대 경로를 지정합니다. Python·Go 클라이언트가 별도 CA를 요구하면 `SSL_CERT_FILE`에 공개 CA 인증서 경로를 지정합니다.

```bash
# 터미널 2
caddy run --config "$TG/tools/local/Caddyfile"
# 터미널 3 · 화면이 필요한 show
cd "$QKOK/frontend"
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

[Caddyfile](Caddyfile)은 `https://localhost:58443`에서 API와 로그인은 58441, /ws는 58442, 나머지는 5173으로 보냅니다. 같은 PC의 서로 다른 브라우저 프로필을 사용합니다. LAN 전용 Nginx와 동시에 띄우지 마세요.

## 5. 한 회차 준비

제너레이터 루트의 서버 준비 터미널에서 `cp demo.example.yaml demo.local.yaml`로 최초 설정을 준비합니다. `host_id`와 `participants`를 지정합니다. 예시는 show 12명 또는 load 100명입니다. 모드마다 해당 DB의 호스트를 사용합니다.

- show에서는 호스트가 `https://localhost:58443/oauth2/authorization/google`로 로그인하고 동일 브라우저의 `/api/me`에서 본인 번호를 확인합니다. 12명이면 선착순 정원과 재고를 3으로 맞춥니다. 호스트 화면에 접근할 수 있는 버전인지 [촬영 대본](../../docs/film-storyboard.md)에서 확인하세요.
- load는 `giveaways: []`를 사용합니다. 아래 명령은 **load 전용 DB에서 최초 한 번만** 실행합니다. 반환 ID를 설정합니다. 기존 호스트가 있다면 재사용합니다.

```bash
docker exec -i qkok-demo-load-postgres-1 psql -X -U platform -d qkok_demo -c \
  "INSERT INTO users(provider,provider_subject,nickname) VALUES ('google','load-local-host','부하 시험') RETURNING id;"
```

```bash
# 두 모드 공통. 새 회차 이름을 사용합니다.
export TAKE=day-1
read -rsp 'qkok_seed 비밀번호 ' QKOK_DEMO_PGPASSWORD; echo
export QKOK_DEMO_PGPASSWORD QKOK_DEMO_PGPORT=5432
qkok-seed demo --take "$TAKE" --dry-run
qkok-seed demo --take "$TAKE" --apply
qkok-seed doctor --take "$TAKE"
```

**show**에서는 [참여 코드 확인](../../docs/film-setup.md#시드-행사의-참여-코드) 후 호스트가 `/host/events/행사번호`에서 직접 시작합니다. 경품이 필요할 때만 LIVE 상태에서 아래를 실행합니다. 사전 등록한 경품은 화면에서 다시 만들지 않습니다.

```bash
export QKOK_DEMO_MINIO_ACCESS="$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["QKOK_DEMO_MINIO_ACCESS"])' "$DEMO/storage.json")"
export QKOK_DEMO_MINIO_SECRET="$(python -c 'import json,sys;print(json.load(open(sys.argv[1]))["QKOK_DEMO_MINIO_SECRET"])' "$DEMO/storage.json")"
qkok-seed prizes --take "$TAKE" --apply
unset QKOK_DEMO_MINIO_ACCESS QKOK_DEMO_MINIO_SECRET
```

**load**에서는 발급용 호스트의 실제 Google 계정이 없습니다. 아래 단계는 해당 시험 회차의 시작 상태만 준비합니다. 호스트 로그인·행사 시작 API 검증에는 포함하지 않습니다. 참여 코드는 녹화와 로그에 남기지 마세요.

```bash
docker exec -i qkok-demo-load-postgres-1 psql -X -v ON_ERROR_STOP=1 -v take="$TAKE" -U platform -d qkok_demo <<'SQL'
UPDATE chat_rooms r SET status='LIVE', started_at=clock_timestamp()
FROM qkok_rehearsal.takes t JOIN users u ON u.provider_subject='load-local-host'
WHERE r.id=t.room_id AND t.name=:'take' AND r.host_id=u.id AND r.status='SCHEDULED';
SELECT r.join_code FROM chat_rooms r JOIN qkok_rehearsal.takes t ON t.room_id=r.id WHERE t.name=:'take';
SQL
```

## 6. 로그인 발급과 실행

```bash
export N=12  # load 기본 1단계는 100
JDK_JAVA_OPTIONS="-Duser.home=$DEMO" bash tools/issuer/run.sh issue "$TAKE" "$N"
unset QKOK_DEMO_PGPASSWORD
```

[발급 안내](../issuer/README.md)에 따라 `$DEMO/.qkok-demo-cookies.tsv`만 별도 클라이언트 계정의 `~/.qkok-demo-cookies.tsv`에 권한 600으로 전달합니다. 유효 시간은 15분입니다. 클라이언트도 1절의 Python 설치를 완료합니다. `config.example.yaml`을 `config.local.yaml`로 복사하고 `base_url`을 `https://localhost:58443`으로, `join_code`와 `participant_count`는 해당 코드·발급 인원으로 설정합니다. `unset QKOK_BASE_URL`로 이전 주소를 해제합니다. 다음 중 해당 모드의 명령만 실행합니다.

```bash
# show · 기능 확인. 41과 42는 이번 행사에서 조회한 선착순·랜덤 경품 번호로 교체
qkok-session -c config.local.yaml
qkok-film -c config.local.yaml --first-id 41 --random-id 42 --report film-show-01.json
# load · 다른 참여자 없는 방에서 한 단계씩
qkok-load -c config.local.yaml --stage 1 --profile normal --report normal-01.jsonl
qkok-load -c config.local.yaml --stage 1 --profile first-come --report burst-01.jsonl
```

위 `qkok-film` 예시는 영상 없이 기능을 확인합니다. 실제 영상은 전용 Linux X11에서 [동시 녹화와 실측 합성](../../docs/film-edit.md) 절차에 따라 `qkok-record`로 먼저 녹화하고 `qkok-film --take`와 `qkok-edit`를 사용합니다. [촬영 진행표](../../docs/filming.md)와 [규모별 설정](../../README.md#go로-대규모-촬영하기)을 참고합니다. 기능 촬영의 경품과 쿠폰은 show에서만 쓰세요. load의 `first-come`은 선착순과 같은 채팅 패턴만 생성합니다. 실제 당첨을 만들지 않습니다.

## 7. 종료·전환·복구

1. 발화와 수신을 마치고 보고서와 서버 저장 결과를 대조합니다. `qkok-film` 중단은 q와 Enter입니다. 진행 중인 `qkok-load`는 Ctrl+C로 정리합니다. 클라이언트·서버의 사용한 TSV만 안전하게 폐기합니다.
2. 프런트엔드와 Caddy를 각각 Ctrl+C로 종료합니다. `run` 터미널도 Ctrl+C로 종료합니다. LAN은 전용 Nginx·관측·역할 터미널을 모두 종료합니다.
3. 서버에서 `qkok-demo "$MODE" down`을 실행합니다. 컨테이너와 네트워크를 내리고 볼륨은 보존합니다. 모드를 바꿀 때는 `MODE`, `DEMO`, `PG_CONTAINER`, 회차, 인원, 시드 암호와 클라이언트 설정을 함께 전환합니다.
4. 실패하면 `$DEMO/migrate.log`와 역할별 로그를 비공개로 확인합니다. 5432·6379 충돌은 기존 인프라, 58441·58442는 백엔드, 58443은 프록시를 확인합니다. 같은 OS 계정의 실행기와 LAN 역할은 잠금을 공유합니다. 다른 계정·다른 터미널의 프로세스도 확인하세요. 인증 오류는 DB 표식·발급 출처·만료, 외부 연동은 CA·프록시와 역할별 설정부터 점검합니다.

## 실행기 검증

`python -W error -m unittest discover -s tests -p 'test_demo*.py'`로 이관한 10개 테스트와 추가 경로·격리 테스트를 실행합니다. `python -W error -m unittest discover -s tests`는 LAN 역할을 포함한 전체 CI 명령입니다. 네트워크 없는 회귀 테스트와 실제 외부 서비스의 동작 확인은 구분합니다.
