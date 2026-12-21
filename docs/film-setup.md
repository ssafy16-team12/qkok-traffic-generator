# 혼합 촬영 환경과 팀 전달 사항

[서버 설치부터 회차 발급까지](../tools/local/README.md) · [큐콕 환경 설정](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/backend/src/main/resources/application.yml) · [기능 명세](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/docs/requirements/SPEC.md)

**촬영용 PC 한 대**에서 실제 호스트 1명과 실제 참여자 2~3명은 각자 다른 브라우저 프로필과 Google 계정을 사용합니다. 같은 프로필의 다른 탭에는 쿠키와 Push 구독이 공유됩니다. 가상 참여자는 서버 발급 파일을 이용하며 Push 구독을 만들지 않습니다. 실제 사람의 질문이나 당첨을 촬영할 때는 닉네임·알림·쿠폰 공개 범위를 미리 합의하세요.

| 실행 | 환경 | 확인 범위 |
| --- | --- | --- |
| 기능 점검 | 새 행사, 가상 12명 | 인증·입장·구독·발화·수신, 호스트 조작과 대기 |
| 혼합 촬영 | 촬영 DB와 Redis, 실제 GMS·Web Push, 가상 50~100명부터 | 실제 화면과 녹화를 켠 상태로 질문·경품·기기 알림 확인 |
| 규모 촬영 | 위 확인 후 500명부터, 장비 여유에 따라 조절 | 가상 시청자와 실제 사용자 동시 참여, 실측 지연 확인 |
| 성능 시험 | 별도 DB와 Redis, GMS 비활성, Push Worker 중지, 외부 발화 없는 방 | `qkok-load`의 엄격한 대조. 1,000명 이상은 해당 장비에서 재검증 |

[기존 500명 버스트 3회 통과](load/README.md)는 실제 브라우저·녹화·모델을 제외한 결과입니다. 혼합 촬영의 안정성을 보장하지 않습니다.

## 역할별 설정

모든 비밀값은 **서버의 해당 프로세스에만** 주입합니다. 공용 환경 파일을 클라이언트나 Vite에 전달하지 마세요. 특히 `VITE_*`에 인증값을 넣거나 녹화 중 셸 환경·개발자 도구·서명 URL을 노출하지 않습니다.

[qkok-demo show](../tools/local/README.md)는 아래 역할별 설정을 자동으로 분배합니다. 관리 콘솔 포트는 58446입니다. 수동 환경에 사용한 설정이나 계정을 겹쳐 적용하지 않습니다.

### MinIO와 쿠폰

1. 로컬 MinIO 콘솔(`http://127.0.0.1:58446`) 또는 관리 도구로 `qkok-demo-coupons` 비공개 버킷을 준비합니다. 공개 정책이나 버킷 자체 정책은 두지 않고 전용 사용자 정책으로 권한을 부여합니다. 관리자는 초기 설정에만 사용합니다.
2. API에 로컬 버킷용 `S3_ACCESS_KEY`, `S3_SECRET_KEY`를 함께 지정하고 아래 값을 적용합니다. 키가 없으면 SDK가 기본 인증 체인을 사용하므로 로컬 키와 엔드포인트가 맞는지 먼저 확인합니다. `AWS_REGION`은 MinIO 서명을 위한 SDK 설정입니다. 보관 기한 정리까지 검사할 때만 persister에 같은 설정과 삭제 권한을 갖춘 별도 MinIO 계정을 사용합니다.

```bash
export COUPON_STORAGE_ENABLED=true S3_CREATE_BUCKET=false
export S3_BUCKET=qkok-demo-coupons AWS_REGION=us-east-1
export S3_ENDPOINT=http://127.0.0.1:9000
```

