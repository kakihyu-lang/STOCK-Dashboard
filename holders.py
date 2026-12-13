"""대표 투자자 포트폴리오 (대시보드 '투자유형' 탭 아래).

미국 SEC EDGAR의 13F 공시(분기 말 보유 종목)를 받아서 보여준다.
 - 상위 10종목, 직전 분기 대비 신규·확대·축소·청산
 - 13F는 분기 종료 후 45일까지 늦게 나오고, 미국 상장 주식의 '매수(롱)' 보유만 담는다(공매도·해외주식 대부분 제외).
 - 13F에는 티커가 없어서 OpenFIGI(CUSIP→티커)와 SEC 회사 목록(이름→티커)으로 붙인다. 못 붙이면 이름만 보여준다.
 - SEC는 요청자 표시(User-Agent)를 요구한다. 환경변수 SEC_USER_AGENT 에 "이름 이메일" 을 넣으면 그 값을 쓴다.
"""
import datetime as dt
import json
import os
import re
import time
import xml.etree.ElementTree as ET

import requests

_UA_ENV = os.environ.get("SEC_USER_AGENT")
UA = _UA_ENV or "kakihyu-lang market-board personal dashboard kakihyu-lang@users.noreply.github.com"

# (키, 표시 이름, 유형, CIK, 이름 확인용 단어)  — CIK가 다른 회사면 이름 확인에서 걸러진다
FUNDS = [
    ("berkshire", "버크셔 해서웨이", "가치·우량", "0001067983", "BERKSHIRE"),
    ("aqr", "AQR", "모멘텀·퀀트", "0001167557", "AQR"),
    ("duquesne", "듀케인 (드러켄밀러)", "매크로·재량", "0001536411", "DUQUESNE"),
    ("coatue", "코튜", "성장", "0001135730", "COATUE"),
    ("ark", "ARK 인베스트", "성장", "0001697748", "ARK INVESTMENT"),
]
UP_PCT = 5.0      # 보유 주식 수가 이만큼(%) 이상 늘면 '확대', 줄면 '축소'
TOP = 10
LIST_N = 5        # 신규·청산·확대·축소 목록 길이


# ---------------------------------------------------------------- 받기
def _get(url, as_json=False, post=None, tries=3):
    last = None
    for k in range(tries):
        try:
            if post is None:
                r = requests.get(url, timeout=(6, 40), headers={"User-Agent": UA, "Accept-Encoding": "gzip, deflate"})
            else:
                r = requests.post(url, json=post, timeout=(6, 40), headers={"User-Agent": UA, "Content-Type": "application/json"})
            if r.status_code in (429, 503):
                time.sleep(3 * (k + 1))
                continue
            if r.status_code == 403:       # 요청자 표시(User-Agent) 문제일 가능성이 커서 다시 시도해도 소용없다
                body = " ".join(r.text.split())[:160]
                raise RuntimeError(f"403 거부: {body}  (SEC_USER_AGENT 에 '이름 이메일' 설정 필요)")
            r.raise_for_status()
            time.sleep(0.15)               # SEC 권장: 초당 10건 이하
            return r.json() if as_json else r.content
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2)
    raise last or RuntimeError("요청 실패")


def list_13f(cik, want):
    """최근 13F-HR 두 건 → (회사이름, [{acc, filed, period}, 최신순])"""
    j = _get(f"https://data.sec.gov/submissions/CIK{cik}.json", as_json=True)
    name = j.get("name", "")
    if want not in name.upper():
        raise ValueError(f"CIK {cik} 이름이 다름: {name}")
    r = j["filings"]["recent"]
    out = []
    for i, f in enumerate(r["form"]):
        if f == "13F-HR":
            out.append({"acc": r["accessionNumber"][i], "filed": r["filingDate"][i], "period": r["reportDate"][i]})
    out.sort(key=lambda x: x["period"], reverse=True)
    return name, out[:2]


def fetch_infotable(cik, acc):
    d = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
    idx = _get(d + "index.json", as_json=True)
    xmls = [(int(x.get("size") or 0), x["name"]) for x in idx["directory"]["item"]
            if x["name"].lower().endswith(".xml") and "primary_doc" not in x["name"].lower()]
    if not xmls:
        raise ValueError("정보 테이블 파일 없음")
    return _get(d + max(xmls)[1])


