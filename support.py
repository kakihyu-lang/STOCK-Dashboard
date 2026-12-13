"""전저점 표 (대시보드 '전저점' 탭).

전저점 = 앞뒤 10거래일 중 장중 저가가 가장 낮은 날 가운데 가장 최근 것.
최근 3거래일은 저점으로 보지 않고, 뒤에 10거래일이 다 안 지난 저점은 '미확정'.
"""
import datetime as dt

import yfinance as yf

W, SKIP = 10, 3

# 섹터별 (야후 티커, 표시 이름) — 종목을 넣고 빼려면 이 목록만 고치면 됩니다.
SECTORS = [
    ("AI 전력기기·송배전", [("GEV", "GE버노바"), ("ETN", "이튼"), ("267260.KS", "HD현대일렉트릭")]),
    ("원자력", [("CEG", "컨스텔레이션"), ("VST", "비스트라")]),
    ("스테이블코인·결제", [("CRCL", "써클"), ("COIN", "코인베이스"), ("V", "비자")]),
    ("우주·국방위성", [("SPCX", "스페이스X"), ("RKLB", "로켓랩")]),
    ("보안·양자·광물", [("PANW", "팔로알토"), ("MP", "MP머티리얼즈"), ("IBM", "IBM")]),
]


def analyze(rows):
    """rows: 오래된 순 [(날짜, 저가, 종가)] → 현재가·전저점·그 아래 저점."""
    n = len(rows)
    if n <= W + SKIP:
        return None
    lows = [r[1] for r in rows]
    piv = [i for i in range(W, n - SKIP) if lows[i] == min(lows[i - W:i + W + 1])]
    if not piv:
        return None
    i = piv[-1]
    price, low = rows[-1][2], lows[i]
    # 그 아래 저점: 전저점과 현재가보다 모두 낮은 과거 저점 중 가장 최근 것
    under = [j for j in piv[:-1] if lows[j] < min(low, price)]
    j = under[-1] if under else None
    return {
        "price": round(price, 2),
        "low": round(low, 2), "low_date": rows[i][0],
        "gap": round((price / low - 1) * 100, 1),
        "confirmed": i < n - W,
        "next": round(lows[j], 2) if j is not None else None,
        "next_date": rows[j][0] if j is not None else None,
        "asof": rows[-1][0],
    }


def _rows(sym):
    h = yf.Ticker(sym).history(period="2y", interval="1d", auto_adjust=False)
    h = h.dropna(subset=["Low", "Close"])
    return [(d.strftime("%Y-%m-%d"), float(lo), float(c))
            for d, lo, c in zip(h.index, h["Low"], h["Close"])]


def build():
    items, fails = [], []
    for sector, sym, name in [(sec, s, n) for sec, lst in SECTORS for s, n in lst]:
        try:
            res = analyze(_rows(sym))
        except Exception as e:  # noqa: BLE001
            print(f"[전저점] {sym} 실패: {type(e).__name__} {e}")
            res = None
        if res:
            items.append(dict(res, sector=sector, sym=sym, name=name, kr=sym.endswith((".KS", ".KQ"))))
        else:
            fails.append(sym)
    print(f"[전저점] {len(items)}개 계산, 실패 {len(fails)}개")
    return {"items": items, "fails": fails,
            "updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
