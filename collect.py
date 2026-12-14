"""시장 데이터 수집 -> data.js 생성.

사용법:
    pip install yfinance feedparser
    python collect.py

index.html 과 같은 폴더에 data.js 가 만들어진다. index.html 을 열면 끝.
평일 아침/마감 후에 작업 스케줄러(Windows) 또는 cron 으로 돌리면 자동 갱신된다.
"""
import json
import os
import time
import datetime as dt
from pathlib import Path

# GitHub 서버는 UTC 라서 '업데이트 시각'과 '오늘 날짜'가 어긋난다 → 한국시간으로 고정
os.environ["TZ"] = "Asia/Seoul"
if hasattr(time, "tzset"):
    time.tzset()

import feedparser
import yfinance as yf

import allocation  # 동적자산배분 신호 (allocation.py)
import econ  # 주요 경제지표 (econ.py)
import yen_carry  # 엔캐리 청산 위험 점수
import fed_outlook  # 다음 FOMC 금리 전망
import styles  # 투자유형 벤치마크 (유형별 대표 ETF 성적)
import holders  # 대표 투자자 13F 포트폴리오
import support  # 관심 종목 전저점
import flows  # 자산 이동 (금 포지션·MMF·수급·상대강도)

OUT = Path(__file__).parent / "data.js"
CAL = Path(__file__).parent / "calendar.json"  # 직접 편집하는 일정 파일
MAT = Path(__file__).parent / "materials.json"  # 오늘의 핵심재료 3 (직접 작성, 선택)

INDICES = [
    ("코스피", "^KS11", "KR"), ("코스닥", "^KQ11", "KR"),
    ("S&P 500", "^GSPC", "US"), ("나스닥", "^IXIC", "US"), ("다우", "^DJI", "US"),
    ("원/달러", "KRW=X", "FX"), ("미 10년물", "^TNX", "FX"),
    ("WTI", "CL=F", "FX"), ("금", "GC=F", "FX"),
]

# 관심종목: 원하는 대로 바꾸면 된다. 한국은 .KS(코스피) / .KQ(코스닥)
WATCH = [
    ("삼성전자", "005930.KS", "KR"), ("SK하이닉스", "000660.KS", "KR"),
    ("한미반도체", "042700.KS", "KR"), ("LG에너지솔루션", "373220.KS", "KR"),
    ("NVIDIA", "NVDA", "US"), ("Micron", "MU", "US"), ("Apple", "AAPL", "US"),
    ("Microsoft", "MSFT", "US"), ("Tesla", "TSLA", "US"), ("Broadcom", "AVGO", "US"),
]

# ---- 증시맵 -------------------------------------------------------------
# 한국: KRX 공식 업종 분류 + 시가총액 + 등락률을 pykrx 로 한 번에 받는다.
#       KRX 데이터포털(data.krx.co.kr) 무료 계정 로그인이 필요하다 (README 참고).
#       계정이 없거나 실패하면 아래 MAP_KR_FALLBACK (야후, 업종은 근사치) 로 대체한다.
KR_TOP_N = 250        # 시가총액 상위 몇 종목까지 그릴지
GAINER_MIN_CAP = 5e10   # 급등주 후보의 최소 시가총액 (500억원). 잡주를 거르는 용도
GAINER_N = 30           # 급등주 목록 길이
import os as _os, sys as _sys
INTRADAY = (_os.getenv("INTRADAY") == "1") or ("--intraday" in _sys.argv)  # run_morning.bat 이 켠다. 기본 False        # False: 장 마감(15:40) 전에는 직전 영업일 데이터로 마감 시황을 만든다. True: 장중 값 사용

MAP_KR_FALLBACK = [
    ("삼성전자", "005930.KS", "전기·전자"), ("SK하이닉스", "000660.KS", "전기·전자"),
    ("한미반도체", "042700.KS", "전기·전자"), ("리노공업", "058470.KQ", "전기·전자"),
    ("삼성전기", "009150.KS", "전기·전자"), ("LG에너지솔루션", "373220.KS", "전기·전자"),
    ("삼성SDI", "006400.KS", "전기·전자"),
    ("LG화학", "051910.KS", "화학"), ("POSCO퓨처엠", "003670.KS", "화학"),
    ("에코프로비엠", "247540.KQ", "화학"), ("에코프로", "086520.KQ", "화학"),
    ("현대차", "005380.KS", "운송장비·부품"), ("기아", "000270.KS", "운송장비·부품"),
    ("현대모비스", "012330.KS", "운송장비·부품"), ("HD현대중공업", "329180.KS", "운송장비·부품"),
    ("HD한국조선해양", "009540.KS", "운송장비·부품"),
    ("삼성바이오로직스", "207940.KS", "제약"), ("셀트리온", "068270.KS", "제약"),
    ("알테오젠", "196170.KQ", "제약"), ("HLB", "028300.KQ", "제약"),
    ("KB금융", "105560.KS", "은행"), ("신한지주", "055550.KS", "은행"),
    ("하나금융지주", "086790.KS", "은행"), ("삼성생명", "032830.KS", "보험"),
    ("NAVER", "035420.KS", "IT 서비스"), ("카카오", "035720.KS", "IT 서비스"),
    ("크래프톤", "259960.KS", "오락·문화"),
    ("한화에어로스페이스", "012450.KS", "기계·장비"), ("두산에너빌리티", "034020.KS", "기계·장비"),
    ("한국전력", "015760.KS", "전기·가스"), ("POSCO홀딩스", "005490.KS", "금속"),
    ("KT", "030200.KS", "통신"),
]

