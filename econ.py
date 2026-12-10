"""주요 경제지표 요약 (대시보드 '경제지표' 탭).

FRED(미국 세인트루이스 연은)에서 매번 새로 받아 최근값 · 1개월 전 · 3개월 전 · 흐름을 만든다.
FRED에 없는 지표(ISM PMI, 한국 수출, 한은 기준금리, OECD 선행지수)는 아래 MANUAL 에서 직접 고친다.
"""
import csv
import datetime as dt
import io
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

# (구분, 이름, FRED 코드, 계산, 단위, 발표 시기, 보는 법, 오르면 나쁜 지표인가)
#   계산: lvl = 값 그대로(월간), yoy = 전년 대비 %, diff = 전월 대비 차이, daily = 일·주간 값, q = 분기
SERIES = [
    ("경기", "비농업 고용 월간 증감", "PAYEMS", "diff", "천 명", "매월 첫째 금요일", "시장 반응이 가장 큼. 마이너스는 고용 감소", False),
    ("경기", "실업률", "UNRATE", "lvl", "%", "매월 첫째 금요일", "저점에서 오르기 시작하면 경기둔화 신호", True),
    ("경기", "신규 실업수당 청구", "ICSA", "daily", "천 건", "매주 목요일", "주간 지표라 가장 빠름. 늘면 고용 악화", True),
    ("경기", "소매판매 (전년비)", "RSAFS", "yoy", "%", "매월 중순", "미국 GDP의 약 70%인 소비의 흐름", False),
    ("경기", "실질 GDP 성장률 (전기비 연율)", "A191RL1Q225SBEA", "q", "%", "분기", "후행지표라 확인용", False),
    ("경기", "시카고 연은 경기지수 (CFNAI 3개월평균)", "CFNAIMA3", "lvl", "", "매월 하순", "0 위면 평균 이상 성장. 4계절 경기 축", False),
    ("물가", "CPI (전년비)", "CPIAUCSL", "yoy", "%", "매월 10~15일", "수치보다 방향이 중요. 4계절 물가 축", True),
    ("물가", "근원 CPI (전년비)", "CPILFESL", "yoy", "%", "매월 10~15일", "식품·에너지 제외한 추세 물가", True),
    ("물가", "근원 PCE (전년비)", "PCEPILFE", "yoy", "%", "매월 말", "연준의 실제 목표 지표 (2%)", True),
    ("물가", "PPI 최종수요 (전년비)", "PPIFIS", "yoy", "%", "CPI 전후", "생산자물가. 소비자물가보다 앞서는 편", True),
    ("물가", "10년 기대인플레이션", "T10YIE", "daily", "%", "매일", "채권시장이 예상하는 앞으로의 물가", True),
    ("금리", "연준 기준금리 (상단)", "DFEDTARU", "daily", "%", "FOMC 연 8회", "인하는 주식에 우호적. 경기 악화로 인한 인하는 예외", True),
    ("금리", "미국 10년물 국채금리", "DGS10", "daily", "%", "매일", "오르면 성장주·기술주에 부담", True),
    ("금리", "미국 2년물 국채금리", "DGS2", "daily", "%", "매일", "기준금리 기대를 반영", True),
    ("금리", "장단기 금리차 (10년-2년)", "T10Y2Y", "daily", "%p", "매일", "역전 뒤 플러스 복귀가 경기침체 경고", False),
    ("금리", "달러인덱스 (광의)", "DTWEXBGS", "daily", "", "매일", "강달러는 신흥국·한국 주식과 원자재에 불리", True),
    ("금리", "하이일드 스프레드", "BAMLH0A0HYM2", "daily", "%p", "매일", "급히 벌어지면 신용위험 신호", True),
    ("심리", "VIX (공포지수)", "VIXCLS", "daily", "", "매일", "20 아래 안정, 30 위 공포", True),
    ("심리", "미시간대 소비자심리", "UMCSENT", "lvl", "", "매월", "소비의 선행지표", False),
    ("한국", "원/달러 환율", "DEXKOUS", "daily", "원", "매일 (1~2주 지연)", "원화 약세(상승)는 외국인 매도 압력", True),
]

