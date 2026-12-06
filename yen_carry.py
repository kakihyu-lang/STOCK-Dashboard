"""엔캐리 청산 위험 점수 (대시보드 '경제지표' 탭 맨 위).

엔캐리 규모를 직접 재는 통계는 없다. 그래서 '청산이 일어나기 쉬운 조건'과 '청산이 시작된 흔적'을 5개 지표로 나눠 0~100점으로 만들고 가중 평균한다.
  1) 엔 강세 속도    : 엔·달러 1개월 변화 (엔이 빨리 오를수록 위험)
  2) 엔 변동성       : 엔·달러 20일 실현변동성 ÷ 1년 중앙값 (변동성이 커질수록 위험)
  3) 위험자산 충격   : VIX 수준 + 나스닥 60일 고점 대비 낙폭
  4) 포지션 쏠림     : CFTC 헤지펀드의 엔 선물 순포지션 (엔 매도가 많이 쌓였을수록 청산할 물량이 많음)
  5) 금리차 축소     : 미·일 2년 금리차의 3개월 변화 (좁혀질수록 위험)
점수 기준은 2024년 8월 급락 같은 과거 사례에 맞춘 참고용 경험 규칙이며, 예측 모델이 아니다.
"""
import datetime as dt
import math
import time

import requests

WEIGHTS = {"move": 0.25, "vol": 0.20, "risk": 0.20, "cftc": 0.20, "spread": 0.15}
LABELS = [(60, "청산 진행 가능성"), (35, "주의"), (0, "안정")]
EVENTS = [("2024-07-10", "엔 약세 정점 직전"), ("2024-07-31", "BOJ 인상 직후"), ("2024-08-05", "엔캐리 청산 급락일"),
          ("2025-04-07", "미국 관세 충격")]
START = "2023-06-01"
MIN_BASE = 100          # 변동성 기준값에 필요한 최소 거래일 수


