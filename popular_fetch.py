"""인기 도서 목록 popular.json 만들기(M18 ②, PC에서 주 1회).

  python -I tool/popular_fetch.py                 # 정보나루 인기대출(최근 30일) + 카카오 표지 → docs/popular.json
  python -I tool/popular_fetch.py --out some.json
  python -I tool/popular_fetch.py --web --out assets/sample/popular.json   # 키 없이 정보나루 웹 CSV로 실제 순위(앱 번들)
  python -I tool/popular_fetch.py --sample        # 정보나루 키 없이: 손으로 고른 제목을 카카오로 찾아 assets/sample/popular.json

데이터 흐름: 정보나루 `loanItemSrch`(전체 + 장르 6종, 각 50권) → ISBN마다 카카오 책 검색(표지 URL·출판사·출간연도)
  (DATA4LIBRARY_KEY가 비었거나 --web이면 API 대신 정보나루 '인기대출도서' 화면의 공개 CSV 내려받기를 쓴다.
   화면의 세부주제는 2자리(81 = 한국문학)라 2자리로 200위까지 받고 CSV의 KDC 열로 3자리 장르(813 = 소설)만 남긴다.
   데이터 이용허락: 국립중앙도서관 제공, 저작자표시(BY) — 앱에 '출처: 도서관 정보나루'가 이미 나온다.)
→ `{updated_at, week_label, source, genres:[{id, name, items:[{rank, isbn13, title, author, publisher, year, pages, cover_url}]}]}`
→ GitHub Pages에 `popular.json`으로 올리면 앱이 7일마다 한 번 받는다(`Secrets.popularJsonUrl`).
  11-27: 공개 Pages 저장소의 GitHub Actions가 매주 월요일 이 스크립트를 돌려 popular.json을 바꿔 올린다
  (`docs/pages/.github/workflows/weekly-popular.yml`, 저장소 루트에는 이 파일의 복사본 `popular_fetch.py`).
  - 출력 파일이 이미 있으면 그 안의 표지·출판사를 ISBN으로 다시 쓴다(카카오 호출 절약, 카카오 키가 없어도 지난주 책은 표지 유지).
  - 장르마다 MIN_PER_GENRE권이 안 되면 파일을 쓰지 않고 실패로 끝난다(지난주 목록이 그대로 남고 앱은 캐시를 계속 보여 준다).

키는 환경변수(GitHub Actions 비밀값) → tool/.env 순으로 읽고, 카카오 키가 비면 lib/secrets.dart에서 읽는다(파일이 없으면 건너뜀).
채팅·문서에 키를 붙이지 않는다. 앱은 이 스크립트도, 정보나루 API도 직접 부르지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "도서관 정보나루"

# 장르 = 정보나루 KDC(한국십진분류) 매핑. kdc = 대분류 1자리, dtl_kdc = 세부 3자리. 여러 개면 합쳐 대출 수로 다시 정렬.
GENRES = [
    {"id": "all", "name": "전체", "params": [{}]},
    {"id": "novel", "name": "소설", "params": [{"dtl_kdc": "813"}, {"dtl_kdc": "843"}, {"dtl_kdc": "833"}, {"dtl_kdc": "863"}]},
    {"id": "essay", "name": "에세이", "params": [{"dtl_kdc": "814"}, {"dtl_kdc": "818"}, {"dtl_kdc": "844"}, {"dtl_kdc": "848"}]},
    {"id": "humanities", "name": "인문", "params": [{"kdc": "1"}, {"kdc": "9"}]},
    {"id": "business", "name": "경제경영", "params": [{"dtl_kdc": "320"}, {"dtl_kdc": "325"}, {"dtl_kdc": "327"}]},
    {"id": "selfhelp", "name": "자기계발", "params": [{"dtl_kdc": "199"}, {"dtl_kdc": "189"}]},
    {"id": "science", "name": "과학", "params": [{"kdc": "4"}]},
]
PER_GENRE = 50
MIN_PER_GENRE = 30  # 이보다 적으면 받기가 깨진 것으로 보고 파일을 쓰지 않는다.
# 11-26: 에세이 인기작 대부분이 818(한국 기타 문학, 잡문)에 분류돼 814만으로는 6권뿐이었다 → 818·848 추가.
# 어린이·학습서 제외: ISBN 부가기호 첫 자리 5(중고 학습)·6(초등 학습)·7(아동). 공공도서관 순위는 아동서가 많아
# 과학·인문 상위가 학습만화로 채워졌다(독서로그는 어른 독자 앱). 4(청소년)는 어른도 많이 읽어 남긴다.
CHILD_ADDCODE = ("5", "6", "7")

# --sample: 정보나루 키가 없을 때 쓰는 손 고른 제목(실제 책, 카카오로 ISBN·표지를 채운다).
SAMPLE_TITLES = {
    "novel": ["불편한 편의점 김호연", "아몬드 손원평", "파친코 이민진", "달러구트 꿈 백화점 이미예", "작별하지 않는다 한강",
              "소년이 온다 한강", "채식주의자 한강", "어서 오세요 휴남동 서점입니다 황보름", "구의 증명 최진영", "모순 양귀자"],
    "essay": ["나는 메트로폴리탄 미술관의 경비원입니다", "마흔에 읽는 쇼펜하우어 강용수", "내가 틀릴 수도 있습니다", "언어의 온도 이기주",
              "하마터면 열심히 살 뻔했다 하완", "모든 삶은 흐른다 로랑스 드빌레르", "어린이라는 세계 김소영", "슬픔의 방문 장일호",
              "보통의 존재 이석원", "무례한 사람에게 웃으며 대처하는 법 정문정"],
    "humanities": ["사피엔스 유발 하라리", "총 균 쇠 재레드 다이아몬드", "도둑맞은 집중력 요한 하리", "역사의 쓸모 최태성",
                   "지적 대화를 위한 넓고 얕은 지식 채사장", "정의란 무엇인가 마이클 샌델", "호모 데우스 유발 하라리",
                   "생각에 관한 생각 대니얼 카너먼", "공정하다는 착각 마이클 샌델", "죽음의 수용소에서 빅터 프랭클"],
    "business": ["세이노의 가르침", "돈의 속성 김승호", "부의 추월차선 엠제이 드마코", "부자 아빠 가난한 아빠 로버트 기요사키",
                 "트렌드 코리아 2026 김난도", "돈의 심리학 모건 하우절", "레버리지 롭 무어", "자본주의 EBS",
                 "돈 뜨겁게 사랑하고 차갑게 다루어라 앙드레 코스톨라니", "부의 인문학 브라운스톤"],
    "selfhelp": ["역행자 자청", "원씽 게리 켈러", "아주 작은 습관의 힘 제임스 클리어", "데일 카네기 인간관계론", "미움받을 용기 기시미 이치로",
                 "더 해빙 이서윤", "그릿 앤절라 더크워스", "몰입 황농문", "럭키 드로우 드로우앤드류", "타이탄의 도구들 팀 페리스"],
    "science": ["코스모스 칼 세이건", "이기적 유전자 리처드 도킨스", "물고기는 존재하지 않는다 룰루 밀러", "떨림과 울림 김상욱",
                "하늘과 바람과 별과 인간 김상욱", "정리하는 뇌 대니얼 레비틴", "침묵의 봄 레이첼 카슨", "엔드 오브 타임 브라이언 그린",
                "이토록 뜻밖의 뇌과학 리사 펠드먼 배럿", "열두 발자국 정재승"],
}


# ---------- 키 ----------
def load_env() -> dict[str, str]:
    import os

    env: dict[str, str] = {}
    f = ROOT / "tool" / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    # GitHub Actions: 저장소 비밀값이 환경변수로 들어온다(비어 있으면 무시).
    for k in ("DATA4LIBRARY_KEY", "KAKAO_REST_API_KEY"):
        if os.environ.get(k, "").strip():
            env[k] = os.environ[k].strip()
    secrets = ROOT / "lib" / "secrets.dart"
    if not env.get("KAKAO_REST_API_KEY") and secrets.exists():
        m = re.search(r"kakaoRestApiKey\s*=\s*'([^']*)'", secrets.read_text(encoding="utf-8"))
        if m:
            env["KAKAO_REST_API_KEY"] = m.group(1)
    return env


def load_prev(path: Path) -> dict[str, dict]:
    """지난번 popular.json의 ISBN → {cover_url, publisher, year, author}. 없거나 깨졌으면 빈 dict."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, dict] = {}
    for g in data.get("genres") or []:
        for it in g.get("items") or []:
            if it.get("isbn13") and it.get("cover_url"):
                out[it["isbn13"]] = {k: it.get(k) for k in ("cover_url", "publisher", "year", "author")}
    return out


