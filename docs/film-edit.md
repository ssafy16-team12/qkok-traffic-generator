# 호스트와 참여자 동시 촬영

[2쪽 촬영 큐시트 PDF](film-cues.pdf) · [시나리오와 90초 축약안](film-storyboard.md) · [서버와 계정 준비](../README.md#go로-대규모-촬영하기) · [진행 신호](filming.md)

촬영 담당자가 세 명령을 실행합니다. `qkok-record`는 두 화면을 같은 프레임에 담고 `qkok-film --take`는 장면과 실측값을 기록합니다. 녹화가 끝나면 `qkok-edit`로 영상 아래에 필요한 수치만 붙입니다. OBS나 터미널 화면 녹화는 필요 없습니다. 브라우저 조작과 최종 컷 연결, 내레이션, 민감 정보 마스킹은 별도 작업입니다.

## 1. 촬영 영역 확인

- 같은 Linux PC, 같은 부팅 세션과 사용자 계정에서 녹화와 제너레이터를 실행합니다. 전용 로컬 X11 데스크톱이 필요합니다. Wayland와 Windows 바탕화면, WSLg, 원격 X11, LAN 분산 녹화는 지원 범위 밖입니다.
- Python 3.12 환경에서 저장소 루트를 열고 아래 도구를 설치합니다. Debian 계열 기준 FFmpeg 6 이상에서 x11grab, libx264, libass와 한글 글꼴을 확인합니다. 합성은 다른 컴퓨터에서도 완성된 회차 폴더 전체를 사용해 진행할 수 있습니다.
- 호스트와 참여자를 각각 별도 프로필로 로그인합니다. **왼쪽 호스트 900×900, 오른쪽 참여자 900×900**을 가로로 붙입니다. 화면 배율 100%에서 브라우저 내용이 두 정사각형에 모두 들어오게 맞춥니다. 좌표는 실제 픽셀입니다. 두 화면 사이에 창 테두리나 빈칸이 들어가지 않아야 합니다.
- 앞을 가린 창과 마우스, 팝업도 그대로 찍힙니다. 주소 표시줄, 실제 코드, 로그인, 개발자 도구, 터미널은 밖에 두고 개인 알림을 끕니다. 시연용 알림만 허용하고 배너가 영역 밖에 뜨면 앱 수신함을 촬영합니다. **자동 가림이나 오디오 녹음은 없습니다.** 공개 전 프레임별로 계정, 코드, 바코드, 서명 주소를 확인합니다.

```bash
source .venv/bin/activate
python -m pip install -e .
sudo apt-get install ffmpeg fonts-noto-cjk
ffmpeg -hide_banner -devices | grep x11grab
ffmpeg -hide_banner -encoders | grep libx264
ffmpeg -hide_banner -filters | grep ' ass '
fc-match 'Noto Sans CJK KR'
mkdir -p -m 700 film-takes
# 본 촬영 전 5초 시험. 화면 좌상단이 0,0일 때의 예입니다.
qkok-record film-takes/check01 --x 0 --y 0 --side 900 --seconds 5
qkok-edit film-takes/check01 film-takes/check01.mp4 --dashboard off
```

테스트 영상의 양쪽 경계와 한글을 확인합니다. 디스크 여유와 CPU 사용률도 살펴봅니다. 25fps로 요청하지만 지연으로 프레임이 빠질 수 있습니다. 부하 측정 회차와 녹화 회차를 구분하고 프레임 손실이 크면 인원이나 해상도를 낮춥니다. `--side`는 320~2160 사이 짝수입니다. 전체 너비는 그 두 배입니다.

## 2. 한 회차씩 녹화

매번 새 폴더 이름으로 진행합니다. 서버 설정의 행사 회차와 파일 이름을 함께 메모합니다. 아래는 A 회차 예시입니다. **왼쪽과 오른쪽 화면이 모두 준비된 후** 첫 터미널에서 실행합니다.

```bash
qkok-record film-takes/a01 --x 0 --y 0 --side 900 --seconds 900
```

‘양쪽 화면 녹화 중’ 안내가 뜨면 두 번째 터미널에서 같은 가상 환경을 활성화하고 아래 명령을 실행합니다. 첫 터미널은 계속 열어 둡니다.

```bash
source .venv/bin/activate
qkok-film -c config.local.yaml --engine go --script film.large.yaml \
  --scene entry --scene chat --take film-takes/a01 --report film-takes/a01/report.json
```

- A는 전원 구독 뒤 n과 Enter, 채팅 준비 후 다시 n과 Enter를 누릅니다. B와 F는 각각 새 행사와 새 녹화를 시작합니다. 아래 예시의 41, 42는 실제 경품 ID로 바꿉니다. B는 `first`에서 n을 먼저 누르고 OPEN 대기 안내 뒤 호스트가 시작합니다.
- B에서는 오른쪽 참여자가 OPEN 확인 직후 먼저 응모합니다. 제너레이터가 5초 대기 후 가상 발화를 시작합니다. `qkok-film`이 먼저 종료돼도 **같은 참여자의 당첨 알림 → 내 당첨 → 테스트 쿠폰 열기 → 수령 확인 → 수령 상태 재조회**까지 녹화를 유지합니다.
- 각 회차의 마지막 화면과 보고서의 최종 상태를 모두 확인하고 **2초를 더 남긴 뒤 첫 터미널에서 Ctrl+C**로 녹화를 저장합니다. 기본 상한은 900초, 설정 범위는 1~3600초입니다. 녹화 상한은 로그인 유효시간을 연장하지 않습니다. 화면 잠금, 절전, 시계 변경을 피합니다. 편집 중 서버를 계속 켜 둘 필요는 없습니다.

```bash
# B · 별도 녹화 명령 qkok-record film-takes/b01 실행 후
qkok-film -c config.local.yaml --engine go --script film.large.yaml \
  --scene entry --scene first --first-id 41 --scene announcement \
  --take film-takes/b01 --report film-takes/b01/report.json

# F · 별도 녹화 명령 qkok-record film-takes/f01 실행 후
qkok-film -c config.local.yaml --first-id 41 --random-id 42 \
  --take film-takes/f01 --report film-takes/f01/report.json
```

## 3. 실측 합성과 검수

```bash
qkok-edit film-takes/a01 film-takes/a01.mp4
# 예시 구간. 실제 원본의 초 단위 시작·끝으로 바꿉니다.
qkok-edit film-takes/b01 film-takes/burst.mp4 --start 55.2 --end 63
# 당첨 알림과 수령 장면은 하단 수치 없이 내보냅니다.
qkok-edit film-takes/b01 film-takes/claim.mp4 --start 63 --end 80 --dashboard off
qkok-edit film-takes/f01 film-takes/answer.mp4 --start 120 --end 135 --dashboard off
```

출력은 **1920×1080 H.264 MP4**입니다. 두 화면에 동일한 원본 구간을 적용합니다. 후편집에는 영상 위아래 여백을 사용해 앱 내용을 가리지 않습니다. 원본과 출력 모두 덮어쓰지 않습니다. 하단이 필요 없는 구간은 `--dashboard off`로 양쪽 화면과 역할만 남깁니다.

| 자동 표시 시점 | 하단 지표와 해석 |
| --- | --- |
| 입장 | 목표와 실제 입장, 구독 승인 누계를 따로 표시합니다. 현재 연결 수와 구분합니다. |
| 평시 채팅·선착순 | 가상 발화, 개인 접수, 거절, 미확인, 방 수신 합계입니다. 한 건을 가상 구독자 100명이 받으면 수신은 100건입니다. 당첨 수와 저장 여부는 별도로 대조합니다. |
| 질문·묶음 | 추적 중인 가상 질문이 있을 때만 추적 수, 편입 수, 관측한 묶음 수를 표시합니다. 호스트가 보는 전체 질문 수나 모델 정확도로 해석하지 않습니다. |
| 답변·발표·랜덤·종료 등 | 지표를 숨깁니다. 실제 앱의 알림과 당첨 내역을 보여 줍니다. |

`screen.mkv`의 첫 프레임과 `record.json`의 단조 시각을 맞춥니다. `timeline.jsonl`은 약 0.5초마다 각 엔진이 마지막으로 확인한 누적 수치를 기록합니다. 장면을 넘겨도 같은 회차의 누적값은 유지됩니다. Go 조회와 질문 관측 주기만큼 늦을 수 있습니다. 일시정지 중인 표본과 다음 표본 없이 2초가 지난 구간은 숨깁니다. 개별 프레임의 응답 지연이나 모델 처리 시간은 이 영상으로 측정하지 않습니다.

영상 태그와 회차 ID가 다르거나 녹화가 실패하면 편집을 중단합니다. 타임라인이 없거나 중단·실패했거나 마지막 관측 전 녹화가 끝났다면 자동 합성이 거부됩니다. 숫자를 보충하지 말고 원인을 확인해 새로 촬영합니다. 소개 화면처럼 측정이 없는 정상 녹화는 `--dashboard off`로 편집합니다. `report.json`으로 발화 계획과 실제 접수·수신·누락을 대조하고 원본과 측정 파일은 비공개로 보관합니다. 최종 편집에는 검수한 MP4만 사용합니다.