# FRED에 없는 지표 — 발표되면 여기 숫자를 고쳐서 올리면 된다. (값이 None 이면 '-' 로 표시)
MANUAL = [
    # (구분, 이름, 기준일, 최근값, 1개월(직전) 전, 3개월 전, 단위, 발표 시기, 보는 법, 오르면 나쁜가, 출처)
    ("경기", "ISM 제조업 PMI", "2026-11-01", 55.4, 55.5, None, "", "매월 첫 영업일",
     "50 위면 확장, 아래면 위축. 가장 빠른 선행지표", False, "ISM"),
    ("한국", "한국 수출 (전년비)", "2026-11-01", 100.2, None, None, "%", "매월 1일",
     "코스피 이익과 가장 밀접. 11월 1,216.4억 달러", False, "산업통상부"),
    ("한국", "반도체 수출 (전년비)", "2026-11-01", 264.9, None, None, "%", "매월 1일",
     "11월 629.8억 달러, 수출의 51.8%", False, "산업통상부"),
    ("한국", "한은 기준금리", "2026-11-26", 3.25, 3.00, 3.00, "%", "금통위 연 8회",
     "11/26 0.25%p 인상. 미국 금리와의 차이도 확인", True, "한국은행"),
    ("한국", "OECD 한국 경기선행지수", None, None, None, None, "", "매월 중순",
     "100 위·상승이면 확장. 코스피를 몇 달 앞서는 경향", False, "OECD"),
]

ORDER = ["경기", "물가", "금리", "심리", "엔캐리", "한국"]
GROUP = {"경기": "경기 — 4계절 그림의 검은 선", "물가": "물가 — 4계절 그림의 주황 점선",
         "금리": "금리·유동성", "심리": "심리·위험", "엔캐리": "엔캐리 (일본 금리)", "한국": "한국"}


CACHE = Path(__file__).with_name("econ_cache.json")  # 마지막으로 받은 값 (FRED가 막힐 때 사용)
_MEMO = {}
_DEAD = {"until": 0.0}  # 연달아 실패하면 잠시 FRED 호출을 멈춘다


def http_get(url, budget=20):
    """응답이 늦게 흘러들어와도 budget 초 안에 반드시 끝나는 GET.
    (요청을 별도 스레드에서 돌리고 기다리다 포기한다. 남은 스레드는 프로그램이 끝날 때 함께 정리된다.)"""
    import queue, threading
    q = queue.Queue()

    def work():
        try:
            r = requests.get(url, timeout=(5, 8),
                             headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) market-board"})
            r.raise_for_status()
            q.put(r.text)
        except Exception as e:
            q.put(e)

    threading.Thread(target=work, daemon=True).start()
    try:
        res = q.get(timeout=budget)
    except queue.Empty:
        raise TimeoutError(f"{budget}초 안에 응답 없음")
    if isinstance(res, Exception):
        raise res
    return res


# 키 없이 쓰는 FRED 주소(fredgraph.csv)는 GitHub 서버 접속을 막는다.
# → 무료 FRED API 키를 GitHub Secrets 의 FRED_API_KEY 로 넣으면 공식 API로 받는다.
# → 키가 없거나 실패하면 아래 지표는 야후 파이낸스로 대신 받는다.
YAHOO = {"VIXCLS": "^VIX", "DGS10": "^TNX", "DEXKOUS": "KRW=X", "DGS2": "2YY=F"}


def _parse_csv(text, code):
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        d = row.get("observation_date") or row.get("DATE")
        v = (row.get(code) or "").strip()
        if d and v and v != ".":
            out.append((d, float(v)))
    return out


def _fred_api(code, start, key):
    url = ("https://api.stlouisfed.org/fred/series/observations"
           f"?series_id={code}&api_key={key}&file_type=json&observation_start={start}")
    js = json.loads(http_get(url))
    return [(o["date"], float(o["value"])) for o in js.get("observations", []) if o.get("value") not in (None, ".", "")]


def _yahoo(code, start):
    import yfinance as yf
    df = yf.Ticker(YAHOO[code]).history(start=start, auto_adjust=False)
    out = [(i.strftime("%Y-%m-%d"), float(v)) for i, v in df["Close"].dropna().items()]
    if code == "DGS10" and out and out[-1][1] > 20:  # 예전 형식(×10) 대비
        out = [(d, v / 10) for d, v in out]
    return out