# ---------------------------------------------------------------- 해석
def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_infotable(xml_bytes, period):
    """→ {cusip: {name, shares, value(달러)}}  (옵션·채권 제외, 같은 CUSIP은 합산)"""
    mult = 1000 if period < "2022-12-31" else 1      # 2023년부터 값 단위가 천 달러 → 달러
    out = {}
    for el in ET.fromstring(xml_bytes).iter():
        if _local(el.tag) != "infoTable":
            continue
        f = {}
        for c in el.iter():
            f[_local(c.tag)] = (c.text or "").strip()
        if f.get("putCall") or f.get("sshPrnamtType", "SH") != "SH":
            continue
        cu = f.get("cusip", "").upper()
        try:
            val, sh = float(f["value"]) * mult, float(f["sshPrnamt"])
        except (KeyError, ValueError):
            continue
        if not cu or sh <= 0:
            continue
        o = out.setdefault(cu, {"name": f.get("nameOfIssuer", "").title(), "shares": 0.0, "value": 0.0})
        o["shares"] += sh
        o["value"] += val
    return out


def analyze(cur, prev):
    """cur/prev: parse_infotable 결과. → dict(top, new, exited, up, down, total, n, top10_pct)"""
    total = sum(v["value"] for v in cur.values()) or 1.0
    px = lambda v: v["value"] / v["shares"] if v["shares"] else 0.0  # noqa: E731
    rows = []
    for cu, v in cur.items():
        r = {"cusip": cu, "name": v["name"], "val": v["value"], "w": v["value"] / total * 100, "sh": v["shares"], "kind": None, "pct": None}
        if prev is not None:
            p = prev.get(cu)
            if p is None:
                r["kind"] = "신규"
            else:
                r["pct"] = (v["shares"] / p["shares"] - 1) * 100 if p["shares"] else None
                r["kind"] = "확대" if (r["pct"] or 0) >= UP_PCT else "축소" if (r["pct"] or 0) <= -UP_PCT else "유지"
        rows.append(r)
    rows.sort(key=lambda r: -r["val"])
    res = {"total": total, "n": len(rows), "top10_pct": round(sum(r["w"] for r in rows[:TOP]), 1), "top": rows[:TOP]}
    if prev is not None:
        new = [r for r in rows if r["kind"] == "신규"][:LIST_N]
        exited = sorted(({"cusip": cu, "name": p["name"], "val": p["value"], "w": 0, "sh": p["shares"]}
                         for cu, p in prev.items() if cu not in cur), key=lambda r: -r["val"])[:LIST_N]
        # 확대·축소는 '바뀐 주식 수 × 현재 주가' 금액이 큰 순서
        def delta(r):
            return (r["sh"] - prev[r["cusip"]]["shares"]) * px(cur[r["cusip"]])
        up = sorted((r for r in rows if r["kind"] == "확대"), key=lambda r: -delta(r))[:LIST_N]
        down = sorted((r for r in rows if r["kind"] == "축소"), key=delta)[:LIST_N]
        for r in up + down:
            r["delta"] = delta(r)
        res.update(new=new, exited=exited, up=up, down=down)
    # 같은 행이 여러 목록에 들어가므로 복사해 둔다(뒤에서 단위를 바꿀 때 겹쳐 바뀌지 않게)
    for k in ("top", "new", "exited", "up", "down"):
        if k in res:
            res[k] = [dict(r) for r in res[k]]
    return res


# ---------------------------------------------------------------- 티커 붙이기
def _norm(n):
    n = re.sub(r"[^A-Z0-9 ]", " ", n.upper())
    n = re.sub(r"\b(INC|CORP|CORPORATION|CO|COMPANY|LTD|LIMITED|PLC|HOLDINGS?|HLDGS|GROUP|GRP|NEW|THE|CL|CLASS|COM|ORD|SHS|ADS|ADR|SPONSORED|DEL|NV|SA|LP|LLC|TR|ETF|[A-C])\b", " ", n)
    return " ".join(n.split())


