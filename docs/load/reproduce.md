# 한 방 1만 명 비교 실험 재현

실험에서는 [큐콕 cf5a7c3](https://github.com/ssafy16-team12/qkok/tree/cf5a7c34a20e6b2e77a8977743f1534ad18dc401)의 API·Chat·Persister·Classifier를 한 프로세스씩 실행했습니다. 이후 추가된 [큐콕 load 환경 준비](https://github.com/ssafy16-team12/qkok/blob/8d0a921e7589cabf463817328e03c5c68a3b1e12/infra/demo/README.md)에서도 같은 백엔드 코드를 사용합니다. 이 실험은 별도 DB·Redis·JWT 발급기와 전용 LIVE 행사 한 곳을 준비해 실행했습니다. 외부 모델, AWS, 푸시, 쿠폰, 호스트 화면은 사용하지 않습니다.

## 비교 조건

- Linux x86_64 한 환경에서 전체 프로세스가 CPU 4코어 상당, 메모리 16GiB를 공유합니다. Java 21 각 역할은 `-XX:ActiveProcessorCount=2`로 실행합니다. 최대 힙은 API 768, Chat 3,072, Persister와 Classifier 각각 512 MiB입니다. Chat에 `SERVER_TOMCAT_MAX_CONNECTIONS=13000`을 지정했습니다. PostgreSQL 16(pgvector)과 Redis 7.4(AOF everysec)를 사용했습니다.
- Python 3.12.14, aiohttp 3.14.5, Go 1.26.12, Gorilla WebSocket 1.5.3입니다. [설치](go.md) 후 동일한 [단계 설정](../../scale.example.yaml)과 로그인 파일의 앞 N명을 사용하세요. 모든 계정은 합성 사용자입니다. 실험을 반복해도 참여 이력은 유지합니다. 한 회차가 끝나면 소켓 회수와 저장 완료를 확인한 뒤 다음 회차를 시작합니다.
- 프로세스당 파일 한도는 16,384입니다. 단일 프록시는 1만 연결의 양방향 소켓 2만 개를 열 수 없어 두 실행기 모두 같은 Nginx 1.26.3 워커 4개로 측정했습니다. 이 설정은 촬영용 Caddy와 같은 포트를 사용합니다. 촬영 환경을 먼저 종료하세요.

## 로컬 프록시

프록시 계정에서 저장소 루트를 시작점으로 다음과 같이 준비합니다. [인증서 안내](../../tools/local/README.md)에 따라 mkcert의 로컬 CA를 준비하세요. 실제 실험은 전용 localhost 인증서를 신뢰했고 TLS 인증서 검증을 유지했습니다. 프록시 비밀키와 JWT 서명키는 클라이언트에 전달하지 않습니다.

```bash
umask 077
export LOAD_PROXY="$(mktemp -d)"
mkdir "$LOAD_PROXY/temp"
cp docs/load/nginx-load.conf "$LOAD_PROXY/nginx.conf"
cd "$LOAD_PROXY"
mkcert -cert-file localhost.crt -key-file localhost.key localhost
ulimit -Sn
nginx -p "$LOAD_PROXY/" -c nginx.conf -t -e /dev/null
nginx -p "$LOAD_PROXY/" -c nginx.conf -e /dev/null
```

[설정 예제](nginx-load.conf)는 API와 WebSocket만 로컬에 연결합니다. 별도 터미널에서 프록시 디렉터리의 `nginx.pid`로 마스터를 확인하고 `pgrep -P "$(cat nginx.pid)"`로 워커를 찾습니다. 각 워커에서 `/proc/<PID>/limits`와 `/proc/<PID>/fd`를 확인합니다. 워커별 기존 FD에 연결 14,000개와 여유 128개를 더해도 한도 이내인지 점검합니다. Chat과 생성기도 각각 기존 FD 외에 예정 인원과 여유 128개를 수용해야 합니다. 워커가 여러 개인 경우 한 프로세스에 전체 필요량을 적용하는 `--proxy-pid`는 생략하고 각 워커를 따로 관측합니다.

## 실행

[발급 안내](../../tools/issuer/README.md)에 따라 부하 시험 전용 사용자 10,000명을 준비합니다. 생성기 전용 계정에서 `config.local.yaml`에 전용 행사 코드, `https://localhost:58443`, `participant_count: 10000`을 지정합니다. 사설 CA는 공개 인증서 경로를 `SSL_CERT_FILE`에 설정합니다. 서버가 출력한 실제 PID를 환경 변수에 넣고 Bash에서 한 번에 한 명령씩 실행하세요.

```bash
pids=(--api-pid "$API_PID" --chat-pid "$CHAT_PID" --persister-pid "$PERSISTER_PID" --classifier-pid "$CLASSIFIER_PID")
qkok-load -c config.local.yaml "${pids[@]}" --engine python --profile normal --stage 1 --report py-normal-1.jsonl
qkok-load -c config.local.yaml "${pids[@]}" --engine go --profile normal --stage 1 --report go-normal-1.jsonl
```

- 각 엔진에서 `--stage`를 한 단계씩 올리고 결과 파일은 매번 새 경로로 지정합니다. `--to-stage`로 연속 실행할 때에도 로그인 수명 15분을 고려해 구간을 나누세요. 예를 들어 1~4단계 후 서버에서 다시 발급하고 5단계부터 진행합니다. 단계를 건너뛰기 전에 자원·이전 실패 원인과 정리 상태를 먼저 확인하세요.
- 버스트는 `--profile first-come`으로 다시 1단계에서 시작합니다. 연결 수만 같아도 전파량은 크게 달라집니다. 목표 미달이나 수신 누락이 발생하면 확대를 멈추고 앞 단계로 돌아가세요.
- DB 읽기 권한이 있는 담당자는 각 구간 직후 아래 쿼리로 격리 행사 누적값을 확인합니다. `psql`의 `event_id`에 실제 행사 번호를 지정합니다. 채팅·접수 순번·메시지 ID의 고유 개수와 마지막 순번, DB 커서, Redis의 `room:{행사번호}:seq`를 대조합니다. 저장 확인은 클라이언트의 개인 응답·전원 수신 판정과 별개입니다.

```sql
BEGIN READ ONLY;
SELECT count(*), count(DISTINCT chat_seq), count(DISTINCT client_msg_id), max(chat_seq)
  FROM chat_messages WHERE chat_room_id = :event_id;
SELECT last_chat_seq FROM room_cursor WHERE chat_room_id = :event_id;
COMMIT;
```
