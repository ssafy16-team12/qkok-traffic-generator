# 큐콕 트래픽 제너레이터

콕콕콕 팀의 [큐콕](https://github.com/ssafy16-team12/qkok) 발표 영상용 트래픽 제너레이터입니다. Python 3.12와 터미널에서 실행합니다.

**처음 실행할 때는 [제너레이터에서 서버 설치부터 종료까지](tools/local/README.md)를 따라가세요.** 큐콕은 서비스 코드와 공통 Compose를 제공하고, 이 저장소가 시연 전용 실행기·촬영 대본·부하 시험을 관리합니다.

[동시 촬영 큐시트 PDF](docs/film-cues.pdf) · [호스트·참여자 녹화와 실측 합성](docs/film-edit.md)

**[촬영 대본 〈제 질문, 보셨나요?〉](docs/film-storyboard.md)** · [평시 1만 명과 선착순 2,500명 실행](#go로-대규모-촬영하기) · [로컬 실측](docs/film-large-results.md)

**실제 사용자와 함께 촬영할 때는 [촬영 당일 체크리스트](docs/filming.md)를 따라 `qkok-film`을 사용하세요.** [서버·브라우저 준비](docs/film-setup.md) · [혼합 실측 결과](docs/film-results.md)

| 목적 | 명령 | 기준 |
| --- | --- | --- |
| 서버 관리 | `qkok-demo show` 또는 `qkok-demo load` 뒤에 동작 지정 | 외부 큐콕 경로와 JAR, 모드별 인프라·Java 역할 제어 |
| 혼합 촬영 | `qkok-film` | 로컬 실접속, 장면별 조작, 외부 계정 구분, 실제 API 관측 |
| 단일 채팅 시간표 | `qkok-traffic live` | 실제 입장과 채팅, 고정 시간표 |
| 두 컴퓨터 부하 시험 | [LAN 설치부터 종료까지](#두-컴퓨터에서-lan-부하-시험하기) | A에 큐콕 서버, B에 Python 또는 Go 생성기 |
| 엄격한 성능 시험 | `qkok-load` 또는 [`qkok-load --engine go`](docs/load/go.md) | GMS를 끈 별도 환경, 다른 사용자 없는 방 |
| 오프라인 연습 | `qkok-show` | 계획과 진행자 대기, 전송 없음 |

`preview`, `rehearse`, `ramp`, `qkok-show`는 계속 오프라인입니다. [처음 설치하기](#시작하기) · [AWS 없이 로컬 서버 연결하기](tools/local/README.md) · [로그인 일괄 발급](tools/issuer/README.md)

## 시연 서버 관리

Linux 또는 WSL2에서 `python -m pip install -e .`으로 설치합니다. 큐콕 경로 `QKOK`과 JAR 경로 `QKOK_BOOT_JAR`를 각각 절대 경로로 지정합니다. 서비스 저장소에는 별도 시연 도구가 필요 없습니다.

| 순서 | 기능 촬영 | 부하 시험 |
| --- | --- | --- |
| 새 환경에서 한 번 | `qkok-demo show init` | `qkok-demo load init` |
| 인프라와 Flyway | `qkok-demo show up` | `qkok-demo load up` |
| 최초 준비 | `qkok-demo show storage`, 시드 권한·발급기·외부 설정 | 시드 권한·부하용 발급기 |
| 로컬 기동 | `qkok-demo show check` 후 `qkok-demo show run` | `qkok-demo load check` 후 `qkok-demo load run` |
| 종료 | Ctrl+C 후 `qkok-demo show down` | Ctrl+C 후 `qkok-demo load down` |

**기존 환경은 [보존 항목과 최초 준비 여부](tools/local/README.md#1-기존-환경-확인과-설치)를 먼저 확인합니다.** 프로젝트·볼륨·JWT와 설정은 모드별로 유지됩니다. 모드 전환 전에는 기존 프록시·백엔드·인프라를 차례로 내립니다. [두 PC LAN](#두-컴퓨터에서-lan-부하-시험하기)은 load의 인프라까지만 공유하고 `tools/lan-role.sh`와 전용 Nginx를 사용합니다.

## Go로 대규모 촬영하기

[3분 30초 촬영 대본과 90초 축약안](docs/film-storyboard.md) · [회차별 로컬 결과와 한계](docs/film-large-results.md) · [장면 조작표](docs/filming.md)

`qkok-film`은 촬영 진행과 실제 채팅을 담당합니다. 영상은 전용 Linux X11에서 `qkok-record`로 먼저 녹화하고 `qkok-film --take`로 같은 회차에 수치를 남긴 뒤 `qkok-edit`로 합성합니다. 기본은 Python이며 `--engine go`를 붙이면 Python이 장면과 호스트 대기, 질문·경품 조회, 보고서를 맡고 Go가 입장·구독·발화·수신 대조를 담당합니다. 같은 실행의 장면 사이에는 연결을 유지합니다. 인원 변경은 실행을 끝낸 뒤 새로 입장하는 방식입니다. **로컬 `https://localhost:58443` 한 방 전용**입니다.

| 촬영 컷 | 가상 접속 | 대본과 발화 | 확인할 장면 |
| --- | ---: | --- | --- |
| F · 기능 | 12 → 50~100 | 기본 `film.example.yaml` | 실제 질문 묶음, 답변, 랜덤 추첨, 기기 화면 |
| A · 평시 | 1,000 → 2,500 → 5,000 → 7,500 → 10,000 | `film.large.yaml`에 서로 다른 대사 100개, 60초 | 1만 명 중 100명이 한 번씩 보낸 방 전파 |
| B · 선착순 | 500 → 1,000 → 2,500 | 같은 대본에서 인원의 절반이 3초간 발화 | 2,500명 중 최대 1,250건과 실제 마감·발표 |

A는 인원만 줄여도 100건입니다. 비중 1%를 유지하려면 `film.large.yaml`을 루트의 `film.local.yaml`로 복사하고 `chat.count`와 `chat.speakers`를 인원÷100으로 맞춘 뒤 `--script film.local.yaml`을 지정하세요. B는 250ms씩 12구간에 분산합니다. [SPEC 4장](https://github.com/ssafy16-team12/qkok/blob/0d1e89a/docs/requirements/SPEC.md)의 평시 비율과 선착순 참여 비율을 적용한 분리 촬영입니다. 1만 명 선착순이나 두 방 동시 목표를 검증한 결과로 사용하지 마세요.

### 1. 실행 환경 만들기

1. Linux/WSL2에서 [서버와 인증서 준비](tools/local/README.md)를 마칩니다. 실제 호스트가 조작하는 A·B와 기능 촬영 F는 `show`의 별도 회차로 진행합니다. [GMS·MinIO·Web Push 설정](docs/film-setup.md)을 적용하고 대규모 촬영 전에는 모델 사용량을 확인합니다. GMS 없이 발화 패턴만 시험할 때는 별도 `load`에서 `qkok-load`를 사용합니다. 운영 키와 AWS 배포는 필요 없습니다.
2. 1만 명 회차에서는 **서버도** 연결 한도를 확보해야 합니다. 이번 실측의 Chat 전용 실행 옵션은 `SERVER_TOMCAT_MAX_CONNECTIONS=13000`과 JVM `-Xmx3072m`였습니다. 시작 전 각 셸에서 `ulimit -Sn`, `ulimit -Hn`을 확인하세요. 프록시는 WS 하나에 양쪽 소켓을 씁니다. 단일 프록시라면 3만 개와 여유분 이상, 생성기·Chat은 각각 1만 개와 여유분 이상을 확보합니다. 예를 들어 하드 한도가 충분하다면 시작 전에 `ulimit -Sn 65536`을 적용합니다. 다중 워커는 워커별 한도와 분산을 확인합니다.
3. 클라이언트에 Python 3.12, Go 1.25 이상과 C 컴파일러를 설치하고 제너레이터 루트에서 실행합니다. 업데이트할 때마다 같은 버전으로 다시 빌드합니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
(cd loadgo && go mod verify && go test -race ./... && go build -o ../.venv/bin/qkok-go-worker .)
chmod 700 .venv/bin/qkok-go-worker
qkok-film --help
```

### 2. 회차별 행사와 로그인 준비

- 서버 준비 계정에서 [회차 생성 절차](tools/local/README.md#5-한-회차-준비)에 따라 `demo.local.yaml`의 `host_id`와 `participants`를 설정합니다. A는 `giveaways: []`, B는 선착순 정원 10·재고 10을 예시로 사용합니다. F에서만 랜덤까지 준비해도 됩니다. A와 B를 따로 만들면 누적 입장 수와 경품 대상자가 섞이지 않습니다.
- 예를 들어 A는 `qkok-seed demo --take film-a --dry-run` 후 `qkok-seed demo --take film-a --apply`를 실행합니다. 확인한 행사 ID의 호스트 대시보드에서 직접 시작합니다. B는 이름을 `film-b`로 바꾸고 LIVE 뒤에 `qkok-seed prizes --take film-b --dry-run`과 `qkok-seed prizes --take film-b --apply`를 실행합니다. [참여 코드·경품 ID 조회](docs/film-setup.md#시드-행사의-참여-코드)를 참고하세요. B의 경품은 아직 시작하지 않습니다.
- **지금 촬영할 회차 한 개만** 서버에서 `DEMO="$HOME/.qkok-demo/show"`를 지정한 뒤 `JDK_JAVA_OPTIONS="-Duser.home=$DEMO" bash tools/issuer/run.sh issue film-a 10000` 또는 `JDK_JAVA_OPTIONS="-Duser.home=$DEMO" bash tools/issuer/run.sh issue film-b 2500`으로 발급합니다. [전용 계정으로 전달](tools/issuer/README.md)한 `~/.qkok-demo-cookies.tsv`의 권한은 0600입니다. 다음 회차에는 기존 파일을 양쪽에서 안전하게 정리하고 새 파일을 발급합니다. 로그인 유효 시간은 발급부터 15분입니다.
- 클라이언트에서 처음 한 번 `cp config.example.yaml config.local.yaml`을 실행하고 아래 항목만 바꿉니다. 다른 키와 시나리오 상대 경로는 유지합니다. `QKOK_BASE_URL`이 설정값을 덮어쓰지 않도록 확인합니다.

```yaml
base_url: https://localhost:58443
join_code: DEMO2026  # 이번 회차 코드로 교체
participant_count: 10000  # B에서는 2500, 발급 파일 전체 인원과 일치
connections_per_second: 100  # Go 촬영 상한. 장비 여유와 로그인 잔여 시간에 맞춰 조절
```

`qkok-session`과 Python 촬영의 연결 설정은 최대 초당 10명입니다. 별도의 12명 발급본과 낮은 속도로 사전 점검한 뒤 대규모 회차로 전환합니다. Go 촬영 자체가 전원의 본인 확인·CSRF·입장·참여자 권한·LIVE·구독 승인을 검사합니다. 입장만 확인하려면 `--scene entry`만 지정하세요.

### 3. 녹화와 장면 진행

영상까지 남길 때는 [동시 녹화 및 편집 명령](docs/film-edit.md)을 사용합니다. 아래는 녹화 없이 트래픽과 보고서를 확인하는 명령입니다. 각 회차 준비가 끝날 때마다 **하나씩** 사용합니다. B의 41은 실제 선착순 경품 ID로 바꿉니다. 보고서 이름은 매번 새로 지정합니다.

```bash
# A · 전원 구독 후 n, 채팅 화면을 잡고 다시 n
qkok-film -c config.local.yaml --engine go --script film.large.yaml \
  --scene entry --scene chat --report film-a-01.json

# B · 구독 후 n, 선착순 안내에서 n, OPEN 대기 문구가 나오면 호스트가 시작
qkok-film -c config.local.yaml --engine go --script film.large.yaml \
  --scene entry --scene first --first-id 41 --scene announcement --report film-b-01.json
```

- 모든 키는 Enter로 확정합니다. `n`은 현재 대기만 해제하고 `p`·`r`은 정지·재개, `q`는 중단입니다. 서버 시계, 기존 연결 수신, 로그인 만료는 계속됩니다. 이미 보낸 채팅은 취소되지 않습니다. 버스트 중에는 정지하지 마세요.
- 두 촬영 대본 모두 제너레이터가 서버 OPEN을 확인하면 **가상 발화를 5초간 대기**합니다. 그동안 오른쪽 참여자가 먼저 채팅하고, 5초 뒤에도 OPEN이면 가상 발화를 3초간 진행합니다. 기존 로컬 대본을 사용할 때는 `first.delay_seconds`를 5로 맞춥니다. **채팅 시도와 경품 당첨은 별개입니다.** 첫 묶음에서 마감돼도 남은 채팅이 이어질 수 있습니다. 발표 조회는 4%인 100명이 5초 동안 현황판과 내 당첨을 각각 조회합니다. SPEC의 최대 읽기 부하는 이 컷의 측정 대상에 포함하지 않았습니다.
- `--scene announcement`를 빼면 발화에 집중할 수 있습니다. 이후 같은 행사에서 `--scene announcement --first-id 41`만 별도 보고서로 실행할 수 있습니다. 이미 닫힌 경품은 재사용하지 않습니다. 질문을 포함하려면 `--scene questions --scene clusters` 순으로 같은 실행에서 지정합니다. 1,000명 초과 시 단독 전체 질문 조회는 차단합니다.
- `status=finished`, `worker_status=done`(위 두 명령), `approved=target`, 장면별 `planned=sent`, `missed=0`, 접수와 구독자별 수신을 함께 확인합니다. `unconfirmed`, `missing`, `unmatched_sequences`, 중복·역순·거절이 없어야 합니다. `all_ms.p95`는 한 메시지가 모든 가상 구독자에게 도착한 지연의 95백분위입니다. Go의 `send_lag_ms`는 Python에서 발화 묶음을 요청하기까지의 지연입니다. 저장과 당첨은 서버에서 별도 대조합니다.
- `skipped_closed`, `timeout`, 관측 실패나 STOMP 오류가 있으면 보고서를 보존하고 인원·조회 비율을 낮춰 새 회차를 준비합니다. 늦은 구간은 몰아 보내지 않습니다. 3초는 발화 시간이며 수신 대기는 별도로 최대 약 15초입니다. 녹화 전에 동일 장비·브라우저 상태로 다시 확인하세요.

## 실제 채팅과 질문 확인

격리된 큐콕 서버와 호스트가 시작한 새 행사 하나를 사용합니다. 가상 참여자용 로그인 파일과 설정이 준비된 Linux·macOS 클라이언트에서 실행하세요. 아래 기본 예시는 12명·60초입니다.

```bash
qkok-traffic preview -c config.local.yaml
qkok-traffic live -c config.local.yaml
# 분류와 그룹 편입을 기다린 뒤 같은 설정과 로그인 파일로 대조
qkok-session -c config.local.yaml --questions
```

- `live`는 실제 입장 기록과 채팅을 생성합니다. 별도 `--join`은 필요 없습니다. 전체 인원의 구독 승인을 받은 다음에 시간이 시작됩니다. 준비 중·종료 행사에서는 전송하지 않습니다.
- 5초마다 입장·승인·발화·재시도·접수·거절·미확인을 표시합니다. 전송 시간 종료 후 3초간 마지막 응답을 기다립니다. 로그인 수명 15분 안에 준비와 실행을 마쳐야 합니다. 시간이 부족하면 새로 발급하거나 인원과 실행 시간을 줄이세요.
- 수신은 구독자별 합계입니다. 예를 들어 12명이 모두 승인된 뒤 채팅 60건이 접수되면 해당 채팅은 합계 720회 수신해야 합니다. 같은 방의 다른 사용자 발화도 수신 합계에 포함되며 미수신은 제너레이터가 접수 확인한 순번 기준입니다.
- `live` 종료 코드 0은 채팅 확인 성공, 1은 중단 또는 미발화·미확인·거절·미수신·중복·역순 발생, 2는 입력 오류입니다. Ctrl+C로 중단하면 세션을 정리합니다. 성공 여부와 무관하게 이미 접수된 발화와 입장 기록은 남습니다.
- 채팅 접수만으로 저장·AI 군집화를 판정하지 않습니다. 내 질문에서 아직 그룹을 확인할 수 없으면 `--questions`만 다시 실행하세요. 같은 방에서 채팅을 반복하면 이전 응답과 구별하기 어렵습니다. 실제 모델 실행 여부는 분류 서버에서 확인합니다.
- `live`는 개별 채팅 설정 한 개를 사용합니다. 경품과 수동 전환은 `qkok-film`, 로컬 단계별 시험은 `qkok-load`를 사용합니다.

## 격리 시연 서버에 실제 입장하기

설치 후 Linux·macOS에서 실행합니다. `qkok-session`은 실제 서버에 연결합니다. 대상과 허용 인원을 확인한 전용 행사에서만 사용하세요. 리허설 명령은 여전히 오프라인입니다.

1. 서버 담당자가 발급한 시연용 로그인 파일만 전용 클라이언트 계정의 `~/.qkok-demo-cookies.tsv`로 보호해 전달합니다. 소유자만 읽을 수 있게 권한을 600 또는 400으로 설정하고, 링크를 사용하지 마세요. 개인키와 DB 비밀번호는 클라이언트에 제공하지 않습니다.
2. `config.example.yaml`을 `config.local.yaml`로 복사합니다. 발급 때 지정한 HTTPS 주소, 호스트가 확인한 참여 코드와 발급 인원수를 입력합니다. QKOK_BASE_URL 환경 변수가 있으면 YAML보다 우선합니다. 행사 상태별 허용 작업은 아래 표를 참고하세요.
3. 아래 명령을 한 단계씩 실행합니다. 기본은 본인과 참여 코드의 행사 번호·상태를 확인합니다. `--join`은 실제 참여 기록을 만듭니다. `--questions`는 이미 입장한 사용자의 질문을 읽기만 합니다.

```bash
qkok-session -c config.local.yaml
qkok-session -c config.local.yaml --join
qkok-session -c config.local.yaml --ws-check
qkok-session -c config.local.yaml --questions
```

[큐콕 SPEC 8.2](https://github.com/ssafy16-team12/qkok/blob/cff5cb4/docs/requirements/SPEC.md#82-rest-엔드포인트-api-컨테이너)에 따라 다음과 같이 동작합니다.

| 작업 | 준비 SCHEDULED | 진행 LIVE | 종료 ENDED |
|---|---|---|---|
| 기본 조회 | 가능 | 가능 | 가능 |
| `--join` | 가능 | 가능 | 차단 |
| `--ws-check` | 차단 | 기존 참여자 | 차단 |
| `--questions` | 기존 참여자 | 기존 참여자 | 기존 참여자 |

- 종료 뒤에는 만료 전인 기존 로그인 파일로 내 질문을 확인할 수 있습니다. 시연용 발급기는 종료된 회차에 새 쿠키를 발급하지 않습니다. 입장하지 않은 사용자의 조회가 거부되면 중단합니다.
- `--ws-check`는 기존 입장 기록과 LIVE·PARTICIPANT 역할을 확인합니다. 사용자별 CSRF를 받아 같은 HTTPS 출처의 `/ws`에 WSS로 연결하고 STOMP 1.2 CONNECTED를 확인한 뒤 연결을 종료합니다. 입장 요청·구독·채팅 전송은 하지 않습니다. 연결 성공으로 구독 승인이나 AI 동작을 판단할 수 없습니다. 4401은 로그인 만료 또는 로그아웃입니다.
- 사용자별로 별도 세션을 열어 순차 처리합니다. 시작 간격은 connections_per_second를 따르며 실제 요청 시간만큼 더 느려질 수 있습니다. 15분 이내에 끝낼 수 있도록 소수부터 확인하세요. 도중 실패하면 이전 입장은 유지되며 자동 재시도하지 않습니다. 서버 기록을 확인하세요. 종료 후 로그인 파일은 안전하게 삭제하세요.
- 질문은 **새 행사에서 같은 계획·순번·원문으로 실제 발화한 뒤** 대조합니다. 내 질문 응답에 clientMsgId가 없어서 이전 회차 문장과 구별할 수 없습니다. 애매한 문구·미편입·누락은 미관측입니다. 빈 회차에서는 미관측이 정상입니다. 종료 코드 0은 해당 단계 확인, 1은 중단·미검증·불일치, 2는 입력 또는 발급 파일 오류입니다.

## 시작하기

저장소 루트에서 가상환경을 만들고 활성화합니다.

```bash
# macOS, Linux
python3.12 -m venv .venv
source .venv/bin/activate
```

```powershell
# Windows PowerShell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

이후 명령은 공통입니다.

```bash
python -m pip install -e .
qkok-traffic preview
qkok-traffic rehearse
```

- `preview`는 시간표 전체를 바로 출력합니다. `rehearse`는 연결 준비와 채팅 시각에 맞춰 한 줄씩 표시합니다. Ctrl+C로 멈춥니다.
- 예시는 12명이 초당 3명씩 입장을 준비하고, 준비가 끝난 뒤 60초 동안 일반 채팅 45건과 질문 15건을 계획합니다. 실제 전송은 0건입니다.
- 명령어를 찾지 못하면 활성화한 가상환경에서 `python -m qkok_traffic_generator preview`로 실행합니다.

## 터미널 대시보드

```bash
qkok-show rehearse --dashboard
qkok-traffic ramp --profile first-come --stage 1 --to-stage 3 --dashboard --report demo-run.jsonl
```

촬영 화면은 현재 장면·진행 시간·누적 일반 채팅과 질문 계획·최근 대사를 표시합니다. 단계별 부하 화면에서는 로컬 디코더 준비 인원, 처리한 프레임과 바이트 수, 예정 시각 대비 지연을 확인합니다. 서버가 접수하거나 AI가 처리한 수치는 표시하지 않습니다.

| 조작 | 동작 |
| --- | --- |
| P | 진행 중 일시정지, 다시 누르면 재개 |
| Enter | 호스트 확인 후 계속 |
| Q 또는 Ctrl+C | 종료. 부하 실행 중에는 지정한 파일에 중단 상태를 남깁니다. |

대기 시간은 진행 시간에서 빠집니다. 호스트 대기 없이 전체 장면을 연습하려면 `qkok-show rehearse --dashboard --auto`를 사용하세요. 가로 100칸 이상을 권장합니다. POSIX 터미널과 Windows Terminal에서 대화형 표시를 지원합니다. 파일로 출력하거나 지원하지 않는 환경에서는 일반 텍스트로 기록합니다. 단축키가 없는 환경에서는 Ctrl+C로 종료합니다.

## 3분 통합 촬영 리허설

```bash
qkok-show preview
qkok-show rehearse --stage 1
qkok-show rehearse --auto --stage 3
```

[진행표](presentation.yaml)는 **입장과 인사 → 프로젝트 Q&A → 답변 전환 → 선착순 → 반응 → 발표 직후 조회 → 랜덤 추첨 → 마무리** 순서입니다. 한 방의 1단계가 기본입니다. 준비 시간과 호스트 대기는 본편 180초에서 제외합니다.

- `preview`는 예정 시각과 대사를 즉시 출력합니다. `rehearse`는 시간에 맞춰 진행하고 호스트 확인 지점에서 멈춥니다. 실제 화면을 확인한 뒤 Enter로 계속합니다. q와 Enter로 중단하며 Ctrl+C는 언제든 사용할 수 있습니다. `--auto`는 대기 없이 시간만 맞추는 연습용입니다.
- 본편 67초에 답변을 시작하고 77초에 답변 완료 상태를 확인합니다. 98초에 선착순을 시작하고 125초에 결과 화면을 확인합니다. 호스트 동작을 자동으로 실행하거나 당첨자를 생성하지 않습니다.
- 장면 구성은 `-c`로 바꿉니다. 초 단위 `gates`가 같은 시각의 채팅보다 먼저 실행됩니다. 장면별 `source`는 설정 파일 기준 상대 경로, first-come 또는 announcement입니다. 짧은 대사는 `lines`에 순서대로 씁니다. 장면을 잇는 과정에서 질문 ID가 중복되거나 사용자별 간격이 1.3초 미만이면 중단합니다.
- 발표 질문과 재질문은 각각 `qkok-check -c presets/showcase.yaml`, `qkok-check -c presets/answer.yaml`로 별도 확인합니다. 이때 시각은 해당 장면 기준입니다. 초당 10건을 넘는 구간은 합계와 한 문장만 표시합니다.

## 규모를 낮추거나 높여서 리허설하기

[큐콕 SPEC 4장](https://github.com/ssafy16-team12/qkok/blob/cff5cb4/docs/requirements/SPEC.md#4-비기능-요구사항과-규모)의 목표를 7단계로 나눴습니다. 처음에는 1단계, 방 하나로 시작합니다. 자동으로 단계를 올리지 않습니다.

```bash
qkok-traffic stages --rooms 2
qkok-traffic preview --profile normal
qkok-traffic rehearse --profile first-come --stage 1
qkok-traffic preview --profile first-come --stage 7 --rooms 2
qkok-traffic preview --profile announcement --stage 6 --rooms 2
```

| 단계 | 방당 접속 | 평시 60초 | 선착순 3초 | 발표 직후 3초 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 100 | 1 | 50 | 50 |
| 2 | 500 | 5 | 250 | 250 |
| 3 | 1,000 | 10 | 500 | 500 |
| 4 | 2,500 | 25 | 1,250 | 1,250 |
| 5 | 5,000 | 50 | 2,500 | 2,500 |
| 6 | 7,500 | 75 | 3,750 | 3,750 |
| 7 | 10,000 | 100 | 5,000 | 5,000 |

- 표는 모두 방당 인원입니다. 두 방의 참여자 ID 범위는 분리합니다. `stages`는 선택한 방 수의 합계도 보여 줍니다.
- `normal`은 1%, `first-come`은 50%가 한 번씩 일반 채팅을 보낼 계획입니다. 별도 참여 키워드가 없습니다. `announcement`는 절반이 현황판·내 당첨을 확인한다는 가정입니다. 조회 인원만 세며 API 호출 횟수는 미정입니다.
- `preview`는 시간창, 인원, 중복·방 혼입과 초별 분포를 검사합니다. `rehearse`는 전체 연결 준비 시간을 기다리고 초별 계획을 표시합니다. 서버와 통신하지 않습니다. 7단계 두 방에서 준비에 약 200초가 걸리므로 빠른 확인은 `preview`를 사용하세요.
- 단계별 설정은 [scale.example.yaml](scale.example.yaml)을 복사해 `-c`로 지정합니다. `stages`는 1%와 50%가 정수가 되도록 방당 100명 단위로 지정합니다. `--rooms`와 `--stage`는 파일보다 우선합니다. 준비 속도는 두 방 합산입니다. 채팅 속도는 선택한 상황의 인원과 시간으로 계산합니다.
- 촬영이 어렵거나 실연동 중 지연·누락·거절이 생기면 Ctrl+C로 중단하고 같은 명령에서 `--stage 7`을 `--stage 6`처럼 낮추세요. 같은 시드와 환경에서 방별 접수·수신·저장과 지연을 다시 확인한 뒤 다음 단계로 넘어가세요. 두 방의 화면에 다른 방 채팅이 보이면 즉시 중단합니다.
- 실연동에서 선착순은 시작 후 서버 접수 순서와 중복 당첨 여부를 확인합니다. 랜덤 추첨은 마감까지 채팅한 고유 참여자를 확인합니다. 호스트를 빼고 정원·유효 재고·대상자 중 최솟값과 대조하며 재고 0일 때 시작 차단도 확인합니다. 로컬에서 당첨자를 생성하지 않습니다.

## 로컬 큐콕에 실제 단계별 부하 보내기

[Python·Go 비교 결과](docs/load/comparison.md) · [버스트 결과](docs/load/burst-comparison.md) · [로컬 재현](docs/load/reproduce.md) · [이전 Python 실험](docs/load/README.md)

실제 로컬 한 방에서 Go는 1만 명이 연결된 상태로 평시 100건을 접수하고 구독자별 100만 건을 수신했습니다. 3초 버스트는 별도로 시험했으며 2,500명에서 두 구현 모두 통과하지 못했습니다.

기본 실행기는 Python입니다. 대규모 실험은 [Go 선택 설치·비교 안내](docs/load/go.md)를 참고하세요. Linux에서 `python -m pip install -e .`로 명령을 갱신한 뒤 [같은 컴퓨터에 큐콕을 준비](tools/local/README.md)합니다. GMS를 끄고 격리된 LIVE 행사 한 곳을 비워 두세요. 실제 참여 기록과 채팅이 남습니다. 다른 방·외부 서버로 전달하는 프록시를 사용하지 마세요.

1. [서버 도구](tools/issuer/README.md)로 필요한 최대 인원만큼 시연 로그인을 발급하고 전용 계정의 홈에 둡니다. 개인키는 서버에만 둡니다. `config.local.yaml`에 발급 출처와 같은 `https://localhost:58443`, 실제 참여 코드, 파일 전체 인원(`participant_count`)을 넣습니다. TLS 인증서를 신뢰하도록 설정합니다. localhost는 127.0.0.1로 고정됩니다.
2. [규모 설정](scale.example.yaml)을 확인합니다. 한 방에서 단계마다 앞 N명의 쿠키로 본인 확인, 행사 입장, WebSocket 연결과 구독을 새로 합니다. 입장과 소켓 연결의 시작 속도는 각각 초당 최대 100명입니다. 인원 증가 시 15분 로그인 수명과 파일 디스크립터를 먼저 확인하세요.
3. 처음에는 1단계만 실행합니다. 다음 단계는 결과와 서버 여유를 확인한 후 새 보고서 경로로 실행하세요.

```bash
qkok-load -c config.local.yaml --profile normal --stage 1 --report normal-01.jsonl
qkok-load -c config.local.yaml --profile first-come --stage 1 --to-stage 2 --report burst-01.jsonl
```

- `--scale scale.example.yaml`에서 인원·연결 속도·시드·대사를 읽습니다. 일반 촬영용 발화율·질문 비율·시간 대신 아래 SPEC 부하를 사용합니다. 전원 구독 승인 후 `normal`은 60초 동안 1%가 균등 간격으로, `first-come`은 3초 동안 50%가 250ms 단위 12개 묶음으로 한 번씩 보냅니다. 지난 구간은 건너뛰고 재전송하지 않습니다. 선착순 행사 개시·당첨·조회·AI 처리는 검사하지 않습니다.
- 관측할 프로세스의 PID를 `--api-pid`, `--chat-pid`, `--persister-pid`, `--classifier-pid`, `--proxy-pid`로 추가하세요. 프록시 PID가 있으면 연결당 양쪽 소켓 2개를 사전 점검합니다. 생성기와 프록시 모두 128개 여유를 둡니다. 제한이 있는 cgroup v2에서는 비활성 파일 캐시를 뺀 사용량이 한도의 85%에 이르면 중단합니다. 한도가 없으면 메모리는 별도 감시하세요.
- STOMP 하트비트는 10초/10초로 협상합니다. 실부하는 CONNECTED 이후 수신 대기 한도를 협상 주기의 3배(큐콕 30초)로 둡니다. 일반 live는 2배입니다. 수신 대기를 늘리면 단절 감지도 늦어집니다. 같은 방에서 최근 검증한 배치 16개까지 본문 바이트가 같으면 해석 결과를 재사용하며, 구독 경계와 순번은 각 소켓에서 검사합니다.
- 발화 후 3초간 더 수신하고 연결을 정리합니다. 발화 미달, 거절·미확인, 수신 누락·중복·역순, 접수와 대조할 수 없는 순번, 세션 오류, 자원 제한 중 하나라도 생기면 다음 단계로 넘어가지 않습니다. 시간 초과는 보고서의 `timeout`과 당시 진행 단계(`phase`)를 함께 확인하세요. 실패 시 종료 코드 1, Ctrl+C는 130입니다.
- 새 JSONL 파일(권한 0600)에 단계마다 한 줄씩 기록합니다. `sent`는 발화 시도, `accepted`는 개인 접수, `received`는 대조한 고유 수신 합계입니다. `missing`은 접수 건수 × 승인 인원에서 수신 합계를 뺀 값입니다. DB 저장은 별도로 확인하세요.
- `entry_ms`는 개인 입장 시작부터 구독 승인, `ack_ms`·`first_ms`·`all_ms`는 발화 시도부터 개인 접수·첫 수신·전원 수신까지입니다. 관측된 표본 수와 p50·p95·p99·최댓값을 함께 보세요. `send_lag_ms`와 `loop_lag_ms`는 예정 시각 대비 발화 지연과 생성기 이벤트 루프 지연입니다. CPU는 단계 평균 코어 수, RSS는 표본 최댓값, 루프백 송신량은 같은 네트워크 공간 전체입니다. 장비를 공유하면 생성기 병목도 함께 측정됩니다.

## 두 컴퓨터에서 LAN 부하 시험하기

**A가 큐콕 서버, B가 가상 참여자 전원**입니다. 각 PC에서 생성기를 절반씩 실행하면 중복 로그인과 잘못된 수신 집계가 생깁니다. 이 절차에서는 B에서만 한 번 실행합니다. 기존 한 대 실행은 위의 `qkok-load` 명령 그대로이며 기본값은 `--mode local`입니다. LAN 옵션은 `qkok-load`의 Python·Go 엔진에만 적용됩니다. 촬영 명령과 오프라인 연습에는 영향이 없습니다.

| 구분 | A · 예시 192.168.50.10 | B · 예시 192.168.50.11 |
| --- | --- | --- |
| 준비 | Linux, Bash, Python 3.12, Docker Compose v2, JDK 21, OpenSSL 3, Nginx 1.26, curl | Linux, Bash, Python 3.12, OpenSSL, curl, Go 엔진은 Go 1.25 이상과 C 컴파일러 |
| 실행 | PostgreSQL·Redis, API·Chat·Persister·Classifier, Nginx, `qkok-lan monitor` | `qkok-load --mode lan` |
| 보관 | DB 비밀번호, JWT 서명 키, TLS 개인키는 A에만 유지 | 공개 인증서 한 장과 15분짜리 로그인 파일만 전달받음 |

**사전 점검** — 허가한 별도 유선 사설망에서 두 PC의 `ip -br -4 addr`, `ip route get 상대방IP`, 시계 동기화(`timedatectl`), 링크 속도와 `ulimit -Sn`을 확인합니다. 예시 IP는 실제 고정 사설 IPv4로 바꿉니다. A의 방화벽은 B에서 오는 TCP 58443만 시험용으로 열고, DB·Redis·Java 포트는 루프백에 둡니다. 공유기 포트 포워딩, 공용망, 운영 계정과 운영 키는 사용하지 마세요. 프록시의 IP 제한은 방화벽과 함께 사용합니다.

### 1. 양쪽 설치와 A의 격리 DB

각 PC에서 전용 일반 사용자로 제너레이터 루트에서 실행합니다. 홈은 Git 밖에 두고 A의 경로는 영문·숫자·점·밑줄·하이픈을 사용합니다. 새 터미널마다 변수와 가상환경을 다시 설정하세요.

```bash
umask 077
export TG="$PWD" SERVER_IP=192.168.50.10 CLIENT_IP=192.168.50.11
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
qkok-lan --help
qkok-load --help
```

A에서 [서버 준비](tools/local/README.md)에 필요한 공통 Compose와 JAR만 큐콕에서 참조합니다. Linux의 `flock`(util-linux)이 필요합니다. 같은 서버 OS 계정에서 진행합니다. 기존 `qkok-demo-load`를 재사용한다면 `init`과 최초 SQL은 건너뜁니다. **로컬과 LAN은 같은 load DB·Redis를 사용하므로 새 회차로 구분하고 동시에 실행하지 않습니다.** 로컬 Caddy와 Java 역할을 먼저 종료합니다. `show`가 켜져 있으면 `qkok-demo show down`까지 마칩니다.

```bash
export QKOK="$(cd ../qkok && pwd)"
export QKOK_LAN_ISSUER_HOME="$HOME/.qkok-demo/load/lan"
export DEMO="$QKOK_LAN_ISSUER_HOME"
export QKOK_BOOT_JAR="$QKOK/backend/build/libs/platform.jar"
export PG_CONTAINER=qkok-demo-load-postgres-1 TAKE=lan-01 N=100
export LAN_DIR="$HOME/qkok-lan-01"
(cd "$QKOK/backend" && bash gradlew bootJar)
qkok-demo load init   # 새 환경에서 한 번만
qkok-demo load up
```

**기존 LAN 발급기가 `~/.qkok-demo/load/.qkok-demo-issuer`에 있는 경우**에만 위 두 변수를 `export QKOK_LAN_ISSUER_HOME="$HOME/.qkok-demo/load" DEMO="$HOME/.qkok-demo/load"`로 변경하세요. 기존 LAN 실행기는 이 경로를 기본값으로 유지합니다. 로컬용 키가 있으면 그대로 두고 새 LAN 발급기는 `load/lan`에 만듭니다. 출처가 다르면 실행이 거부됩니다. 셸 추적과 녹화를 끄고 기존 키·인증·쿠키 파일을 덮어쓰지 않습니다.

아래에서 DB 최초 SQL은 **새 DB에서만**, 발급기 초기화와 합성 호스트 등록은 각각 해당 항목이 없을 때만 실행합니다. 기존 환경도 `read`와 `export`는 필요합니다.

```bash
docker exec -i "$PG_CONTAINER" psql -X -v ON_ERROR_STOP=1 -U platform -d qkok_demo < tools/bootstrap.sql
docker exec -i "$PG_CONTAINER" psql -X -v ON_ERROR_STOP=1 -U platform -d qkok_demo < tools/takes.sql
docker exec -it "$PG_CONTAINER" psql -X -U platform -d qkok_demo -c '\password qkok_seed'
read -rsp 'qkok_seed 비밀번호 ' QKOK_DEMO_PGPASSWORD; echo
export QKOK_DEMO_PGPASSWORD QKOK_DEMO_PGPORT=5432
qkok-seed doctor
mkdir -m 700 -p "$DEMO"
JDK_JAVA_OPTIONS="-Duser.home=$DEMO" bash tools/issuer/run.sh init https://qkok-load.test:58443
docker exec -i "$PG_CONTAINER" psql -X -U platform -d qkok_demo -c \
  "INSERT INTO users(provider,provider_subject,nickname) VALUES ('google','load-local-host','부하 시험') RETURNING id;"
```

### 2. A에서 시험 회차와 로그인 대상 준비

위에서 나온 호스트 ID로 `demo.local.yaml`을 작성합니다. 첫 실행은 100명입니다. 이후 더 높은 단계에는 새 회차 이름과 해당 단계 이상 인원을 사용하고 `N`, `participants`, B의 `participant_count`를 같게 맞춥니다. 재접속한 터미널에서는 앞의 `read`와 `export`로 시드 암호를 다시 입력합니다.

```yaml
title: LAN 채팅 검증
host_id: 1
participants: 100
giveaways: []
```

```bash
qkok-seed demo --take "$TAKE" --dry-run
qkok-seed demo --take "$TAKE" --apply
qkok-seed doctor --take "$TAKE"
docker exec -i "$PG_CONTAINER" psql -X -v ON_ERROR_STOP=1 -v take="$TAKE" -U platform -d qkok_demo <<'SQL'
UPDATE chat_rooms r SET status='LIVE', started_at=clock_timestamp()
FROM qkok_rehearsal.takes t JOIN users u ON u.provider_subject='load-local-host'
WHERE r.id=t.room_id AND t.name=:'take' AND r.host_id=u.id AND r.status='SCHEDULED';
SELECT r.id,r.status,r.join_code FROM chat_rooms r JOIN qkok_rehearsal.takes t
ON t.room_id=r.id WHERE t.name=:'take';
SQL
unset QKOK_DEMO_PGPASSWORD
```

부하 전용 초기 데이터 절차입니다. 출력된 행사 번호와 LIVE 상태를 확인하고 참여 코드는 B 담당자에게만 안전하게 전달합니다. 호스트 로그인과 행사 시작 API는 검증 범위에서 빠집니다. 참여자 인증·입장과 채팅·저장은 실제 서비스 경로를 거칩니다.

### 3. A에서 백엔드와 단일 IP 전용 프록시 시작

A의 제너레이터 루트에서 1단계의 `QKOK_BOOT_JAR`와 `QKOK_LAN_ISSUER_HOME`을 동일하게 설정한 터미널 네 개로 각각 한 줄씩 실행합니다. 4개 역할의 PID를 기록하고 모두 `Started PlatformApplication`이 나올 때까지 기다립니다. [실행 스크립트](tools/lan-role.sh)는 전용 DB 표식과 발급 출처를 대조하고, 큐콕의 load 설정처럼 외부 모델·푸시·쿠폰 저장을 끕니다. Google 로그인 설정에는 부하 전용 더미 값을 사용하고 기존 인증·CSRF 검사를 유지합니다. Chat의 연결 설정은 13,000, 최대 힙은 3 GiB입니다. 실제 수용량은 별도 측정합니다.

```bash
bash tools/lan-role.sh api
bash tools/lan-role.sh chat
bash tools/lan-role.sh persister
bash tools/lan-role.sh classifier
```

A에서 별도 터미널로 아래를 실행합니다. 첫 두 응답은 각각 401, 503이어야 합니다. `prepare`는 Git 밖의 새 디렉터리(700)에 7일짜리 TLS 인증서, 개인키(600), Nginx 설정을 만듭니다. 재시작할 때는 기존 디렉터리에서 Nginx만 다시 시작합니다. IP 변경·만료 시 새 경로로 다시 준비하고 공개 인증서도 다시 전달합니다.

```bash
curl --noproxy '*' -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:58441/api/me
curl --noproxy '*' -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:58441/api/push/vapid-public-key
qkok-lan prepare --server-ip "$SERVER_IP" --client-ip "$CLIENT_IP" --out "$LAN_DIR"
openssl x509 -in "$LAN_DIR/qkok-load.crt" -noout -fingerprint -sha256
nginx -t -p "$LAN_DIR/" -c nginx.conf -e /dev/null
nginx -p "$LAN_DIR/" -c nginx.conf -e /dev/null
```

프록시는 A의 지정 IP에서 58443만 수신합니다. B에서 보낸 본인 확인·CSRF·행사 조회·입장 및 `/ws` 요청만 허용합니다. [프록시 설정](src/qkok_traffic_generator/nginx-lan.conf)은 접근 로그와 재시도를 끄고 워커 4개를 사용합니다. 양방향 소켓을 감안해 [파일 한도](docs/load/reproduce.md)를 확인하세요. 1만 명을 시도하려면 프록시 전체는 2만 소켓 이상, Chat과 생성기는 각각 1만 소켓 이상과 추가 여유가 필요합니다.

### 4. B에서 연결 확인 후 A에서 단기 로그인 발급

B에서 [Go 설치와 빌드](docs/load/go.md)를 마칩니다. Python만 쓸 때는 빌드를 건너뜁니다. 제너레이터 루트의 `config.example.yaml`을 `config.local.yaml`로 복사하고 다음 세 항목만 수정합니다. 참여 코드는 2단계 결과로 교체하세요. `base_url`에는 아래 고정 이름을 유지합니다. IP는 실행 명령에 따로 지정하므로 DNS나 hosts 파일을 수정할 필요가 없습니다.

```yaml
base_url: https://qkok-load.test:58443
join_code: "DEMO2026"
participant_count: 100
```

A에서 B로 **`$LAN_DIR/qkok-load.crt`만 먼저** 전달합니다. 다음은 B의 SSH 서버를 이미 안전하게 사용할 수 있고 수신 계정이 `loaduser`일 때의 예시입니다. 상대 호스트 키를 확인하고 새 전용 계정에 기존 파일이 없는지 확인하세요. SSH를 쓸 수 없으면 암호화한 이동식 저장소로 같은 두 파일만 옮깁니다.

```bash
# A
scp "$LAN_DIR/qkok-load.crt" "loaduser@$CLIENT_IP:qkok-load.crt"
```

```bash
# B — A와 지문이 같은지 확인하고 401을 기대합니다.
unset QKOK_BASE_URL
openssl x509 -in "$HOME/qkok-load.crt" -noout -fingerprint -sha256
curl --noproxy '*' --resolve "qkok-load.test:58443:$SERVER_IP" \
  --cacert "$HOME/qkok-load.crt" -sS -o /dev/null -w '%{http_code}\n' \
  https://qkok-load.test:58443/api/me
```

**실행 직전에만** A에서 아래를 실행합니다. 발급기는 기존 파일을 덮어쓰지 않습니다. 실행 중인 회차가 끝나면 두 PC에서 그 회차의 TSV만 삭제하고 다음 발급을 진행합니다. B에서는 로그인 파일을 열거나 내용을 로그에 남기지 않습니다.

```bash
# A
read -rsp 'qkok_seed 비밀번호 ' QKOK_DEMO_PGPASSWORD; echo
export QKOK_DEMO_PGPASSWORD QKOK_DEMO_PGPORT=5432
JDK_JAVA_OPTIONS="-Duser.home=$DEMO" bash tools/issuer/run.sh issue "$TAKE" "$N"
unset QKOK_DEMO_PGPASSWORD
scp -p "$DEMO/.qkok-demo-cookies.tsv" "loaduser@$CLIENT_IP:.qkok-demo-cookies.tsv"
```

```bash
# B
chmod 600 "$HOME/.qkok-demo-cookies.tsv"
stat -c '%U %a' "$HOME/.qkok-demo-cookies.tsv"
```

### 5. A에서 기록 시작 후 B에서 한 단계씩 실행

A에서 `ip route get "$CLIENT_IP"`의 dev 뒤 장치명과 3단계의 실제 Java PID로 바꿉니다. Chat PID는 필수입니다. 다른 역할과 각 Nginx 워커 PID도 추가할 수 있습니다. 관측기를 먼저 시작하세요.

```bash
# A — 아래 PID와 장치명은 예시입니다.
proxy=()
for pid in $(pgrep -P "$(cat "$LAN_DIR/nginx.pid")"); do proxy+=(--proxy-pid "$pid"); done
qkok-lan monitor --interface enp3s0 --seconds 180 --report "$HOME/server-01.jsonl" \
  --api-pid 1101 --chat-pid 1102 --persister-pid 1103 --classifier-pid 1104 "${proxy[@]}"
```

B에서 Bash 배열에 공통 옵션을 둡니다. 아래 세 명령은 별도 시험입니다. 하나씩 실행하고 결과·저장·자원 회복을 확인합니다. 실행마다 새 보고서 경로를 지정합니다.

```bash
# B
lan=(-c config.local.yaml --mode lan --server-ip "$SERVER_IP" --lan-cert "$HOME/qkok-load.crt")
qkok-load "${lan[@]}" --engine go --profile normal --stage 1 --report "$HOME/normal-01.jsonl"
qkok-load "${lan[@]}" --engine go --profile first-come --stage 1 --report "$HOME/burst-01.jsonl"
qkok-load "${lan[@]}" --engine python --profile first-come --stage 1 --report "$HOME/python-01.jsonl"
```

| 단계 | 동시 참여자 | 평시 60초 목표 | 버스트 3초 목표 | 버스트 전원 수신 목표 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 100 | 1 | 50 | 5,000 |
| 2 | 500 | 5 | 250 | 125,000 |
| 3 | 1,000 | 10 | 500 | 500,000 |
| 4 | 2,500 | 25 | 1,250 | 3,125,000 |
| 5 | 5,000 | 50 | 2,500 | 12,500,000 |
| 6 | 7,500 | 75 | 3,750 | 28,125,000 |
| 7 | 10,000 | 100 | 5,000 | 50,000,000 |

- 100명 발급 파일로는 1단계까지만 가능합니다. 각 프로필을 별도로 낮은 단계부터 올립니다. 예를 들어 2,500명분을 준비했다면 먼저 `--stage 1 --to-stage 3`을 통과하고 서버 여유를 확인한 뒤 `--stage 4`를 실행합니다. 실패하면 확대를 멈추세요. 필요하면 [규모 설정](scale.example.yaml)을 `scale.local.yaml`로 복사해 연결 속도만 낮추고 `--scale scale.local.yaml`을 추가합니다. 로그인 수명 안에 입장부터 추가 수신까지 끝낼 수 있는 구간만 실행하세요.
- B에서 `Ctrl+C`로 부하를 중단합니다. A의 관측기는 매초 새 줄을 쓰며 1~3,600초 후 또는 `Ctrl+C`로 종료합니다. **A의 관측기 종료는 B를 멈추지 않습니다.** 메모리 경고, 서버 재시작, 연결 단절이 생기면 B에서 즉시 중단하세요.
- B의 `started_utc`~`ended_utc` 구간을 A의 `utc`와 맞춥니다. A의 CPU 평균과 RSS 최고치는 관측 시작부터의 값입니다. `peak_cgroup_pct`는 관측기가 속한 cgroup 기준입니다. `rx_bytes`·`tx_bytes`는 해당 장치 전체의 누적 증분입니다. 인접 표본의 바이트 차이 × 8 ÷ 경과 초 ÷ 1,000,000으로 Mbps를 구합니다. 전용망에서 링크 속도와 함께 비교하세요.
- B에서 `sent < planned`이면 먼저 생성기 발화 지연을, `accepted < sent`이면 거절·미확인과 서버 접수를 봅니다. 접수가 모두 됐는데 `missing`이 있으면 A의 Chat·프록시 CPU, 송신량과 B의 수신 처리·소켓 상태를 함께 확인합니다. 한 가지 지표로 원인을 확정할 수 없습니다. [DB 읽기 전용 대조](docs/load/reproduce.md#실행)에서는 시험 전후 누적 건수 차이를 비교하세요.

### 6. 문제 해결과 종료

| 증상 | 확인할 곳 |
| --- | --- |
| 연결 거부·시간 초과 | A에서 Nginx가 지정 IP에 바인딩됐는지, 양쪽 라우팅과 방화벽, Wi-Fi 단말 간 차단 확인 |
| 403 또는 TLS 오류 | 실제 B 출발지 IP, 고정 호스트명과 포트, 양쪽 시계와 공개 인증서 지문 확인. TLS 검증을 해제하지 않습니다. |
| 실행 전 오류·`entry` | YAML 출처·코드·전체 인원, 발급 출처·만료·소유자·600 권한, 빈 보고서 경로, Go 재빌드 여부 확인. B에서는 서버 PID 옵션을 제거합니다. |
| `connect` 또는 구독 실패 | Chat의 허용 Origin, 58442 포트, API와 Chat의 동일한 발급기 공개키, Nginx의 WebSocket 업그레이드 확인 |
| `file_limit`·누락·메모리 경고 | 단계 축소 후 각 프로세스의 열린 파일과 한도, 부하 PC·서버 메모리, 망 대역폭 확인 |

B의 부하 종료와 저장 완료를 확인한 뒤 A의 관측기, Nginx, 각 Java 터미널을 차례로 `Ctrl+C`로 종료합니다. A에서 `qkok-demo load down`으로 전용 인프라를 내리고 임시 방화벽 허용을 회수합니다. 두 PC의 단기 쿠키 파일과 불필요한 인증서·키를 정리합니다. 파일을 삭제해도 쿠키는 만료 전까지 유효합니다. [노출 대응](tools/issuer/README.md)을 확인하세요. 로컬로 복귀할 때는 `unset QKOK_LAN_ISSUER_HOME` 후 localhost용 설정·발급 파일로 전환하고 LAN 옵션을 모두 뺍니다. 로컬과 LAN은 API 58441, Chat 58442를 공유하며 프록시는 모두 58443을 사용합니다. LAN 역할이 하나라도 실행 중이면 동일 계정의 `qkok-demo` 실행·인프라 전환·종료는 잠금으로 차단됩니다.

**검증 범위** — 큐콕 06d5473, GMS 비활성 환경에서 한 물리 호스트의 격리 네트워크에 프록시와 생성기를 서로 다른 사설 IP로 두고, 내부 중계를 통해 실제 백엔드와 연결했습니다. 새 부하 DB와 역할 실행 스크립트로 100명 버스트를 Go·Python 각 1회 실행해 각각 50건 접수, 5,000건 수신, 누락·중복·역순 0건과 DB 누적 100건을 확인했습니다. 허용 목록 밖의 IP는 403이었습니다. 별도 환경의 100명 Go 평시도 수신 100건을 확인했습니다. 물리 PC 두 대의 대역폭과 2,500명 이상 버스트 결과는 별도 측정이 필요합니다.

## 오프라인 단계별 부하 리허설

```bash
qkok-traffic ramp --profile first-come --stage 1 --to-stage 3 --rooms 2 --report take01.jsonl
```

- `--to-stage`를 명시할 때만 한 단계씩 높입니다. 생략하면 시작 단계만 실행합니다. 각 단계는 준비부터 독립적으로 다시 실행합니다. 시작 단계·방 수·준비 속도는 [규모 설정](scale.example.yaml)을 따릅니다.
- 참여자별 디코더를 준비하고 시간표에 맞춰 실제 채팅 본문과 STOMP SEND 프레임을 메모리에서 인코딩·디코딩해 대조합니다. `normal`은 60초, `first-come`은 3초입니다. `announcement`는 3초간 조회 시점만 집계합니다. 소켓과 API 호출이 없으므로 서버 부하나 전달 성공률을 측정하지 않습니다.
- 준비나 처리 시작이 100ms 이상 밀리거나 마지막 작업이 시간창을 넘기면 다음 단계로 진행하지 않습니다. 100ms는 이 도구의 로컬 중단 기준입니다. Ctrl+C로 중단할 수 있습니다.
- 선택 사항인 `--report`는 새 파일에 한 단계당 JSON 한 줄을 씁니다. 준비 인원, 목표 건수, 대조한 프레임 수·바이트, 조회 시점 수, 최대 처리 시작 지연(ms), 준비 포함 경과 시간(초), 종료 상태가 기록됩니다. 기존 파일은 보존합니다. 상태는 completed(완료), late(지연), failed(대조 실패), interrupted(중단)입니다.

## 개별 채팅·질문 설정 바꾸기

`--profile`을 생략하면 아래 설정을 사용합니다. 소규모 촬영과 질문 비율 조절에 적합합니다.

[config.example.yaml](config.example.yaml)을 `config.local.yaml`로 복사한 뒤 `qkok-traffic preview -c config.local.yaml`로 확인합니다. 시나리오 파일 경로는 설정 파일을 기준으로 해석합니다.

| 항목 | 의미 |
| --- | --- |
| `base_url`, `join_code` | 격리된 HTTPS 출처와 영문·숫자 참여 코드입니다. 셸 환경 변수 `QKOK_BASE_URL`이 있으면 주소를 덮어씁니다. .env 파일을 자동으로 읽지 않습니다. |
| `participant_count` | 발화에 참여할 수 있는 인원 1~10,000명 |
| `connections_per_second` | 초당 연결 시작 예정 수 0.1~10 |
| `messages_per_second` | 전체 초당 전송 상한 0.1~10 |
| `duration_seconds` | 연결 준비 이후 채팅 시간 1~1800초 |
| `question_ratio` | 질문 목표 비율 0~1. 나머지는 일반 채팅입니다. |
| `seed` | 같은 설정과 시나리오에서 시간표를 재현하는 정수 |
| `scenario`, `expected_clusters` | [발화 문장](scenarios/demo.example.yaml)과 [검증용 정답](scenarios/expected_clusters.yaml) |

설정 상한은 서비스 성능 보장값이 아닙니다. 서비스 수용량은 측정하지 않았습니다. 사용자별로 한 번 발화하면 1.3~3.7초간 쉬며, 가능한 사람이 없으면 다음 발화를 늦춥니다. 일반 문장은 목록을 섞어 한 바퀴씩 사용합니다. 질문은 파일 순서대로 한 번씩만 사용합니다. 질문을 소진하면 일반 채팅으로 채우며 비율이 1이면 더 이상 발화하지 않습니다.

## 행사별 채팅 고르기

32초 동안 일반 채팅 24건과 질문 8건이 섞입니다. 유사 질문 두 주제는 각각 세 명이 묻고 나머지 두 질문은 단독 그룹을 기대합니다. 아래 파일 이름을 바꿔 실행합니다.

| 설정 | 행사 | 유사 질문 주제 |
| --- | --- | --- |
| [showcase.yaml](presets/showcase.yaml) | SSAFY 발표회 | 백엔드 기술, 코드 공개 |
| [careers.yaml](presets/careers.yaml) | 채용 설명회 | 마감 시각, 포트폴리오 |
| [festival.yaml](presets/festival.yaml) | 대학 축제 | 초대 가수 무대, 분실물 부스 |

```bash
qkok-traffic preview -c presets/showcase.yaml
qkok-traffic rehearse -c presets/showcase.yaml
qkok-check -c presets/showcase.yaml
```

## 촬영 준비

1. `preview`로 질문별 참여자와 노출 시각을 점검합니다. 질문 ID는 두 YAML에 같은 키로 한 번씩 기록합니다. 한 문장은 1~500자입니다.
2. `rehearse`로 진행 멘트를 맞춥니다. 기본 예시에서 1초, 5초, 13초에 서로 다른 참여자가 발표 자료를 묻습니다. 9초의 주차 질문은 단독 그룹을 기대합니다. 17초부터는 녹화본 질문도 나옵니다.
3. 호스트가 격리 행사에 입장하고 시작한 뒤, 서버 전용 도구에서 가상 사용자별 단기 로그인 쿠키를 일괄 발급합니다. 실제 계정과 운영 키를 사용하지 않습니다. YAML, 인자, 로그, Git 또는 화면 녹화에 쿠키를 남기지 않습니다.
4. 인증·입장과 구독이 확인되면 소수 참여자로 먼저 점검합니다. 채팅 전파와 개인 접수는 별도로 확인합니다. 실제 저장·분류 Worker와 실제 임베딩 모델을 확인하고 요청형 질문의 LLM 판별도 확인합니다. 로컬 고정 응답과 모의 임베딩은 군집 검증에서 제외합니다.
5. 호스트 질문 목록에서 대표 문구와 고유 질문자 수가 변하는 모습을 촬영합니다. 유사 질문을 모두 보내기 전에 해당 묶음을 답변 완료로 전환하지 않습니다. 개별 질문의 실제 그룹 ID를 대조할 수 없다면 군집 일치는 미검증으로 기록합니다. 분류 대기·실패는 독립 질문 성공으로 세지 않습니다.

## 가상 참여자 로그인 준비

[시연 서버 전용 키 생성과 로그인 일괄 발급](tools/issuer/README.md)을 먼저 진행하세요. 격리 서버의 Java 21 도구가 큐콕의 실제 발급기와 검증기를 사용합니다. Python에는 개인키를 제공하지 않습니다.

## 실채팅 연동 기준

[큐콕 cff5cb4 SPEC 8~9장](https://github.com/ssafy16-team12/qkok/blob/cff5cb4/docs/requirements/SPEC.md)을 따릅니다.

- 같은 HTTPS 출처에서 참여자별 쿠키를 분리합니다. `/api/me`, 참여 코드, 행사 번호, CSRF 쿠키와 헤더를 확인하고 입장합니다. 입장 응답과 재조회 결과 모두 LIVE·PARTICIPANT여야 합니다.
- WSS 연결에 Origin과 쿠키를, STOMP CONNECT에 같은 CSRF 헤더를 사용합니다. 개인·방 채널을 구독하고 개인 `ROOM_JOINED`의 `roomId`와 `fromSeq`를 확인합니다. 기준 순번 이전은 제외합니다. 승인 실패·단절·행사 종료 시 중단합니다.
- 전송 본문은 `clientMsgId`와 `text`만 포함합니다. 개인 응답을 사용자와 ID로 대조하고 `CHAT_BATCH`의 순번·발신자·본문·시각을 확인합니다. 검증용 라벨은 전송하지 않습니다.
- 서버 기본 한도는 방별 사용자당 5초에 5건입니다. 실제 발화 간격은 사용자별 최소 1.3초이고 전체 속도 제한도 함께 적용합니다. 3초 동안 개인 응답이 없을 때만 같은 ID로 재시도를 예약합니다. 최초 전송 후 60초와 실행 시간 안에서만 재시도하며 도배 거절은 재전송하지 않습니다. 대기나 지연으로 시간이 부족하면 미발화로 남깁니다.

## 개발 검증

```bash
python -m unittest discover -s tests -v
```

[개발 지침](AGENTS.md)에 따라 테스트 결과와 미검증 범위를 PR에 기록합니다.

## 촬영 장면과 질문 그룹 확인

설치한 뒤 명령이 추가된 경우 `python -m pip install -e .`을 다시 실행하세요. `qkok-check`는 로컬 계획과 수기로 기록한 질문별 그룹을 비교합니다. 기대 그룹을 서비스로 보내지 않습니다.

| 장면 | 리허설 명령 | 확인할 내용 |
| --- | --- | --- |
| 일반 채팅과 Q&A 60초 | `qkok-traffic rehearse` | 질문 15개, 유사 그룹 4개와 단독 3개 |
| 짧은 데모 20초 | `qkok-traffic rehearse -c presets/qa.yaml` | 실습 코드 3명, 귀가 셔틀 2명, 분실물 1명 |
| 답변 전환 40초 | `qkok-traffic rehearse -c presets/answer.yaml` | 같은 주제의 질문이 답변 완료 전후로 2개씩 분리 |

`qkok-check -c presets/qa.yaml`로 질문별 시각과 기대 고유 질문자 수를 확인합니다. 짧은 데모는 1초에 실습 코드 질문이 뜨고 8초와 11초에 표현이 다른 질문이 합류하는 장면을 목표로 합니다. 질문 표시와 편입 시간은 실제 처리 지연에 따라 달라집니다.

**답변 전환 촬영**은 다른 질문이 없는 새 행사에서 진행합니다. 아래 시각은 연결 준비 이후의 발화 예정 시각입니다. 호스트 화면에서 직접 상태를 확인합니다.

1. 4초의 a01이 그룹에 들어오면 답변을 시작합니다.
2. 14초의 a02가 답변 중인 그룹에 편입됐는지 확인하고 답변을 완료합니다. 늦게 합류한 참여자의 같은 회차 시작 푸시는 추후 범위입니다.
3. 24초의 a03과 34초의 a04는 새 그룹에 들어가야 합니다. a03 전에 완료가 확인되지 않았다면 이 회차는 비교에서 제외합니다. 시간이 모자라면 설정을 같은 폴더에 복사하고 초당 전송량을 0.5로, 시간을 80초로 바꿔 다시 확인합니다.

### 관측 기록 비교

새 행사 한 회차에서만 `qkok-check -c presets/qa.yaml --responses observed-responses.yaml`로 내 질문을 대조할 수 있습니다. YAML의 정수 키는 계획의 참여자 순번(1부터), 값은 해당 사용자의 `GET /api/me/questions?eventId=행사번호` JSON 배열입니다. 다른 회차 응답이나 인증 헤더를 넣지 마세요. 응답에 clientMsgId가 없어 같은 사람이 보낸 원문이 계획과 응답에서 각각 한 번만 나올 때 연결합니다. 누락·중복과 그룹 정보가 모두 null인 경우는 미관측입니다. 이 응답만으로 처리 대기와 실패는 구별할 수 없습니다.

새 회차마다 빈 양식을 한 번 생성합니다. 기존 파일을 덮어쓰지 않도록 매번 새 이름을 사용하세요.

```bash
qkok-check -c presets/qa.yaml --template > observed-qa.yaml
```

Windows PowerShell에서는 `qkok-check -c presets/qa.yaml --template | Set-Content -Encoding utf8 observed-qa.yaml`로 저장합니다.

1. 같은 방·회차에서 실제 저장과 임베딩, 필요한 LLM 판별이 실행됐는지 확인합니다. 참여자의 내 질문에서 질문별 그룹 ID를 확인할 수 있을 때만 양식의 `null`을 그룹 번호(양의 정수)로 바꿉니다. 그룹별 인원만 보고 번호를 추정하지 않습니다.
2. 관측할 수 없으면 `null`, 처리 중이면 `PENDING`, 실패는 `FAILED`, 질문으로 판별되지 않았다면 `REJECTED`로 기록합니다. 이 형식은 도구의 로컬 기록용입니다. 토큰·개인정보를 기록하지 않습니다.
3. `qkok-check -c presets/qa.yaml --observed observed-qa.yaml`로 검사합니다. 계획에 등장한 질문끼리 같은 그룹인지 대조합니다. 기대보다 나뉜 질문과 다른 주제에 합쳐진 질문을 구분합니다. 관측 비교 종료 코드는 일치 0, 불일치 또는 미확인 1, 입력 오류 2입니다.

양식과 계획 출력만으로는 군집 일치를 판정하지 않습니다. 비교 범위 밖의 일반 채팅 오분류, 모델 구동 여부, 호스트의 상태 변경, 대표 질문과 실제 질문자 수는 별도로 확인하세요. 이 소수 사례로 SPEC 4.3의 질문 재현율 90%, 그룹 편입 정밀도 95%, 편입 지연 p95 5초 달성을 판정할 수 없습니다.

## 테스트 쿠폰 준비

저장소 루트에서 설치 후 실행합니다. 사용 중인 버전에서 명령이 없으면 `python -m pip install -e .`으로 갱신하세요.

```bash
qkok-coupons --take take01 --style coffee --count 10
```

`coffee`, `chicken`, `gift` 중 하나를 골라 한 번에 1~1,000장을 만듭니다. 실제 교환이 불가능한 촬영용 이미지입니다. 새 폴더 `demo-output/take01/`에 PNG와 수기 등록용 `codes.csv`를 저장합니다. 목록은 파일명과 직접 입력할 가상 코드를 짝지어 줍니다. 코드와 이미지는 버전 관리와 화면 공유에서 제외하세요.

`COMPLETE`가 있는 회차만 사용합니다. 실패했거나 이미 존재하는 회차는 덮어쓰지 않습니다. 다른 이름을 선택해 다시 실행하세요. 이 명령은 로컬 파일만 생성합니다. 서비스의 중복 검사·업로드·당첨은 별도 검증 대상입니다.

## 격리된 시연 DB에 사용자 준비하기

서버에서만 실행합니다. 채팅 PC에는 DB 비밀번호를 제공하지 마세요. [큐콕 Flyway V15까지](https://github.com/ssafy16-team12/qkok/tree/cff5cb4/backend/src/main/resources/db/migration)를 적용한 별도의 PostgreSQL 인스턴스를 준비합니다. 운영 인스턴스와 포트 포워딩은 사용하지 않습니다.

1. 시연 전용 인스턴스에 `qkok_demo` DB를 만들고 큐콕의 Flyway 마이그레이션을 적용하세요. 서버의 IPv4 루프백에서만 DB에 연결합니다. PostgreSQL의 호스트 인증은 SCRAM을 사용하세요.
2. 관리자가 저장소 루트에서 `psql -X -v ON_ERROR_STOP=1 -d qkok_demo -f tools/bootstrap.sql`을 **최초 한 번** 실행합니다. 접속하려는 인스턴스가 맞는지 먼저 확인하세요. 이 스크립트는 클러스터에 전용 역할 `qkok_seed`와 별도 추적 스키마를 생성합니다. 역할이나 스키마가 이미 있으면 중단합니다. 기존 큐콕 테이블의 구조를 바꾸지 않습니다.
3. 같은 인스턴스의 관리자 psql에서 `\password qkok_seed`로 전용 비밀번호를 지정합니다. 실행 셸에서 시크릿 저장소를 통해 `QKOK_DEMO_PGPASSWORD`를 주입합니다. 포트는 `QKOK_DEMO_PGPORT`로 지정합니다(기본 5432). .env 파일은 자동으로 읽지 않습니다.
4. 새 버전 설치 후 먼저 계획을 확인합니다.

```bash
python -m pip install -e .
qkok-seed doctor
qkok-seed users --count 100 --dry-run
qkok-seed users --count 100 --apply
qkok-seed doctor
```

- `doctor`는 분류 열·pgvector(1536)·저장 커서·종료 경계도 확인합니다. 행사 생성 후 `qkok-seed doctor --take day-1`로 해당 회차의 임베딩 프로필(V13 이후 기본 `oai-te3l-1536-sym-v1`, 기존 방 `oai-te3s-1536-sym-v1`도 지원)을 확인하세요. 실제 모델은 별도로 큐콕 서버에서 GMS_ENABLED 설정과 키 주입, Worker 실행 및 실제 요청 결과를 확인해야 합니다. 이 도구에는 GMS 키를 주지 않습니다.
- 접속 대상은 127.0.0.1의 전용 DB와 역할로 고정합니다. 관리자만 만들 수 있는 표식과 권한, 사용자 필드와 추적 기록을 점검합니다. 이 검사는 인프라 격리를 대신할 수 없습니다.
- `--apply`를 생략하면 읽기 전용입니다. 수량은 두 방 합산 목표 1~20,000명입니다. 예를 들어 기존 100명에서 500명으로 올리면 400명만 추가합니다. 수량을 낮춰도 삭제하지 않습니다. 같은 DB의 준비 작업은 트랜잭션 잠금으로 직렬화합니다.
- 큐콕의 제약에 맞춰 provider에는 google, subject에는 시연 전용 `qkok-demo:v1:<일련번호>`를 사용합니다. ID는 DB가 발급하고 `qkok_rehearsal.actors`에 연결합니다. 기존 계정을 가져오지 않습니다. 충돌이나 누락 시 중단합니다. 실제 Google 계정은 생성하지 않습니다.
- 준비된 사용자 행만으로는 로그인하거나 채팅할 수 없습니다. 서버 측 JWT 일괄 발급, 본인 확인, 행사 입장과 실제 구독은 별도 절차입니다. 서명 키는 이 도구에서 받지 않습니다.

## 회차별 행사와 경품을 바로 준비하기

[행사 생성](https://github.com/ssafy16-team12/qkok/blob/cff5cb4/backend/src/main/java/com/team12/platform/room/service/RoomCreationService.java)과 [기능명세 PRIZE-01·03](https://github.com/ssafy16-team12/qkok/blob/cff5cb4/docs/requirements/기능명세서.md)을 기준으로 두 단계로 나눕니다. 격리 DB에 초기 데이터를 직접 넣는 시연 도구입니다. 생성 API와 이벤트 전파를 시험할 때는 실제 서비스 화면을 사용하세요.

### 한 번만 준비할 사항

1. 위 사용자 준비 절차를 완료한 뒤 격리 DB 소유자가 `psql -X -v ON_ERROR_STOP=1 -d qkok_demo -f tools/takes.sql`을 한 번 실행합니다. 이 스크립트는 새 회차·경품 등록 기록과 해당 행사를 잠그는 함수, 필요한 조회·삽입 권한만 추가합니다.
2. [demo.example.yaml](demo.example.yaml)을 `demo.local.yaml`로 복사합니다. `host_id`를 시연 DB의 실제 호스트 계정 번호로 바꿉니다. 참여자용 합성 ID는 사용할 수 없습니다. `participants`는 방당 필요한 사용자 풀의 크기입니다. 두 방을 동시에 촬영하려면 사용자 합계를 미리 등록하고 입장 시 서로 다른 ID를 배정하세요. 이 도구는 참여자를 방에 배정하지 않습니다.
3. 채팅만 촬영할 때는 `giveaways: []`를 사용합니다. 그 외에는 경품마다 이름, 유형, 스타일, 정원과 재고를 지정합니다. 한 방에 선착순 하나와 여러 랜덤 경품을 둘 수 있습니다. 이미지 생성은 회차당 총 1,000장까지 지원합니다. 재고 0도 허용합니다.
4. 이미지가 필요하면 격리 MinIO에 비공개 `qkok-demo-coupons` 버킷을 준비하고 큐콕도 같은 버킷을 사용하도록 설정합니다. 시연 서버의 127.0.0.1에서만 HTTP로 연결합니다. 리전은 `us-east-1`, `QKOK_DEMO_MINIO_PORT` 기본값은 9000입니다. 버킷 정책은 비워 두고 버킷에 한정한 전용 계정에 ListBucket, GetBucketPolicy, GetObject, PutObject 권한을 부여합니다. 해당 계정의 `QKOK_DEMO_MINIO_ACCESS`와 `QKOK_DEMO_MINIO_SECRET`은 서버 보안 설정으로 주입합니다. 큐콕의 운영 키나 MinIO 관리자 키는 사용하지 않습니다.

### 촬영할 때마다

```bash
qkok-seed demo --take take01 --dry-run
qkok-seed demo --take take01 --apply
```

행사는 SCHEDULED로 생성하고 호스트만 입장시킵니다. [시드 행사의 참여 코드](docs/film-setup.md#시드-행사의-참여-코드)를 확인하고 호스트가 **직접 행사를 시작**합니다. 실제 참여자 입장, 채팅, 질문, 당첨, 배정과 알림은 미리 생성하지 않습니다.

```bash
qkok-seed prizes --take take01 --dry-run
qkok-seed prizes --take take01 --apply
```

- 경품이 있는 경우에만 실행합니다. LIVE 상태에서 선착순은 SCHEDULED, 랜덤은 OPEN으로 생성합니다. 호스트가 같은 시점에 별도로 경품을 등록하지 않도록 합니다. DB 직접 등록 후 호스트 화면을 새로고침합니다.
- 테스트 이미지는 직접 생성해 업로드합니다. 별도 `qkok-coupons` 명령은 수기 등록용입니다. 영문 대문자와 숫자로 만든 가상 코드의 SHA-256만 DB에 저장합니다. 이 문자 집합은 큐콕 cf5a7c3의 정규화 후에도 동일합니다.
- 사전 확인은 쓰기 권한과 실제 업로드 성공을 보장하지 않습니다. 조건부 쓰기를 지원하는 MinIO가 필요합니다. DB와 이미지 저장소 사이에 단일 트랜잭션은 없습니다. 실패 시 DB를 확인한 후 같은 설정·회차로 재시도하면 이미 올라간 동일 이미지를 재사용합니다. 다른 이미지는 덮어쓰지 않습니다. 중단한 회차의 미참조 이미지는 자동 삭제하지 않습니다.
- 재실행 시 기존 경품의 DB상 가용 재고를 표시합니다. 배정된 당첨 결과를 초기화하거나 재고를 보충하지 않습니다. 다음 촬영은 명령 두 개의 `--take`를 모두 `take02`로 바꿔 새 행사를 생성하세요. 같은 회차의 설정을 바꾸면 중단합니다.
- 선착순 정원 10명에 재고 0장으로 시작 거절, 3장으로 당첨 상한 3명을 확인할 수 있습니다. 실제 시작과 당첨은 큐콕에서 확인해야 합니다.
