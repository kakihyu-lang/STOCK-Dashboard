"""투자유형 벤치마크 (대시보드 '투자유형' 탭).

유형별 대표 ETF의 가격(배당 반영)으로 수익률·변동성·최대낙폭·200일선·누적곡선을 계산한다.
ETF는 '그 유형의 성격'을 보여주는 대용품이며, 특정 투자자의 실제 성과와는 다르다.
가격은 야후파이낸스(yfinance)에서 받는다. 일부 종목이 실패해도 나머지로 표를 만든다.
"""
import math
import time

# (유형, 한 줄 설명, [(티커, 이름), ...])
TYPES = [
    ("인덱스", "시장 전체를 그대로 보유. 모든 유형의 비교 기준", [("VOO", "S&P 500"), ("QQQ", "나스닥 100")]),
    ("가치", "이익·자산에 비해 싼 주식", [("VTV", "미국 가치주")]),
    ("우량(퀄리티)", "수익성·재무가 탄탄한 기업", [("QUAL", "미국 우량주")]),
    ("성장", "매출·이익이 빠르게 크는 기업", [("VUG", "미국 성장주")]),
    ("모멘텀", "최근 1년 많이 오른 종목 (12-1개월 위험조정)", [("SPMO", "S&P 500 모멘텀"), ("MTUM", "MSCI 미국 모멘텀")]),
    ("저변동·방어", "가격이 덜 출렁이는 종목", [("USMV", "미국 저변동")]),
    ("퀀트 멀티팩터", "가치·모멘텀·퀄리티 등을 섞어 규칙으로 선정", [("LRGF", "미국 멀티팩터")]),
    ("자산배분", "주식·채권·실물 등을 섞어 분산", [("AOR", "성장형 자산배분 60/40"), ("ALLW", "올웨더(브리지워터)")]),
    ("매크로·추세추종", "선물로 상승·하락 추세를 따라감", [("DBMF", "매니지드 퓨처스")]),
]
BASE = "VOO"            # 비교 기준
DAYS = 253              # 곡선에 보내는 거래일 수 (약 1년)


def _fetch_one(sym):
    import yfinance as yf
    last = None
    for k in (1, 2):
        try:
            df = yf.Ticker(sym).history(period="4y", interval="1d", auto_adjust=True)
            s = {i.strftime("%Y-%m-%d"): float(v) for i, v in df["Close"].dropna().items() if float(v) > 0}
            if len(s) > 30:
                return s
            last = ValueError("데이터 부족")
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(2)
    raise last or ValueError("가격 없음")


def fetch_all():
    raw, fails = {}, []
    for _, _, etfs in TYPES:
        for sym, _ in etfs:
            try:
                raw[sym] = _fetch_one(sym)
            except Exception as e:  # noqa: BLE001
                fails.append(sym)
                print(f"[투자유형] {sym} 실패: {type(e).__name__} {e}")
    return raw, fails


def _ret(c, n):
    return round((c[-1] / c[-1 - n] - 1) * 100, 1) if len(c) > n else None


def metrics(c):
    """c: 오래된 순 종가 리스트(앞쪽 None 제외)."""
    out = {"r1m": _ret(c, 21), "r3m": _ret(c, 63), "r6m": _ret(c, 126), "r1y": _ret(c, 252), "r3y": _ret(c, 756)}
    w = c[-253:]
    if len(w) >= 120:
        r = [w[i] / w[i - 1] - 1 for i in range(1, len(w))]
        m = sum(r) / len(r)
        vol = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252) * 100
        peak, mdd = w[0], 0.0
        for p in w:
            peak = max(peak, p)
            mdd = min(mdd, p / peak - 1)
        out["vol"] = round(vol, 1)
        out["mdd"] = round(mdd * 100, 1)
        # 수익÷위험 (무위험금리 0% 가정, 1년 수익률 ÷ 연 변동성)
        out["ratio"] = round(out["r1y"] / vol, 2) if out["r1y"] is not None and vol > 0 else None
        out["off_high"] = round((w[-1] / max(w) - 1) * 100, 1)
    else:
        out.update(vol=None, mdd=None, ratio=None, off_high=None)
    out["ma200"] = round((c[-1] / (sum(c[-200:]) / 200) - 1) * 100, 1) if len(c) >= 200 else None
    return out


def compute(raw, fails=None):
    """raw: {티커: {날짜: 종가}} → 대시보드용 dict."""
    fails = list(fails or [])
    if BASE in raw:
        dates = sorted(raw[BASE])
    else:
        dates = sorted(set().union(*[set(s) for s in raw.values()])) if raw else []
    if not dates:
        return {"error": "가격 데이터 없음", "fails": fails}
    last_date = dates[-1]
    grid = dates[-DAYS:]
    items, series = [], {}
    for tname, desc, etfs in TYPES:
        for sym, name in etfs:
            s = raw.get(sym)
            if not s:
                continue
            ds = sorted(d for d in s if d <= last_date)
            c = [s[d] for d in ds]
            if len(c) < 60 or ds[-1] < dates[-5]:   # 최근 거래일 데이터가 없으면 제외
                fails.append(sym)
                continue
            m = metrics(c)
            m.update(type=tname, desc=desc, tkr=sym, name=name, last=round(c[-1], 2), since=ds[0][:7])
            items.append(m)
            # 곡선: 그리드 날짜마다 가장 가까운 이전 값 (없으면 null)
            i, cur, ser = 0, None, []
            for d in grid:
                while i < len(ds) and ds[i] <= d:
                    cur = s[ds[i]]
                    i += 1
                ser.append(round(cur, 2) if cur is not None else None)
            series[sym] = ser
    if not items:
        return {"error": "계산 가능한 ETF 없음", "fails": fails}
    return {"asof": last_date, "base": BASE, "items": items, "dates": grid, "series": series,
            "types": [{"name": t, "desc": d} for t, d, _ in TYPES], "fails": sorted(set(fails))}


def build():
    try:
        raw, fails = fetch_all()
        res = compute(raw, fails)
        if res.get("error"):
            print("[투자유형] 실패:", res["error"])
        else:
            print(f"[투자유형] {len(res['items'])}개 ETF 계산, 실패 {len(res['fails'])}개, 기준일 {res['asof']}")
        return res
    except Exception as e:  # noqa: BLE001
        print(f"[투자유형] 실패: {type(e).__name__} {e}")
        return {"error": f"{type(e).__name__}", "fails": []}