def check(data: dict) -> None:
    """받은 목록이 정상인지(장르 7개, 장르마다 MIN_PER_GENRE권 이상). 아니면 파일을 쓰지 않고 실패."""
    names = [g["name"] for g in data["genres"]]
    short = [f"{g['name']} {len(g['items'])}권" for g in data["genres"] if len(g["items"]) < MIN_PER_GENRE]
    if len(names) != len(GENRES) or short:
        sys.exit(f"[중단] 목록이 이상해 파일을 쓰지 않습니다: 장르 {names}, 부족 {short}")


# ---------- HTTP ----------
def get_json(url: str, headers: dict[str, str] | None = None, retries: int = 2) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "reading_log popular_fetch", **(headers or {})})
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            if i == retries:
                raise
            print(f"  재시도 {i + 1}: {e}", file=sys.stderr)
            time.sleep(1.5)
    return {}


# ---------- 정보나루 ----------
def data4library(key: str, params: dict[str, str], start: dt.date, end: dt.date) -> list[dict]:
    q = {
        "authKey": key,
        "startDt": start.isoformat(),
        "endDt": end.isoformat(),
        "pageNo": "1",
        "pageSize": str(PER_GENRE),
        "format": "json",
        **params,
    }
    url = "http://data4library.kr/api/loanItemSrch?" + urllib.parse.urlencode(q)
    data = get_json(url)
    docs = (data.get("response") or {}).get("docs") or []
    out = []
    for d in docs:
        doc = d.get("doc") or d
        isbn = str(doc.get("isbn13") or "").strip()
        title = str(doc.get("bookname") or "").strip()
        if not title:
            continue
        out.append(
            {
                "isbn13": isbn or None,
                "title": title,
                "author": clean_author(doc.get("authors")),
                "publisher": str(doc.get("publisher") or "").strip() or None,
                "year": to_int(doc.get("publication_year")),
                "pages": None,
                "cover_url": str(doc.get("bookImageURL") or "").strip() or None,
                "loan_count": to_int(doc.get("loan_count")) or 0,
            }
        )
    return out