# 미국: GICS 11개 업종 (한글). 종목을 늘리거나 바꾸려면 여기만 고친다.
MAP_US = [
    ("NVIDIA", "NVDA", "정보기술"), ("Apple", "AAPL", "정보기술"), ("Microsoft", "MSFT", "정보기술"),
    ("Broadcom", "AVGO", "정보기술"), ("AMD", "AMD", "정보기술"), ("Micron", "MU", "정보기술"),
    ("Qualcomm", "QCOM", "정보기술"), ("Intel", "INTC", "정보기술"), ("TSMC", "TSM", "정보기술"),
    ("ASML", "ASML", "정보기술"), ("Oracle", "ORCL", "정보기술"), ("Salesforce", "CRM", "정보기술"),
    ("Adobe", "ADBE", "정보기술"), ("Palantir", "PLTR", "정보기술"),
    ("Alphabet", "GOOGL", "커뮤니케이션"), ("Meta", "META", "커뮤니케이션"),
    ("Netflix", "NFLX", "커뮤니케이션"), ("Disney", "DIS", "커뮤니케이션"), ("AT&T", "T", "커뮤니케이션"),
    ("Amazon", "AMZN", "경기소비재"), ("Tesla", "TSLA", "경기소비재"),
    ("Home Depot", "HD", "경기소비재"), ("McDonald's", "MCD", "경기소비재"), ("Nike", "NKE", "경기소비재"),
    ("Walmart", "WMT", "필수소비재"), ("Costco", "COST", "필수소비재"), ("P&G", "PG", "필수소비재"),
    ("Coca-Cola", "KO", "필수소비재"), ("PepsiCo", "PEP", "필수소비재"),
    ("JPMorgan", "JPM", "금융"), ("Berkshire", "BRK-B", "금융"), ("Visa", "V", "금융"),
    ("Mastercard", "MA", "금융"), ("Bank of America", "BAC", "금융"), ("Goldman Sachs", "GS", "금융"),
    ("Eli Lilly", "LLY", "헬스케어"), ("UnitedHealth", "UNH", "헬스케어"), ("J&J", "JNJ", "헬스케어"),
    ("AbbVie", "ABBV", "헬스케어"), ("Merck", "MRK", "헬스케어"),
    ("Caterpillar", "CAT", "산업재"), ("GE Aerospace", "GE", "산업재"),
    ("RTX", "RTX", "산업재"), ("Honeywell", "HON", "산업재"),
    ("Exxon", "XOM", "에너지"), ("Chevron", "CVX", "에너지"),
    ("Linde", "LIN", "소재"), ("NextEra", "NEE", "유틸리티"),
]

NEWS_FEEDS = [
    ("KR", "한국경제", ["https://www.hankyung.com/feed/finance", "https://www.hankyung.com/feed/economy", "https://www.hankyung.com/feed/all-news"]),
    ("KR", "매일경제", "https://www.mk.co.kr/rss/50200011/"),
    ("KR", "연합뉴스", "https://www.yna.co.kr/rss/economy.xml"),
    ("KR", "이데일리", "http://rss.edaily.co.kr/stock_news.xml"),
    ("US", "Google News", "https://news.google.com/rss/search?q=Wall+Street+stocks&hl=ko&gl=KR&ceid=KR:ko"),
    ("US", "Google News", "https://news.google.com/rss/search?q=%EB%89%B4%EC%9A%95%EC%A6%9D%EC%8B%9C&hl=ko&gl=KR&ceid=KR:ko"),
]


def quote(name, sym, region):
    h = yf.Ticker(sym).history(period="2mo", interval="1d")["Close"].dropna()
    if len(h) < 2:
        return None
    last, prev = float(h.iloc[-1]), float(h.iloc[-2])
    return {
        "name": name, "symbol": sym, "region": region,
        "price": round(last, 2), "chg": round(last - prev, 2),
        "pct": round((last / prev - 1) * 100, 2),
        "spark": [round(float(x), 2) for x in h.tail(30)],
        "asof": h.index[-1].strftime("%Y-%m-%d"),
    }


def collect(items):
    out = []
    for name, sym, region in items:
        try:
            q = quote(name, sym, region)
            if q:
                out.append(q)
        except Exception as e:  # 한 종목 실패가 전체를 막지 않게
            print("skip", sym, e)
    return out


