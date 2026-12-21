# AWS 없이 같은 컴퓨터에서 실행하기

[큐콕 develop cf5a7c3](https://github.com/ssafy16-team12/qkok/tree/cf5a7c3) 기준입니다. Linux 또는 WSL2 한 곳에서 실행합니다. 실제 로그인·GMS·Web Push는 각 외부 서비스에 연결할 수 있어야 합니다.

**화면은 [0d1e89a 기준 촬영 대본](../../docs/film-storyboard.md)을 참고하세요.** 로그인·호스트 화면이 추가됐고 참여자 채팅방과 기기 알림 촬영은 화면 연동을 확인한 뒤 진행합니다. [1만 명·2,500명 Go 촬영](../../README.md#go로-대규모-촬영하기)은 별도 연결 설정을 사용합니다. [브라우저 요건·담당자 전달 사항·장애 대응](../../docs/film-setup.md)을 함께 확인하세요.

## 1. 촬영과 부하 시험 분리

서비스 촬영에는 `qkok-film`, GMS를 끈 성능 시험에는 `qkok-load`라는 **서로 다른 Compose 프로젝트 이름**을 사용합니다. 아래 예시는 촬영 환경입니다. 같은 공용 포트를 쓰므로 한 환경만 켭니다. 프로젝트마다 DB 이름은 `qkok_demo`로 같아도 컨테이너와 볼륨은 따로 만들어야 합니다. Compose 파일에 공용 외부 볼륨을 지정하지 마세요.

1. Linux에 JDK 21, Node.js 24, Python 3.12, Docker Compose v2, psql, Caddy 2와 mkcert를 준비합니다. 서버 준비 계정과 채팅 실행 계정에 각각 [제너레이터 설치](../../README.md#시작하기)를 마칩니다.
2. 큐콕 루트에서 [로컬 인프라 안내](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/infra/README.md)를 참고해 `.env.example`을 Git 밖에 복사합니다. 아래 `film.env`는 소유자만 읽게 하고 Compose용 값만 채웁니다. `DB_NAME=qkok_demo`, `DB_USERNAME`은 초기 DB 관리자 계정으로 지정합니다. `DB_PASSWORD`, `REDIS_PASSWORD`, `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`는 환경별 시연 전용 값으로 준비합니다. 같은 이름의 셸 변수가 파일 설정을 덮어쓰지 않게 하세요.
3. 큐콕 루트에서 실행합니다. 최초 MinIO 빌드에는 Go 의존성 다운로드가 필요합니다.

```bash
export FILM_ENV="$HOME/.config/qkok/film.env"
docker compose --env-file "$FILM_ENV" -p qkok-film up --build -d
docker compose --env-file "$FILM_ENV" -p qkok-film ps
(cd backend && bash gradlew bootJar)
export QKOK_BOOT_JAR="$PWD/backend/build/libs/platform.jar"
```

PostgreSQL 16(pgvector), Redis 7, MinIO가 모두 healthy인지 확인합니다. 예시는 각각 5432, 6379, 9000 포트를 씁니다. DB 이름은 기존 볼륨에서 환경 변수만 바꿔도 변경되지 않습니다.

**전환 순서**는 촬영 종료 → 제너레이터·브라우저·Caddy·모든 Java 역할 종료 → 큐콕 루트에서 `docker compose --env-file "$FILM_ENV" -p qkok-film stop` → 별도 설정 파일과 `-p qkok-load`로 새 환경 시작입니다. 각 환경의 최초 설정은 따로 수행하며, 전용 계정 홈·JWT 키·단기 로그인 파일·브라우저 프로필·보고서 경로도 분리합니다. 다른 환경의 발급 설정을 덮어쓰거나 볼륨을 삭제할 필요가 없습니다. 부하 DB의 미처리 질문을 실제 모델이 나중에 읽을 수 있으므로 같은 DB에서 GMS만 켜고 끄지 마세요.

## 2. DB와 발급 도구 최초 설정

Java 역할마다 같은 시연 인스턴스를 가리키도록 아래 값을 지정합니다. 예시 경로는 실제 경로로 바꾸세요. Compose의 설정 파일은 별도 터미널에서 띄우는 Java와 Python에 자동으로 적용되지 않습니다.

```bash
export QKOK_BOOT_JAR=/srv/qkok/backend/build/libs/platform.jar
export SERVER_ADDRESS=127.0.0.1 DB_URL=jdbc:postgresql://127.0.0.1:5432/qkok_demo
export REDIS_HOST=127.0.0.1 REDIS_PORT=6379
```

1. 최초 마이그레이션 전용 터미널에만 초기 DB 관리자의 `DB_USERNAME`, `DB_PASSWORD`와 `REDIS_PASSWORD`를 안전하게 주입합니다. 외부 접근을 차단하고 `SPRING_PROFILES_ACTIVE=api SERVER_PORT=58441 FLYWAY_ENABLED=true java -jar "$QKOK_BOOT_JAR"`로 Flyway V15까지 적용한 뒤 그 프로세스를 종료합니다.
2. 관리자 터미널에서 제너레이터 루트로 이동해 `psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -p 5432 -U "$DB_USERNAME" -d qkok_demo`로 접속합니다. 아래는 **새 인스턴스의 최초 한 번** 실행하는 예시입니다. 관리자와 별도로 앱 계정과 준비용 계정을 둡니다.

```sql
CREATE ROLE qkok_demo_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE qkok_demo TO qkok_demo_app;
GRANT USAGE ON SCHEMA public TO qkok_demo_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO qkok_demo_app;
REVOKE ALL ON TABLE public.flyway_schema_history FROM qkok_demo_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO qkok_demo_app;
\password qkok_demo_app
\i tools/bootstrap.sql
\password qkok_seed
\i tools/takes.sql
\q
```

3. 실제 Java 터미널에는 `DB_USERNAME=qkok_demo_app`, 앱 계정의 `DB_PASSWORD`, 같은 `REDIS_PASSWORD`를 넣습니다. `FLYWAY_ENABLED`는 끕니다. 운영 자격증명과 API 서명 설정을 공용 셸에 두지 마세요.
4. 제너레이터 루트의 **서버 준비 계정**에만 `QKOK_BOOT_JAR`, `QKOK_DEMO_PGPORT=5432`, `qkok_seed`의 `QKOK_DEMO_PGPASSWORD`를 준비합니다. [발급 도구](../issuer/README.md)가 배포와 같은 JAR의 JWT 발급기를 사용합니다.

```bash
qkok-seed doctor
bash tools/issuer/run.sh init https://localhost:58443
```

## 3. 인증서·프런트엔드·프록시

- mkcert의 로컬 CA를 해당 PC에서만 신뢰하도록 준비하고, Git 밖의 보호된 폴더에서 `mkcert -cert-file localhost.crt -key-file localhost.key localhost`로 발급합니다. Python에 사설 CA가 필요하면 클라이언트 셸에서 `SSL_CERT_FILE`을 CA **공개 인증서** 경로로 지정합니다. TLS 검증을 해제하지 마세요.
- 큐콕의 `frontend/`에서 `npm ci` 후 `npm run dev -- --host 127.0.0.1 --port 5173 --strictPort`로 시작합니다.
- Caddy 전용 터미널에 `QKOK_LOCAL_CERT`, `QKOK_LOCAL_KEY`로 인증서와 TLS 키의 절대 경로를 지정하고 제너레이터 루트에서 `caddy run --config tools/local/Caddyfile`을 실행합니다. [Caddyfile](Caddyfile)은 루프백에만 바인딩합니다. 화면과 제너레이터는 모두 `https://localhost:58443`을 씁니다.
- Google OAuth 웹 앱에 `https://localhost:58443/login/oauth2/code/google`을 정확히 등록합니다. 시연 계정의 접근 권한을 확인하고 API에만 `QKOK_AUTH_GOOGLE_CLIENTID`, `QKOK_AUTH_GOOGLE_CLIENTSECRET`을 주입합니다. 가상 사용자도 본인 확인과 CSRF를 거치므로 Google 로그인 구성이 활성화된 API가 필요합니다.

## 4. 서버 역할 시작

[MinIO·실제 모델·Web Push 역할별 설정](../../docs/film-setup.md#역할별-설정)을 먼저 적용합니다. 다음 명령은 **각각 별도 터미널**에서 실행하세요. 아래 API는 발급 도구와 같은 서버 계정 홈을 사용하는 예시입니다. Chat에는 `verify.properties`와 이 설정이 가리키는 `public.json`만 별도 배포하고 경로를 맞춥니다.

```bash
# API
SPRING_PROFILES_ACTIVE=api SERVER_PORT=58441 \
  SPRING_CONFIG_ADDITIONAL_LOCATION="file:$HOME/.qkok-demo-issuer/verify.properties,file:$HOME/.qkok-demo-issuer/api-sign.properties" \
  java -jar "$QKOK_BOOT_JAR"

# Chat
SPRING_PROFILES_ACTIVE=chat SERVER_PORT=58442 \
  SPRING_CONFIG_ADDITIONAL_LOCATION="file:$HOME/.qkok-demo-issuer/verify.properties" \
  QKOK_CHAT_ALLOWEDORIGINS=https://localhost:58443 java -jar "$QKOK_BOOT_JAR"

# 저장·선착순 판정·랜덤 추첨
SPRING_PROFILES_ACTIVE=persister SERVER_PORT=58444 java -jar "$QKOK_BOOT_JAR"

# 질문 분류, 실제 모델은 이 역할만 사용
SPRING_PROFILES_ACTIVE=classifier SERVER_PORT=58445 java -jar "$QKOK_BOOT_JAR"

# 실제 알림 촬영에만 추가
SPRING_PROFILES_ACTIVE=push SERVER_PORT=58446 java -jar "$QKOK_BOOT_JAR"
```

각 역할의 `http://127.0.0.1:<포트>/actuator/health`를 서버에서 확인합니다. UP이어도 OAuth, 실제 모델, 기기 수신, 쿠폰 열기는 별도 확인해야 합니다.

## 5. 한 회차 준비

1. 호스트가 `https://localhost:58443/oauth2/authorization/google`에서 로그인하고 같은 브라우저의 `/api/me`에서 본인 번호를 확인합니다. 이 과정은 녹화에서 제외하세요. 서버 준비 계정에서 [demo.example.yaml](../../demo.example.yaml)을 `demo.local.yaml`로 복사하고 `host_id`와 `participants`를 입력합니다. 아래 예시는 12명이며 예제 파일의 기본값은 100명입니다. 경품 없는 점검에는 `giveaways: []`를 사용합니다.
2. **12명으로 경품까지 검증할 때** 선착순의 `capacity`와 `stock`을 각각 3으로 낮춰 시작하세요. 참여율 50%면 가상 응모자가 6명뿐이므로 예제의 10자리 모두를 채우기 어렵습니다. 실제 사람이 당첨돼야 한다면 화면에서 먼저 응모할 시간을 확보하고 서버 결과를 그대로 확인합니다. 설정을 확정한 뒤 제너레이터 루트에서 새 회차 이름으로 진행합니다. `demo`가 부족한 합성 사용자도 함께 만듭니다.

```bash
qkok-seed demo --take day-1 --dry-run
qkok-seed demo --take day-1 --apply
qkok-seed doctor --take day-1
```

3. [행사 번호와 참여 코드](../../docs/film-setup.md#시드-행사의-참여-코드)를 확인하고 호스트가 실제 화면에서 직접 시작합니다. LIVE 확인 후 경품이 있을 때만 다음 두 명령을 실행합니다. 이미 연 화면은 새로고침합니다.

```bash
qkok-seed prizes --take day-1 --dry-run
qkok-seed prizes --take day-1 --apply
```

4. 촬영 직전에 `bash tools/issuer/run.sh issue day-1 12`를 실행합니다. [전용 클라이언트 계정](../../README.md#격리-시연-서버에-실제-입장하기)에는 로그인 TSV만 안전하게 전달합니다. `config.local.yaml`의 `base_url`은 `https://localhost:58443`, `join_code`는 이번 행사 코드, `participant_count`는 발급 수와 같아야 합니다. `QKOK_BASE_URL`이 기존 주소를 덮어쓰지 않는지 확인합니다.
5. `qkok-session -c config.local.yaml`로 로그인과 행사를 확인한 다음 [촬영 명령](../../README.md)을 실행합니다. 채팅 전송만 별도로 확인한다면 새 행사에서 `qkok-traffic live -c config.local.yaml`을 실행하고 실제 모델 처리가 끝난 뒤 `qkok-session -c config.local.yaml --questions`로 그 시간표를 대조합니다. 촬영 장면과 기본 시간표를 한 방에 겹쳐 실행하지 마세요.

재촬영은 회차 이름을 모두 바꾸고 5단계를 반복합니다. 기존 행사·쿠폰·당첨은 초기화하지 않습니다.

**로그인 잔여 시간**은 가장 먼저 만료되는 참여자를 기준으로 봅니다. 발급·전달·접속·진행자 대기까지 15분에 포함됩니다. 일시정지로 만료 시각이 연장되지는 않습니다. 장면이 길면 장면 사이에 실행을 종료하고, 사용한 TSV를 서버와 클라이언트 양쪽에서 안전하게 정리한 다음 같은 LIVE 회차로 다시 발급·전달해 남은 장면만 시작하세요. 파일은 덮어쓸 수 없으며 삭제 후에도 기존 쿠키는 만료까지 유효할 수 있습니다. 실사용자는 별도로 로그인 상태를 확인합니다.

## 이전 검증 범위

기존 로컬 시험에서는 테스트 호스트와 LIVE 행사를 준비해 12명의 인증·입장·구독을 확인했습니다. 60초에 일반 45건과 질문 15건 접수, 구독자별 720건 수신, PostgreSQL 60건 저장을 확인했습니다. 중복·누락·역순은 없었습니다. 외부 Google 로그인과 실제 모델은 검증하지 않았습니다. [기존 규모별 부하 시험](../../docs/load/README.md)도 브라우저와 녹화를 포함하지 않았습니다.