def _figi(cusips):
    out = {}
    cl = sorted(cusips)
    for i in range(0, len(cl), 10):
        batch = cl[i:i + 10]
        try:
            res = _get("https://api.openfigi.com/v3/mapping", as_json=True,
                       post=[{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in batch], tries=2)
        except Exception as e:  # noqa: BLE001
            print(f"[13F] OpenFIGI 실패: {type(e).__name__}")
            continue
        for c, r in zip(batch, res):
            for d in r.get("data") or []:
                if d.get("ticker") and d.get("marketSector") == "Equity":
                    out[c] = d["ticker"]
                    break
        time.sleep(3)                       # 키 없이는 분당 25건
    return out


def _sec_names():
    try:
        j = _get("https://www.sec.gov/files/company_tickers.json", as_json=True)
    except Exception as e:  # noqa: BLE001
        print(f"[13F] SEC 회사목록 실패: {type(e).__name__}")
        return {}
    m = {}
    for v in j.values():                      # 시가총액 큰 순서로 정렬돼 있어 먼저 나온 티커를 쓴다
        m.setdefault(_norm(v["title"]), v["ticker"])
    return m


def attach_tickers(funds):
    need = set()
    for f in funds:
        for k in ("top", "new", "exited", "up", "down"):
            for r in f.get(k, []):
                need.add(r["cusip"])
    tk = _figi(need) if need else {}
    names = _sec_names() if need else {}
    miss = 0
    for f in funds:
        for k in ("top", "new", "exited", "up", "down"):
            for r in f.get(k, []):
                r["tkr"] = tk.get(r["cusip"]) or names.get(_norm(r["name"]))
                miss += r["tkr"] is None
    return miss


# ---------------------------------------------------------------- 전체
def _clean(rows):
    for r in rows:
        r["val"] = round(r["val"] / 1e6, 1)         # 백만 달러
        r["w"] = round(r["w"], 2)
        if r.get("pct") is not None:
            r["pct"] = round(r["pct"], 1)
        r.pop("sh", None)
        if "delta" in r:
            r["delta"] = round(r["delta"] / 1e6, 1)
    return rows


def build_fund(key, label, style, cik, want):
    name, fl = list_13f(cik, want)
    if not fl:
        raise ValueError("13F 없음")
    cur = parse_infotable(fetch_infotable(cik, fl[0]["acc"]), fl[0]["period"])
    prev = None
    if len(fl) > 1:
        try:
            prev = parse_infotable(fetch_infotable(cik, fl[1]["acc"]), fl[1]["period"])
        except Exception as e:  # noqa: BLE001
            print(f"[13F] {label} 직전 분기 실패: {type(e).__name__} {e}")
    a = analyze(cur, prev)
    return {"key": key, "name": label, "style": style, "sec_name": name, "ok": True,
            "period": fl[0]["period"], "filed": fl[0]["filed"], "prev_period": fl[1]["period"] if prev is not None else None,
            "total": round(a["total"] / 1e9, 1), "n": a["n"], "top10_pct": a["top10_pct"],
            "top": a["top"], "new": a.get("new", []), "exited": a.get("exited", []), "up": a.get("up", []), "down": a.get("down", [])}


def build():
    funds, fails = [], []
    if not _UA_ENV:
        print("[13F] SEC_USER_AGENT 가 설정되지 않아 기본값을 씁니다 (SEC가 막으면 설정 필요)")
    for key, label, style, cik, want in FUNDS:
        try:
            funds.append(build_fund(key, label, style, cik, want))
            print(f"[13F] {label} {funds[-1]['period']} 종목 {funds[-1]['n']}개")
        except Exception as e:  # noqa: BLE001
            fails.append(label)
            print(f"[13F] {label} 실패: {type(e).__name__} {e}")
    if not funds:
        return {"error": "13F를 받지 못함", "fails": fails}
    try:
        miss = attach_tickers(funds)
        print(f"[13F] 티커 못 찾은 종목 {miss}개")
    except Exception as e:  # noqa: BLE001
        print(f"[13F] 티커 붙이기 실패: {type(e).__name__} {e}")
    for f in funds:
        for k in ("top", "new", "exited", "up", "down"):
            _clean(f[k])
    return {"asof": max(f["filed"] for f in funds), "funds": funds, "fails": fails}