def fred(code, start=None):
    mk = code if start is None else f"{code}@{start}"      # 기간이 다르면 따로 기억
    start = start or (dt.date.today() - dt.timedelta(days=800)).isoformat()
    if mk in _MEMO:
        return _MEMO[mk]
    key = os.environ.get("FRED_API_KEY", "").strip()
    errs = []
    if time.time() >= _DEAD["until"]:
        try:
            out = _fred_api(code, start, key) if key else _parse_csv(
                http_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={code}&cosd={start}"), code)
            if not out:
                raise ValueError("빈 응답")
            _MEMO[mk] = out
            return out
        except Exception as e:
            errs.append(f"FRED {e}")
            _DEAD["n"] = _DEAD.get("n", 0) + 1
            if _DEAD["n"] >= 3:                 # 3번 실패하면 이번 실행에서는 더 묻지 않음
                _DEAD["until"] = time.time() + 3600
    else:
        errs.append("FRED 응답 없음 (건너뜀)")
    if code in YAHOO:
        try:
            out = _yahoo(code, start)
            if out:
                _MEMO[mk] = out
                return out
        except Exception as e:
            errs.append(f"야후 {e}")
    raise RuntimeError(" / ".join(errs))


# ---- 일본 국채 2년물 (일본 재무성 국채금리 CSV, 매일 갱신) ----
MOF = "https://www.mof.go.jp/jgbs/reference/interest_rate/"


def _era(label):
    """'R8.12.3' → '2026-12-03'  (S=쇼와, H=헤이세이, R=레이와)"""
    import re
    m = re.match(r"([SHR])(\d+)\.(\d+)\.(\d+)", label.strip())
    if not m:
        return None
    base = {"S": 1925, "H": 1988, "R": 2018}[m.group(1)]
    return f"{base + int(m.group(2)):04d}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"


def parse_jgb(text, col="2年"):
    lines = [l.split(",") for l in text.splitlines()]
    head = next(l for l in lines if l and l[0].strip() == "基準日")
    i = head.index(col)
    out = []
    for l in lines:
        if len(l) > i and l[0][:1] in "SHR":
            d = _era(l[0])
            try:
                if d:
                    out.append((d, float(l[i])))
            except ValueError:  # '-' 등 결측
                pass
    return out


def _get_sjis(url):
    """shift-jis CSV 를 시간 제한 안에서 받는다."""
    import queue, threading
    q = queue.Queue()

    def work():
        try:
            r = requests.get(url, timeout=(5, 15), headers={"User-Agent": "Mozilla/5.0 market-board"})
            r.raise_for_status()
            q.put(r.content.decode("shift-jis", "replace"))
        except Exception as ex:
            q.put(ex)
    threading.Thread(target=work, daemon=True).start()
    try:
        res = q.get(timeout=30)
    except queue.Empty:
        raise TimeoutError("재무성 응답 없음")
    if isinstance(res, Exception):
        raise res
    return res


def jgb2y():
    if "JGB2Y" in _MEMO:
        return _MEMO["JGB2Y"]
    # 과거 전체(전월 말까지) + 이번 달 파일을 합친다
    cutoff = (dt.date.today() - dt.timedelta(days=800)).isoformat()
    rows = parse_jgb(_get_sjis(MOF + "data/jgbcm_all.csv")) + parse_jgb(_get_sjis(MOF + "jgbcm.csv"))
    out = sorted({d: v for d, v in rows if d >= cutoff}.items())
    if not out:
        raise ValueError("일본 국채 데이터 없음")
    _MEMO["JGB2Y"] = out
    return out



# ---- 일본 정책금리 (일본은행이 매 영업일 공개하는 무담보 콜금리 O/N 평균 → 0.25%p 단위로 맞춤) ----
BOJ = "https://www.boj.or.jp/en/statistics/market/short/mutan/"
BOJ_FALLBACK = (1.25, "2026-10-30")   # 콜금리를 못 받을 때 쓰는 값 (BOJ 인상 때 고치면 됨)


def _bytes(url):
    import queue, threading
    q = queue.Queue()

    def work():
        try:
            r = requests.get(url, timeout=(5, 15), headers={"User-Agent": "Mozilla/5.0 market-board"})
            r.raise_for_status()
            q.put(r.content)
        except Exception as ex:
            q.put(ex)
    threading.Thread(target=work, daemon=True).start()
    try:
        res = q.get(timeout=30)
    except queue.Empty:
        raise TimeoutError("일본은행 응답 없음")
    if isinstance(res, Exception):
        raise res
    return res


def parse_call_xlsx(data):
    """일본은행 일별 콜금리 xlsx 에서 '평균' 값(C10)을 꺼낸다. (openpyxl 없이 표준 라이브러리만 사용)"""
    import re, zipfile
    z = zipfile.ZipFile(io.BytesIO(data))
    sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    m = re.search(r'<(?:\w+:)?c r="C10"[^>]*>\s*<(?:\w+:)?v>([^<]+)</(?:\w+:)?v>', sheet)
    if not m:
        raise ValueError("평균 콜금리 칸을 찾지 못함")
    return float(m.group(1))


def _call_on(day):
    """day 이전 가장 가까운 영업일의 (날짜, 평균 콜금리). 휴일이면 하루씩 거슬러 올라간다."""
    for k in range(8):
        d = day - dt.timedelta(days=k)
        if d.weekday() >= 5:
            continue
        for kind in ("md/%d/md%s.xlsx" % (d.year, d.strftime("%Y%m%d")), "mp/mp%s.xlsx" % d.strftime("%Y%m%d")):
            try:
                return d, parse_call_xlsx(_bytes(BOJ + "d_release/" + kind))
            except Exception:
                continue
    raise ValueError("콜금리 파일 없음")


def boj_policy():
    """(기준일, 현재, 약 1개월 전, 약 3개월 전) — 콜금리를 0.25%p 단위로 반올림한 정책금리."""
    snap = lambda v: round(v * 4) / 4
    today = dt.date.today()
    d0, v0 = _call_on(today)
    past = []
    for days in (30, 91):                      # 옛날 파일이 없으면 그 칸만 비워 둔다
        try:
            past.append(snap(_call_on(today - dt.timedelta(days=days))[1]))
        except Exception:
            past.append(None)
    return d0.isoformat(), snap(v0), past[0], past[1], v0


def _ym(d): return d[:7]


def _shift(ym, k):
    y, m = map(int, ym.split("-"))
    n = y * 12 + (m - 1) + k
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


def monthly(obs):
    """월 → 값. 빠진 달(예: 2025년 10월 셧다운)은 앞뒤 달 평균으로 채운다."""
    m = {_ym(d): v for d, v in obs}
    keys = sorted(m)
    k = keys[0]
    while k < keys[-1]:
        if k not in m:
            a, b = m.get(_shift(k, -1)), m.get(_shift(k, 1))
            if a is not None and b is not None:
                m[k] = (a + b) / 2
        k = _shift(k, 1)
    return m


def transform(kind, obs):
    """(기준일, 최근값, 1개월 전, 3개월 전, 흐름[...])"""
    if kind == "daily":
        last = dt.date.fromisoformat(obs[-1][0])
        def at(days):
            t = (last - dt.timedelta(days=days)).isoformat()
            v = [x for d, x in obs if d <= t]
            return v[-1] if v else None
        trail = [at(7 * w) for w in range(25, -1, -1)]
        return obs[-1][0], obs[-1][1], at(30), at(91), [x for x in trail if x is not None]
    if kind == "q":
        vals = [v for _, v in obs]
        return obs[-1][0], vals[-1], vals[-2] if len(vals) > 1 else None, None, vals[-8:]
    m = monthly(obs)
    last = max(m)
    if kind == "lvl":
        f = lambda ym: m.get(ym)
    elif kind == "diff":
        f = lambda ym: m[ym] - m[_shift(ym, -1)] if ym in m and _shift(ym, -1) in m else None
    else:  # yoy
        f = lambda ym: (m[ym] / m[_shift(ym, -12)] - 1) * 100 if ym in m and _shift(ym, -12) in m else None
    trail = [f(_shift(last, -k)) for k in range(12, -1, -1)]
    return last + "-01", f(last), f(_shift(last, -1)), f(_shift(last, -3)), [x for x in trail if x is not None]


def _r(x, n=3):
    return None if x is None else round(x, n)


def build():
    t0 = time.time()
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    codes = [x[2] for x in SERIES]
    with ThreadPoolExecutor(6) as ex:          # 동시에 받아서 시간 단축
        got = dict(zip(codes, ex.map(lambda c: _try(c), codes)))
    rows, fails = [], []
    for cat, name, code, kind, unit, when, how, bad in SERIES:
        row = {"cat": cat, "name": name, "unit": unit, "when": when, "how": how, "bad_up": bad,
               "src": "FRED " + code, "code": code, "freq": kind}
        obs = got[code]
        try:
            if isinstance(obs, Exception):
                raise obs
            d, v, p1, p3, trail = transform(kind, obs)
            if code == "ICSA":  # 건 → 천 건
                v, p1, p3, trail = [None if x is None else x / 1000 for x in (v, p1, p3)] + [[x / 1000 for x in trail]]
            row.update(date=d, v=_r(v), p1=_r(p1), p3=_r(p3), trail=[_r(x) for x in trail])
            cache[code] = row
        except Exception as e:  # 실패하면 지난번 값을 쓴다
            fails.append(code)
            row = dict(cache[code], stale=True) if code in cache else dict(row, date=None, v=None, p1=None, p3=None, trail=[], error=str(e))
        rows.append(row)
    # 일본 2년물, 미·일 2년 금리차 (재무성 + 미국 2년물)
    try:
        jp = jgb2y()
        us = dict(got.get("DGS2") if not isinstance(got.get("DGS2"), Exception) and got.get("DGS2") else [])
        for nm, series, when, how, bad, src in (
            ("일본 2년 국채금리", jp, "매일", "BOJ 금리 인상 기대가 반영됨. 오르면 엔캐리 매력이 줄어듦", False, "일본 재무성"),
            ("미·일 2년 금리차", [(d, us[d] - v) for d, v in jp if d in us], "매일",
             "좁혀질수록 엔캐리 매력 감소 (엔 강세·청산 압력)", False, "미국 2년물 − 일본 2년물"),
        ):
            if not series:
                continue
            d, v, p1, p3, trail = transform("daily", series)
            row = {"cat": "엔캐리", "name": nm, "unit": "%p" if "차" in nm else "%", "when": when, "how": how,
                   "bad_up": bad, "src": src, "code": "JP2Y", "freq": "daily",
                   "date": d, "v": _r(v), "p1": _r(p1), "p3": _r(p3), "trail": [_r(x) for x in trail]}
            rows.append(row)
            cache["JP:" + nm] = row
    except Exception as ex:
        print("[경제지표] 일본 2년물 실패:", ex)
        fails.append("JP2Y")
        rows += [dict(cache[k], stale=True) for k in ("JP:일본 2년 국채금리", "JP:미·일 2년 금리차") if k in cache]
    # 일본 정책금리 (자동, 실패하면 BOJ_FALLBACK)
    pol = dict(cat="엔캐리", name="일본 정책금리 (BOJ)", unit="%", when="BOJ 회의 연 8회",
               how="금리 인상은 엔캐리 청산 요인. 무담보 콜금리(O/N)를 0.25%p 단위로 맞춘 값", bad_up=True,
               code="BOJ", freq="daily", trail=[])
    try:
        d, v, p1, p3, raw = boj_policy()
        pol.update(date=d, v=v, p1=p1, p3=p3, src=f"일본은행 무담보 콜금리 {raw:.3f}%")
        cache["BOJ"] = pol
    except Exception as ex:
        print("[경제지표] 일본 정책금리 실패:", ex)
        fails.append("BOJ")
        pol = dict(cache["BOJ"], stale=True) if "BOJ" in cache else dict(
            pol, date=BOJ_FALLBACK[1], v=BOJ_FALLBACK[0], p1=BOJ_FALLBACK[0], p3=None, manual=True, src="일본은행 (수동 값)")
    rows.append(pol)
    for cat, name, d, v, p1, p3, unit, when, how, bad, src in MANUAL:
        rows.append({"cat": cat, "name": name, "date": d, "v": v, "p1": p1, "p3": p3, "unit": unit,
                     "when": when, "how": how, "bad_up": bad, "src": src + " (수동 입력)", "trail": [], "manual": True})
    rows.sort(key=lambda r: (ORDER.index(r["cat"]), 0 if r["name"].startswith("ISM") else 1))  # ISM은 경기 맨 위
    try:
        CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    print(f"[경제지표] {len(rows)}개, FRED 실패 {fails or '없음'}, {time.time() - t0:.0f}초")
    return {"rows": rows, "groups": GROUP, "fails": fails, "key": bool(os.environ.get("FRED_API_KEY", "").strip())}


def _try(code):
    try:
        return fred(code)
    except Exception as e:
        print(f"[경제지표] {code} 실패: {e}")
        return e


if __name__ == "__main__":
    import json
    print(json.dumps(build(), ensure_ascii=False, indent=1)[:3000])
