"""주간 검색 성과 수집 (GitHub Actions에서 매주 실행).

1) 구글 Search Console: 지난 28일 검색어·페이지별 노출, 클릭, 평균 순위
2) 구글 애널리틱스(GA4): 지난 28일 페이지별 조회수, 사용자 수, 평균 참여 시간
3) 네이버 검색광고: 우리 페이지 자격증들의 월간 검색량("○○", "○○시험일정")과 연관 검색어

결과: data/seo/<날짜>.json, reports/seo/<날짜>.md
설정(GitHub Secrets)이 없는 항목은 건너뛴다.
"""
import base64
import hashlib
import hmac
import json
import os
import time
import urllib.parse
from datetime import date, datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
TODAY = datetime.now(KST).date()
SITE = "sc-domain:ddaynote.com"
OUT_JSON = f"data/seo/{TODAY}.json"
OUT_MD = f"reports/seo/{TODAY}.md"


# ---------- 구글 (서비스 계정) ----------

def google_token(scopes):
    """키 없는 방식(Workload Identity, google-github-actions/auth가 만든 자격 증명)을 먼저 쓰고,
    없으면 서비스 계정 JSON(GOOGLE_SA_JSON)을 쓴다."""
    from google.auth.transport.requests import Request
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        import google.auth
        cred, _ = google.auth.default(scopes=scopes)
    else:
        raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
        if not raw:
            return None
        from google.oauth2 import service_account
        cred = service_account.Credentials.from_service_account_info(json.loads(raw), scopes=scopes)
    cred.refresh(Request())
    return cred.token


def search_console():
    token = google_token(["https://www.googleapis.com/auth/webmasters.readonly"])
    if not token:
        return {"skipped": "구글 연결 설정 없음"}
    end = TODAY - timedelta(days=3)          # 검색 데이터는 2~3일 늦게 들어온다
    start = end - timedelta(days=27)
    url = ("https://searchconsole.googleapis.com/webmasters/v3/sites/"
           f"{urllib.parse.quote(SITE, safe='')}/searchAnalytics/query")
    out = {"start": str(start), "end": str(end)}
    for key, dims in (("by_page", ["page"]), ("by_query", ["query"]), ("by_page_query", ["page", "query"])):
        r = requests.post(url, headers={"Authorization": f"Bearer {token}"}, timeout=60,
                          json={"startDate": str(start), "endDate": str(end), "dimensions": dims,
                                "rowLimit": 1000})
        if r.status_code != 200:
            return {"error": f"{r.status_code} {r.text[:300]}"}
        out[key] = [{"keys": [urllib.parse.unquote(k) for k in row["keys"]],
                     "clicks": row["clicks"], "impressions": row["impressions"],
                     "ctr": round(row["ctr"] * 100, 2), "position": round(row["position"], 1)}
                    for row in r.json().get("rows", [])]
    return out


def analytics():
    prop = os.environ.get("GA4_PROPERTY_ID", "").strip()
    token = google_token(["https://www.googleapis.com/auth/analytics.readonly"]) if prop else None
    if not token:
        return {"skipped": "GA4_PROPERTY_ID 또는 구글 연결 설정 없음"}
    r = requests.post(f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport",
                      headers={"Authorization": f"Bearer {token}"}, timeout=60, json={
                          "dateRanges": [{"startDate": "28daysAgo", "endDate": "yesterday"}],
                          "dimensions": [{"name": "pagePath"}],
                          "metrics": [{"name": "screenPageViews"}, {"name": "activeUsers"},
                                      {"name": "userEngagementDuration"}],
                          "orderBys": [{"metric": {"metricName": "screenPageViews"}, "desc": True}],
                          "limit": 500})
    if r.status_code != 200:
        return {"error": f"{r.status_code} {r.text[:300]}"}
    rows = []
    for row in r.json().get("rows", []):
        views, users, dur = (float(m["value"]) for m in row["metricValues"])
        rows.append({"page": urllib.parse.unquote(row["dimensionValues"][0]["value"]),
                     "views": int(views), "users": int(users),
                     "avg_engage_sec": round(dur / users, 1) if users else 0})
    return {"rows": rows}


# ---------- 네이버 검색광고 ----------

def naver_keywords(names):
    cid = os.environ.get("NAVER_AD_CUSTOMER_ID", "").strip()
    lic = os.environ.get("NAVER_AD_ACCESS_LICENSE", "").strip()
    sec = os.environ.get("NAVER_AD_SECRET_KEY", "").strip()
    if not (cid and lic and sec):
        return {"skipped": "네이버 검색광고 키 없음"}

    def call(hints):
        ts = str(int(time.time() * 1000))
        sig = base64.b64encode(hmac.new(sec.encode(), f"{ts}.GET./keywordstool".encode(),
                                        hashlib.sha256).digest()).decode()
        r = requests.get("https://api.searchad.naver.com/keywordstool",
                         params={"hintKeywords": ",".join(hints), "showDetail": "1"},
                         headers={"X-Timestamp": ts, "X-API-KEY": lic, "X-Customer": cid,
                                  "X-Signature": sig}, timeout=30)
        r.raise_for_status()
        return r.json().get("keywordList", [])

    def num(v):
        return 5 if isinstance(v, str) else int(v or 0)   # "< 10" 은 5로 본다

    hints = []
    for n in names:
        hints += [n.replace(" ", ""), (n + "시험일정").replace(" ", "")]
    hints += [k.replace(" ", "") for k in hub_keywords()]
    exact, related = {}, {}
    for i in range(0, len(hints), 5):            # 한 번에 5개까지
        batch = hints[i:i + 5]
        try:
            rows = call(batch)
        except Exception as e:  # noqa: BLE001
            return {"error": repr(e), "partial": exact}
        want = {h.upper() for h in batch}
        for row in rows:
            kw = row.get("relKeyword", "")
            total = num(row.get("monthlyPcQcCnt")) + num(row.get("monthlyMobileQcCnt"))
            item = {"monthly": total, "comp": row.get("compIdx", "")}
            if kw.upper() in want:
                exact[kw] = item
            elif ("시험" in kw or "일정" in kw or "합격" in kw) and total >= 100:
                related[kw] = item
        time.sleep(0.4)
    top_related = dict(sorted(related.items(), key=lambda x: -x[1]["monthly"])[:80])
    return {"exact": exact, "related": top_related}


