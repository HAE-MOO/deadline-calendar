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
    # (연도, 종목코드) — 종목코드 1320 정보처리기사, 1471 가스기사: 종목별로 일정이 다른지 확인
    for year, jm in ((THIS_YEAR, None), (THIS_YEAR + 1, None),
                     (THIS_YEAR + 1, "1320"), (THIS_YEAR + 1, "1471")):
        tag = f"{year}" + (f"_jm{jm}" if jm else "")
        params = {"numOfRows": 50, "pageNo": 1, "dataFormat": "json", "implYy": year, "qualgbCd": "T"}
        if jm:
            params["jmCd"] = jm
        try:
            text = call(url, params)
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                print(f"[일정 {tag}] JSON 아님, 앞부분: {text[:300]}")
                continue
            save(f"schedule_{tag}.json", data)
            body = data.get("body") or data.get("response", {}).get("body", {})
            items = body.get("items") or []
            if isinstance(items, dict):
                items = items.get("item", [])
            if isinstance(items, dict):
                items = [items]
            print(f"[일정 {tag}] header={data.get('header') or data.get('response', {}).get('header')} "
                  f"건수={len(items)}")
            for it in items[:40]:
                print("   ", it.get("description"), "| 필기접수", it.get("docRegStartDt"), "~",
                      it.get("docRegEndDt"), "| 실기시험", it.get("pracExamStartDt"))
        except Exception as e:  # noqa: BLE001
            print(f"[일정 {tag}] 실패: {e!r}")


def probe_pass_rate():
    url = "http://openapi.q-net.or.kr/api/service/rest/InquiryQualPassRateSVC/getList"
    year = THIS_YEAR - 1
    found = {}
    # 1차 확인: 10 기술사, 20 기능장, 30 기사, 40 기능사. 산업기사 코드를 찾기 위해 11~49 도 시험.
    for grd in [10, 20, 30, 40] + [g for g in range(11, 50) if g % 10]:
        items, page, code, msg, total = [], 1, None, None, None
        try:
            while True:
                code, msg, total, got = xml_items(call(url, {"grdCd": grd, "baseYY": year,
                                                            "numOfRows": 1000, "pageNo": page}))
                items += got
                if len(got) < 1000:
                    break
                page += 1
        except Exception as e:  # noqa: BLE001
            print(f"[합격률 grdCd={grd}] 실패: {e!r}")
            continue
        if not items and grd % 10:
            continue  # 빈 코드는 로그 생략
        grades = sorted({i.get("grdNm", "") for i in items})
        print(f"[합격률 grdCd={grd} {year}] code={code} msg={msg} total={total} "
              f"받은건수={len(items)} 등급명={grades}")
        if items:
            found[grd] = items
            for it in items[:2]:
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
