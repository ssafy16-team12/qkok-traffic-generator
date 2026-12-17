# 큐콕 트래픽 제너레이터

콕콕콕 팀의 큐콕 시연 및 통합 검증을 위한 Python CLI 프로젝트입니다. YAML로 시연 시나리오를 선택하고, 가상 참여자가 보내는 채팅과 질문을 정의할 예정입니다. 시나리오는 큐콕의 실시간 채팅과 AI 질문 군집화를 확인하는 데 사용합니다. [큐콕 서비스 저장소](https://github.com/ssafy16-team12/qkok)

현재는 개발 환경과 설정 예시가 준비된 상태입니다. CLI와 시나리오 실행기는 후속 작업에서 구현합니다.

## 로컬 개발 준비

저장소를 클론한 뒤 루트에서 Python 가상환경을 만듭니다.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

```bash
python3 -m venv .venv
source .venv/bin/activate
```

| 경로 | 용도 |
| --- | --- |
| `src/qkok_traffic_generator/` | Python CLI와 실행 로직이 들어갈 패키지 |
| `config.example.yaml` | 실행 설정의 예시 |
| `scenarios/` | 시연용 채팅 및 질문 시나리오 |
| `.env.example` | 로컬 환경 변수 이름을 확인하는 예시 |
| `tests/` | CLI, 설정, 시나리오 및 연동 테스트 위치 |
| `AGENTS.md` | 개발과 AI 협업 규칙 |

실제 접속 정보는 `.env`에 두고, 개인 실행 설정은 `config.local.yaml`에 둡니다. 예시 YAML의 값과 필드는 구현 시 확정합니다. 공용 시나리오에는 가상 참가자와 예시 질문을 사용합니다.