def heatmap_kr(top=KR_TOP_N):
    """KRX 업종·시총·등락률 (pykrx). 성공하면 (종목 리스트, 기준일), 실패하면 None."""
    import os
    if not (os.getenv("KRX_ID") and os.getenv("KRX_PW")):
        print("[증시맵] KRX_ID / KRX_PW 가 설정되지 않아 근사 업종(야후) 방식으로 대체합니다. README 참고.")
        return None
    for attempt in (1, 2):               # pykrx 는 import 시점에 KRX에 접속한다 → 한 번 더 시도
        try:
            from pykrx import stock      # 로그인은 환경변수로 자동 진행된다
            break
        except ImportError:
            print("[증시맵] pip install pykrx 가 필요합니다.")
            return None
        except Exception as e:            # KRX 접속 실패가 수집 전체를 죽이지 않게
            print(f"[증시맵] pykrx 불러오기 실패({attempt}/2):", type(e).__name__, e)
            if attempt == 2:
                return None
            time.sleep(10)
    today = dt.date.today()
    now = dt.datetime.now()
    start = 1 if (not INTRADAY and now.hour * 60 + now.minute < 15 * 60 + 40) else 0
    if start:
        print("[증시맵] 장 마감 전이라 직전 영업일 기준으로 만듭니다. (장중 값을 쓰려면 INTRADAY = True)")
    for back in range(start, 10):        # 휴장일이면 직전 영업일로 거슬러 간다
        d = (today - dt.timedelta(days=back)).strftime("%Y%m%d")
        frames = []
        for mk in ("KOSPI", "KOSDAQ"):
            try:
                df = stock.get_market_sector_classifications(d, mk)
                if len(df):
                    df = df.copy()
                    df["시장"] = mk
                    frames.append(df)
            except Exception as e:
                print("[증시맵] KRX 조회 실패", d, mk, e)
        if frames:
            import pandas as pd
            chk = pd.concat(frames)
            if back == 0 and INTRADAY and float(chk["등락률"].abs().sum()) == 0:
                print("[증시맵] 오늘 장중 값이 아직 없어 직전 영업일로 대체합니다.")
                frames = []
                continue
            break
    else:
        return None
    import pandas as pd
    df = pd.concat(frames)
    df = df[df.index.astype(str).str.endswith("0")]   # 우선주 제외(보통주 코드는 0으로 끝남)
    df = df[df["시가총액"] > 0]
    date = f"{d[:4]}-{d[4:6]}-{d[6:]}"
    summary = krx_summary(df, date)
    live = (d == today.strftime("%Y%m%d")) and now.hour * 60 + now.minute < 15 * 60 + 40
    summary["intraday"] = bool(live)
    summary["asof"] = now.strftime("%H:%M")
    summary["investors"] = None if live else krx_investors(stock, d)
    df = df.sort_values("시가총액", ascending=False).head(top)
    out = [{"name": r["종목명"], "symbol": str(code), "sector": r["업종명"],
            "cap": float(r["시가총액"]), "pct": round(float(r["등락률"]), 2)}
           for code, r in df.iterrows()]
    return out, date, summary


def krx_investors(stock, d):
    """투자자별 순매수(원)와 외국인·기관 순매수/순매도 상위 종목.
    투자자 데이터는 장 마감 후에 확정되므로, 비어 있으면 직전 영업일로 거슬러 간다."""
    import pandas as pd
    base = dt.datetime.strptime(d, "%Y%m%d").date()
    for back in range(0, 8):
        day = base - dt.timedelta(days=back)
        dd = day.strftime("%Y%m%d")
        try:
            top = {}
            for who, key in (("외국인", "외국인"), ("기관합계", "기관")):
                frames = []
                for mk in ("KOSPI", "KOSDAQ"):
                    df = stock.get_market_net_purchases_of_equities(dd, dd, mk, who)
                    if len(df):
                        frames.append(df)
                if not frames:
                    raise ValueError("empty")
                df = pd.concat(frames).sort_values("순매수거래대금", ascending=False)
                rec = lambda c, r: {"name": r["종목명"], "symbol": str(c), "value": int(r["순매수거래대금"])}
                top[key] = {"buy": [rec(c, r) for c, r in df.head(5).iterrows()],
                            "sell": [rec(c, r) for c, r in df.tail(5).iloc[::-1].iterrows()]}
            flow = {}
            for mk in ("KOSPI", "KOSDAQ"):
                t = stock.get_market_trading_value_by_investor(dd, dd, mk)
                row = {}
                for label, key in (("개인", "개인"), ("외국인", "외국인"), ("기관합계", "기관")):
                    if label in t.index:
                        row[key] = int(t.loc[label, "순매수"])
                pen = [i for i in t.index if str(i).startswith("연기금")]
                if pen:
                    row["연기금"] = int(t.loc[pen[0], "순매수"])
                flow[mk] = row
            if back:
                print(f"[수급] {d} 투자자 데이터가 아직 없어 {dd} 기준으로 표시합니다.")
            return {"date": day.isoformat(), "flow": flow, "top": top}
        except Exception:
            continue
    print("[수급] 최근 8일간 투자자 데이터를 가져오지 못했습니다.")
    return {"date": None, "flow": None, "top": {}}


