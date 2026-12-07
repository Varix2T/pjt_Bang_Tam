# 방구석 탐험대

> “친구와 둘이 할 수 있는 잔잔한 게임”처럼, 원하는 플레이 경험을 일상적인 말로 검색하는 인디 게임 추천 서비스입니다.

## 프로젝트 소개

함께 플레이할 수 있는지, 분위기가 내 취향에 맞는지 알아보려면 여러 게임의 설명을 일일이 읽어야 합니다. 방구석 탐험대는 사용자가 원하는 조건을 문장으로 입력하면 게임 설명과 태그에서 근거를 찾아 후보를 좁힙니다. 추천 카드를 선택하면 상세 화면에서 가격과 플레이 정보를 확인할 수 있습니다. [기획·기능 자료](광주1반_11조_인디게임_추천_서비스.docx)

![게임 추천 조건을 문장으로 입력하고 추천 목록에서 To the Moon 상세 화면을 여는 과정](docs/images/demo.gif)

## 주요 기능

- **자연어 추천** — 로그인한 뒤 플레이 인원, 분위기와 같은 조건을 한 문장에 담아 검색합니다. 추천 결과에서 각 게임이 선택된 이유를 확인할 수 있습니다.
- **게임 탐색** — 홈에서 할인·신작 게임을 발견하고, 상세 화면에서 가격, 스크린샷, 영상을 확인합니다.
- **찜과 커뮤니티** — 관심 있는 게임을 찜하고 후기나 파트너 모집 글을 남깁니다. 프로필에서는 찜 목록과 활동 메달을 확인할 수 있습니다.

## 담당 역할

**김채원 · 백엔드 및 AI 추천 개발**

### 게임 카탈로그와 API 연결

Django REST Framework로 게임 데이터를 웹 화면에 전달하는 API를 구성하고, 프론트엔드에서 사용하는 주소와 응답 필드를 맞췄습니다. 외부에서 수집한 게임 정보를 DB에 적재하고, 새 개발 환경에서도 같은 카탈로그로 시작할 수 있도록 초기 데이터(fixture)를 정리했습니다.

### 자연어 검색의 후보 선별과 추천 근거

사용자가 입력한 문장에서 필수 조건과 선호를 나누고, 게임 설명과 태그에서 후보별 근거를 찾는 추천 흐름을 구현했습니다. 검색어와 비슷한 단어가 있어도 실제 플레이 조건이 맞지 않는 사례를 점검하고, 같은 검색 경로가 서비스 API에서도 쓰이도록 연결했습니다. [추천 검색 개선과 검증 기록](docs/TROUBLESHOOTING_AND_PORTFOLIO.md)

## 기술 스택

| 영역 | 기술 | 사용 목적 |
| --- | --- | --- |
| 웹 | Vue 3, Pinia, Vue Router, Axios | 탐색 조건과 로그인 상태 관리, 화면 전환, API 호출 |
| 서버·데이터 | Django 5.2, Django REST Framework, SQLite | 게임·회원·커뮤니티 API와 게임 카탈로그 저장 |
| 추천·수집 | SSAFY GMS, RAWG, Steam, YouTube | 검색 의도 해석, 게임 정보·가격·영상 보강 |

## 아키텍처 특징

`Vue 탐색 화면 → Django 추천 API → 검색 의도 추출 → SQLite 후보 조회 → 조건별 근거 검증 → 결과 정렬`

- **필수 조건과 선호를 구분합니다.** 예를 들어 ‘2인 협동’이 꼭 필요하다면 게임 설명에서 그 근거를 먼저 확인합니다. 분위기 등 추가 선호는 통과한 후보의 순위를 정하는 데 씁니다. [검색 개선 과정과 평가 기록](docs/TROUBLESHOOTING_AND_PORTFOLIO.md)
- **상세 정보와 영상의 로딩 시점을 나눕니다.** 게임 정보를 먼저 표시하고 영상은 별도 API로 조회합니다. 한 번 찾은 영상은 DB에 저장해 다음 방문에 재사용합니다. [백엔드 구조와 데이터 수집](backend/back_README.md)

## 저장소 구조

```text
backend/
  config/            Django 설정과 URL 진입점
  games/             카탈로그, 게임 데이터와 수집 명령
  recommendations/   의도 추출, 후보 검증, 추천 API
  accounts/          회원·메달·알림
  community/         게시글과 댓글
  wishlists/         찜 목록
frontend/src/        Vue 화면, 상태 저장소, API 클라이언트
docs/                검색 품질과 데이터 동기화 개선 기록
```

화면별 구성은 [프론트엔드 안내](frontend/front_README.md), 일정과 설계 자료는 [팀 프로젝트 노션](https://app.notion.com/p/Notion-361088fa848f804c87d3fafcf6ffc7d7)에 정리되어 있습니다.

## 실행 방법

1. Python 3과 Node.js 24.12 이상을 준비하고 `git clone https://github.com/Varix2T/pjt_Bang_Tam.git`으로 복제합니다.
2. **백엔드** — PowerShell에서 아래 명령을 실행합니다.

   ```powershell
   cd pjt_Bang_Tam/backend
   python -m venv .venv
   .\.venv\Scripts\python -m pip install -r requirements.txt
   .\.venv\Scripts\python manage.py migrate
   .\.venv\Scripts\python manage.py loaddata games medals
   .\.venv\Scripts\python manage.py runserver
   ```

3. **프론트엔드** — 새 터미널에서 저장소의 `frontend/`로 이동해 `npm ci`, `npm run dev`를 차례로 실행하고 `http://localhost:5173`을 엽니다.

기본 게임 탐색은 키 없이 사용할 수 있습니다. **AI 추천**은 개인 발급 `GMS_API_KEY`와 `GMS_BASE_URL`, `GMS_MODEL`, `RECOMMEND_USE_LLM=True`를 `backend/.env`에 설정한 뒤 백엔드를 다시 시작합니다. 새 게임·영상을 수집할 때는 각각 개인 [RAWG 키](https://rawg.io/apidocs)와 [YouTube 키](https://developers.google.com/youtube/data/getting-started)를 사용합니다. [환경변수 안내](backend/back_README.md)
