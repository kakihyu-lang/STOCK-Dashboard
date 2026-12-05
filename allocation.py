"""동적자산배분 신호 계산 (강환국 유튜브 전략, 엑셀 '동적자산23년_2월_수정본' 과 같은 계산).

엑셀 입력 방식을 그대로 따른다.
  - 매월 마지막 거래일의 일별 데이터 사용
  - 주가 = Open, 이동평균선 열 = Adj Close
  - 1/3/6/12개월 수익률과 13612W 스코어는 주가(Open)로 계산
  - 12개월 이동평균 = 최근 12개 월말 Adj Close 평균

collect.py 가 build() 를 불러 data.js 의 "alloc" 항목으로 넣는다.
"""
import datetime as dt

# ---- 설정 (엑셀 '포트폴리오' 시트) ----
TOTAL_MANWON = 160          # 총 투자금액(만원)
DYN_RATIO = 0.4             # 동적자산배분 비중
RUNNING = ["baa_g", "dual", "bond"]   # 실제 운용하는 전략(금액을 1/3씩 배정)

NAMES = {
    "SPY": "미국주식", "VEA": "선진국 주식", "VWO": "개발도상국 주식", "BND": "미국혼합채권",
    "QQQ": "나스닥", "AGG": "미국종합채권", "TIP": "물가연동채", "PDBC": "원자재",
    "BIL": "초단기국채(현금)", "IEF": "미국 중기국채", "TLT": "미국 장기국채", "LQD": "미국 회사채",
    "EFA": "선진국 주식(EAFE)", "SHY": "미국 단기국채", "HYG": "하이일드 채권", "BWX": "국제 채권",
    "EMB": "개도국 채권", "IWM": "미국 소형주", "VGK": "유럽 주식", "EWJ": "일본 주식",
    "VNQ": "미국 리츠", "GLD": "금", "EEM": "개발도상국 주식(EEM)", "CASH": "현금",
}
TICKERS = [t for t in NAMES if t != "CASH"]

BONDS8 = ["SHY", "IEF", "TLT", "TIP", "LQD", "HYG", "BWX", "EMB"]
BAA_SAFE = ["TIP", "PDBC", "BIL", "IEF", "TLT", "LQD", "BND"]
VAA_SAFE = ["LQD", "IEF", "SHY"]


# ---- 지표 ----
def metrics(series):
    """series: {ticker: [(date, open, adjclose), ...]} 월말 13개 이상, 마지막이 기준일."""
    m = {}
    for t, rows in series.items():
        if len(rows) < 13:
            continue
        p = [r[1] for r in rows]
        a = [r[2] for r in rows]
        r1, r3, r6, r12 = (p[-1] / p[-1 - k] - 1 for k in (1, 3, 6, 12))
        sma = sum(a[-12:]) / 12
        m[t] = {
            "price": p[-1], "r1": r1, "r3": r3, "r6": r6, "r12": r12,
            "score": 12 * r1 + 4 * r3 + 2 * r6 + r12,
            "sma": sma, "ratio": p[-1] / sma,
        }
    return m


def top(m, tickers, key, n):
    return sorted(tickers, key=lambda t: m[t][key], reverse=True)[:n]


def add(w, t, x):
    if x > 1e-9:
        w[t] = w.get(t, 0) + x


def detail(m, tickers, *keys):
    return [{"t": t, **{k: round(m[t][k], 4) for k in keys}} for t in tickers]


# ---- 전략 (엑셀 시트와 같은 규칙) ----
def baa_safe(m, w, share):
    """안전자산 7개 중 현재가/12개월 이동평균 상위 3개, 이동평균보다 낮으면 그 몫은 BIL."""
    for t in top(m, BAA_SAFE, "ratio", 3):
        add(w, t if m[t]["price"] > m[t]["sma"] else "BIL", share / 3)


def s_baa_g(m):
    canary = ["SPY", "VEA", "VWO", "BND"]
    off = all(m[t]["score"] > 0 for t in canary)
    w = {}
    if off:
        add(w, top(m, ["QQQ", "VEA", "VWO", "AGG"], "score", 1)[0], 1)
    else:
        baa_safe(m, w, 1)
    return {"mode": "공격" if off else "안전", "weights": w,
            "canary": detail(m, canary, "score"),
            "rule": "카나리아(SPY·VEA·VWO·BND) 스코어가 모두 0 초과면 QQQ·VEA·VWO·AGG 중 1위 100%, 아니면 안전자산 상위 3개(이동평균 아래면 BIL)"}