def clip(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def label(score):
    for th, name in LABELS:
        if score >= th:
            return name


# ---------------------------------------------------------------- 데이터 받기
def fetch_prices():
    """엔·달러, VIX, 나스닥 일별 종가 (야후). → {날짜: (jpy, vix, nasdaq)}"""
    import yfinance as yf
    out = {}
    cols = {}
    for key, sym in (("jpy", "JPY=X"), ("vix", "^VIX"), ("nas", "^IXIC")):
        df = yf.Ticker(sym).history(start=START, auto_adjust=False)
        cols[key] = {i.strftime("%Y-%m-%d"): float(v) for i, v in df["Close"].dropna().items()}
    for d in sorted(set(cols["jpy"]) & set(cols["vix"]) & set(cols["nas"])):
        out[d] = (cols["jpy"][d], cols["vix"][d], cols["nas"][d])
    if not out:
        raise ValueError("가격 데이터 없음")
    return out


def fetch_cftc():
    """CFTC 헤지펀드(레버리지 펀드)의 엔 선물 순포지션(계약 수). → [(보고일, 순포지션)]  (공식 공개 API, 매주 금요일 갱신)"""
    url = ("https://publicreporting.cftc.gov/resource/gpe5-46if.json"
           "?$select=report_date_as_yyyy_mm_dd,lev_money_positions_long,lev_money_positions_short"
           "&$where=cftc_contract_market_code='097741' AND report_date_as_yyyy_mm_dd>='2023-01-01'"
           "&$order=report_date_as_yyyy_mm_dd&$limit=1000")
    r = requests.get(url, timeout=(5, 20), headers={"User-Agent": "Mozilla/5.0 market-board"})
    r.raise_for_status()
    out = [(x["report_date_as_yyyy_mm_dd"][:10],
            float(x["lev_money_positions_long"]) - float(x["lev_money_positions_short"])) for x in r.json()]
    if not out:
        raise ValueError("CFTC 데이터 없음")
    return out


# ---------------------------------------------------------------- 점수 계산
def _vol20(jpy, i):
    if i < 20:
        return None
    r = [math.log(jpy[k] / jpy[k - 1]) for k in range(i - 19, i + 1)]
    m = sum(r) / 20
    return math.sqrt(sum((x - m) ** 2 for x in r) / 19) * math.sqrt(252) * 100


def score_at(dates, jpy, vix, nas, i, cftc=None, spread=None):
    """i번째 거래일의 (총점, 구성 지표 목록). 계산에 필요한 자료가 없는 지표는 빼고 가중치를 다시 나눈다."""
    d = dates[i]
    parts = {}
    # 1) 엔 강세 속도
    if i >= 21:
        chg = jpy[i] / jpy[i - 21] - 1
        parts["move"] = (clip(-chg / 0.06) * 100, f"엔·달러 1개월 {chg * 100:+.1f}%", f"{jpy[i]:.1f}엔")
    # 2) 엔 변동성
    v = _vol20(jpy, i)
    vols = [x for x in (_vol20(jpy, k) for k in range(max(20, i - 250), i)) if x is not None]
    if v is not None and len(vols) >= MIN_BASE:
        base = sorted(vols)[len(vols) // 2]
        ratio = v / base
        parts["vol"] = (clip(ratio - 1) * 100, f"20일 변동성 {v:.1f}% (평소의 {ratio:.1f}배)", f"{ratio:.1f}배")
    # 3) 위험자산 충격
    hi = max(nas[max(0, i - 60):i + 1])
    dd = nas[i] / hi - 1
    s_vix, s_dd = clip((vix[i] - 15) / 20), clip(-dd / 0.12)
    parts["risk"] = ((s_vix + s_dd) / 2 * 100, f"VIX {vix[i]:.1f} · 나스닥 고점 대비 {dd * 100:.1f}%", f"VIX {vix[i]:.0f}")
    # 4) 포지션 쏠림 (CFTC는 화요일 기준, 금요일 공개 → 보고일+3일 뒤부터 사용)
    if cftc:
        known = [(rd, n) for rd, n in cftc if (dt.date.fromisoformat(rd) + dt.timedelta(days=3)).isoformat() <= d]
        if len(known) >= 52:
            win = [n for _, n in known[-156:]]
            cur = known[-1][1]
            pct = sum(1 for n in win if n <= cur) / len(win)      # 낮을수록 엔 매도(숏)가 많이 쌓인 상태
            parts["cftc"] = ((1 - pct) * 100, f"헤지펀드 엔 순포지션 {cur / 1000:+.0f}천 계약 (3년 중 하위 {pct * 100:.0f}%)",
                             f"{cur / 1000:+.0f}천")
    # 5) 금리차 축소 (현재값과 3개월 전 값은 최신일에만 계산 가능)
    if spread and i == len(dates) - 1:
        cur, past = spread
        if cur is not None and past is not None:
            ch = cur - past
            parts["spread"] = (clip((0.3 - ch) / 0.9) * 100, f"미·일 2년 금리차 {cur:.2f}%p (3개월 {ch:+.2f}%p)", f"{ch:+.2f}%p")
    if not parts:
        return None, []
    w = sum(WEIGHTS[k] for k in parts)
    total = sum(parts[k][0] * WEIGHTS[k] for k in parts) / w
    items = [{"key": k, "score": round(parts[k][0]), "weight": round(WEIGHTS[k] / w * 100), "text": parts[k][1],
              "short": parts[k][2]} for k in ("move", "vol", "risk", "cftc", "spread") if k in parts]
    return total, items


NAMES = {"move": "엔 강세 속도", "vol": "엔 변동성", "risk": "위험자산 충격", "cftc": "포지션 쏠림", "spread": "금리차 축소"}


def compute(prices, cftc, spread):
    dates = sorted(prices)
    jpy, vix, nas = ([prices[d][k] for d in dates] for k in range(3))
    i = len(dates) - 1
    total, items = score_at(dates, jpy, vix, nas, i, cftc, spread)
    for it in items:
        it["name"] = NAMES[it["key"]]
    res = {"asof": dates[i], "score": None if total is None else round(total), "label": None if total is None else label(total),
           "parts": items, "usdjpy": round(jpy[i], 2)}
    # 과거 사례 (같은 계산으로 그날의 점수)
    ev = []
    for d, name in EVENTS:
        k = max((n for n, x in enumerate(dates) if x <= d), default=None)
        if k is not None and dates[k] >= START:
            t, _ = score_at(dates, jpy, vix, nas, k, cftc, spread)
            if t is not None:
                ev.append({"date": dates[k], "name": name, "score": round(t), "label": label(t)})
    res["events"] = ev
    # 최근 2년 흐름 (주 1회)
    hist = []
    for k in range(len(dates) - 1, MIN_BASE + 20, -5):
        if dates[k] < (dt.date.fromisoformat(dates[i]) - dt.timedelta(days=730)).isoformat():
            break
        t, _ = score_at(dates, jpy, vix, nas, k, cftc, spread)
        if t is not None:
            hist.append([dates[k], round(t)])
    res["history"] = hist[::-1]
    res["line"] = [[dates[k], round(jpy[k], 2)] for k in range(max(0, len(dates) - 260), len(dates), 5)]
    return res


def build(spread=None):
    """spread = (현재 미·일 2년 금리차, 3개월 전 값) — econ.build()의 행에서 가져옴"""
    t0 = time.time()
    try:
        prices = fetch_prices()
    except Exception as e:
        print("[엔캐리] 가격 실패:", e)
        return {"error": str(e)}
    try:
        cftc = fetch_cftc()
    except Exception as e:
        print("[엔캐리] CFTC 실패:", e)
        cftc = None
    res = compute(prices, cftc, spread)
    res["missing"] = [NAMES[k] for k in WEIGHTS if k not in [p["key"] for p in res["parts"]]]
    print(f"[엔캐리] {res['asof']} {res['score']}점 ({res['label']}), 빠진 지표 {res['missing'] or '없음'}, {time.time() - t0:.0f}초")
    return res