def krx_summary(df, date):
    """마감 시황·급등주 페이지용 요약 (전 종목 기준)."""
    def row(code, r):
        return {"name": r["종목명"], "symbol": str(code), "market": r["시장"], "sector": r["업종명"],
                "close": float(r["종가"]), "pct": round(float(r["등락률"]), 2),
                "cap": float(r["시가총액"])}
    breadth = {}
    for mk in ("KOSPI", "KOSDAQ"):
        sub = df[df["시장"] == mk]
        breadth[mk] = {"up": int((sub["등락률"] > 0).sum()), "down": int((sub["등락률"] < 0).sum()),
                       "flat": int((sub["등락률"] == 0).sum()),
                       "limit_up": int((sub["등락률"] >= 29.5).sum()),
                       "limit_down": int((sub["등락률"] <= -29.5).sum())}
    sectors = []
    for name, g in df.groupby("업종명"):
        cap = float(g["시가총액"].sum())
        sectors.append({"name": name, "n": int(len(g)), "cap": cap,
                        "pct": round(float((g["시가총액"] * g["등락률"]).sum() / cap), 2)})
    cand = df[df["시가총액"] >= GAINER_MIN_CAP]
    gainers = [row(c, r) for c, r in cand.sort_values("등락률", ascending=False).head(GAINER_N).iterrows()]
    losers = [row(c, r) for c, r in cand.sort_values("등락률").head(10).iterrows()]
    top_cap = [row(c, r) for c, r in df.sort_values("시가총액", ascending=False).head(10).iterrows()]
    return {"date": date, "breadth": breadth, "sectors": sectors, "gainers": gainers,
            "losers": losers, "top_cap": top_cap, "min_cap": GAINER_MIN_CAP}


SECTOR_KO = {
    "Information Technology": "정보기술", "Financials": "금융", "Health Care": "헬스케어",
    "Consumer Discretionary": "경기소비재", "Communication Services": "커뮤니케이션",
    "Industrials": "산업재", "Consumer Staples": "필수소비재", "Energy": "에너지",
    "Utilities": "유틸리티", "Real Estate": "부동산", "Materials": "소재",
}


