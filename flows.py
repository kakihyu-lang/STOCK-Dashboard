"""자산 이동 탭 ('자산 이동' 화면의 데이터).

돈이 어디로 움직이는지를 '자동으로 믿고 받을 수 있는 출처'만으로 본다. 칸마다 따로 받고, 하나가 실패해도 나머지는 그대로 나온다.
  1) 금 선물 포지션     : CFTC 공개 API, COMEX 금(코드 088691)의 '관리자금(Managed Money)' 분류 순포지션. 헤지펀드 전체가 아니다.
  2) 개인용 MMF 잔고    : FRED WRMFNS(개인용 머니마켓펀드 잔고, 주간). 기관용 MMF는 포함되지 않는다.
  3) 한국 투자자 수급   : pykrx(KRX 데이터포털). 외국인·기관·개인 순매수, 최근 1일 / 7일 / 30일 합산.
  4) 자산군 가격 상대강도: 야후 파이낸스의 대표 ETF 수익률. 가격 움직임일 뿐 '자금 유입'이 아니다.
  5) 수동 입력          : 중앙은행·ETF 금 수요처럼 자동으로 받기 어려운 값. 아래 MANUAL 에서 직접 고친다(출처·기준일 필수).

칸마다 기준일(asof), 갱신일(fetched), 지연일수(lag), 수집 성공 여부(ok)를 같이 내보낸다.
수집에 실패하면 마지막으로 성공한 값(flows_cache.json)을 'cached' 표시와 함께 보여 준다.
"""
import datetime as dt
import json
import os
import time
from pathlib import Path

import requests

CACHE = Path(__file__).with_name("flows_cache.json")

# ---------------------------------------------------------------- 수동 입력 (직접 고치는 곳)
# 숫자를 바꿀 때는 출처·기준일·성격(보고/추정/보도 인용)을 같이 고친다.
# value 는 화면에 그대로 찍히는 문자열이다. 확인하지 못한 값은 넣지 말고 비워 둔다("").
MANUAL = [
    {"label": "중앙은행·공공기관 금 순매입", "period": "2026년 3분기", "value": "321", "unit": "톤",
     "extra": "전년 동기 226톤 대비 +42% · 보고분 120톤 + WGC 추정 201톤",
     "as_of": "2026-09-30", "published": "2026-11-03", "kind": "보고+추정",
     "source": "World Gold Council, Gold Demand Trends Q3 2026",
     "url": "https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/central-banks"},
    {"label": "중앙은행·공공기관 금 순매입 (올해 누적)", "period": "2026년 1~3분기", "value": "675", "unit": "톤",
     "extra": "전년 같은 기간 대비 +6%",
     "as_of": "2026-09-30", "published": "2026-11-03", "kind": "보고+추정",
     "source": "World Gold Council, Gold Demand Trends Q3 2026",
     "url": "https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/central-banks"},
    {"label": "금 ETF 순유입", "period": "2026년 3분기", "value": "211", "unit": "톤",
     "extra": "2분기 순유출에서 반전",
     "as_of": "2026-09-30", "published": "2026-11-03", "kind": "보도 인용(원문 미확인)",
     "source": "WGC Gold Demand Trends Q3 2026 (언론 보도 인용)",
     "url": "https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026"},
    {"label": "중앙은행 보고 순매입 (월간)", "period": "2026년 10월", "value": "40", "unit": "톤",
     "extra": "중국 26톤 · 폴란드 17톤, 7개월 연속 순매입",
     "as_of": "2026-10-31", "published": "2026-12-03", "kind": "보고분(2차 보도)",
     "source": "WGC 월간 집계 (언론 보도 인용, 원문 미확인)",
     "url": "https://www.gold.org/goldhub/data/gold-reserves-by-country"},
]

# ---------------------------------------------------------------- 공통
MAX_LAG = {"gold": 10, "mmf": 24, "krx": 5, "rs": 5, "manual": 120}   # 이 일수보다 오래되면 '오래됨' 표시


def _today():
    return dt.date.today()


def _pct_rank(vals, cur):
    """cur 이 vals 중 몇 %보다 크거나 같은가 (0~100)."""
    return sum(1 for v in vals if v <= cur) / len(vals) * 100