def s_baa_b(m):
    canary = ["SPY", "VEA", "VWO", "BND"]
    off = all(m[t]["score"] >= 0 for t in canary)
    w = {}
    if off:
        for t in top(m, ["QQQ", "VEA", "VWO", "AGG", "SPY", "VGK", "EWJ", "VNQ", "GLD", "TLT", "HYG", "LQD"], "score", 6):
            add(w, t, 1 / 6)
    else:
        baa_safe(m, w, 1)
    return {"mode": "공격" if off else "안전", "weights": w,
            "canary": detail(m, canary, "score"),
            "rule": "카나리아 모두 0 이상이면 공격자산 12개 중 상위 6개, 아니면 BAA 안전자산 규칙"}


def s_dual(m):
    w = {}
    off = m["SPY"]["r12"] > 0
    if off:
        add(w, top(m, ["SPY", "EFA"], "r12", 1)[0], 1)
    else:
        for t in top(m, BONDS8, "r6", 3):
            add(w, t if m[t]["r6"] > 0 else "CASH", 1 / 3)
    return {"mode": "공격" if off else "안전", "weights": w,
            "canary": detail(m, ["SPY", "EFA"], "r12"),
            "rule": "SPY 1년 수익률이 0 초과면 SPY·EFA 중 1년 수익률 높은 쪽 100%, 아니면 채권 8개 중 6개월 상위 3개(마이너스면 현금)"}


def s_bond(m):
    w = {}
    for t in top(m, BONDS8, "r6", 3):
        add(w, t if m[t]["r6"] > 0 else "CASH", 1 / 3)
    return {"mode": "채권", "weights": w, "canary": [],
            "rule": "채권 8개 중 6개월 수익률 상위 3개, 마이너스면 그 몫은 현금"}


def s_paa(m):
    assets = ["SPY", "QQQ", "IWM", "VGK", "EWJ", "EEM", "VNQ", "GLD", "PDBC", "HYG", "LQD", "TLT"]
    down = sum(m[t]["price"] < m[t]["sma"] for t in assets)
    safe = min(down, 6) / 6
    w = {}
    add(w, "IEF", safe)
    for t in top(m, assets, "ratio", 6):
        add(w, t, (1 - safe) / 6)
    return {"mode": f"하락추세 {down}개", "weights": w, "canary": [],
            "rule": "12개 중 이동평균 아래 개수 n → IEF n/6(6개 이상 100%), 나머지는 현재가/이동평균 상위 6개"}


def s_vaa_a(m):
    offa = ["SPY", "EFA", "EEM", "AGG"]
    off = all(m[t]["score"] >= 0 for t in offa)
    w = {}
    add(w, top(m, offa if off else VAA_SAFE, "score", 1)[0], 1)
    return {"mode": "공격" if off else "안전", "weights": w,
            "canary": detail(m, offa, "score"),
            "rule": "SPY·EFA·EEM·AGG 스코어가 모두 0 이상이면 그중 1위, 아니면 LQD·IEF·SHY 중 1위 100%"}


def s_vaa_m(m):
    assets = ["SPY", "QQQ", "IWM", "VGK", "EWJ", "EEM", "VNQ", "GLD", "PDBC", "HYG", "LQD", "TLT"]
    bad = sum(m[t]["score"] < 0 for t in assets)
    safe = min(bad, 4) / 4
    w = {}
    add(w, top(m, VAA_SAFE, "score", 1)[0], safe)
    for t in top(m, assets, "score", 5):
        add(w, t, (1 - safe) / 5)
    return {"mode": f"하락 {bad}개", "weights": w, "canary": [],
            "rule": "12개 중 스코어 마이너스 개수 n → 안전자산 n×25%(4개 이상 100%), 나머지는 스코어 상위 5개"}