# GICS 세부업종 -> 짧은 한글. 여기에 없는 이름은 영어 그대로 보인다. 마음대로 고쳐도 된다.
SUB_KO = {
    # 에너지
    "Oil & Gas Drilling": "시추", "Oil & Gas Equipment & Services": "에너지장비·서비스",
    "Integrated Oil & Gas": "종합석유", "Oil & Gas Exploration & Production": "석유 탐사·생산",
    "Oil & Gas Refining & Marketing": "정유·판매", "Oil & Gas Storage & Transportation": "석유 저장·운송",
    "Coal & Consumable Fuels": "석탄·연료",
    # 소재
    "Commodity Chemicals": "범용화학", "Diversified Chemicals": "종합화학",
    "Fertilizers & Agricultural Chemicals": "비료·농화학", "Industrial Gases": "산업용가스",
    "Specialty Chemicals": "특수화학", "Construction Materials": "건설자재",
    "Metal, Glass & Plastic Containers": "금속·유리 용기",
    "Paper & Plastic Packaging Products & Materials": "포장재", "Aluminum": "알루미늄",
    "Diversified Metals & Mining": "금속·광업", "Copper": "구리", "Gold": "금", "Steel": "철강",
    "Forest Products": "임산물", "Paper Products": "제지",
    # 산업재
    "Aerospace & Defense": "항공·방산", "Air Freight & Logistics": "항공화물·물류",
    "Passenger Airlines": "항공사", "Airlines": "항공사", "Building Products": "건축자재",
    "Construction & Engineering": "건설·엔지니어링", "Electrical Components & Equipment": "전기부품",
    "Heavy Electrical Equipment": "중전기기", "Industrial Conglomerates": "복합기업",
    "Construction Machinery & Heavy Transportation Equipment": "건설기계",
    "Agricultural & Farm Machinery": "농기계", "Industrial Machinery & Supplies & Components": "산업기계",
    "Trading Companies & Distributors": "무역·유통", "Commercial Printing": "상업인쇄",
    "Environmental & Facilities Services": "환경·시설관리", "Office Services & Supplies": "사무서비스",
    "Diversified Support Services": "지원서비스", "Security & Alarm Services": "보안서비스",
    "Human Resource & Employment Services": "인력서비스", "Research & Consulting Services": "컨설팅",
    "Data Processing & Outsourced Services": "데이터처리", "Passenger Ground Transportation": "여객운송",
    "Cargo Ground Transportation": "화물운송", "Rail Transportation": "철도", "Railroads": "철도",
    "Marine Transportation": "해운", "Ground Transportation": "육상운송", "Trucking": "트럭운송",
    "Airport Services": "공항서비스", "Marine Ports & Services": "항만",
    # 경기소비재
    "Automotive Parts & Equipment": "자동차부품", "Automobile Manufacturers": "자동차",
    "Motorcycle Manufacturers": "오토바이", "Distributors": "유통업체", "Leisure Products": "레저용품",
    "Homebuilding": "주택건설", "Consumer Electronics": "가전", "Home Furnishings": "가구",
    "Housewares & Specialties": "생활용품", "Household Appliances": "가전제품",
    "Apparel, Accessories & Luxury Goods": "의류·명품", "Footwear": "신발", "Textiles": "섬유",
    "Casinos & Gaming": "카지노", "Hotels, Resorts & Cruise Lines": "호텔·크루즈",
    "Leisure Facilities": "레저시설", "Restaurants": "외식", "Education Services": "교육",
    "Specialized Consumer Services": "소비자서비스", "Broadline Retail": "종합유통",
    "Internet & Direct Marketing Retail": "온라인소매", "General Merchandise Stores": "종합소매",
    "Apparel Retail": "의류소매", "Computer & Electronics Retail": "전자제품소매",
    "Home Improvement Retail": "주택개량소매", "Other Specialty Retail": "전문소매",
    "Automotive Retail": "자동차소매", "Homefurnishing Retail": "가구소매",
    # 필수소비재
    "Drug Retail": "약국", "Food Distributors": "식품유통", "Food Retail": "식품소매",
    "Consumer Staples Merchandise Retail": "필수소비 소매", "Hypermarkets & Super Centers": "대형마트",
    "Brewers": "맥주", "Distillers & Vintners": "주류", "Soft Drinks & Non-alcoholic Beverages": "음료",
    "Soft Drinks": "음료", "Agricultural Products & Services": "농산물", "Packaged Foods & Meats": "포장식품",
    "Tobacco": "담배", "Household Products": "생활용품", "Personal Care Products": "퍼스널케어",
    "Personal Products": "퍼스널케어",
    # 헬스케어
    "Health Care Equipment": "의료장비", "Health Care Supplies": "의료용품",
    "Health Care Distributors": "의료유통", "Health Care Services": "의료서비스",
    "Health Care Facilities": "의료시설", "Managed Health Care": "건강보험",
    "Health Care Technology": "헬스케어IT", "Biotechnology": "바이오",
    "Life Sciences Tools & Services": "생명과학 장비", "Pharmaceuticals": "제약",
    # 금융
    "Diversified Banks": "대형은행", "Regional Banks": "지방은행", "Diversified Financial Services": "종합금융",
    "Multi-Sector Holdings": "복합지주", "Specialized Finance": "특수금융",
    "Commercial & Residential Mortgage Finance": "모기지금융",
    "Transaction & Payment Processing Services": "결제처리", "Consumer Finance": "소비자금융",
    "Asset Management & Custody Banks": "자산운용", "Investment Banking & Brokerage": "투자은행·증권",
    "Diversified Capital Markets": "자본시장", "Financial Exchanges & Data": "거래소·데이터",
    "Mortgage REITs": "모기지리츠", "Insurance Brokers": "보험중개", "Life & Health Insurance": "생명보험",
    "Multi-line Insurance": "종합보험", "Property & Casualty Insurance": "손해보험",
    "Reinsurance": "재보험",
    # 정보기술
    "IT Consulting & Other Services": "IT 컨설팅", "Internet Services & Infrastructure": "인터넷인프라",
    "Application Software": "응용SW", "Systems Software": "시스템SW", "Communications Equipment": "통신장비",
    "Technology Hardware, Storage & Peripherals": "하드웨어", "Electronic Equipment & Instruments": "전자장비",
    "Electronic Components": "전자부품", "Electronic Manufacturing Services": "전자제조",
    "Technology Distributors": "IT유통", "Semiconductor Materials & Equipment": "반도체 장비",
    "Semiconductors": "반도체",
    # 커뮤니케이션
    "Alternative Carriers": "대체통신", "Integrated Telecommunication Services": "종합통신",
    "Wireless Telecommunication Services": "무선통신", "Advertising": "광고", "Broadcasting": "방송",
    "Cable & Satellite": "케이블·위성", "Publishing": "출판", "Movies & Entertainment": "영화·엔터",
    "Interactive Home Entertainment": "게임", "Interactive Media & Services": "인터넷미디어",
    # 유틸리티
    "Electric Utilities": "전력", "Gas Utilities": "가스", "Multi-Utilities": "복합유틸리티",
    "Water Utilities": "수도", "Independent Power Producers & Energy Traders": "독립발전",
    "Independent Power Producers": "독립발전", "Renewable Electricity": "신재생전력",
    # 부동산
    "Diversified REITs": "복합리츠", "Industrial REITs": "산업리츠", "Hotel & Resort REITs": "호텔리츠",
    "Office REITs": "오피스리츠", "Health Care REITs": "헬스케어리츠",
    "Multi-Family Residential REITs": "아파트리츠", "Single-Family Residential REITs": "주택리츠",
    "Retail REITs": "리테일리츠", "Self-Storage REITs": "셀프스토리지", "Other Specialized REITs": "특수리츠",
    "Specialized REITs": "특수리츠", "Telecom Tower REITs": "통신타워", "Timber REITs": "산림리츠",
    "Data Center REITs": "데이터센터", "Real Estate Services": "부동산서비스",
    "Real Estate Management & Development": "부동산개발",
}


