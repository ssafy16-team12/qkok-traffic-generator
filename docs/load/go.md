# Go로 로컬 큐콕 채팅 부하 측정하기

기본 촬영·리허설과 기본 부하 엔진은 Python입니다. [대규모 촬영](../../README.md#go로-대규모-촬영하기)에는 `qkok-film --engine go`를 사용하세요. `qkok-load --engine go`를 선택하면 Python이 기존 YAML 검증, 로그인 파일 확인, 발화 계획 생성과 자원 감시를 맡습니다. 참여자별 REST 입장부터 WebSocket·STOMP 구독, 발화와 수신 대조는 한 단계마다 새 Go 프로세스가 담당합니다.

## 설치

Linux, Python 3.12 가상환경, Go 1.25 이상이 필요합니다. 저장소 루트에서 실행하세요. Python 촬영만 하는 팀원은 Go 설치를 생략할 수 있습니다.

```bash
source .venv/bin/activate
python -m pip install -e .
(cd loadgo && go mod verify && go test -race ./... && go build -o ../.venv/bin/qkok-go-worker .)
chmod 700 .venv/bin/qkok-go-worker
qkok-load --help
```

경합 검사에는 C 컴파일러가 필요합니다. Go 코드를 갱신하면 다시 빌드합니다. 전용 계정이 소유하고 다른 사람이 파일을 교체할 수 없는 가상환경을 쓰세요. 실행기는 Python과 같은 bin 디렉터리에서 자기 소유의 실행 파일만 받습니다. 로그인과 참여 코드는 로컬 자식 프로세스의 표준 입력 파이프로 전달합니다. 서버 서명 키는 복사하지 않습니다.

## 실험 순서

1. [로컬 서비스](../../tools/local/README.md)와 [일괄 발급](../../tools/issuer/README.md)을 준비합니다. GMS·외부 전송을 끈 격리된 LIVE 행사 한 곳을 사용합니다. 호스트와 일반 참여자도 채팅을 보내지 않도록 합니다. 기본 로컬 모드는 같은 컴퓨터의 `https://localhost:포트`만 허용하며 서버 인증서 검증이 필수입니다. 로컬 CA를 쓴다면 `SSL_CERT_FILE`에 공개 CA 인증서 경로를 설정하세요.
2. [설정과 판정 기준](../../README.md)을 확인합니다. `participant_count`는 발급 파일 전체 인원과 일치해야 합니다. [단계 설정](../../scale.example.yaml)의 기본 순서는 100, 500, 1,000, 2,500, 5,000, 7,500, 10,000명입니다. 단계마다 앞 N명이 입장합니다. 단기 로그인 수명 안에 준비·발화·추가 수신을 마칠 수 있게 구간을 나누고 필요하면 서버에서 다시 발급하세요.
3. 아래 명령은 각각 실제 참여 기록과 채팅을 남깁니다. 한 번에 하나씩 실행하고 새 보고서 이름을 쓰세요. 같은 단계에서 Python과 비교하려면 `--engine python`으로 바꾸고 같은 시드·서버·프록시·관측 PID를 유지합니다. CPU와 메모리가 회복되고 이전 단계 저장이 완료됐는지 확인하세요.

```bash
qkok-load --engine go -c config.local.yaml --profile normal --stage 1 --report normal-go-1.jsonl
qkok-load --engine python -c config.local.yaml --profile normal --stage 1 --report normal-python-1.jsonl
qkok-load --engine go -c config.local.yaml --profile first-come --stage 1 --to-stage 2 --report burst-go-1.jsonl
```

4. `--to-stage`는 통과 시에만 다음 단계로 진행합니다. 마지막 단계는 `--stage 7`입니다. 1만 소켓에서 평시 100건은 100만 건, 선착순 5,000건은 5천만 건의 논리적 수신을 만듭니다. 대규모 버스트는 앞 단계의 승인·발화·누락·메모리 여유를 확인한 뒤 실행하세요. `first-come`은 채팅 시간표만 재현합니다. 당첨·쿠폰과 질문 AI는 별도 검증 대상입니다.

## 실패와 결과 읽기

- 입장과 WSS 시작을 각각 초당 최대 100명으로 제한합니다. 전원 승인과 LIVE 재확인 후 평시 60초, 버스트 3초 동안만 발화합니다. 이후 3초 수신합니다. 후속 저장은 DB에서 따로 확인합니다.
- `entry`, `connect`, `verify`는 각각 입장·연결·행사 재확인 중단입니다. `expiry`는 로그인 수명, `socket`·`stomp`·`event`·`write`는 소켓·프레임·이벤트·송신을 점검하세요. `missed_window`는 승인 또는 발화 미달, `incomplete`는 접수·수신 대조 실패, `delivery_order`는 중복·역순입니다. 빈 지표는 측정 실패로 처리합니다.
- 단일 프록시는 `--proxy-pid`로 양방향 소켓 여유를 확인합니다. 여러 워커에 분산된 경우 워커별 열린 FD 수와 한도, 서비스 연결 한도, 임시 포트 여유를 따로 확인합니다. 1만 명이면 프록시 전체 소켓은 최소 2만 개와 추가 REST 연결이 필요합니다. Linux cgroup v2 한도가 있으면 사용률 85%에서 중단합니다.
- `processes.generator`는 Python 프로세스입니다. Go 선택 시 `processes.worker`가 추가됩니다. 평균 CPU 코어 수는 두 값을 더합니다. 각각의 RSS 최댓값은 관측 시점이 다를 수 있어 합은 상한 추정치입니다. Python 전용 `loop_lag_ms`와 `tail_ms`는 Go에서 생략합니다. `all_ms.n`은 전원 수신이 확인된 채팅 수이며 누락 시 p95만으로 비교할 수 없습니다.
- 두 방식은 같은 발화자·문장·슬롯을 사용합니다. Go는 쿠키를 요청 단위로 분리하고 REST 연결 풀을 공유합니다. Python은 참여자별 HTTP 세션을 유지합니다. 한 장비의 결과에는 연결 재사용·클라이언트 처리·서버 스케줄링 영향이 모두 들어갑니다.

## 두 컴퓨터로 분리할 때

기본값은 `--mode local`입니다. 서버와 생성기를 분리할 때만 생성기에서 아래와 같이 실행합니다. `--engine python`에도 같은 옵션이 적용됩니다. 사설망에서 사용을 승인한 시험 서버만 지정하세요.

```bash
qkok-load -c config.local.yaml --engine go --mode lan \
  --server-ip 192.168.50.10 --lan-cert "$HOME/qkok-load.crt" \
  --stage 1 --profile first-come --report lan-go-1.jsonl
```

YAML의 `base_url`, 발급 파일의 출처와 서버의 허용 Origin은 모두 `https://qkok-load.test:58443`입니다. LAN에서는 단일 사설 IPv4에 직접 연결하고 서버가 전달한 공개 인증서 한 장과 호스트 이름을 검증합니다. DNS와 시스템 프록시, 로컬 모드의 인증서 환경변수에 의존하지 않습니다. 서버 PID 옵션은 허용하지 않습니다. 보고서의 `mode`가 `lan`이면 프로세스와 cgroup은 생성기 기준이며 `loopback_tx_bytes`는 생략합니다.
