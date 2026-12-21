# 격리 시연 서버에서 로그인 준비하기

**시연 서버 관리자 전용**입니다. Linux, JDK 21, 전용 OS 계정과 Git 밖에 있는 전용 홈을 사용하세요. 홈과 상위 경로는 신뢰하는 계정만 쓸 수 있어야 합니다. 경로에는 영문·숫자·점·밑줄·하이픈을 씁니다. 운영 계정·인스턴스·키, 원격 포트 포워딩을 사용하지 마세요. 실제 배포 설정은 자동으로 변경하지 않습니다.

**[qkok-demo 환경](../local/README.md)에서는 아래의 단독 실행 예시 대신 모드별 홈을 지정합니다.** 로컬은 `DEMO="$HOME/.qkok-demo/show"` 또는 `DEMO="$HOME/.qkok-demo/load"`, LAN은 [LAN 전용 발급 경로](../../README.md#두-컴퓨터에서-lan-부하-시험하기)를 사용합니다. 모든 init·issue 명령 앞에 `JDK_JAVA_OPTIONS="-Duser.home=$DEMO"`를 붙입니다. 이 경우 서버 파일 위치는 `$DEMO/.qkok-demo-issuer/`와 `$DEMO/.qkok-demo-cookies.tsv`입니다.

## 1. 최초 한 번

1. [격리 DB와 촬영 회차](../../README.md#격리된-시연-db에-사용자-준비하기)를 준비합니다. 관리자가 지정한 로컬 qkok_demo DB의 qkok_seed 비밀번호를 QKOK_DEMO_PGPASSWORD로, 포트를 QKOK_DEMO_PGPORT로 주입합니다. 셸 기록·디버그 로그에 값을 남기지 마세요.
2. 배포와 같은 [큐콕 cff5cb4](https://github.com/ssafy16-team12/qkok/tree/cff5cb4/backend)의 신뢰하는 빌드만 사용하세요. backend에서 `bash gradlew bootJar`로 만든 파일입니다. 다른 버전으로 바뀌면 아래 테스트부터 다시 수행합니다. 이 도구는 JAR의 클래스와 라이브러리를 임시 디렉터리에서 직접 사용합니다.
3. 제너레이터 루트에서 주소를 **실제 격리 환경의 HTTPS 출처**로 바꿉니다. 소문자 DNS 이름과 선택적 포트만 사용합니다. localhost는 로컬 시험에만 사용하세요.

```bash
export QKOK_BOOT_JAR=/srv/qkok/backend/build/libs/platform.jar
bash tools/issuer/run.sh init https://demo.example.invalid
```

홈의 `.qkok-demo-issuer`(700)에 새 RSA 키 쌍과 설정 파일(600)이 생깁니다. 기존 디렉터리는 덮어쓰지 않습니다. 중간 실패 시 전용 계정에서 생성 경위를 확인하고 불완전한 디렉터리를 격리한 후 다시 시작하세요. DB 표식이 바뀌면 새 설정이 필요합니다.

## 2. 격리된 큐콕 서버에 적용

- API 프로세스에만 다음 설정을 추가합니다. 예시는 발급기와 API가 같은 시연 서버의 같은 전용 계정으로 실행되는 경우입니다. 기존 추가 설정이 있으면 목록에 병합하세요. 서버의 기존 환경 변수나 실행 인자가 설정을 덮어쓰지 않는지 확인합니다.

```bash
export SPRING_CONFIG_ADDITIONAL_LOCATION="file:$HOME/.qkok-demo-issuer/verify.properties,file:$HOME/.qkok-demo-issuer/api-sign.properties"
```

- `api` 프로필과 동일 시연 DB를 사용합니다. 이 버전은 Google 로그인 구성이 활성화되어야 본인 확인·CSRF·내 질문 API가 등록됩니다. 생성한 API 설정은 이를 켜고 콜백 경로를 지정합니다. 호스트 로그인에 필요한 **시연용 OAuth 앱**의 QKOK_AUTH_GOOGLE_CLIENTID와 QKOK_AUTH_GOOGLE_CLIENTSECRET은 서버의 비밀 관리 기능으로 따로 주입하고 해당 출처의 `/login/oauth2/code/google`를 등록하세요. 가상 사용자별 Google 계정은 필요 없습니다.
- Chat 서버에는 **verify.properties와 public.json만** 배포합니다. 공개키 파일의 절대 경로를 해당 서버에 맞춰 설정합니다. private.pem, api-sign.properties, DB 비밀번호는 전달하지 마세요. 서비스의 Redis 폐기 검사·Origin·TLS 정책은 유지합니다.
- 서버를 재시작하고 호스트 로그인과 행사 준비를 확인하세요. 이 도구는 Google 앱, TLS 인증서, Redis, GMS 설정을 생성하지 않습니다.

## 3. 촬영 직전

회차별 점검은 [#37](https://github.com/ssafy16-team12/qkok-traffic-generator/pull/37)부터 지원합니다. 저장소 루트에서 `python -m pip install -e .`로 같은 버전의 CLI를 설치하고, 아래 두 명령에서 day-1을 준비한 회차 이름으로 바꾸세요. 점검에 실패하면 발급을 중단하세요.

```bash
qkok-seed doctor --take day-1
bash tools/issuer/run.sh issue day-1 12
```

SCHEDULED 또는 LIVE인 회차에서 순번 1부터 지정 인원(1~10,000명)까지 등록된 합성 참여자만 사용합니다. 두 회차를 동시에 실행하면 같은 순번이 겹치므로 한 회차씩 진행하세요. 로그인 쿠키 수명은 각 발급 시점부터 15분입니다. 입장·촬영 시간을 합해 수명을 넘기지 않도록 하세요. 서비스 자체 JWT는 사용자 인증용입니다. 출력 첫 행의 출처·행사 번호는 클라이언트가 대조하는 정보이며 JWT의 접근 범위를 제한하지 않습니다.

- `~/.qkok-demo-cookies.tsv`(600)만 암호화된 경로로 시연 클라이언트의 전용 계정에 전달합니다. 키 디렉터리는 복사하지 않습니다. 클라이언트는 서버와 별도 계정을 사용하세요. 로그인 파일은 열거나 Git·로그·메신저에 남기지 마세요.
- 촬영이나 전달을 마친 뒤 각 장비에서 해당 파일을 안전하게 삭제합니다. 덮어쓰기는 거부합니다. 파일을 삭제해도 이미 전달된 쿠키는 만료 전까지 유효합니다. 노출 시 시연 서버를 중지하고 키를 교체해 이전 공개키 신뢰를 제거합니다.
- 격리 DB에서만 `bash tools/issuer/smoke.sh day-1`로 검사합니다. 합성 참여자 2명과 기존 회차가 필요합니다. 임시 키로 발급·재검증, 중복 생성 거부, 없는 회차 거부와 파일 권한을 확인합니다. 중간에 의도한 거부 메시지가 출력되고 마지막에 통과 여부를 표시합니다.