# ---------- 정보나루 웹(키 없이) ----------
WEB = "https://www.data4library.kr"
WEB_SIZE = 1000  # 2자리 주제로 받아 3자리로 거르고 아동서도 빼므로 넉넉히(11-26 확인: 1000건까지 줌).


class WebLoan:
    """'인기대출도서' 화면(`/loanDataL`)의 CSV 내려받기 버튼과 같은 요청: 세션 쿠키 + _csrf → `/loanCreatefile` → 파일."""

    def __init__(self, start: dt.date, end: dt.date) -> None:
        import http.cookiejar

        self.start, self.end = start, end
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        page = self._get("/loanDataL").decode("utf-8", "replace")
        m = re.search(r'name="_csrf"[^>]*value="([^"]+)"', page)
        if not m:
            sys.exit("정보나루 화면에서 _csrf를 못 찾았습니다(화면 구조가 바뀜). API 키로 실행하세요.")
        self.csrf = m.group(1)
        self.cache: dict[tuple[str, str], list[dict]] = {}

    def _get(self, path: str, xhr: bool = False) -> bytes:
        headers = {"User-Agent": "Mozilla/5.0 (reading_log popular_fetch)", "Referer": WEB + "/loanDataL"}
        if xhr:
            headers["X-Requested-With"] = "XMLHttpRequest"
        req = urllib.request.Request(WEB + path, headers=headers)
        for i in range(3):
            try:
                with self.opener.open(req, timeout=60) as r:
                    return r.read()
            except Exception as e:  # noqa: BLE001
                if i == 2:
                    raise
                print(f"  재시도 {i + 1}: {e}", file=sys.stderr)
                time.sleep(2)
        return b""

    def fetch(self, params: dict[str, str]) -> list[dict]:
        """GENRES의 params({} / {"kdc": "1"} / {"dtl_kdc": "813"})를 화면 조건으로 바꿔 받고 3자리면 거른다."""
        dtl = params.get("dtl_kdc", "")
        kdc100 = params.get("kdc") or (dtl[:1] if dtl else "A")
        kdc10 = dtl[:2] if dtl else "A"
        key = (kdc100, kdc10)
        if key not in self.cache:
            self.cache[key] = self._download(kdc100, kdc10)
            time.sleep(0.5)
        rows = self.cache[key]
        return [
            dict(r) for r in rows
            if (not dtl or (r["kdc"] or "").startswith(dtl)) and not (r["addcode"] or "").startswith(CHILD_ADDCODE)
        ]

    def _download(self, kdc100: str, kdc10: str) -> list[dict]:
        q = {
            "_csrf": self.csrf, "downOpt": "A", "period": "F",
            "from_loandate": self.start.isoformat(), "to_loandate": self.end.isoformat(),
            "gender": "A", "age": "A", "region": "A", "dtl_region": "A", "dtl_region_str": "A",
            "bookdvsn": "A", "addcode1": "A", "kdc100": kdc100, "kdc10": kdc10, "kdc10_str": "A",
            "size": str(WEB_SIZE), "dvsn": "csv",
        }
        path = self._get("/loanCreatefile?" + urllib.parse.urlencode(q), xhr=True).decode("utf-8", "replace").strip()
        if not path or path == "N":
            return []
        text = self._get("/loan/fileDownload?" + urllib.parse.urlencode({"filePath": path})).decode("utf-8-sig", "replace")
        return parse_loan_csv(text)