def sp500_list():
    """S&P 500 구성종목 + GICS 업종/세부업종 (위키백과 표). 일주일간 sp500_cache.json 에 보관."""
    import io, time
    import requests
    import pandas as pd
    cache = Path(__file__).parent / "sp500_cache.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < 7 * 86400:
        return json.loads(cache.read_text(encoding="utf-8"))
    r = requests.get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                     headers={"User-Agent": "Mozilla/5.0 (personal market-board)"}, timeout=30)
    r.raise_for_status()
    t = pd.read_html(io.StringIO(r.text))[0]
    rows = [{"symbol": str(sy).replace(".", "-"), "full": str(nm),
             "sector": SECTOR_KO.get(sec, sec), "industry": str(sub)}
            for sy, nm, sec, sub in zip(t["Symbol"], t["Security"],
                                        t["GICS Sector"], t["GICS Sub-Industry"])]
    cache.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def market_caps(symbols):
    """시가총액. 자주 안 변하므로 caps_cache.json 에 7일간 보관 (처음 한 번만 오래 걸림)."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    path = Path(__file__).parent / "caps_cache.json"
    cache = json.loads(path.read_text()) if path.exists() else {}
    now = time.time()
    stale = [s for s in symbols if s not in cache or now - cache[s]["t"] > 7 * 86400]

    def get(sym):
        try:
            return sym, float(yf.Ticker(sym).fast_info["market_cap"])
        except Exception:
            return sym, None

    if stale:
        print(f"[증시맵] 미국 시가총액 {len(stale)}종목 조회 중 (처음에는 1~3분 걸립니다)...")
        with ThreadPoolExecutor(8) as ex:
            for sym, cap in ex.map(get, stale):
                if cap and cap > 0:
                    cache[sym] = {"cap": cap, "t": now}
        path.write_text(json.dumps(cache), encoding="utf-8")
    return {s: cache[s]["cap"] for s in symbols if s in cache}


def heatmap_us():
    """S&P 500 전체 (업종 > 세부업종 > 종목). 실패하면 MAP_US 주요 종목으로 대체."""
    try:
        rows = sp500_list()
    except Exception as e:
        print("[증시맵] S&P 500 목록을 못 가져와 주요 종목으로 대체합니다:", e)
        return heatmap(MAP_US), "GICS 업종 · 주요 종목만"
    syms = [r["symbol"] for r in rows]
    caps = market_caps(syms)
    px = yf.download(syms, period="7d", interval="1d", auto_adjust=True,
                     progress=False, group_by="ticker", threads=True)
    out = []
    for r in rows:
        sym = r["symbol"]
        if sym not in caps:
            continue
        try:
            c = px[sym]["Close"].dropna()
            pct = (float(c.iloc[-1]) / float(c.iloc[-2]) - 1) * 100
        except Exception:
            continue
        out.append({"name": sym, "full": r["full"], "symbol": sym, "sector": r["sector"],
                    "industry": SUB_KO.get(r["industry"], r["industry"]), "cap": caps[sym], "pct": round(pct, 2)})
    return out, f"S&P 500 · GICS 업종/세부업종 · {len(out)}종목"


def heatmap(universe):
    """종목군의 시가총액·전일대비 등락률. 시총을 못 구하면 그 종목은 제외한다."""
    syms = [s for _, s, _ in universe]
    px = yf.download(syms, period="7d", interval="1d", auto_adjust=True,
                     progress=False, group_by="ticker")
    out = []
    for name, sym, sector in universe:
        try:
            c = px[sym]["Close"].dropna()
            pct = (float(c.iloc[-1]) / float(c.iloc[-2]) - 1) * 100
            cap = float(yf.Ticker(sym).fast_info["market_cap"])
            if cap > 0:
                out.append({"name": name, "symbol": sym, "sector": sector,
                            "cap": cap, "pct": round(pct, 2)})
        except Exception as e:
            print("map skip", sym, e)
    return out


def fetch_feed(urls):
    """RSS 를 브라우저 UA 로 받아 파싱. 주소 목록을 순서대로 시도해 처음 성공한 것을 쓴다."""
    import requests
    for url in ([urls] if isinstance(urls, str) else urls):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}, timeout=15)
            entries = feedparser.parse(r.content).entries
            if entries:
                return entries, url
        except Exception:
            pass
        try:
            entries = feedparser.parse(url).entries
            if entries:
                return entries, url
        except Exception:
            pass
    return [], None


def news():
    out = []
    for region, src, urls in NEWS_FEEDS:
        entries, used = fetch_feed(urls)
        for e in entries[:20]:
            out.append({"region": region, "source": src, "title": e.title, "link": e.link})
        print(f"[뉴스] {src}({region}): {len(entries[:20])}건" + ("  <- 0건이면 RSS 주소를 확인하세요" if not entries else ""))
    return out


# ---- 주간 시장 캘린더 ------------------------------------------------------
CAL_REGIONS = ["US", "KR"]    # 경제지표로 보여줄 국가 코드. 터미널의 '지역 분포'를 보고 CN, JP 등을 추가해도 된다
CAL_EARN_MIN_CAP = 2e10       # 미국 실적 발표 캘린더 최소 시가총액(달러)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def _num(v):
    try:
        f = float(v)
        return None if f != f else f
    except Exception:
        return None


def _cal_pages(fn, **kw):
    """야후 캘린더는 한 번에 100건까지라 페이지를 넘겨 가며 받는다."""
    import pandas as pd
    frames, off = [], 0
    for _ in range(6):
        df = fn(limit=100, offset=off, force=True, **kw)
        if df is None or len(df) == 0:
            break
        frames.append(df.reset_index())
        if len(df) < 100:
            break
        off += 100
    return pd.concat(frames, ignore_index=True) if frames else None


def cal_yahoo(start, end):
    """미국 경제지표·실적 발표·IPO (야후)."""
    import pandas as pd
    out = []
    cal = yf.Calendars()
    s, e = start.isoformat(), (end + dt.timedelta(days=1)).isoformat()
    kst = lambda col: pd.to_datetime(col, utc=True, errors="coerce").dt.tz_convert("Asia/Seoul")

    df = None
    try:
        df = _cal_pages(cal.get_economic_events_calendar, start=s, end=e)
        if df is not None:
            print("[캘린더] 경제지표 지역 분포:", dict(df["Region"].value_counts().head(12)))
            df = df[df["Region"].isin(CAL_REGIONS)]
            for (_, r), ts in zip(df.iterrows(), kst(df["Event Time"])):
                if pd.isna(ts):
                    continue
                out.append({"date": ts.strftime("%Y-%m-%d"), "time": ts.strftime("%H:%M"), "type": "경제지표",
                            "region": str(r["Region"]), "title": str(r["Event"]),
                            "period": None if pd.isna(r.get("Period")) else str(r.get("Period")),
                            "actual": _num(r.get("Actual")), "expected": _num(r.get("Expected")),
                            "last": _num(r.get("Last"))})
    except Exception as ex:
        print("[캘린더] 경제지표 수집 실패:", ex, "| 컬럼:", None if df is None else list(df.columns))

    df = None
    try:
        df = _cal_pages(cal.get_earnings_calendar, market_cap=CAL_EARN_MIN_CAP, filter_most_active=False,
                        start=s, end=e)
        if df is not None:
            for (_, r), ts in zip(df.iterrows(), kst(df["Event Start Date"])):
                if pd.isna(ts):
                    continue
                has_time = not (ts.tz_convert("UTC").hour == 0 and ts.tz_convert("UTC").minute == 0)
                out.append({"date": ts.strftime("%Y-%m-%d"), "time": ts.strftime("%H:%M") if has_time else "",
                            "type": "실적발표", "region": "US",
                            "title": f"{r.get('Company') or r['Symbol']}({r['Symbol']}) 실적 발표",
                            "expected": _num(r.get("EPS Estimate")), "actual": _num(r.get("Reported EPS")),
                            "marketcap": _num(r.get("Marketcap"))})
    except Exception as ex:
        print("[캘린더] 실적 발표 수집 실패:", ex, "| 컬럼:", None if df is None else list(df.columns))

    df = None
    try:
        df = _cal_pages(cal.get_ipo_info_calendar, start=s, end=e)
        if df is not None:
            d0 = pd.to_datetime(df["Date"], errors="coerce")
            for (_, r), d in zip(df.iterrows(), d0):
                if pd.isna(d) or not (start <= d.date() <= end):
                    continue
                pr = ""
                if _num(r.get("Price From")) and _num(r.get("Price To")):
                    pr = f" · 공모가 {r.get('Price From')}~{r.get('Price To')}"
                out.append({"date": d.strftime("%Y-%m-%d"), "time": "", "type": "신규상장", "region": "US",
                            "title": f"{r.get('Company') or r['Symbol']}({r['Symbol']}) 미국 상장 [{r.get('Exchange') or ''}]{pr}"})
    except Exception as ex:
        print("[캘린더] 미국 IPO 수집 실패:", ex, "| 컬럼:", None if df is None else list(df.columns))
    return out


def cal_kr_ipo(start, end):
    """한국 공모주 청약·신규상장 일정 (38커뮤니케이션 표). 사이트 구조가 바뀌면 0건이 될 수 있다."""
    import re, io
    import requests
    import pandas as pd
    out, seen = [], set()
    rng = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})\s*~\s*(?:(\d{4})\.)?(\d{2})\.(\d{2})")
    one = re.compile(r"(\d{4})[./](\d{2})[./](\d{2})")
    hangul = re.compile(r"[가-힣]")
    pages = [("공모청약", "http://www.38.co.kr/html/fund/index.htm?o=k"),
             ("신규상장", "http://www.38.co.kr/html/fund/index.htm?o=nw")]
    for typ, url in pages:
        n = 0
        try:
            r = requests.get(url, headers=UA, timeout=20)
            html = r.content.decode("euc-kr", errors="ignore")
            for t in pd.read_html(io.StringIO(html)):
                for _, row in t.iterrows():
                    cells = [str(c).strip() for c in row.tolist() if str(c).strip() not in ("", "nan")]
                    name = next((c for c in cells if hangul.search(c) and len(c) <= 30 and not rng.search(c)
                                 and not one.search(c) and c not in ("종목명", "공모주일정")), None)
                    if not name:
                        continue
                    if typ == "공모청약":
                        m = next((rng.search(c) for c in cells if rng.search(c)), None)
                        if not m:
                            continue
                        y1, m1, d1, y2, m2, d2 = m.groups()
                        a = dt.date(int(y1), int(m1), int(d1))
                        b = dt.date(int(y2 or y1), int(m2), int(d2))
                        for day, label in ((a, "청약 시작"), (b, "청약 마감")):
                            key = (typ, name, day)
                            if start <= day <= end and key not in seen:
                                seen.add(key)
                                out.append({"date": day.isoformat(), "time": "", "type": "공모청약",
                                            "region": "KR", "title": f"{name} {label}"})
                                n += 1
                    else:
                        m = next((one.search(c) for c in cells if one.search(c)), None)
                        if not m:
                            continue
                        day = dt.date(*map(int, m.groups()))
                        key = (typ, name, day)
                        if start <= day <= end and key not in seen:
                            seen.add(key)
                            out.append({"date": day.isoformat(), "time": "", "type": "신규상장",
                                        "region": "KR", "title": f"{name} 신규 상장"})
                            n += 1
        except Exception as ex:
            print(f"[캘린더] 한국 {typ} 수집 실패:", ex)
        print(f"[캘린더] 한국 {typ}(38커뮤니케이션): {n}건" + ("  <- 0건이면 calendar.json 에 직접 적으세요" if n == 0 else ""))
    return out


def cal_holidays(start, end):
    """한국·미국(NYSE) 휴장일. pip install holidays 필요."""
    try:
        import holidays
    except ImportError:
        print("[캘린더] 휴장일: pip install holidays 를 하면 한국·미국 휴장일이 자동으로 들어갑니다.")
        return []
    out = []
    yrs = sorted({start.year, end.year})
    kr = dict(holidays.country_holidays("KR", years=yrs, language="ko"))
    for y in yrs:
        kr[dt.date(y, 12, 31)] = "연말 휴장"
        kr[dt.date(y, 5, 1)] = "근로자의 날"
    us = holidays.financial_holidays("NYSE", years=yrs)
    for region, table, label in (("KR", kr, "한국 증시 휴장"), ("US", us, "미국 증시 휴장")):
        for d, name in sorted(table.items()):
            if start <= d <= end:
                out.append({"date": d.isoformat(), "time": "", "type": "시장일정", "region": region,
                            "title": f"{label} ({name})"})
    return out


def collect_calendar():
    """오늘이 속한 주의 월요일부터 2주치 일정. 수동 일정(calendar.json)도 합친다."""
    import re
    today = dt.date.today()
    start = today - dt.timedelta(days=today.weekday())
    end = start + dt.timedelta(days=13)
    items = []
    for fn in (cal_yahoo, cal_kr_ipo, cal_holidays):
        try:
            items += fn(start, end)
        except Exception as ex:
            print("[캘린더] 오류:", fn.__name__, ex)
    if CAL.exists():
        try:
            for e in json.loads(CAL.read_text(encoding="utf-8")):
                if isinstance(e, dict) and re.match(r"^\d{4}-\d{2}-\d{2}$", str(e.get("date", ""))) \
                        and start <= dt.date.fromisoformat(e["date"]) <= end:
                    e.setdefault("type", "시장일정")
                    e.setdefault("region", "KR")
                    e["manual"] = True
                    items.append(e)
        except Exception as ex:
            print("[캘린더] calendar.json 읽기 실패:", ex)
    items.sort(key=lambda e: (e["date"], e.get("time") or "99:99", e["type"]))
    counts = {}
    for e in items:
        counts[e["type"]] = counts.get(e["type"], 0) + 1
    print("[캘린더] 합계:", counts or "없음")
    return items, {"start": start.isoformat(), "end": end.isoformat(), "counts": counts}


def _spread(e):
    for r in (e or {}).get("rows", []):
        if r.get("name") == "미·일 2년 금리차" and r.get("v") is not None and r.get("p3") is not None:
            return (r["v"], r["p3"])
    return None


def main():
    kr = heatmap_kr()
    if kr:
        hm_kr, kr_date, krx = kr
        kr_note = f"KRX 업종 기준 · {kr_date} · 시총 상위 {len(hm_kr)}종목"
    else:
        hm_kr, kr_note, krx = heatmap(MAP_KR_FALLBACK), "근사 업종(야후) · 주요 종목만", None
    hm_us, us_note = heatmap_us()
    hm = {"KR": hm_kr, "US": hm_us}
    meta = {"KR": kr_note, "US": us_note}
    cal, cal_meta = collect_calendar()
    _econ = econ.build()
    data = {
        "demo": False,
        "updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "indices": collect(INDICES),
        "watch": collect(WATCH),
        "heatmap": hm,
        "heatmap_meta": meta,
        "krx": krx,
        "materials": json.loads(MAT.read_text(encoding="utf-8")) if MAT.exists() else [],
        "news": news(),
        "calendar": cal,
        "calendar_meta": cal_meta,
        "alloc": allocation.build(),
        "econ": _econ,
        "carry": yen_carry.build(_spread(_econ)),
        "fed": fed_outlook.build(),
        "styles": styles.build(),
        "holders": holders.build(),
        "support": support.build(),
        "flows": flows.build(krx),
    }
    OUT.write_text("window.DATA = " + json.dumps(data, ensure_ascii=False) + ";",
                   encoding="utf-8")
    print("saved", OUT, "indices:", len(data["indices"]), "watch:", len(data["watch"]))


if __name__ == "__main__":
    main()
