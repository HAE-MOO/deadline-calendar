"""공공데이터 API에서 자격증 데이터를 받아 data/ 에 저장한다 (GitHub Actions에서 매주 실행).

- 국가자격 시험일정: 올해·내년 (국가기술자격)
- 연도별 회별 국가기술자격 합격률: 최근 3년 + 올해

안전장치: 호출이 실패하거나 결과가 기존보다 크게 줄면 기존 파일을 그대로 둔다.
인증키는 환경변수 DATA_GO_KR_KEY (GitHub Secrets, Decoding 키)에서만 읽는다.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

KEY = os.environ.get("DATA_GO_KR_KEY", "").strip()
DATA = "data"
KST = timezone(timedelta(hours=9))
THIS_YEAR = datetime.now(KST).year
SCHEDULE_URL = "https://apis.data.go.kr/B490007/qualExamSchd/getQualExamSchdList"
PASS_URL = "http://openapi.q-net.or.kr/api/service/rest/InquiryQualPassRateSVC/getList"
# 기술사 기능장 기사 산업기사 기능사 1급 2급 단일등급
GRADE_CODES = [10, 20, 30, 31, 40, 32, 33, 39]


def call(url, params):
    q = urllib.parse.urlencode({"serviceKey": KEY, **params})
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": "deadline-calendar"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", errors="replace")


def fetch_schedule(year, qualgb="T", jm=None):
    rows, page = [], 1
    while True:
        params = {"numOfRows": 50, "pageNo": page, "dataFormat": "json", "implYy": year, "qualgbCd": qualgb}
        if jm:
            params["jmCd"] = jm
        data = json.loads(call(SCHEDULE_URL, params))
        header = data.get("header") or data.get("response", {}).get("header", {})
        if str(header.get("resultCode")) not in ("00", "0"):
            raise RuntimeError(f"일정 API 오류: {header}")
        body = data.get("body") or data.get("response", {}).get("body", {})
        items = body.get("items") or []
        if isinstance(items, dict):
            items = items.get("item", [])
        if isinstance(items, dict):
            items = [items]
        rows += items
        if not items or len(rows) >= int(body.get("totalCount") or 0):
            return rows
        page += 1


def fetch_pass_rate(year):
    rows = []
    for grd in GRADE_CODES:
        page = 1
        while True:
            root = ET.fromstring(call(PASS_URL, {"grdCd": grd, "baseYY": year,
                                                 "numOfRows": 1000, "pageNo": page}))
            code = root.findtext(".//resultCode")
            if code not in ("00", "0"):
                raise RuntimeError(f"합격률 API 오류 (grdCd={grd}): {code} {root.findtext('.//resultMsg')}")
            got = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
            rows += got
            if len(got) < 1000:
                break
            page += 1
    return rows


def old_count(path):
    try:
        with open(path, encoding="utf-8") as f:
            return len(json.load(f))
    except (OSError, json.JSONDecodeError):
        return 0


def save_checked(name, fetch):
    """새 결과가 기존의 절반 미만이면 버리고 기존 파일을 유지."""
    path = os.path.join(DATA, name)
    before = old_count(path)
    try:
        rows = fetch()
    except Exception as e:  # noqa: BLE001
        print(f"[유지] {name}: 호출 실패 → 기존 {before}건 유지 ({e!r})")
        return False
    if before and len(rows) < before * 0.5:
        print(f"[유지] {name}: 새 결과 {len(rows)}건이 기존 {before}건보다 크게 적어 기존 유지")
        return False
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print(f"[저장] {name}: {before}건 → {len(rows)}건")
    return True


def main():
    if not KEY:
        sys.exit("DATA_GO_KR_KEY 가 비어 있음 (GitHub Secrets 확인)")
    os.makedirs(DATA, exist_ok=True)
    for y in (THIS_YEAR, THIS_YEAR + 1):
        save_checked(f"schedule_{y}.json", lambda y=y: fetch_schedule(y))
    # 국가전문자격: 종목 이름이 응답에 없어서 종목코드별로 따로 받는다 (data/pro_quals.json)
    try:
        with open(os.path.join(DATA, "pro_quals.json"), encoding="utf-8") as f:
            pro = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    except (OSError, json.JSONDecodeError):
        pro = {}

    def fetch_pro(y):
        out = []
        for name, v in pro.items():
            jm = v["jmCd"] if isinstance(v, dict) else v
            for r in fetch_schedule(y, "S", jm):
                r["jmNm"] = name
                r["jmCd"] = jm
                out.append(r)
        return out

    for y in (THIS_YEAR, THIS_YEAR + 1):
        save_checked(f"schedule_S_{y}.json", lambda y=y: fetch_pro(y))
    for y in range(THIS_YEAR - 3, THIS_YEAR + 1):
        save_checked(f"pass_rate_{y}.json", lambda y=y: fetch_pass_rate(y))


if __name__ == "__main__":
    main()