3. `qkok-seed prizes`를 실행하는 서버 준비 계정은 `QKOK_DEMO_MINIO_PORT=9000`, `QKOK_DEMO_MINIO_ACCESS`, `QKOK_DEMO_MINIO_SECRET`을 사용합니다. 전용 계정에는 해당 버킷의 ListBucket·GetBucketPolicy와 객체의 GetObject·PutObject 권한이 필요합니다. [준비 절차](../README.md#회차별-행사와-경품을-바로-준비하기)에 따라 LIVE 전환 후 최초 한 번 등록합니다. seed로 만든 쿠폰 이미지는 실제 교환할 수 없는 테스트용입니다. 실제 당첨·배정은 서버가 처리합니다.
4. 당첨자는 본인 계정의 내 당첨 화면에서 쿠폰을 열어 **이미지 표시까지** 확인하세요. API의 서명 URL 기본 수명은 60초입니다. 발급된 URL의 호스트·포트·프로토콜은 수정하지 말고 만료 시 다시 엽니다. 쿠폰 배정만으로 이미지 수신을 판정하지 않습니다.

### GMS와 질문

- 촬영은 `SPRING_PROFILES_ACTIVE=classifier`, `GMS_ENABLED=true`와 서버 전용 `GMS_KEY`를 **Classifier에만** 지정합니다. `local` 프로필을 함께 활성화하면 [실제 모델 스케줄러](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/backend/src/main/java/com/team12/platform/question/classifier/QuestionModelScheduler.java)가 실행되지 않습니다. `qkok.classifier.ai.scheduling-enabled`도 꺼져 있지 않아야 합니다. 대규모 성능 시험에서는 별도 환경의 Classifier에 `GMS_ENABLED=false`를 명시하고 키를 주입하지 않습니다.
- 프런트엔드가 없어도 인증된 참여자가 실제로 보낸 질문과 `GET /api/me/questions?eventId=…`를 대조할 수 있습니다. 그룹 미관측만으로 처리 대기·분류 실패·거절을 판정할 수 없습니다. 모델 사용 여부는 서버에서 별도 확인합니다. 호출 대상이 될 수 있으므로 테스트 문장에 개인정보를 넣지 마세요.
- SPEC의 평시 p95 5초·대규모 p95 10초는 Redis 접수부터 최초 그룹 배정 커밋까지의 목표입니다. 클라이언트는 조회·전송·폴링 지연을 포함합니다. DB의 행 시각이나 클라이언트 첫 관측값을 커밋 시각으로 간주하지 않습니다.

### Web Push와 실사용자

1. 시연 전용 VAPID 키 쌍과 연락처를 준비합니다. API와 push에 같은 `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`를 설정합니다. [현재 API](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/backend/src/main/java/com/team12/platform/notify/api/PushController.java)는 공개키 조회 시에도 두 키의 설정 여부를 검사합니다. 공개키는 P-256 비압축 65바이트, 개인키는 32바이트의 base64url 형식입니다. 브라우저에는 공개키만 전달합니다.
2. 실제 참여자 프로필마다 서비스 워커 등록·알림 허용·실제 브라우저 구독을 완료합니다. `GET /api/push/vapid-public-key` 응답을 사용하고, 로그인된 사용자가 `GET /api/csrf`의 헤더와 함께 `POST /api/push/subscriptions`로 구독을 등록했을 때 HTTP 204를 확인합니다. 구독 endpoint·키는 화면과 보고서에 남기지 않습니다.
3. 답변 시작 전에 해당 참여자의 **내 질문에서 대상 묶음 편입을 확인**합니다. 호스트가 답변을 시작한 후 늦게 편입된 사람의 추가 알림은 현재 MVP 범위에 없습니다. 경품 장면에서는 실사용자가 먼저 응모할 시간을 주되 실제 서버 판정을 따릅니다.
4. 답변 시작·당첨·쿠폰 지급별로 앱 내 기록(`GET /api/me/notifications`), 서버 발송 결과, 실제 기기의 배너 표시를 각각 기록합니다. [Push Worker](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/backend/src/main/java/com/team12/platform/notify/push/PushWorker.java)의 SENT는 하나 이상의 Push 서비스가 수락한 상태입니다. 실제 브라우저 표시 여부는 기기에서 확인해야 합니다. 구독이 없으면 SKIPPED가 될 수 있습니다.

## 시드 행사의 참여 코드

`qkok-seed demo`는 행사 ID를 출력합니다. [현재 행사 API](https://github.com/ssafy16-team12/qkok/blob/cf5a7c3/backend/src/main/java/com/team12/platform/room/api/RoomController.java)에서 `joinCode`는 생성 응답에 있고, 기존 행사 조회 응답에는 없습니다. [호스트 화면](https://github.com/ssafy16-team12/qkok/blob/0d1e89a/frontend/src/host/joinCodes.js)은 생성한 브라우저에 코드를 보관합니다. 시드로 만든 행사는 이 코드가 없으므로 **녹화·로그 수집이 꺼진 서버 관리 단말**에서만 아래 읽기 전용 조회를 사용합니다. 접속은 격리 DB의 `qkok_seed` 계정으로 합니다. 이번 회차 코드만 비공개로 전달하고 설정 파일과 함께 Git에서 제외합니다.

```sql
BEGIN READ ONLY;
SELECT r.id, r.join_code, r.status
FROM qkok_rehearsal.takes t JOIN public.chat_rooms r ON r.id = t.room_id
WHERE t.name = 'day-1';
COMMIT;
```

경품 ID는 등록 후 호스트가 `GET /api/events/{id}/giveaways`의 카드에서 확인합니다. 제목이 같아도 다른 행사의 경품 번호를 재사용하지 마세요.

## Windows와 WSL2

- Windows 기본 터미널은 오프라인 리허설에 사용할 수 있습니다. 실제 실행에서는 POSIX 파일 소유권·권한, Bash 발급기, Linux `/proc` 관측이 필요합니다. WSL2에서는 한 배포판 안에 서버·제너레이터를 함께 두고 홈과 로그인 파일은 Linux 파일시스템에 둡니다. `/mnt/c` 경로에서 권한 검사만 우회하지 마세요.
- Windows 브라우저를 사용하면 WSL의 localhost 연결과 Windows의 CA 신뢰를 별도로 확인합니다. 공개 CA 인증서만 신뢰 저장소에 가져옵니다. 브라우저에서 `https://localhost:58443`과 `http://127.0.0.1:9000/minio/health/live`가 모두 열리는지 점검합니다. 첫 주소로만 로그인하고 채팅합니다.
- 다른 PC·휴대폰의 localhost는 그 기기 자신입니다. 현재 Caddy와 MinIO 구성으로 휴대폰 직접 접속은 지원하지 않습니다. 이번 촬영은 같은 PC의 실제 브라우저 알림을 기준으로 하세요. 별도 기기 시연에는 별도 승인된 접근 주소와 인증서, OAuth 콜백, 채팅 Origin, 쿠폰 서명 주소 검토가 필요합니다. iOS는 16.4 이상에서 홈 화면 웹 앱이 필요합니다.

## 담당자 전달 사항

| 담당 | 확인하거나 구현할 항목 |
| --- | --- |
| 프런트엔드 | [0d1e89a 화면](https://github.com/ssafy16-team12/qkok/blob/0d1e89a/frontend/src/router.js)에는 로그인과 호스트 경로가 있습니다. 시드 행사 ID로 `/host/events/{id}`를 확인하세요. 참여자 채팅방·내 질문·당첨·쿠폰·알림 UI와 서비스 워커는 촬영 전에 다시 점검합니다. |
| 백엔드 | 호스트가 시드 행사의 참여 코드를 재조회할 방법, 참여자에게 공개하지 않는 당첨 순번·재고의 제한된 서버 측 대조, 모델 처리 단계·최초 배정 커밋의 관측 가능 여부를 확인하세요. 실제 참여자 API에 민감한 값을 추가할 필요는 없습니다. |
| 촬영 운영 | Google 콜백·시연 계정, VAPID·GMS 사용 권한, 로컬 CA 신뢰, OS 알림 방해 금지 해제와 녹화 도구의 배너 캡처 여부를 실기기에서 점검하세요. |

## 증상별 점검

| 증상 | 먼저 확인할 항목 |
| --- | --- |
| Google 로그인 후 401 또는 CSRF 403 | HTTPS 출처·콜백·만료·구성 파일의 JWT 발급자와 공개키를 대조합니다. 환경 전환 후 이전 쿠키를 재사용하지 않습니다. |
| REST는 되지만 소켓이 거부됨 | `wss://localhost:58443/ws`, Chat의 정확한 Origin, Redis 연결과 공개키 경로를 확인합니다. |
| 채팅은 보이지만 추첨이 멈춤 | persister가 같은 DB·Redis에서 저장 커서를 마감 순번까지 처리했는지 확인합니다. 랜덤의 CLOSED는 마감 상태이며 DRAWN까지 기다립니다. |
| 쿠폰은 배정됐지만 이미지가 안 보임 | 버킷명·리전·계정 권한·서명 URL 만료와 브라우저의 로컬 MinIO 접근, 보안 정책을 확인합니다. 버킷을 공개하거나 인증서 검증을 끄지 않습니다. |
| 알림 기록만 보임 | API와 push의 VAPID 쌍, 해당 프로필의 실제 구독과 권한, 허용된 Push 서비스로의 통신, 서비스 워커 표시 처리를 확인합니다. |
