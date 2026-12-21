# AWS 없이 같은 컴퓨터에서 실행하기

[큐콕 cff5cb4](https://github.com/ssafy16-team12/qkok/tree/cff5cb4) 기준입니다. 기존에 격리된 HTTPS 서버와 로그인 발급 설정이 있으면 아래 4단계부터 진행하세요. 이 예시는 Linux에서 API와 Chat을 별도 프로세스로 실행하고 같은 출처로 연결합니다. API·Chat은 같은 시연 DB와 Redis를 사용합니다. 운영 계정이나 운영 서명 키는 사용하지 마세요.

## 1. 서버와 데이터베이스

- 큐콕의 [로컬 인프라 안내](https://github.com/ssafy16-team12/qkok/blob/cff5cb4/infra/README.md)에 따라 pgvector가 포함된 PostgreSQL 16과 Redis 7을 루프백에 준비합니다. DB 이름은 `qkok_demo`입니다. 채팅만 사용하면 MinIO가 필요 없습니다. 쿠폰까지 사용한다면 로컬 MinIO를 사용하고 서버와 제너레이터의 버킷을 `qkok-demo-coupons`로 맞추세요.
- Java 21로 큐콕 backend에서 `bash gradlew bootJar`를 실행합니다. 각 터미널에서 `QKOK_BOOT_JAR`에 생성된 platform.jar의 절대 경로를 지정합니다. 서비스에는 DB_URL, DB_USERNAME, DB_PASSWORD, REDIS_HOST, REDIS_PORT, REDIS_PASSWORD를 주입합니다. DB_URL 예시는 `jdbc:postgresql://127.0.0.1:5432/qkok_demo`입니다. 서비스 계정과 데이터 준비용 qkok_seed 계정을 분리합니다.
- 최초에는 API 한 곳에서만 `FLYWAY_ENABLED=true`로 큐콕 마이그레이션을 적용합니다. 예를 들어 `SERVER_PORT=58441 SPRING_PROFILES_ACTIVE=api FLYWAY_ENABLED=true java -jar "$QKOK_BOOT_JAR"`로 기동하고 완료 후 종료합니다. 시연 서버 전체를 시작하기 전에 [초기 DB 설정](../../README.md#격리된-시연-db에-사용자-준비하기)의 bootstrap.sql과 [회차 설정](../../README.md#회차별-행사와-경품을-바로-준비하기)의 takes.sql을 적용합니다.

## 2. HTTPS와 로그인

클라이언트에서 신뢰하는 localhost용 TLS 인증서를 사용하세요. 예를 들어 mkcert를 설치한 환경에서 Git 밖의 전용 디렉터리에 `mkcert -cert-file localhost.crt -key-file localhost.key localhost`로 생성합니다. CA는 해당 시연 PC에서만 신뢰하도록 관리합니다. 인증서 검증을 해제하지 마세요.

- 서버 터미널에 QKOK_LOCAL_CERT와 QKOK_LOCAL_KEY로 인증서·TLS 키의 절대 경로를 지정하고 제너레이터 루트에서 `caddy run --config tools/local/Caddyfile`을 실행합니다. [Caddyfile](Caddyfile)은 로컬 HTTPS 58443에서 API 58441, Chat 58442와 프런트엔드 5173으로 전달합니다. Python에서 사설 CA가 필요하면 클라이언트 시작 전 SSL_CERT_FILE을 CA 공개 인증서 경로로 설정합니다.
- 서버에서만 [로그인 발급 안내](../issuer/README.md)에 따라 `bash tools/issuer/run.sh init https://localhost:58443`을 한 번 실행합니다. API에 시연 호스트용 Google OAuth 설정을 주입합니다. 등록할 콜백은 `https://localhost:58443/login/oauth2/code/google`입니다. JWT 개인키는 API와 서버 발급 도구만 사용합니다.

## 3. 큐콕 역할 시작

아래 각 명령은 별도 터미널에서 실행합니다. 설정 파일 경로는 예시이며 Chat에는 공개키와 검증 설정만 읽을 수 있게 합니다. API와 Chat의 JWT 폐기 확인에는 Redis 연결이 필요합니다. 다른 프로세스에 API 전용 서명 설정을 상속하지 마세요.

```bash
# API
SPRING_PROFILES_ACTIVE=api SERVER_PORT=58441 \
  SPRING_CONFIG_ADDITIONAL_LOCATION="file:$HOME/.qkok-demo-issuer/verify.properties,file:$HOME/.qkok-demo-issuer/api-sign.properties" \
  java -jar "$QKOK_BOOT_JAR"

# Chat
SPRING_PROFILES_ACTIVE=chat SERVER_PORT=58442 \
  SPRING_CONFIG_ADDITIONAL_LOCATION="file:$HOME/.qkok-demo-issuer/verify.properties" \
  QKOK_CHAT_ALLOWEDORIGINS=https://localhost:58443 java -jar "$QKOK_BOOT_JAR"

# 저장 Worker
SPRING_PROFILES_ACTIVE=persister SERVER_PORT=58444 java -jar "$QKOK_BOOT_JAR"

# 분류 Worker
SPRING_PROFILES_ACTIVE=classifier SERVER_PORT=58445 java -jar "$QKOK_BOOT_JAR"
```

실제 AI 검증 때는 **분류 Worker에만** 기존 GMS 설정을 적용합니다. 큐콕의 QuestionModelScheduler는 `classifier`에서 `local` 프로필이 없고 GMS가 활성화된 경우에만 작동합니다. PC에서 실행해도 이 조건은 같습니다. 모델을 끄면 질문 후보나 임베딩 대기 단계에 머물 수 있습니다. 제너레이터는 모델 키를 읽거나 GMS를 직접 호출하지 않습니다.

## 4. 한 회차 실행

1. 제너레이터 루트에서 [Python 패키지 설치](../../README.md#시작하기)를 완료합니다. 큐콕 프런트엔드를 실행하고 호스트로 로그인합니다. demo.example.yaml을 demo.local.yaml로 복사해 호스트 번호와 인원(예시 12명)을 입력합니다. 개인정보나 인증값을 설정 파일에 적지 않습니다.
2. 서버에서 아래 명령을 실행한 다음 호스트 화면에서 참여 코드를 확인하고 행사를 시작합니다. 재촬영은 다른 회차 이름을 사용합니다.

```bash
qkok-seed doctor
qkok-seed demo --take day-1 --apply
qkok-seed doctor --take day-1
bash tools/issuer/run.sh issue day-1 12
```

3. 전용 클라이언트 계정에 로그인 TSV만 안전하게 전달합니다. [클라이언트 설정](../../README.md#격리-시연-서버에-실제-입장하기)의 config.local.yaml에 base_url을 `https://localhost:58443`, join_code를 현재 행사 코드, participant_count를 12로 맞춥니다. 클라이언트에 서버용 비밀값을 복사하지 마세요.
4. 아래 명령을 순서대로 실행합니다. 마지막 질문 대조는 실제 모델 처리가 끝난 뒤 같은 회차에서 실행하세요. 서버 상태를 확인하지 않고 같은 시간표를 다시 보내지 마세요.

```bash
qkok-traffic preview -c config.local.yaml
qkok-session -c config.local.yaml
qkok-traffic live -c config.local.yaml
qkok-session -c config.local.yaml --questions
```

## 확인한 범위

격리된 로컬 큐콕 API·Chat·Persister·Classifier와 PostgreSQL·Redis를 사용했습니다. 테스트 행사의 호스트와 LIVE 상태는 로컬 테스트 데이터로 준비했습니다. 참여자 12명의 인증·입장·구독은 서비스 경로로 수행했습니다. 60초 동안 일반 채팅 45건과 질문 15건을 접수하고 구독자별 720건을 수신했습니다. PostgreSQL 저장은 60건이었고, 중복·미수신·역순은 없었습니다. 외부 호스트 로그인과 실제 모델 호출은 이 시험에서 검증하지 않았습니다. 미편입 질문은 성공으로 집계하지 않았습니다. 이 수치는 최대 동시 접속자나 AI 품질의 측정값이 아닙니다.