def parse_loan_csv(text: str) -> list[dict]:
    """정보나루 CSV: 검색조건·제공기관 줄 다음 '순위,서명,저자,출판사,출판년도,권,ISBN,ISBN부가기호,KDC,대출건수,'."""
    import csv

    lines = text.splitlines()
    head = next((i for i, l in enumerate(lines) if l.startswith("순위,")), None)
    if head is None:
        return []
    out = []
    for row in csv.DictReader(lines[head:]):
        title = clean_title(row.get("서명"))
        if not title:
            continue
        isbn = (row.get("ISBN") or "").strip()
        # 제목 안 따옴표로 CSV 줄이 깨지면 열이 밀린다(11-26 '우당탕탕 실수왕 밀리': 저자 칸에 부제, 대출 수 엉뚱).
        # ISBN 13자리 숫자가 아니면 버린다.
        if not (len(isbn) == 13 and isbn.isdigit()):
            continue
        out.append(
            {
                "isbn13": isbn,
                "title": title,
                "author": clean_author(row.get("저자")),
                "publisher": (row.get("출판사") or "").strip() or None,
                "year": to_int(row.get("출판년도")),
                "pages": None,
                "cover_url": None,
                "loan_count": int(re.sub(r"\D", "", row.get("대출건수") or "") or 0),
                "kdc": (row.get("KDC") or "").strip() or None,
                "addcode": (row.get("ISBN부가기호") or "").strip() or None,
            }
        )
    return out


def clean_title(v) -> str:
    """'안녕이라 그랬어 :김애란 소설 ' → '안녕이라 그랬어'(부제·병렬 제목 ' :' ' =' ' - ' 앞까지)."""
    s = re.split(r"\s+[:=]|\s+-\s+", str(v or "").strip(), maxsplit=1)[0]
    return re.sub(r"\s+", " ", s).strip(" :=/")


def clean_author(v) -> str | None:
    s = str(v or "").strip()
    if not s:
        return None
    # "지은이: 홍길동 ; 옮긴이: 김철수" → "홍길동"
    s = re.sub(r"(지은이|글|저자)\s*:\s*", "", s)
    s = s.split(";")[0].split("옮긴이")[0].strip(" ,:")
    return s or None


def to_int(v) -> int | None:
    try:
        return int(str(v).strip()[:4]) if v not in (None, "") else None
    except ValueError:
        return None


