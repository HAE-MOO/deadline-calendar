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
        try:
            text = call(url, {"numOfRows": 100, "pageNo": 1, "dataFormat": "json",
                              "implYy": year, "qualgbCd": "T"})
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                print(f"[일정 {year}] JSON 아님, 앞부분: {text[:300]}")
                continue
            save(f"schedule_{year}.json", data)
            body = data.get("body") or data.get("response", {}).get("body", {})
            items = body.get("items") or []
            if isinstance(items, dict):
                items = items.get("item", [])
            if isinstance(items, dict):
                items = [items]
            print(f"[일정 {year}] header={data.get('header') or data.get('response', {}).get('header')} "
                  f"건수={len(items)}")
            for it in items[:40]:
                print("   ", it.get("description"), "| 필기접수", it.get("docRegStartDt"), "~",
                      it.get("docRegEndDt"), "| 실기시험", it.get("pracExamStartDt"))
        except Exception as e:  # noqa: BLE001
            print(f"[일정 {year}] 실패: {e!r}")


def probe_pass_rate():
    url = "http://openapi.q-net.or.kr/api/service/rest/InquiryQualPassRateSVC/getList"
    year = THIS_YEAR - 1
    found = {}
    # 등급코드 목록이 문서에 없어 10~90을 차례로 시험해 본다.
    for grd in range(10, 100, 10):
        try:
            code, msg, total, items = xml_items(call(url, {"grdCd": grd, "baseYY": year,
                                                          "numOfRows": 1000, "pageNo": 1}))
        except Exception as e:  # noqa: BLE001
            print(f"[합격률 grdCd={grd}] 실패: {e!r}")
            continue
        grades = sorted({i.get("grdNm", "") for i in items})
        print(f"[합격률 grdCd={grd} {year}] code={code} msg={msg} total={total} "
              f"받은건수={len(items)} 등급명={grades}")
        if items:
            found[grd] = items
            for it in items[:5]:
                print("   ", it)
    save(f"pass_rate_{year}.json", found)
    names = sorted({i.get("jmFldNm", "") for v in found.values() for i in v})
    save("pass_rate_names.json", names)
    print(f"[합격률] 종목명 {len(names)}개")


def main():
    if not KEY:
        sys.exit("DATA_GO_KR_KEY 가 비어 있음 (GitHub Secrets 확인)")
    os.makedirs(OUT, exist_ok=True)
    probe_schedule()
    probe_pass_rate()


if __name__ == "__main__":
    main()
