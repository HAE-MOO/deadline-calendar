"""ddaynote.com 하루별 조회수(GA4)를 로그에 찍는다. 파일은 만들지 않는다(커밋 없음).

shorts-factory의 "쇼츠 운영 대시보드" 블로그 탭이 이 로그를 읽어 간다.
GA4는 하루 이틀 늦게 확정되니 매번 최근 7일을 다시 찍고, 받는 쪽이 날짜별로 덮어쓴다.
출력: ga4day: YYYY-MM-DD 조회수 사용자수
"""
import os
import sys

import requests

from seo_collect import google_token


def main():
    prop = os.environ.get("GA4_PROPERTY_ID", "").strip()
    token = google_token(["https://www.googleapis.com/auth/analytics.readonly"]) if prop else None
    if not token:
        sys.exit("GA4_PROPERTY_ID 또는 구글 연결 설정 없음")
    r = requests.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport",
                      headers={"Authorization": f"Bearer {token}"}, timeout=60, json={
                          "dateRanges": [{"startDate": "7daysAgo", "endDate": "today"}],
                          "dimensions": [{"name": "date"}],
                          "metrics": [{"name": "screenPageViews"}, {"name": "activeUsers"}],
                          "orderBys": [{"dimension": {"dimensionName": "date"}}]})
    if r.status_code != 200:
        sys.exit(f"GA4 오류 {r.status_code} {r.text[:300]}")
    for row in r.json().get("rows", []):
        d = row["dimensionValues"][0]["value"]
        views, users = (int(float(m["value"])) for m in row["metricValues"])
        print(f"ga4day: {d[:4]}-{d[4:6]}-{d[6:]} {views} {users}")


if __name__ == "__main__":
    main()