def _load_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cache(c):
    try:
        CACHE.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print("[자산이동] 캐시 저장 실패:", e)


def _finish(block, key):
    """기준일·지연·오래됨 표시를 붙인다."""
    block["key"] = key
    block["max_lag"] = MAX_LAG[key]
    a = block.get("asof")
    if a:
        block["lag"] = (_today() - dt.date.fromisoformat(a)).days
        block["stale"] = block["lag"] > MAX_LAG[key]
    else:
        block["lag"] = None
        block["stale"] = True
    return block


def _run(key, fn, cache):
    """fn() 을 돌려 블록을 만든다. 실패하면 마지막 성공값을 cached 표시와 함께 쓴다."""
    t0 = time.time()
    try:
        b = fn()
        b["ok"], b["cached"], b["error"] = True, False, None
        b["fetched"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        cache[key] = dict(b)
        print(f"[자산이동] {key} 성공 (기준일 {b.get('asof')}, {time.time() - t0:.1f}초)")
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"[:300]
        print(f"[자산이동] {key} 실패: {msg}")
        old = cache.get(key)
        if old:
            b = dict(old)
            b["ok"], b["cached"], b["error"] = False, True, msg
        else:
            b = {"ok": False, "cached": False, "error": msg, "asof": None, "fetched": None}
    return _finish(b, key)


# ---------------------------------------------------------------- 1) 금 선물 포지션 (CFTC)
CFTC_SETS = ["72hh-3qpy", "kh3c-gbw2"]    # 분류별 보고서(선물만) → 실패하면 (선물+옵션 합산)
GOLD_CODE = "088691"                       # COMEX 금
OZ_PER_CONTRACT = 100
OZ_PER_TON = 32150.7


def fetch_gold_rows():
    start = (_today() - dt.timedelta(days=6 * 365)).isoformat()
    errs = []
    for ds in CFTC_SETS:
        url = (f"https://publicreporting.cftc.gov/resource/{ds}.json"
               "?$select=report_date_as_yyyy_mm_dd,m_money_positions_long_all,m_money_positions_short_all,open_interest_all"
               f"&$where=cftc_contract_market_code='{GOLD_CODE}' AND report_date_as_yyyy_mm_dd>='{start}'"
               "&$order=report_date_as_yyyy_mm_dd&$limit=1000")
        try:
            r = requests.get(url, timeout=(5, 25), headers={"User-Agent": "Mozilla/5.0 market-board"})
            r.raise_for_status()
            rows = [(x["report_date_as_yyyy_mm_dd"][:10], float(x["m_money_positions_long_all"]),
                     float(x["m_money_positions_short_all"]), float(x.get("open_interest_all") or 0))
                    for x in r.json()]
            if len(rows) < 30:
                raise ValueError(f"행이 너무 적음({len(rows)})")
            return rows, ds
        except Exception as e:
            errs.append(f"{ds}: {e}")
    raise RuntimeError(" / ".join(errs))


def compute_gold(rows, ds=""):
    """rows = [(보고일, 관리자금 매수, 관리자금 매도, 미결제약정)] 오름차순."""
    net = [(d, lo - sh) for d, lo, sh, _ in rows]
    vals = [n for _, n in net]
    d, lo, sh, oi = rows[-1]
    cur = vals[-1]
    win = vals[-260:]
    prev = vals[-2] if len(vals) > 1 else None
    prev4 = vals[-5] if len(vals) > 4 else None
    return {
        "title": "금 선물 관리자금 순포지션", "asof": d, "source": "CFTC 분류별 보고서(선물만) · COMEX 금", "source_ds": ds,
        "cur": cur, "long": lo, "short": sh, "oi": oi,
        "tons": cur * OZ_PER_CONTRACT / OZ_PER_TON,
        "chg1w": None if prev is None else cur - prev, "chg4w": None if prev4 is None else cur - prev4,
        "pct": _pct_rank(win, cur), "n": len(win),
        "hi": max(win), "lo_": min(win),
        "series": [[x, n] for x, n in net[-156:]],
        "note": "화요일 기준 포지션을 금요일에 공개합니다. '관리자금'은 CFTC가 분류한 펀드·CTA 계열이며 헤지펀드 전체가 아닙니다. 순포지션 = 매수 − 매도 계약 수(1계약 = 100온스).",
    }


def block_gold():
    rows, ds = fetch_gold_rows()
    return compute_gold(rows, ds)


# ---------------------------------------------------------------- 2) 개인용 MMF (FRED)
def compute_mmf(obs):
    """obs = [(날짜, 잔고(십억 달러))] 오름차순."""
    d, cur = obs[-1]
    vals = [v for _, v in obs]
    win = vals[-260:]

    def back(n):
        return vals[-1 - n] if len(vals) > n else None
    p4, p52 = back(4), back(52)
    return {
        "title": "개인용 MMF 잔고", "asof": d, "source": "FRED WRMFNS (개인용 머니마켓펀드, 주간)",
        "cur": cur, "chg4w": None if p4 is None else cur - p4,
        "chg4w_pct": None if not p4 else (cur / p4 - 1) * 100,
        "chg52w_pct": None if not p52 else (cur / p52 - 1) * 100,
        "pct": _pct_rank(win, cur), "n": len(win), "hi": max(win),
        "at_high": cur >= max(win) - 1e-9,
        "series": [[x, v] for x, v in obs[-260:]],
        "note": "개인(소매) 투자자용 MMF만 집계합니다. 기관용 MMF 주간 통계는 2021년에 중단돼 '현금 전체'로 읽으면 안 됩니다. 십억 달러 단위, 계절조정 전 값이며 발표까지 약 2~3주 지연됩니다.",
    }


def block_mmf():
    import econ
    start = (_today() - dt.timedelta(days=6 * 365)).isoformat()
    obs = econ.fred("WRMFNS", start)
    if len(obs) < 30:
        raise ValueError(f"관측값이 너무 적음({len(obs)})")
    return compute_mmf(obs)


# ---------------------------------------------------------------- 3) 한국 투자자 수급 (pykrx)
def compute_krx(by_win, asof):
    """by_win = {"1일": {"KOSPI": {개인,외국인,기관,연기금}, "KOSDAQ": {...}}, "7일": ..., "30일": ...} (원)"""
    tot = {}
    for w, mk in by_win.items():
        t = {}
        for m in mk.values():
            for k, v in m.items():
                t[k] = t.get(k, 0) + v
        tot[w] = t
    return {
        "title": "한국 투자자별 순매수", "asof": asof, "source": "pykrx(KRX 데이터포털) · 코스피+코스닥",
        "windows": by_win, "total": tot,
        "note": "순매수 금액(원). 1일은 기준일 하루, 7일·30일은 기준일까지 달력 기준 합산(영업일로는 약 5일·20일). 외국인·기관이 사고 개인이 파는 쏠림이 며칠째 이어지는지 보는 용도입니다.",
    }


def _investor_row(stock, d1, d2, mk):
    t = stock.get_market_trading_value_by_investor(d1, d2, mk)
    row = {}
    for label, key in (("개인", "개인"), ("외국인", "외국인"), ("기관합계", "기관")):
        if label in t.index:
            row[key] = int(t.loc[label, "순매수"])
    pen = [i for i in t.index if str(i).startswith("연기금")]
    if pen:
        row["연기금"] = int(t.loc[pen[0], "순매수"])
    if not row:
        raise ValueError("투자자 행 없음")
    return row


def block_krx(krx):
    inv = (krx or {}).get("investors") or {}
    end = dt.date.fromisoformat(inv["date"]) if inv.get("date") else _today()
    from pykrx import stock          # KRX_ID / KRX_PW 환경변수로 자동 로그인
    out = {}
    for name, days in (("1일", 0), ("7일", 6), ("30일", 29)):
        d1 = (end - dt.timedelta(days=days)).strftime("%Y%m%d")
        d2 = end.strftime("%Y%m%d")
        mkts = {}
        for mk in ("KOSPI", "KOSDAQ"):
            mkts[mk] = _investor_row(stock, d1, d2, mk)
        out[name] = mkts
    return compute_krx(out, end.isoformat())


# ---------------------------------------------------------------- 4) 자산군 가격 상대강도 (야후)
ASSETS = [  # (묶음, 이름, 티커)
    ("주식", "미국 주식", "VOO"), ("주식", "선진국 주식", "EFA"), ("주식", "신흥국 주식", "EEM"), ("주식", "한국 주식(달러)", "EWY"),
    ("채권", "미국 장기국채", "TLT"), ("채권", "물가연동채", "TIP"), ("채권", "하이일드", "HYG"),
    ("실물", "금", "GLD"), ("실물", "원자재", "DBC"),
    ("현금·통화", "달러", "UUP"), ("현금·통화", "현금(초단기국채)", "BIL"),
]
OFFSETS = {"r1m": 21, "r3m": 63, "r6m": 126, "r1y": 252}


def compute_rs(raw):
    """raw = {티커: [(날짜, 종가)]} → 자산군별 수익률 표."""
    items, fails = [], []
    for grp, name, tkr in ASSETS:
        s = raw.get(tkr)
        if not s or len(s) < 60:
            fails.append(tkr)
            continue
        c = [v for _, v in s]
        row = {"grp": grp, "name": name, "tkr": tkr, "date": s[-1][0]}
        for k, n in OFFSETS.items():
            row[k] = (c[-1] / c[-1 - n] - 1) * 100 if len(c) > n else None
        row["ma200"] = (c[-1] / (sum(c[-200:]) / 200) - 1) * 100 if len(c) >= 200 else None
        items.append(row)
    if not items:
        raise ValueError("가격 데이터 없음")
    cash = next((x for x in items if x["tkr"] == "BIL"), None)
    for x in items:
        for k in ("r1m", "r3m", "r6m", "r1y"):
            x[k + "_ex"] = None if (cash is None or x[k] is None or cash[k] is None) else x[k] - cash[k]
    return {
        "title": "자산군 가격 상대강도", "asof": max(x["date"] for x in items), "source": "야후 파이낸스 · 대표 ETF 수정종가",
        "items": items, "fails": fails,
        "note": "가격 기반 상대강도입니다. 오른 자산이 '돈이 들어온 곳'이라는 뜻은 아닙니다(자금 유입·유출은 별도 통계). '현금 대비'는 초단기국채 ETF(BIL) 수익률을 뺀 값입니다.",
    }


def block_rs():
    import yfinance as yf
    raw = {}
    for _, _, tkr in ASSETS:
        try:
            df = yf.Ticker(tkr).history(period="2y", auto_adjust=True)
            raw[tkr] = [(i.strftime("%Y-%m-%d"), float(v)) for i, v in df["Close"].dropna().items()]
        except Exception as e:
            print(f"[자산이동] {tkr} 실패: {e}")
        time.sleep(0.3)
    return compute_rs(raw)


# ---------------------------------------------------------------- 5) 수동 입력
def block_manual():
    rows = [dict(r) for r in MANUAL if r.get("value")]
    if not rows:
        raise ValueError("수동 입력 값 없음")
    asof = max(r["as_of"] for r in rows)
    for r in rows:
        r["lag"] = (_today() - dt.date.fromisoformat(r["as_of"])).days
    return {"title": "중앙은행·금 ETF (수동 입력)", "asof": asof, "source": "flows.py 의 MANUAL (직접 고침)", "rows": rows,
            "note": "자동 수집이 어려워 직접 적은 값입니다. 보고분과 WGC 추정치가 섞여 있고 분기 자료는 발표가 한 달 이상 늦습니다. 값을 고칠 때는 출처·기준일을 같이 고치세요."}


# ---------------------------------------------------------------- 전체
def build(krx=None):
    """collect.py 에서 호출. 어떤 일이 있어도 예외를 던지지 않는다."""
    try:
        cache = _load_cache()
        blocks = {
            "gold": _run("gold", block_gold, cache),
            "mmf": _run("mmf", block_mmf, cache),
            "krx": _run("krx", lambda: block_krx(krx), cache),
            "rs": _run("rs", block_rs, cache),
            "manual": _run("manual", block_manual, cache),
        }
        _save_cache(cache)
        ok = sum(1 for b in blocks.values() if b["ok"])
        print(f"[자산이동] {ok}/{len(blocks)}개 칸 성공")
        return {"updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "blocks": blocks}
    except Exception as e:
        print("[자산이동] 전체 실패:", type(e).__name__, e)
        return {"error": f"{type(e).__name__}: {e}"}
