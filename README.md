# ZOO북로그 공개 페이지 (GitHub Pages용 폴더)

이 폴더의 파일만 **Public 저장소 루트**에 올린다. 앱 소스·`tool/.env`·`lib/secrets.dart`는 절대 올리지 않는다(이 폴더에는 키가 없다).

| 파일 | 용도 | 앱에 들어가는 주소 |
|---|---|---|
| `index.html` | 첫 페이지(링크 모음) | — |
| `privacy.html` | 개인정보처리방침 | `Secrets.privacyPolicyUrl` = `https://<계정>.github.io/<저장소>/privacy.html` |
| `terms.html` | 이용약관 | — |
| `popular.json` | 인기 도서 목록(매주 자동 갱신) | `Secrets.popularJsonUrl` = `https://<계정>.github.io/<저장소>/popular.json` |
| `popular_fetch.py` | popular.json을 만드는 스크립트(앱 저장소 `tool/popular_fetch.py`의 복사본) | — |
| `.github/workflows/weekly-popular.yml` | 매주 월요일 07:00(KST) 자동 갱신 | — |
| `.nojekyll` | Pages가 파일을 그대로 내보내게 함 | — |

## 매주 자동 갱신 (GitHub Actions)
- 매주 월요일 아침 Actions가 `popular_fetch.py`를 돌려 정보나루 최근 30일 인기대출 순위로 `popular.json`을 바꿔 커밋한다. Pages가 다시 배포되고, 앱은 7일 캐시라 **최대 7일 뒤** 반영된다.
- 정보나루 API 키가 없어도 정보나루 공개 CSV(국립중앙도서관 제공, 저작자표시)로 받는다.
- 저장소 비밀값(Settings › Secrets and variables › Actions), 둘 다 선택:
  - `KAKAO_REST_API_KEY`: 새로 순위에 든 책의 표지. 없으면 지난주에도 있던 책만 표지가 남는다.
  - `DATA4LIBRARY_KEY`: 해외 서버에서 공개 CSV가 막힐 때만 필요(정보나루 인증키).
- 받기가 깨지면 파일을 바꾸지 않고 실패로 끝난다 → 지난주 목록이 그대로 남고, GitHub이 실패 메일을 보낸다.
- 바로 돌리기: Actions 탭 › weekly popular › Run workflow.
- 공개 저장소에 60일 동안 활동이 없으면 GitHub이 예약 실행을 멈춘다. 매주 커밋이 생기므로 보통 멈추지 않는다.

## PC에서 손으로 갱신 (예비)
`reading_log\tool\update_popular.bat` 더블클릭 → 이 폴더가 새로 만들어진다(`READINGLOG_PAGES_REPO`에 저장소 폴더를 지정해 두면 복사·커밋·푸시까지).

방침 원본은 `docs/privacy.html`, 스크립트 원본은 `tool/popular_fetch.py`다. 원본을 고치고 배치 파일로 복사한다(테스트가 두 스크립트가 같은지 확인).