# ---------- 카카오 ----------
def kakao(key: str, query: str, isbn: bool) -> dict | None:
    if not key:
        return None
    q = {"query": query, "size": "1"}
    if isbn:
        q["target"] = "isbn"
    url = "https://dapi.kakao.com/v3/search/book?" + urllib.parse.urlencode(q)
    data = get_json(url, {"Authorization": f"KakaoAK {key}"})
    docs = data.get("documents") or []
    if not docs:
        return None
    d = docs[0]
    isbn13 = next((s for s in str(d.get("isbn") or "").split() if len(s) == 13), None)
    thumb = str(d.get("thumbnail") or "")
    cover = full_cover(thumb) or thumb or None
    return {
        "isbn13": isbn13,
        "title": str(d.get("title") or "").strip(),
        "author": ", ".join(a.strip() for a in (d.get("authors") or []) if a.strip()) or None,
        "publisher": str(d.get("publisher") or "").strip() or None,
        "year": to_int(str(d.get("datetime") or "")[:4]),
        "cover_url": cover,
    }


def full_cover(thumb: str) -> str | None:
    """카카오 썸네일(120×174)의 fname 파라미터가 원본 표지(앱 KakaoBookApi.fullCoverUrl과 같은 규칙)."""
    if "kakaocdn.net/thumb/" not in thumb:
        return None
    fname = urllib.parse.parse_qs(urllib.parse.urlparse(thumb).query).get("fname", [None])[0]
    if not fname or not fname.startswith("http"):
        return None
    return fname.replace("http://", "https://", 1)


def norm(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s).lower()


# ---------- 조립 ----------
def week_label(d: dt.date) -> str:
    """1~7일 = 1주, 8~14일 = 2주 … (앱 캡션 "11월 2주")."""
    return f"{d.month}월 {(d.day - 1) // 7 + 1}주"


def build_live(env: dict[str, str], web: bool = False, prev: dict[str, dict] | None = None) -> dict:
    key = env.get("DATA4LIBRARY_KEY", "")
    kakao_key = env.get("KAKAO_REST_API_KEY", "")
    end = dt.date.today()
    start = end - dt.timedelta(days=30)
    if web or not key:
        print("[정보나루] API 키 없이 웹 CSV로 받습니다" + ("" if web else "(DATA4LIBRARY_KEY 비어 있음)"))
        fetch = WebLoan(start, end).fetch
    else:
        def fetch(params: dict[str, str]) -> list[dict]:
            return data4library(key, params, start, end)
    genres = []
    cache: dict[str, dict] = {}
    for g in GENRES:
        merged: dict[str, dict] = {}
        for params in g["params"]:
            print(f"[정보나루] {g['name']} {params or '전체'}")
            for item in fetch(params):
                k = item["isbn13"] or norm(item["title"])
                if k in merged:
                    merged[k]["loan_count"] += item["loan_count"]
                else:
                    merged[k] = item
            time.sleep(0.3)
        # 같은 제목(다른 판·시리즈 권)은 한 번만 — 대출이 많은 판을 남긴다.
        ranked, seen_titles = [], set()
        for it in sorted(merged.values(), key=lambda x: -x["loan_count"]):
            t = norm(it["title"])
            if t in seen_titles:
                continue
            seen_titles.add(t)
            ranked.append(it)
        ranked = ranked[:PER_GENRE]
        items = []
        for i, it in enumerate(ranked, 1):
            isbn = it["isbn13"]
            hit = cache.get(isbn) if isbn else None
            if isbn and hit is None and prev and isbn in prev:
                hit = cache[isbn] = prev[isbn]  # 지난주에도 있던 책: 표지·출판사 재사용
            if isbn and hit is None and kakao_key:
                try:
                    hit = kakao(kakao_key, isbn, isbn=True) or {}
                except Exception as e:  # noqa: BLE001
                    print(f"  카카오 실패 {isbn}: {e}", file=sys.stderr)
                    hit = {}
                cache[isbn] = hit
                time.sleep(0.1)
            hit = hit or {}
            items.append(
                {
                    "rank": i,
                    "isbn13": isbn,
                    "title": it["title"],
                    "author": hit.get("author") or it["author"],
                    "publisher": hit.get("publisher") or it["publisher"],
                    "year": hit.get("year") or it["year"],
                    "pages": None,
                    "cover_url": hit.get("cover_url") or it["cover_url"],
                }
            )
        genres.append({"id": g["id"], "name": g["name"], "items": items})
    # '전체' 항목에 원래 장르 표시(장르 목록에 있는 ISBN이면).
    where = {}
    for g in genres[1:]:
        for it in g["items"]:
            where.setdefault(it["isbn13"] or norm(it["title"]), (g["id"], g["name"]))
    for it in genres[0]["items"]:
        hit = where.get(it["isbn13"] or norm(it["title"]))
        if hit:
            it["genre"], it["genre_name"] = hit
    return wrap(genres, end)


