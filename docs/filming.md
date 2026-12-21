# 큐콕 촬영 당일 진행표

[촬영 대본](film-storyboard.md) · [Go 촬영 설정과 명령](../README.md#go로-대규모-촬영하기) · [설치·서버 실행](../tools/local/README.md) · [GMS·Push·브라우저 설정과 담당자 전달](film-setup.md) · [질문 대조](film-questions.md) · [경품 판정](film-prizes.md) · [실측 기록](film-results.md)

[왼쪽 호스트·오른쪽 참여자 촬영 큐시트 PDF](film-cues.pdf) · [동시 녹화와 실측 후편집](film-edit.md)

## 녹화 전

- [ ] 개발 중인 화면 버전을 확인합니다. 기준 커밋 `0d1e89a`에는 로그인과 호스트 화면이 있으며 참여자 채팅방 경로는 아직 없습니다. 아래의 실제 호스트 조작과 알림 촬영은 해당 UI와 서비스 워커가 있는 버전에서 진행하세요.
- [ ] Linux 또는 WSL2에 촬영 전용 PostgreSQL·Redis·MinIO와 API·Chat·persister·classifier·push를 준비합니다. 부하 시험용 볼륨과 분리하세요. 인증서 신뢰와 `https://localhost:58443` 연결을 확인합니다.
- [ ] 호스트와 실제 참여자 2~3명은 각각 별도 브라우저 프로필에서 로그인합니다. OS 알림·녹화와 Push 구독을 테스트합니다. 호스트와 참여자 화면을 나란히 고정하고 터미널은 녹화 영역 밖에 둡니다. 비밀 설정과 개발자 도구는 닫습니다.
- [ ] 새 회차에 가상 사용자를 준비합니다. 호스트가 화면에서 행사를 시작한 후 경품을 준비합니다. 선착순 촬영에서는 정원 3명과 유효한 미배정 테스트 쿠폰 3장을 권장합니다. 오른쪽 참여자 한 명이 먼저 응모해도 가상 발화 전에 마감되지 않도록 합니다. 선착순과 랜덤의 **서로 다른 경품 번호**를 확인합니다.
- [ ] 발급 서버에서 `JDK_JAVA_OPTIONS="-Duser.home=$HOME/.qkok-demo/show" bash tools/issuer/run.sh issue day-1 12`처럼 참여자별 로그인을 발급합니다. 채팅 계정 홈에 `.qkok-demo-cookies.tsv`만 0600으로 전달합니다. 기존 발급 파일은 덮어쓰지 않습니다.
- [ ] 제너레이터 루트에서 `python -m pip install -e .`을 실행합니다. 처음이라면 `config.example.yaml`을 `config.local.yaml`로 복사하고 HTTPS 주소, 참여 코드, 발급 인원 전체, 초당 연결 시작 수(최대 10)를 적습니다. `qkok-session -c config.local.yaml`로 사전 점검합니다. 행사 ID와 참여 코드, 발급 출처·인원은 일치해야 합니다.

## 기본 Python 촬영 실행

영상이 필요하면 먼저 `qkok-record`로 녹화를 시작하고 아래 명령에 `--take 녹화폴더`를 추가합니다. 각 명령은 새 녹화 회차를 사용합니다. 아래 41과 42는 이번 행사에서 확인한 경품 번호로 교체하세요. 장면을 생략하면 전체 순서입니다. 모든 실행은 입장부터 다시 합니다. 기존 파일과 같은 경로에는 보고서를 쓰지 않습니다.

```bash
qkok-film -c config.local.yaml --first-id 41 --random-id 42 --report film-take01.json

# 대화 또는 특정 장면만 실행
qkok-film -c config.local.yaml --scene chat --report film-chat.json
qkok-film -c config.local.yaml --scene questions --scene clusters --report film-qa.json
qkok-film -c config.local.yaml --scene answer --scene encore --report film-answer.json
qkok-film -c config.local.yaml --scene first --first-id 41 --scene announcement --report film-first.json
qkok-film -c config.local.yaml --scene random --random-id 42 --report film-random.json
qkok-film -c config.local.yaml --scene closing --report film-end.json
```

한 실행 안에서 `--scene`은 같은 이름을 중복 지정할 수 없습니다. `closing`은 마지막에만 둡니다. `--scene entry`로 입장 확인만 할 수 있습니다. `--scene announcement --first-id 41`은 이미 발표된 결과도 조회합니다. `random`은 응모부터 추첨 결과 조회까지 포함합니다. 이미 추첨된 경품에서는 발화를 건너뜁니다.

**터미널에 한 글자를 입력하고 Enter를 누릅니다.** `n`은 화면 확인 대기에서만 다음으로 넘어갑니다. 미리 누른 입력은 저장하지 않습니다. `p`는 새 입장 시작·장면 발화·발표 조회를 멈추고 `r`은 이어서 진행합니다. 이미 시작된 작업, 소켓 수신, 하트비트, 상태 감시와 질문 관측은 계속됩니다. 서버의 행사 시계와 JWT는 멈추지 않습니다. `q` 또는 Ctrl+C로 중단하면 연결을 정리하고 부분 집계를 남깁니다. 창을 강제 종료하면 보고서를 잃을 수 있습니다.

| 장면 | 진행자와 실제 참여자가 확인할 작업 |
| --- | --- |
| entry → chat | 가상 전원 구독 승인 후 입장 화면을 확인합니다. 실제 참여자가 채팅을 보내 외부 발화 수가 올라가는지 봅니다. |
| questions → clusters | 실제 사람이 “큐콕 소스 코드를 외부에도 공개하실 예정인가요?”라고 보냅니다. n으로 가상 질문을 보낸 뒤 호스트와 해당 사용자의 내 질문에서 편입을 확인할 때까지 기다립니다. |
| answer → encore | 호스트가 직접 답변을 시작합니다. 실제 참여자의 기기 배너를 확인하고 n으로 후속 질문을 보냅니다. 답변 완료 후에만 재질문을 시작합니다. |
| first | **먼저 n**으로 대기를 시작합니다. OPEN 대기 안내 후 호스트가 시작합니다. 시작을 확인한 오른쪽 참여자가 한 번 응모합니다. OPEN 관측 5초 후에도 열려 있으면 가상 채팅을 시작합니다. 서버 OPEN 전에는 n을 다시 눌러도 가상 응모가 시작되지 않습니다. |
| announcement → celebrate | 선착순 CLOSED를 확인해 자동 조회합니다. 두 장면 first와 announcement를 연속 지정하면 발화가 끝나기 전에도 마감을 관측합니다. 오른쪽 참여자의 당첨 알림 → 내 당첨 → 테스트 쿠폰 열기 → 수령 확인 → 수령 상태 재조회를 녹화합니다. 미당첨이면 새 회차에서 다시 촬영합니다. `celebrate`가 있는 대본에서만 수령 확인 뒤 n을 누릅니다. |
| random | 호스트가 실제 응모를 확인하고 마감 안내 후 직접 마감합니다. CLOSED 뒤 서버 추첨 DRAWN까지 기다리고 현황판과 내 당첨을 확인합니다. |
| closing | 마지막 인사를 마친 뒤 안내에 맞춰 호스트가 실제 행사 종료를 누릅니다. 서버 종료 확인 후 집계를 확인합니다. |

## 조절과 재촬영

[film.example.yaml](../film.example.yaml)을 같은 디렉터리의 `film.local.yaml`로 복사한 뒤 `--script film.local.yaml`을 추가합니다. 시드와 일반 채팅 표본은 `config.local.yaml`, 장면별 설정은 촬영 파일에서 가져옵니다. 일반 live용 총 발화율·시간·질문 비율은 사용하지 않습니다.

다음 상한과 예시는 기본 Python 엔진 기준입니다.

- 대화 장면은 `count`건을 `seconds`초로 나눕니다. `speakers`와 실제 인원, 건수 중 작은 수만큼 임의 선정해 순환합니다. 초당 10건 이하, 개인 간격 1.3초 이상입니다. `question_ratio`는 건수에 곱해 반올림합니다. 준비된 질문 수보다 많으면 시작하지 않습니다.
- `first.ratio`와 `announcement.ratio`는 가상 참여자 수의 비율입니다. 반올림 후 최소 1명입니다. 예시에서는 절반이 참여합니다. 첫 발화 지연은 `first.delay_seconds`, 집중 시간은 각 `seconds`입니다. 선착순은 초당 평균 최대 200명, 250ms 단위입니다. 조회는 초당 100명까지입니다. 1,000명으로 늘리면 기본 조회 500명에 최소 5초가 필요합니다.
- 12명 기능 확인 → 50~100명 실제 모델·녹화 확인 → 500명 촬영 순서로 진행합니다. 기본 Python 엔진은 한 방 최대 1,000명입니다. Go 촬영은 평시 10,000명, 선착순 2,500명까지 별도로 설정할 수 있습니다. 기존 실측에서 1,000명 버스트의 편차가 컸기 때문입니다. 더 큰 성능 시험은 별도 환경에서 `qkok-load`를 사용합니다.
- 로그인 잔여 시간은 발급 파일에서 가장 빠른 만료 기준입니다. 연결·장면의 예상 최소 시간도 부족하면 시작을 거절합니다. 120초 이하면 경고하고 만료 직전에는 중단합니다. 호스트 대기까지 15분을 넘길 가능성이 있으면 질문과 경품을 나누세요. 대기 중 q로 종료하고 같은 LIVE 행사에 **새로 발급한** 파일로 남은 장면만 실행합니다. 소켓을 유지한 채 파일만 바꿔도 갱신되지 않습니다.
- 질문 대조는 같은 실행에서 보낸 표본 기준입니다. 재발급 후 `--scene clusters`만 쓰면 기존 질문의 현황을 한 번 합산하며 이전 발화의 지연을 복원하지 않습니다. 경품을 처음부터 재촬영하려면 새 회차 이름으로 [회차 준비](../tools/local/README.md#5-한-회차-준비)를 반복합니다. 기존 당첨·쿠폰·질문과 DB를 덮어쓰지 않습니다.

## 종료 후

- [ ] `mode=mixed_film` 보고서와 실제 화면을 대조합니다. `finished`는 실행 완료를 뜻합니다. AI 성공, Push 표시, 당첨을 보증하지 않습니다. `skipped_closed`는 마감을 확인해 생략한 가상 발화입니다. Go에서는 이 경우 성공으로 집계하지 않습니다. `push=not_measured`는 기기에서 직접 확인합니다.
- [ ] 개인 접수, 외부 발화, 누락·중복·역순, 지연을 확인합니다. 대시보드는 약 2초 간격의 실제 발화율과 누적 지연 p50/p95/p99(ms)를 표시합니다. CPU는 평균 코어 수이고 RSS는 표본 최대입니다. 추가 측정은 `--api-pid`, `--chat-pid`, `--persister-pid`, `--classifier-pid`, `--proxy-pid`에 실제 PID를 지정하세요. 프록시 파일 한도 사전 점검에는 해당 PID가 필요합니다.
- [ ] `unconfirmed`, `unmatched_sequences`, `missing` 또는 중복·역순이 있으면 해당 회차를 정상으로 판단하지 않습니다. 종료 코드 1은 실행·전달·관측 오류, 2는 설정 오류, 130은 중단입니다. 저속으로 새 파일에 재시도하세요.
- [ ] 서버에서 [경품 읽기 전용 감사 PR](https://github.com/ssafy16-team12/qkok-traffic-generator/pull/62)의 도구로 대조합니다. 화면에서 확인한 실제 알림, 쿠폰 지급·열람·수령 상태, 진행 중인 질문은 별도로 기록합니다. 촬영물을 공유하기 전에 개인정보와 쿠폰을 확인하고 로그인 파일을 안전하게 폐기하세요.
