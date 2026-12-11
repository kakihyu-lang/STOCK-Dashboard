"""다음 FOMC 금리 전망 (경제지표 탭).
CME FedWatch는 유료 API라서, 같은 원리(30일 연방기금금리 선물 = 100 - 시장이 예상하는 평균 금리)로 직접 계산한다.
  · 회의 다음 달 선물 가격 → 회의 뒤의 시장 예상 금리
  · 현재 실효 연방기금금리(FRED DFF)와 비교 → 25bp 단위 인하/동결/인상 확률(근사)
선물을 못 받으면 '2년 국채금리 − 정책금리' 차이로 방향만 보여 준다.
"""
import datetime as dt

import econ

# 연준 공식 일정 (결정 발표일 = 2일째). 매년 연준이 다음 해 일정을 발표하면 여기에 추가한다.
FOMC = ["2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28",
        "2027-09-15", "2027-10-27", "2027-12-08"]
MONTH = "FGHJKMNQUVXZ"


def next_meeting(today=None):
    today = today or dt.date.today()
    for d in FOMC:
        if dt.date.fromisoformat(d) >= today:
            return d
    return None


def _future_price(year, month):
    """야후의 30일 연방기금금리 선물 (예: 2027년 2월 → ZQG27.CBT). 실패하면 None."""
    sym = f"ZQ{MONTH[month - 1]}{str(year)[2:]}.CBT"
    try:
        import yfinance as yf
        df = yf.Ticker(sym).history(period="10d", auto_adjust=False)
        v = df["Close"].dropna()
        if len(v):
            return float(v.iloc[-1]), sym
    except Exception as e:
        print("[금리전망] 선물 실패", sym, str(e)[:80])
    return None


def _last(code):
    try:
        obs = [(d, v) for d, v in econ.fred(code) if v is not None]
        return obs[-1] if obs else None
    except Exception as e:
        print("[금리전망] FRED 실패", code, str(e)[:80])
        return None


def probabilities(delta_bp):
    """시장 내재 금리 변화(bp)를 25bp 단위 확률로. 한 번에 25bp 넘게 반영되면 '여러 번' 가능성으로 표시."""
    n = delta_bp / 25.0
    cut, hike = max(0.0, -n), max(0.0, n)
    cut, hike = min(cut, 1.0), min(hike, 1.0)
    return {"cut": round(cut * 100), "hold": round((1 - max(cut, hike)) * 100), "hike": round(hike * 100),
            "big": abs(n) > 1.0}


def build(today=None):
    today = today or dt.date.today()
    meet = next_meeting(today)
    out = {"meeting": meet, "days": None, "ok": False}
    if not meet:
        return out
    md = dt.date.fromisoformat(meet)
    out["days"] = (md - today).days
    eff, up, lo, y2 = _last("DFF"), _last("DFEDTARU"), _last("DFEDTARL"), _last("DGS2")
    if eff:
        out["eff"] = round(eff[1], 2)
    if up and lo:
        out["range"] = [round(lo[1], 2), round(up[1], 2)]
    if y2 and eff:
        out["y2"] = round(y2[1], 2)
        out["y2_gap"] = round(y2[1] - eff[1], 2)         # 음수 = 시장이 인하를 앞서 반영
    # 회의 다음 달 선물
    ny, nm = (md.year + (md.month == 12), md.month % 12 + 1)
    fut = _future_price(ny, nm)
    if fut and eff:
        implied = 100 - fut[0]
        delta = (implied - eff[1]) * 100
        out.update(implied=round(implied, 3), delta_bp=round(delta), src=fut[1], ok=True, **probabilities(delta))
    print(f"[금리전망] 다음 FOMC {meet} (D-{out['days']}), 현재 {out.get('eff')}%, 변화 {out.get('delta_bp')}bp, 확률 "
          f"{ {k: out.get(k) for k in ('cut', 'hold', 'hike')} }")
    return out