def s_daa(m):
    a, b = m["VWO"]["score"] >= 0, m["BND"]["score"] >= 0
    offr = (a + b) / 2
    assets = ["SPY", "QQQ", "IWM", "VGK", "EWJ", "EEM", "VNQ", "GLD", "PDBC", "HYG", "LQD", "TLT"]
    w = {}
    for t in top(m, assets, "score", 6):
        add(w, t, offr / 6)
    add(w, top(m, VAA_SAFE, "score", 1)[0], 1 - offr)
    return {"mode": f"공격 {int(offr * 100)}%", "weights": w,
            "canary": detail(m, ["VWO", "BND"], "score"),
            "rule": "VWO·BND 스코어 둘 다 0 이상 공격 100%, 하나만 50%, 둘 다 아니면 0% → 공격분은 상위 6개, 나머지는 LQD·IEF·SHY 중 1위"}


STRATS = [
    ("baa_g", "BAA 공격형", s_baa_g), ("dual", "변형 듀얼모멘텀", s_dual), ("bond", "채권 동적자산배분", s_bond),
    ("baa_b", "BAA 균형형", s_baa_b), ("paa", "PAA", s_paa), ("vaa_a", "VAA 공격형", s_vaa_a),
    ("vaa_m", "VAA 중도형", s_vaa_m), ("daa", "DAA", s_daa),
]


def signals(series):
    m = metrics(series)
    missing = [t for t in TICKERS if t not in m]
    out = []
    for key, name, fn in STRATS:
        try:
            r = fn(m)
            r["weights"] = sorted(([t, round(x, 4)] for t, x in r["weights"].items()), key=lambda z: -z[1])
        except KeyError as e:
            r = {"mode": "데이터 부족", "weights": [], "canary": [], "rule": f"{e} 데이터가 없습니다"}
        out.append({"key": key, "name": name, "running": key in RUNNING, **r})
    table = [{"t": t, **{k: round(v, 4) for k, v in m[t].items()}} for t in TICKERS if t in m]
    return out, table, missing


# ---- 데이터 수집 ----
def month_ends(df_t, today):
    """일별 DataFrame -> 완료된 월의 월말 행들, 그리고 최신 일자 행."""
    df_t = df_t.dropna(subset=["Open", "Adj Close"])
    rows = [(d.date(), float(r["Open"]), float(r["Adj Close"])) for d, r in df_t.iterrows()]
    by = {}
    for r in rows:
        by[(r[0].year, r[0].month)] = r
    cur = (today.year, today.month)
    done = [by[k] for k in sorted(by) if k < cur]
    return done, (rows[-1] if rows else None)


def fetch(today=None):
    import yfinance as yf
    today = today or dt.date.today()
    start = (today.replace(day=1) - dt.timedelta(days=430)).isoformat()
    df = yf.download(TICKERS, start=start, interval="1d", auto_adjust=False,
                     group_by="ticker", progress=False, threads=True)
    confirmed, preview = {}, {}
    for t in TICKERS:
        try:
            done, last = month_ends(df[t], today)
        except Exception as e:
            print("[자산배분]", t, "실패:", e)
            continue
        confirmed[t] = done[-13:]
        if last and done and last[0] > done[-1][0]:
            preview[t] = (done + [last])[-13:]
        else:
            preview[t] = done[-13:]
    return confirmed, preview


def amounts():
    dyn = TOTAL_MANWON * DYN_RATIO
    return {"total": TOTAL_MANWON, "dyn": dyn, "per": round(dyn / len(RUNNING), 2)}


def pack(series):
    sig, table, missing = signals(series)
    asof = max((v[-1][0] for v in series.values() if v), default=None)
    return {"asof": asof.isoformat() if asof else None, "strategies": sig, "table": table, "missing": missing}


def build():
    try:
        confirmed, preview = fetch()
    except Exception as e:
        print("[자산배분] 수집 실패:", e)
        return None
    res = {"confirmed": pack(confirmed), "preview": pack(preview),
           "names": NAMES, "money": amounts(), "running": RUNNING}
    print("[자산배분] 확정", res["confirmed"]["asof"], "/ 미리보기", res["preview"]["asof"])
    return res


if __name__ == "__main__":
    import json
    print(json.dumps(build(), ensure_ascii=False, indent=1)[:3000])
