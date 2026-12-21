# 큐콕 트래픽 제너레이터

콕콕콕 팀의 [큐콕](https://github.com/ssafy16-team12/qkok) 발표 영상용 트래픽 제너레이터입니다. Python 3.12와 터미널에서 실행합니다.

**실제 사용자와 함께 촬영할 때는 [촬영 당일 체크리스트](docs/filming.md)를 따라 `qkok-film`을 사용하세요.** [서버·브라우저 준비](docs/film-setup.md) · [혼합 실측 결과](docs/film-results.md)

| 목적 | 명령 | 기준 |
| --- | --- | --- |
| 혼합 촬영 | `qkok-film` | 로컬 실접속, 장면별 조작, 외부 계정 구분, 실제 API 관측 |
| 단일 채팅 시간표 | `qkok-traffic live` | 실제 입장과 채팅, 고정 시간표 |
| 엄격한 성능 시험 | `qkok-load` 또는 [`qkok-load --engine go`](docs/load/go.md) | GMS를 끈 별도 환경, 다른 사용자 없는 방 |
| 오프라인 연습 | `qkok-show` | 계획과 진행자 대기, 전송 없음 |

`preview`, `rehearse`, `ramp`, `qkok-show`는 계속 오프라인입니다. [처음 설치하기](#시작하기) · [AWS 없이 로컬 서버 연결하기](tools/local/README.md) · [로그인 일괄 발급](tools/issuer/README.md)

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
