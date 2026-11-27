"""공공데이터 API 응답 확인용 (사이트에는 아무것도 반영하지 않음).

- 국가자격 시험일정 조회 (apis.data.go.kr/B490007/qualExamSchd)
- 연도별 회별 국가기술자격 합격률 (openapi.q-net.or.kr InquiryQualPassRateSVC)

결과는 probe_out/ 폴더에 저장되고, Actions 실행 결과의 Artifacts에서 내려받을 수 있다.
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
OUT = "probe_out"
KST = timezone(timedelta(hours=9))
THIS_YEAR = datetime.now(KST).year


def call(url, params):
    q = urllib.parse.urlencode({"serviceKey": KEY, **params})
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": "deadline-calendar"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def xml_items(text):
    root = ET.fromstring(text)
    code = root.findtext(".//resultCode") or root.findtext(".//returnReasonCode")
    msg = root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg")
    items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
    total = root.findtext(".//totalCount")
    return code, msg, total, items


def save(name, data):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def probe_schedule():
    url = "https://apis.data.go.kr/B490007/qualExamSchd/getQualExamSchdList"
    for year in (THIS_YEAR, THIS_YEAR + 1):
        rows, page = [], 1
        try:
            while True:
                data = json.loads(call(url, {"numOfRows": 50, "pageNo": page, "dataFormat": "json",
                                             "implYy": year, "qualgbCd": "T"}))
                body = data.get("body") or data.get("response", {}).get("body", {})
                items = body.get("items") or []
                if isinstance(items, dict):
                    items = items.get("item", [])
                if isinstance(items, dict):
                    items = [items]
                rows += items
                total = int(body.get("totalCount") or 0)
                if not items or len(rows) >= total:
                    break
                page += 1
        except Exception as e:  # noqa: BLE001
            print(f"[일정 {year}] 실패: {e!r}")
        save(f"schedule_{year}.json", rows)
        kinds = sorted({(r.get("description") or "").split(" (")[0] for r in rows})
        print(f"[일정 {year}] 총 {len(rows)}건, 구분={kinds}")


GRADE_CODES = [10, 20, 30, 31, 32, 33, 39]  # 기술사 기능장 기사 산업기사 1급 2급 단일등급


def probe_pass_rate():
    url = "http://openapi.q-net.or.kr/api/service/rest/InquiryQualPassRateSVC/getList"
    for year in range(THIS_YEAR - 3, THIS_YEAR + 1):
        rows = []
        for grd in GRADE_CODES:
            page = 1
            try:
                while True:
                    code, msg, total, got = xml_items(call(url, {"grdCd": grd, "baseYY": year,
                                                                "numOfRows": 1000, "pageNo": page}))
                    rows += got
                    if len(got) < 1000:
                        break
                    page += 1
            except Exception as e:  # noqa: BLE001
                print(f"[합격률 {year} grdCd={grd}] 실패: {e!r}")
        save(f"pass_rate_{year}.json", rows)
        jip = [r for r in rows if r.get("jmFldNm") == "정보처리기사"]
        print(f"[합격률 {year}] 총 {len(rows)}건, 종목 {len({r.get('jmCd') for r in rows})}개, "
              f"정보처리기사 {len(jip)}건")


def main():
    if not KEY:
        sys.exit("DATA_GO_KR_KEY 가 비어 있음 (GitHub Secrets 확인)")
    os.makedirs(OUT, exist_ok=True)
    probe_schedule()
    probe_pass_rate()


if __name__ == "__main__":
    main()
