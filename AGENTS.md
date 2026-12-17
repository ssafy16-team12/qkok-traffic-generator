# 큐콕 트래픽 제너레이터 개발 지침

- 이 도구는 큐콕의 실시간 채팅과 AI 질문 군집화 시연 및 통합 검증을 지원한다. 큐콕의 API 또는 인증 계약을 연동하기 전에 서비스 저장소의 구현과 문서를 확인한다. 공유 인터페이스를 바꿔야 하면 담당자와 합의한다. [큐콕 서비스 저장소](https://github.com/ssafy16-team12/qkok)
- [큐콕 기여 안내](https://github.com/ssafy16-team12/qkok/blob/develop/CONTRIBUTING.md)에 따라 독립 기능마다 이슈와 PR을 하나씩 연다. 이슈에 관련 기능 명세 ID, 구현 범위와 검증 방법을 기록한다. 제목에 도메인을 붙이고 이슈와 PR에 같은 도메인 라벨을 적용한다. 우선순위와 담당자는 팀이 정한 경우에만 지정한다.
- 예를 들어 `[TEST] 시연 리허설` 이슈 번호가 1이면 작업 ID는 `TEST-1`, 브랜치는 `feat/TEST-1-chat-rehearsal`, 커밋은 `feat(test): [TEST-1] 리허설 구현`, PR 제목은 `[TEST-1] 시연 리허설`로 작성한다. PR 본문에 실제 이슈 번호를 `Closes #1`처럼 한 줄로 적는다. 기본 브랜치가 main이면 develop 병합 후 이슈 종료 여부를 별도 확인한다.
- 최신 develop에서 분기해 develop 대상으로 PR을 연다. Codex 자동 리뷰를 확인하고 지적 사항은 검증 후 후속 커밋으로 반영한다. CI 통과, 작성자 외 팀원 한 명 이상의 승인, 리뷰 지적 해결 후 일반 PR은 Squash Merge한다. 배포 PR은 develop에서 main으로 Merge Commit을 사용한다. main과 develop에 직접 푸시, 강제 푸시 또는 삭제를 하지 않는다.
- 문서와 커밋은 한국어로 작성하고 Conventional Commits를 따른다. Python은 UTF-8, LF, 공백 4칸, 함수와 변수는 snake_case, 클래스는 PascalCase를 사용한다.
- 실제 기능을 추가할 때 변경 범위에 맞춰 테스트하고, PR에 실행한 테스트와 확인하지 못한 범위를 남긴다. 큐콕으로 트래픽을 보내기 전에 사용자가 지정한 시연 또는 통합 검증 환경과 대상 범위를 확인한다.
- JWT, 서명 개인키, API Key 및 운영 자격증명은 커밋하지 않는다. 예시에는 가상의 데이터와 빈 시크릿 값만 사용한다.