# ---------- 리포트 ----------

def page_names():
    try:
        with open("qual/links.json", encoding="utf-8") as f:
            return [i["name"] for i in json.load(f)["items"]]
    except (OSError, json.JSONDecodeError, KeyError):
        return []


def covered_terms():
    """이미 페이지가 있는 것으로 볼 이름들 (정식 이름 + 줄임말 + 등급별 모음 키워드)."""
    terms = []
    try:
        with open("qual/links.json", encoding="utf-8") as f:
            for i in json.load(f)["items"]:
                terms += [i["name"]] + list(i.get("aliases") or []) + list(i.get("loose_aliases") or [])
    except (OSError, json.JSONDecodeError, KeyError):
        pass
    try:
        with open("qual/hubs.json", encoding="utf-8") as f:
            for h in json.load(f):
                terms += h.get("keywords", [])
    except (OSError, json.JSONDecodeError):
        pass
    return sorted({t.replace(" ", "").upper() for t in terms if t}, key=len, reverse=True)


def hub_keywords():
    try:
        with open("qual/hubs.json", encoding="utf-8") as f:
            return [k for h in json.load(f) for k in h.get("keywords", [])]
    except (OSError, json.JSONDecodeError):
        return []


def report(data):
    L = [f"# 주간 검색 성과 리포트 ({TODAY})", ""]
    sc = data["search_console"]
    L.append("## 구글 검색 (Search Console, 지난 28일)")
    if "by_page" in sc:
        tot_c = sum(r["clicks"] for r in sc["by_page"])
        tot_i = sum(r["impressions"] for r in sc["by_page"])
        L.append(f"- 기간 {sc['start']} ~ {sc['end']} · 노출 {tot_i:,}회 · 클릭 {tot_c:,}회")
        L += ["", "| 페이지 | 노출 | 클릭 | CTR | 평균 순위 |", "|---|---|---|---|---|"]
        for r in sorted(sc["by_page"], key=lambda x: -x["impressions"])[:20]:
            L.append(f"| {r['keys'][0].replace('https://ddaynote.com', '')} | {r['impressions']:.0f} | "
                     f"{r['clicks']:.0f} | {r['ctr']}% | {r['position']} |")
        L += ["", "**검색어 상위 20**", "", "| 검색어 | 노출 | 클릭 | 평균 순위 |", "|---|---|---|---|"]
        for r in sorted(sc["by_query"], key=lambda x: -x["impressions"])[:20]:
            L.append(f"| {r['keys'][0]} | {r['impressions']:.0f} | {r['clicks']:.0f} | {r['position']} |")
    else:
        L.append(f"- {sc}")
    ga = data["analytics"]
    L += ["", "## 방문 (GA4, 지난 28일)"]
    if "rows" in ga:
        L.append(f"- 전체 조회수 {sum(r['views'] for r in ga['rows']):,}")
        L += ["", "| 페이지 | 조회수 | 사용자 | 평균 참여(초) |", "|---|---|---|---|"]
        for r in ga["rows"][:20]:
            L.append(f"| {r['page']} | {r['views']} | {r['users']} | {r['avg_engage_sec']} |")
    else:
        L.append(f"- {ga}")
    nv = data["naver"]
    L += ["", "## 네이버 월간 검색량"]
    if "exact" in nv:
        L += ["", "| 키워드 | 월간 검색수 | 경쟁 |", "|---|---|---|"]
        for k, v in sorted(nv["exact"].items(), key=lambda x: -x[1]["monthly"]):
            L.append(f"| {k} | {v['monthly']:,} | {v['comp']} |")
        L += ["", "**아직 페이지가 없는 연관 검색어 (시험·일정·합격 포함, 상위 30)**", ""]
        have = covered_terms()
        cnt = 0
        for k, v in nv["related"].items():
            if not any(h in k.upper() for h in have):
                L.append(f"- {k}: {v['monthly']:,} ({v['comp']})")
                cnt += 1
                if cnt >= 30:
                    break
    else:
        L.append(f"- {nv}")
    return "\n".join(L) + "\n"


def main():
    names = page_names()
    data = {"date": str(TODAY), "pages": names,
            "search_console": search_console(),
            "analytics": analytics(),
            "naver": naver_keywords(names)}
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    os.makedirs(os.path.dirname(OUT_MD), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write(report(data))
    for k in ("search_console", "analytics", "naver"):
        v = data[k]
        print(k, "→", v.get("skipped") or v.get("error") or "OK")


if __name__ == "__main__":
    main()