def build_sample(env: dict[str, str]) -> dict:
    kakao_key = env.get("KAKAO_REST_API_KEY", "")
    if not kakao_key:
        sys.exit("카카오 키가 없어 샘플을 만들 수 없습니다(tool/.env 또는 lib/secrets.dart).")
    genres = []
    by_genre: dict[str, list[dict]] = {}
    for g in GENRES:
        if g["id"] == "all":
            continue
        items = []
        for q in SAMPLE_TITLES[g["id"]]:
            try:
                hit = kakao(kakao_key, q, isbn=False)
            except Exception as e:  # noqa: BLE001
                print(f"  카카오 실패 {q!r}: {e}", file=sys.stderr)
                hit = None
            time.sleep(0.1)
            if not hit or not hit["isbn13"]:
                print(f"  못 찾음: {q!r}", file=sys.stderr)
                continue
            items.append({"rank": len(items) + 1, "pages": None, **hit})
            print(f"  {g['name']} {len(items):2}. {hit['title']} / {hit['author']} / {hit['publisher']}")
        by_genre[g["id"]] = items
        genres.append({"id": g["id"], "name": g["name"], "items": items})
    # 전체 = 장르별 상위를 돌아가며 10권(섞여 보이게).
    overall, seen = [], set()
    for depth in range(10):
        for g in GENRES[1:]:
            lst = by_genre.get(g["id"], [])
            if depth < len(lst) and lst[depth]["isbn13"] not in seen and len(overall) < 10:
                seen.add(lst[depth]["isbn13"])
                # '전체' 목록 항목은 원래 장르를 같이 적는다(홈 카드 캡션 "소설"·시트 "이번 주 1위 · 소설").
                overall.append({**lst[depth], "rank": len(overall) + 1, "genre": g["id"], "genre_name": g["name"]})
    genres.insert(0, {"id": "all", "name": "전체", "items": overall})
    return wrap(genres, dt.date.today(), note="샘플(손으로 고른 제목, 대출 순위 아님)")


def wrap(genres: list[dict], day: dt.date, note: str | None = None) -> dict:
    out = {
        "updated_at": day.isoformat(),
        "week_label": week_label(day),
        "source": SOURCE,
        "genres": genres,
    }
    if note:
        out["note"] = note
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="정보나루 없이 손 고른 제목으로 assets/sample/popular.json")
    ap.add_argument("--web", action="store_true", help="API 키가 있어도 정보나루 웹 CSV로 받기(키가 없으면 자동)")
    ap.add_argument("--out", help="출력 파일(기본: docs/popular.json, --sample은 assets/sample/popular.json)")
    a = ap.parse_args()
    env = load_env()
    out = Path(a.out) if a.out else (ROOT / ("assets/sample/popular.json" if a.sample else "docs/popular.json"))
    data = build_sample(env) if a.sample else build_live(env, web=a.web, prev=load_prev(out))
    if not a.sample:
        check(data)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=1)
    out.write_text(text, encoding="utf-8", newline="\n")  # Windows에서도 LF(저장소 파일과 같게)
    n = sum(len(g["items"]) for g in data["genres"])
    covers = sum(1 for g in data["genres"] for it in g["items"] if it.get("cover_url"))
    print(f"→ {out} ({len(text.encode('utf-8')) / 1024:.1f}KB, 장르 {len(data['genres'])}개, 항목 {n}개, 표지 {covers}/{n})")


if __name__ == "__main__":
    main()
