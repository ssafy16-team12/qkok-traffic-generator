# 큐콕 트래픽 제너레이터

콕콕콕 팀의 [큐콕](https://github.com/ssafy16-team12/qkok) 발표 영상용 채팅 리허설 도구입니다. Python 3.12와 터미널에서 실행합니다.

**현재는 오프라인에서 시연 순서를 확인할 수 있습니다.** `live`는 설정을 읽거나 연결하기 전에 종료 코드 2로 중단합니다. 리허설은 실제 채팅 접수나 AI 분류 결과를 생성하지 않습니다.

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

## 설정 바꾸기

[config.example.yaml](config.example.yaml)을 `config.local.yaml`로 복사한 뒤 `qkok-traffic preview -c config.local.yaml`로 확인합니다. 시나리오 파일 경로는 설정 파일을 기준으로 해석합니다.

| 항목 | 의미 |
| --- | --- |
| `base_url`, `join_code` | 격리된 HTTPS 출처와 영문·숫자 참여 코드입니다. 셸 환경 변수 `QKOK_BASE_URL`이 있으면 주소를 덮어씁니다. .env 파일을 자동으로 읽지 않습니다. |
| `participant_count` | 발화에 참여할 수 있는 인원 1~200명 |
| `connections_per_second` | 초당 연결 시작 예정 수 0.1~10 |
| `messages_per_second` | 전체 초당 전송 상한 0.1~10 |
| `duration_seconds` | 연결 준비 이후 채팅 시간 1~1800초 |
| `question_ratio` | 질문 목표 비율 0~1. 나머지는 일반 채팅입니다. |
| `seed` | 같은 설정과 시나리오에서 시간표를 재현하는 정수 |
| `scenario`, `expected_clusters` | [발화 문장](scenarios/demo.example.yaml)과 [검증용 정답](scenarios/expected_clusters.yaml) |

설정 상한은 리허설용입니다. 서비스 수용량은 측정하지 않았습니다. 사용자별로 한 번 발화하면 1.3~3.7초간 쉬며, 가능한 사람이 없으면 다음 발화를 늦춥니다. 일반 문장은 목록을 섞어 한 바퀴씩 사용합니다. 질문은 파일 순서대로 한 번씩만 사용합니다. 질문을 소진하면 일반 채팅으로 채우며 비율이 1이면 더 이상 발화하지 않습니다.

## 촬영 준비

1. `preview`로 질문별 참여자와 노출 시각을 점검합니다. 질문 ID는 두 YAML에 같은 키로 한 번씩 기록합니다. 한 문장은 1~500자입니다.
2. `rehearse`로 진행 멘트를 맞춥니다. 기본 예시에서 1초, 5초, 13초에 서로 다른 참여자가 발표 자료를 묻습니다. 9초의 주차 질문은 단독 그룹을 기대합니다. 17초부터는 녹화본 질문도 나옵니다.
3. 실연동 버전에서는 호스트가 격리 행사에 입장하고 시작한 뒤, 서버 전용 도구에서 가상 사용자별 단기 로그인 쿠키를 일괄 발급합니다. 실제 계정과 운영 키를 사용하지 않습니다. YAML, 인자, 로그, Git 또는 화면 녹화에 쿠키를 남기지 않습니다.
4. 인증·입장과 구독이 확인되면 소수 참여자로 먼저 점검합니다. 채팅 전파와 개인 접수는 별도로 확인합니다. 실제 저장·분류 Worker와 실제 임베딩 모델을 확인하고 요청형 질문의 LLM 판별도 확인합니다. 로컬 고정 응답과 16차원 테스트 벡터는 군집 검증에서 제외합니다.
5. 호스트 질문 목록에서 대표 문구와 고유 질문자 수가 변하는 모습을 촬영합니다. 유사 질문을 모두 보내기 전에 해당 묶음을 답변 완료로 전환하지 않습니다. 개별 질문의 실제 그룹 ID를 대조할 수 없다면 군집 일치는 미검증으로 기록합니다. 분류 대기·실패는 독립 질문 성공으로 세지 않습니다.

## 연동을 열기 전 확인 사항

[서비스 SPEC](https://github.com/ssafy16-team12/qkok/blob/97293f2/docs/requirements/SPEC.md) 8~9장과 16~17장 기준입니다. 배포 커밋에서 다음 항목을 재검토하고 테스트를 통과한 뒤 실행 경로를 연결합니다.

- B 담당과 일괄 발급 결과 전달, 사용자별 만료·신원, CSRF 발급과 REST·CONNECT 헤더, 행사 입장 응답의 상태·역할을 확인합니다.
- A 담당과 허용 Origin, 구독 승인과 기준 순번, 접수 이벤트와 방 배치 JSON, 도배 제한을 확인합니다. 중복 방지 확인 전 무응답은 미확인으로 남깁니다.
- C·B 담당과 저장 완료 조건, 분류 작업과 질문별 조회 계약을 확인합니다. 채팅 본문은 `clientMsgId`와 `text`만 허용합니다. 검증용 기대 그룹은 전송하지 않습니다.
- 시연 환경 주소, 행사와 허용 트래픽을 확인합니다. Redis·DB에 직접 채팅을 쓰거나 군집 결과를 편집하지 않습니다.

## 개발 검증

```bash
python -m unittest discover -s tests -v
```

[개발 지침](AGENTS.md)에 따라 테스트 결과와 미검증 범위를 PR에 기록합니다.
