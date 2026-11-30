"""자격증별 시험일정·합격률 페이지 생성기.

입력 (data/):
  qual_info.json          시험정보 CSV를 정리한 것 (개요·수행직무·진로·취득방법 등)
  schedule_<연도>.json     국가자격 시험일정 API 응답 (국가기술자격)
  pass_rate_<연도>.json    연도별 회별 국가기술자격 합격률 API 응답
출력:
  qual/<종목명>/index.html

사용: python scripts/build_qual_pages.py [--top 50] [--only 정보처리기사] [--out 폴더]
"""
import argparse
import glob
import html
import json
import os
import re
import urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta, timezone

SITE = "https://ddaynote.com"
KST = timezone(timedelta(hours=9))
GA_ID = "G-045Q5ZFENV"  # 구글 애널리틱스 측정 ID (비워 두면 태그를 넣지 않음)


HEAD_META = (f'<link rel="icon" href="{SITE}/favicon.ico" sizes="any">'
             f'<link rel="icon" href="{SITE}/assets/favicon.svg" type="image/svg+xml">'
             f'<link rel="apple-touch-icon" href="{SITE}/assets/apple-touch-icon.png">'
             '<meta property="og:type" content="website"><meta property="og:site_name" content="ddaynote">'
             f'<meta property="og:image" content="{SITE}/assets/og.png">'
             '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
             '<meta name="twitter:card" content="summary_large_image">')


def ga_tag():
    if not GA_ID or "X" in GA_ID:
        return ""
    return (f'<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>\n'
            "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
            f"gtag('js',new Date());gtag('config','{GA_ID}');</script>")
DATA = "data"

# 합격률 API 등급명 → 시험일정 API 등급 구분
SCHEDULE_GROUP = {"기사": "기사", "산업기사": "기사", "기능사": "기능사", "기술사": "기술사", "기능장": "기능장"}


def josa(word, pair):  # pair: "은는", "이가"
    ch = re.sub(r"[^가-힣]", "", word)[-1:] or "가"
    has_final = (ord(ch) - 0xAC00) % 28 != 0
    return word + (pair[0] if has_final else pair[1])


def esc(s):
    return html.escape(str(s or ""), quote=True)


def ymd(s):
    s = (s or "").strip()
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else ""


def short(d):  # 2026-07-20 → 7.20
    return f"{int(d[5:7])}.{int(d[8:10])}" if d else "-"


def span(a, b):
    a, b = ymd(a), ymd(b)
    if not a:
        return ""
    return short(a) if (not b or a == b) else f"{short(a)}~{short(b)}"


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


# ---------- 데이터 정리 ----------

def load_pass_rates():
    """{종목명: {grade, jmCd, years: {연도: [{seq, typ, rate, n, passed}]}}}"""
    out = {}
    for path in sorted(glob.glob(os.path.join(DATA, "pass_rate_*.json"))):
        for r in load_json(path, []):
            name = (r.get("jmFldNm") or "").strip()
            if not name:
                continue
            q = out.setdefault(name, {"grade": r.get("grdNm", ""), "jmCd": r.get("jmCd", ""),
                                      "years": defaultdict(list)})
            q["years"][r.get("implYy", "")].append({
                "seq": int(r.get("implSeq") or 0),
                "typ": r.get("examTypCcd", ""),
                "rate": (r.get("passRate") or "").replace("%", ""),
                "n": int(r.get("recptNoCnt") or 0),
                "passed": int(r.get("examPassCnt") or 0),
            })
    return out


def load_schedules():
    """{등급: [{year, seq, reg:[(시작,끝)], doc_exam, doc_pass, prac_reg, prac_exam, prac_pass}]}"""
    groups = defaultdict(dict)
    for path in sorted(glob.glob(os.path.join(DATA, "schedule_*.json"))):
        for r in load_json(path, []):
            m = re.match(r"국가기술자격 (\S+) \(", r.get("description") or "")
            if not m:
                continue
            grade, seq = m.group(1), int(r.get("implSeq") or 0)
            if grade == "기능사" and not 1 <= seq <= 4:
                continue  # 기능사 상시 회차는 정기 회차표에서 제외
            key = (r.get("implYy"), seq)
            row = groups[grade].setdefault(key, {
                "year": r.get("implYy"), "seq": seq, "reg": [],
                "doc_exam": (r.get("docExamStartDt"), r.get("docExamEndDt")),
                "doc_pass": r.get("docPassDt"),
                "prac_reg": (r.get("pracRegStartDt"), r.get("pracRegEndDt")),
                "prac_exam": (r.get("pracExamStartDt"), r.get("pracExamEndDt")),
                "prac_pass": r.get("pracPassDt"),
            })
            reg = (r.get("docRegStartDt"), r.get("docRegEndDt"))
            if reg[0] and reg not in row["reg"]:
                row["reg"].append(reg)
    result = {}
    for grade, rows in groups.items():
        lst = sorted(rows.values(), key=lambda x: (x["year"], x["seq"]))
        for x in lst:
            x["reg"].sort()  # 앞쪽이 정기 접수, 뒤쪽은 빈자리 추가 접수
        result[grade] = lst
    return result


def latest_applicants(q):
    years = sorted(y for y, rows in q["years"].items() if rows)
    return sum(r["n"] for r in q["years"][years[-1]]) if years else 0


# ---------- 본문 텍스트 다듬기 ----------

def tidy(text):
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"\s*([①②③④⑤⑥⑦⑧⑨⑩])\s*", r"\n\1 ", t)
    t = re.sub(r"\s+-\s+(필기|실기)", r"\n- \1", t)
    t = re.sub(r"\s+(\d+)\.\s*(?=[가-힣A-Za-z])", r"\n   \1. ", t)
    t = re.sub(r"\s+(▣)", r"\n\1", t)
    t = re.sub(r"\s+(□)", r"\n   \1", t)
    return t.strip()


def paragraphs(text):
    return "".join(f"<p>{esc(line)}</p>" for line in tidy(text).split("\n") if line.strip())


# ---------- HTML ----------

CSS = """
:root { --navy:#1b2a52; --yellow:#ffc400; --red:#e5484d; --bg:#fff; --card:#f4f6fa; --text:#2d3240; --sub:#7a8194; --line:#e6e9f0; }
* { box-sizing:border-box; }
body { margin:0; font-family:"Pretendard","Noto Sans KR","Malgun Gothic",sans-serif; color:var(--text); background:var(--bg); }
.wrap { max-width:760px; margin:0 auto; padding:24px 18px 48px; }
.crumb { font-size:13px; color:var(--sub); } .crumb a { color:var(--sub); }
h1 { font-size:26px; color:var(--navy); margin:8px 0 6px; letter-spacing:-0.5px; }
h1 span { background:linear-gradient(transparent 62%, var(--yellow) 62%); }
.lead { margin:0; color:var(--sub); font-size:14px; line-height:1.6; }
h2 { font-size:18px; color:var(--navy); margin:34px 0 10px; }
.next { margin-top:20px; border:1px solid #ffd9da; background:#fff5f5; border-radius:16px; padding:14px 16px; display:flex; gap:14px; align-items:center; }
.next.none { background:var(--card); border-color:var(--line); }
.dday { min-width:72px; text-align:center; font-weight:800; font-size:20px; color:#fff; background:var(--red); border-radius:12px; padding:10px 0; }
.dday.today { background:var(--yellow); color:var(--navy); }
.next .t { font-weight:700; font-size:16px; } .next .s { font-size:13px; color:var(--sub); margin-top:3px; }
.upcoming { margin:10px 0 0; padding:0; list-style:none; font-size:14px; }
.upcoming li { display:flex; gap:10px; padding:7px 2px; border-bottom:1px solid var(--line); }
.upcoming li b { min-width:58px; color:var(--navy); }
.scroll { overflow-x:auto; }
table { width:100%; border-collapse:collapse; font-size:14px; white-space:nowrap; }
th, td { border-bottom:1px solid var(--line); padding:9px 8px; text-align:center; }
th { background:var(--card); color:var(--navy); font-weight:700; font-size:13px; }
td:first-child, th:first-child { text-align:left; }
tr.past td { color:#b3b8c5; }
.note { font-size:12.5px; color:var(--sub); margin-top:8px; line-height:1.6; }
.bars { display:grid; gap:8px; margin:6px 0 14px; }
.bar { display:grid; grid-template-columns:64px 1fr 56px; align-items:center; gap:8px; font-size:13.5px; }
.bar .track { height:12px; background:var(--card); border-radius:6px; overflow:hidden; }
.bar .fill { height:100%; background:var(--navy); border-radius:6px; }
.bar .fill.prac { background:var(--yellow); }
.legend { font-size:12.5px; color:var(--sub); }
.legend i { display:inline-block; width:10px; height:10px; border-radius:3px; margin:0 4px 0 8px; vertical-align:middle; }
.info p { margin:0 0 6px; font-size:14.5px; line-height:1.75; white-space:pre-wrap; }
details { border:1px solid var(--line); border-radius:12px; padding:10px 14px; margin-top:10px; }
summary { cursor:pointer; font-weight:700; color:var(--navy); font-size:14.5px; }
.chips { display:flex; flex-wrap:wrap; gap:8px; }
.chips a { border:1px solid var(--line); border-radius:999px; padding:7px 14px; font-size:14px; color:var(--text); text-decoration:none; }
.btns { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.btns a { background:var(--navy); color:#fff; text-decoration:none; border-radius:10px; padding:10px 14px; font-size:14px; font-weight:700; }
.btns a.sub { background:var(--card); color:var(--navy); }
footer { margin-top:34px; font-size:12.5px; color:var(--sub); line-height:1.7; border-top:1px solid var(--line); padding-top:14px; }
"""


def schedule_section(name, grade, rows, today, lead=None):
    if not rows:
        return "", []
    events = []
    body = []
    for x in rows:
        regs = x["reg"]
        main = regs[0] if regs else ("", "")
        cells = [
            f"{x['year']}년 {x['seq']}회",
            span(*main) + (f"<br><small>추가 {span(*regs[1])}</small>" if len(regs) > 1 else ""),
            span(*x["doc_exam"]), short(ymd(x["doc_pass"])),
            span(*x["prac_reg"]), span(*x["prac_exam"]), short(ymd(x["prac_pass"])),
        ]
        last = ymd(x["prac_pass"]) or ymd(x["prac_exam"][1]) or ymd(x["doc_pass"])
        cls = ' class="past"' if last and last < today else ""
        body.append(f"<tr{cls}>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
        label = f"{x['year']}년 {x['seq']}회"
        for d, what in ((main[0], "필기 원서접수 시작"), (main[1], "필기 원서접수 마감"),
                        (x["doc_exam"][0], "필기 시험 시작"), (x["doc_pass"], "필기 합격 발표"),
                        (x["prac_reg"][0], "실기 원서접수 시작"), (x["prac_reg"][1], "실기 원서접수 마감"),
                        (x["prac_exam"][0], "실기 시험 시작"), (x["prac_pass"], "최종 합격 발표")):
            if ymd(d):
                events.append({"date": ymd(d), "name": f"{label} {what}"})
    years = sorted({x["year"] for x in rows})
    extra = (" 표는 정기 회차만 정리했고, 상시 시험 일정은 Q-net에서 따로 확인할 수 있어요."
             if grade == "기능사" else "")
    next_year = str(int(years[-1]) + 1)
    pending = (f'<p class="note">{next_year}년 시험일정은 아직 공단에서 공고하지 않았어요. '
               "공고되면 이 페이지에 자동으로 반영돼요.</p>")
    html_ = f"""
<h2>{esc(name)} 시험일정 ({' · '.join(years)})</h2>
<p class="lead">{esc(lead) if lead else esc(josa(name, "은는")) + " " + esc(grade) + " 등급이라 같은 등급 종목과 같은 일정으로 시행돼요."}{extra}</p>
<div class="scroll"><table>
<tr><th>회차</th><th>필기 접수</th><th>필기 시험</th><th>필기 발표</th><th>실기 접수</th><th>실기 시험</th><th>최종 발표</th></tr>
{''.join(body)}
</table></div>
<p class="note">필기는 CBT 상시 시험장 사정에 따라 기간 중 하루를 골라 응시해요. '추가'는 빈자리 추가 접수 기간이에요.</p>
{pending}"""
    return html_, events


def rate_years(q):
    return sorted(y for y, rows in q["years"].items() if rows)[-3:]


def pass_rate_section(name, q):
    years = rate_years(q)
    if not years:
        return ""
    bars, tables = [], []
    for y in years:
        rows = q["years"][y]
        agg = {}
        for typ in ("필기", "실기"):
            rs = [r for r in rows if r["typ"] == typ]
            n = sum(r["n"] for r in rs)
            agg[typ] = (round(sum(r["passed"] for r in rs) / n * 100, 1) if n else None, n)
        line = [f'<div class="bar"><span>{y}년</span><div>']
        for typ, cls in (("필기", ""), ("실기", " prac")):
            rate, _ = agg[typ]
            if rate is not None:
                line.append(f'<div class="track" title="{typ} {rate}%"><div class="fill{cls}" '
                            f'style="width:{rate}%"></div></div>')
        line.append("</div><span>" + " / ".join(
            f"{agg[t][0]}%" for t in ("필기", "실기") if agg[t][0] is not None) + "</span></div>")
        bars.append("".join(line))
        by_seq = defaultdict(dict)
        for r in rows:
            by_seq[r["seq"]][r["typ"]] = r
        for seq in sorted(by_seq):
            d = by_seq[seq]
            seq_label = "상시" if seq == 0 else f"{seq}회"

            def cell(typ):
                r = d.get(typ)
                return f"{r['rate']}% <small>({r['n']:,}명)</small>" if r else "-"
            tables.append(f"<tr><td>{y}년 {seq_label}</td><td>{cell('필기')}</td><td>{cell('실기')}</td></tr>")
    latest = q["years"][years[-1]]
    doc_n = sum(r["n"] for r in latest if r["typ"] == "필기")
    prac = [r for r in latest if r["typ"] == "실기"]
    prac_rate = round(sum(r["passed"] for r in prac) / max(1, sum(r["n"] for r in prac)) * 100, 1)
    return f"""
<h2>{esc(name)} 합격률 ({years[0]}~{years[-1]})</h2>
<p class="lead">{years[-1]}년에는 필기 응시자 {doc_n:,}명, 실기 합격률은 {prac_rate}%였어요.</p>
<div class="legend">연도별 합격률<i style="background:var(--navy)"></i>필기<i style="background:var(--yellow)"></i>실기</div>
<div class="bars">{''.join(bars)}</div>
<details><summary>회차별 합격률 자세히 보기</summary>
<div class="scroll"><table><tr><th>회차</th><th>필기 합격률 (응시자)</th><th>실기 합격률 (응시자)</th></tr>
{''.join(reversed(tables))}</table></div></details>"""


def info_section(name, info):
    if not info:
        return ""
    parts = []
    for key, title in (("overview", "어떤 자격증인가요?"), ("duties", "어떤 일을 하나요?"),
                       ("career", "진로와 전망"), ("howto", "시험 과목과 취득 방법")):
        if (info.get(key) or "").strip():
            parts.append(f"<h2>{esc(name)} {title}</h2><div class='info'>{paragraphs(info[key])}</div>")
    if (info.get("legal_benefits") or "").strip():
        parts.append("<details><summary>법령상 우대 현황 보기</summary><div class='info'>"
                     f"{paragraphs(info['legal_benefits'])}</div></details>")
    if (info.get("history") or "").strip():
        parts.append(f"<p class='note'>변천 과정: {esc(tidy(info['history']))}</p>")
    return "".join(parts)


def dday_js(events, empty=("올해 남은 일정이 없어요", "내년 일정이 공고되면 자동으로 추가돼요.")):
    return """<script>
(function(){
  var ev = %EVENTS%;
  var now = new Date(Date.now() + 9*3600e3); var today = now.toISOString().slice(0,10);
  var t0 = Date.parse(today);
  var up = ev.filter(function(e){ return e.date >= today; });
  function dd(d){ var n = Math.round((Date.parse(d)-t0)/864e5); return n===0 ? "D-DAY" : "D-"+n; }
  if (!document.getElementById("nd")) return;
  if (!up.length) {
    document.getElementById("nd").style.display = "none";
    document.getElementById("nt").textContent = %EMPTY_T%;
    document.getElementById("ns").textContent = %EMPTY_S%;
    return;
  }
  var box = document.getElementById("next"); box.className = "next";
  var nd = document.getElementById("nd"); nd.textContent = dd(up[0].date);
  if (up[0].date === today) nd.className = "dday today";
  document.getElementById("nt").textContent = up[0].name;
  document.getElementById("ns").textContent = up[0].date.replace(/-/g, ".");
  document.getElementById("up").innerHTML = up.slice(1, 4).map(function(e){
    return "<li><b>"+dd(e.date)+"</b><span>"+e.name+" ("+e.date.slice(5).replace("-", ".")+")</span></li>";
  }).join("");
})();
</script>""".replace("%EVENTS%", json.dumps(sorted(events, key=lambda e: e["date"]), ensure_ascii=False)
              ).replace("%EMPTY_T%", json.dumps(empty[0], ensure_ascii=False)
              ).replace("%EMPTY_S%", json.dumps(empty[1], ensure_ascii=False))


NEXT_BOX = ('<div class="next none" id="next"><div class="dday" id="nd">-</div><div>'
            '<div class="t" id="nt">다가오는 일정을 불러오는 중</div><div class="s" id="ns"></div>'
            '</div></div><ul class="upcoming" id="up"></ul>')


def build_manual_page(name, m, updated):
    """API가 없는 자격증 (data/manual_quals.json)."""
    url = f"{SITE}/qual/{name}/"
    years = sorted(m.get("rates", {}))
    short_nm = m.get("short", "")
    if short_nm:
        title = f"{short_nm} 시험일정·합격률 {updated[:4]} | {name} 상시시험·연말 마감 D-day"
    else:
        title = f"{name} 시험일정·합격률 {updated[:4]} | 상시시험 접수·연말 마감 D-day"
    desc = (f"{short_nm + '(' + name + ')' if short_nm else name} 상시시험 접수 방법과 연말 마감 D-day, 시험 과목·합격 기준, "
            f"{years[0] if years else ''}~{years[-1] if years else ''}년 필기·실기 합격률을 한 페이지에 모았어요.")
    rows = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td><td>{esc(c)}</td><td>{esc(d)}</td></tr>"
                   for a, b, c, d in m.get("subjects", []))
    bars, trs = [], []
    for y in years:
        r = m["rates"][y]
        line = [f'<div class="bar"><span>{y}년</span><div>']
        for typ, cls in (("필기", ""), ("실기", " prac")):
            v = (r.get(typ) or "").strip()
            if v:
                line.append(f'<div class="track" title="{typ} {v}%"><div class="fill{cls}" style="width:{v}%"></div></div>')
        line.append("</div><span>" + " / ".join(f"{r[t]}%" for t in ("필기", "실기") if (r.get(t) or "").strip())
                    + "</span></div>")
        bars.append("".join(line))
        trs.append(f"<tr><td>{y}년</td><td>{esc((r.get('필기') or '-') + ('%' if r.get('필기') else ''))}</td>"
                   f"<td>{esc((r.get('실기') or '-') + ('%' if r.get('실기') else ''))}</td></tr>")
    sib = m.get("sibling")
    chips = f'<a href="../{esc(sib)}/">{esc(sib)}</a>' if sib else ""
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title,
                     "description": desc, "url": url, "dateModified": updated}, ensure_ascii=False)
    agency_url = esc(m.get("agency_url", ""))
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
{HEAD_META}
<script type="application/ld+json">{ld}</script>
{ga_tag()}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<div class="crumb"><a href="../../">마감 캘린더</a> › 자격증 › {esc(m.get("grade", ""))}</div>
<h1><span>{esc(short_nm or name)}</span> 시험일정·합격률</h1>
<p class="lead">{esc(name)} · {esc(m.get("agency", ""))} 시행 · 상시시험. 기준일 {updated}</p>

{NEXT_BOX}
<div class="btns"><a href="{agency_url}" target="_blank" rel="noopener">{esc(m.get("agency", ""))} 접수 바로가기</a><a class="sub" href="../../">전체 마감 캘린더 보기</a></div>

<h2>{esc(name)} 시험일정</h2>
<div class="info"><p>{esc(m.get("schedule_note", ""))}</p></div>
{f'<div class="next none"><div><div class="t">알아둘 변경 사항</div><div class="s">{esc(m["notice"])}</div></div></div>' if m.get("notice") else ""}

<h2>{esc(name)} 시험 과목과 합격 기준</h2>
<div class="scroll"><table><tr><th>구분</th><th>과목</th><th>출제 형태</th><th>시간</th></tr>{rows}</table></div>
<div class="info" style="margin-top:10px">{"".join(f"<p>· {esc(c)}</p>" for c in m.get("criteria", []))}
<p>· 응시료: {esc(m.get("fee", ""))}</p><p>· {esc(m.get("eligibility", ""))}</p></div>

<h2>{esc(name)} 합격률</h2>
<div class="legend">연도별 합격률<i style="background:var(--navy)"></i>필기<i style="background:var(--yellow)"></i>실기</div>
<div class="bars">{"".join(bars)}</div>
<div class="scroll"><table><tr><th>연도</th><th>필기 합격률</th><th>실기 합격률</th></tr>{"".join(reversed(trs))}</table></div>
<p class="note">{esc(m.get("rate_source", ""))}</p>

<h2>{esc(name)} 어떤 자격증인가요?</h2>
<div class="info"><p>{esc(m.get("overview", ""))}</p></div>
{f"<h2>같이 보는 자격증</h2><div class='chips'>{chips}</div>" if chips else ""}

<footer>
출처: {esc(m.get("agency", ""))} 시험안내, 국가기술자격 통계연보. 상시시험은 시험장마다 열리는 날짜가 달라요.
접수 전에 반드시 <a href="{agency_url}" target="_blank" rel="noopener">공식 홈페이지</a>에서 다시 확인하세요.<br><a href="../../privacy/" style="color:inherit">개인정보처리방침</a>
</footer>
</div>
{dday_js(m.get("events", []))}
</body>
</html>
"""


def build_round_page(name, m, existing, updated):
    """회차가 정해졌지만 API가 없는 시험 (data/round_quals.json)."""
    url = f"{SITE}/qual/{name}/"
    short_nm = m.get("short") or name
    year = m.get("year") or updated[:4]
    full = m.get("full", "")
    head = f"{short_nm}({full})" if full else (f"{short_nm}({name})" if short_nm != name else name)
    has_rates = bool(m.get("rates"))
    title = f"{short_nm} 시험일정 {year} | 접수기간, 시험일, 발표일 D-day" + (" 합격률" if has_rates else "")
    desc = (f"{year} {head} 시험일정을 회차별 접수기간, 시험일, 발표일로 정리하고 다음 일정까지 D-day로 보여줘요. "
            f"시험 과목, 합격 기준, 응시료{', 합격률' if has_rates else ''}도 한 페이지에 모았어요.")
    def table(cols, rows):
        th = "".join(f"<th>{esc(c)}</th>" for c in cols)
        tr = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in rows)
        return f'<div class="scroll"><table><tr>{th}</tr>{tr}</table></div>'
    subj = "".join(f"<tr><td>{esc(a)}</td><td>{esc(b)}</td><td>{esc(c)}</td><td>{esc(d)}</td></tr>"
                   for a, b, c, d in m.get("subjects", []))
    chips = "".join(f'<a href="../{esc(r)}/">{esc(r)}</a>' for r in m.get("related", []) if r in existing)
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title,
                     "description": desc, "url": url, "dateModified": updated}, ensure_ascii=False)
    agency, agency_url = esc(m.get("agency", "")), esc(m.get("agency_url", ""))
    pending = (f'<div class="next none"><div><div class="t">{esc(year)}년 일정 공고 전</div>'
               f'<div class="s">{esc(m["pending"])}</div></div></div>') if m.get("pending") else ""
    notice = (f'<div class="next none"><div><div class="t">알아둘 변경 사항</div>'
              f'<div class="s">{esc(m["notice"])}</div></div></div>') if m.get("notice") else ""
    rates = ""
    if has_rates:
        rates = (f'<h2>{esc(short_nm)} {esc(m.get("rates_title", "합격률"))}</h2>'
                 + table(m.get("rate_cols", []), m["rates"])
                 + f'<p class="note">{esc(m.get("rate_source", ""))}</p>')
    empty = tuple(m.get("empty") or ("올해 남은 일정이 없어요", "다음 일정이 공고되면 이 페이지에 반영할게요."))
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
{HEAD_META}
<script type="application/ld+json">{ld}</script>
{ga_tag()}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<div class="crumb"><a href="../../">마감 캘린더</a> › <a href="../">자격증</a> › {esc(m.get("grade", ""))}</div>
<h1><span>{esc(short_nm)}</span> 시험일정 {esc(year)}</h1>
<p class="lead">{esc(full or name)}, {agency} 시행. 기준일 {updated}</p>

{"" if (m.get("pending") and not m.get("events")) else NEXT_BOX}
<div class="btns"><a href="{agency_url}" target="_blank" rel="noopener">{agency} 접수 바로가기</a><a class="sub" href="../../">전체 마감 캘린더 보기</a></div>
{pending}
<h2>{esc(m.get("rounds_title", short_nm + " 시험일정"))}</h2>
{table(m.get("round_cols", []), m.get("rounds", []))}
<div class="info" style="margin-top:10px"><p>{esc(m.get("schedule_note", ""))}</p></div>
{notice}

<h2>{esc(short_nm)} 시험 과목과 합격 기준</h2>
<div class="scroll"><table><tr><th>구분</th><th>과목</th><th>출제 형태</th><th>시간</th></tr>{subj}</table></div>
<div class="info" style="margin-top:10px">{"".join(f"<p>· {esc(c)}</p>" for c in m.get("criteria", []))}
<p>· 응시료: {esc(m.get("fee", ""))}</p><p>· {esc(m.get("eligibility", ""))}</p></div>
{rates}

<h2>{esc(short_nm)} 어떤 시험인가요?</h2>
<div class="info"><p>{esc(m.get("overview", ""))}</p></div>
{f"<h2>같이 보는 자격증</h2><div class='chips'>{chips}</div>" if chips else ""}

<footer>
출처: {agency} 시험 공고. 일정은 시행기관 사정으로 바뀔 수 있어요.
접수 전에 반드시 <a href="{agency_url}" target="_blank" rel="noopener">공식 홈페이지</a>에서 다시 확인하세요.<br><a href="../../privacy/" style="color:inherit">개인정보처리방침</a>
</footer>
</div>
{dday_js(m.get("events", []), empty)}
</body>
</html>
"""


def load_pro_schedules():
    """{종목명: [{year, seq, stage, reg, exam, pass}]} — data/schedule_S_*.json"""
    out = defaultdict(list)
    for path in sorted(glob.glob(os.path.join(DATA, "schedule_S_*.json"))):
        for r in load_json(path, []):
            name = r.get("jmNm")
            if not name:
                continue
            m = re.search(r"(\d+)회\s*([^)]*)\)", r.get("description") or "")
            out[name].append({
                "year": r.get("implYy", ""), "seq": int(m.group(1)) if m else int(r.get("implSeq") or 0),
                "stage": (m.group(2).strip() if m else "") or "시험",
                "reg": (r.get("docRegStartDt"), r.get("docRegEndDt")),
                "exam": (r.get("docExamStartDt"), r.get("docExamEndDt")),
                "pass": r.get("docPassDt"),
            })
    for rows in out.values():
        rows.sort(key=lambda x: (ymd(x["exam"][0]) or "9999", x["stage"]))
    return out


def build_pro_page(name, meta, rows, related, today, updated):
    """국가전문자격 (일정 API + data/pro_quals.json)."""
    url = f"{SITE}/qual/{name}/"
    qnet = f"https://www.q-net.or.kr/man001.do?gId={meta.get('gId', '')}&gSite=L"
    years = sorted({r["year"] for r in rows})
    year_label = " · ".join(years)
    title = f"{name} 시험일정 {years[-1] if years else updated[:4]} | 원서접수·시험·합격발표 D-day"
    desc = (f"{name} {year_label}년 원서접수, 시험일, 합격자 발표 일정을 D-day로 정리했어요. "
            "한국산업인력공단 공개 데이터로 매주 자동 갱신해요.")
    events, body = [], []
    for r in rows:
        label = f"{r['year']}년 {r['seq']}회 {r['stage']}"
        last = ymd(r["pass"]) or ymd(r["exam"][1]) or ymd(r["exam"][0])
        cls = ' class="past"' if last and last < today else ""
        body.append(f"<tr{cls}><td>{esc(label)}</td><td>{span(*r['reg'])}</td><td>{span(*r['exam'])}</td>"
                    f"<td>{short(ymd(r['pass']))}</td></tr>")
        for d, what in ((r["reg"][0], "원서접수 시작"), (r["reg"][1], "원서접수 마감"),
                        (r["exam"][0], "시험일"), (r["pass"], "합격자 발표")):
            if ymd(d):
                events.append({"date": ymd(d), "name": f"{label} {what}"})
    next_year = str(int(years[-1]) + 1) if years else ""
    has_next = any(e["date"] > f"{today[:4]}-12-31" for e in events)
    pending = ("" if has_next else
               f'<p class="note">{next_year}년 시험일정은 아직 공단에서 공고하지 않았어요. 공고되면 이 페이지에 자동으로 반영돼요.</p>')
    chips = "".join(f'<a href="../{esc(n)}/">{esc(n)}</a>' for n in related)
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title,
                     "description": desc, "url": url, "dateModified": updated}, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
{HEAD_META}
<script type="application/ld+json">{ld}</script>
{ga_tag()}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<div class="crumb"><a href="../../">마감 캘린더</a> › 자격증 › 국가전문자격</div>
<h1><span>{esc(name)}</span> 시험일정</h1>
<p class="lead">한국산업인력공단 공개 데이터로 매주 자동 갱신해요. 기준일 {updated}</p>

{NEXT_BOX if events else ""}
<div class="btns"><a href="{esc(qnet)}" target="_blank" rel="noopener">Q-net {esc(name)} 원서접수 바로가기</a><a class="sub" href="../../">전체 마감 캘린더 보기</a></div>

<h2>{esc(name)} 시험일정 ({esc(year_label)})</h2>
<div class="scroll"><table>
<tr><th>구분</th><th>원서접수</th><th>시험일</th><th>합격 발표</th></tr>
{"".join(body)}
</table></div>
<p class="note">원서접수 기간에는 빈자리 추가 접수 기간이 포함될 수 있어요. 시험 장소와 세부 일정은 Q-net 시행계획 공고에서 확인하세요.</p>
{pending}

<h2>{esc(josa(name, "은는"))} 어떤 자격증인가요?</h2>
<div class="info"><p>{esc(meta.get("desc", ""))} 시험은 한국산업인력공단이 시행해요.</p></div>
{f"<h2>같이 많이 보는 국가전문자격</h2><div class='chips'>{chips}</div>" if chips else ""}

<footer>
출처: 한국산업인력공단(공공데이터포털 국가자격 시험일정 조회 서비스).
일정은 공단 사정에 따라 바뀔 수 있으니 접수 전에 반드시 <a href="{esc(qnet)}" target="_blank" rel="noopener">Q-net</a>에서 다시 확인하세요.<br><a href="../../privacy/" style="color:inherit">개인정보처리방침</a>
</footer>
</div>
{dday_js(events)}
</body>
</html>
"""


# 등급별 시험일정 모음 페이지: (주소, 표시 이름, 일정 등급, 포함 등급, 검색 키워드)
HUBS = [
    ("기사-시험일정", "기사·산업기사", "기사", ["기사", "산업기사"], ["기사시험일정", "산업기사시험일정"]),
    ("기능사-시험일정", "기능사", "기능사", ["기능사"], ["기능사시험일정"]),
    ("기술사-시험일정", "기술사", "기술사", ["기술사"], ["기술사시험일정"]),
    ("기능장-시험일정", "기능장", "기능장", ["기능장"], ["기능장시험일정"]),
]


def build_hub_page(slug, label, grade, grades, rows, members, today, updated):
    url = f"{SITE}/qual/{slug}/"
    years = sorted({x["year"] for x in rows})
    y = years[-1] if years else updated[:4]
    title = f"{y} {label} 시험일정 총정리 | 회차별 원서접수·시험·합격발표 D-day"
    desc = (f"{y}년 국가기술자격 {label} 시험의 회차별 필기·실기 원서접수, 시험일, 합격자 발표 일정을 "
            "D-day로 한눈에 정리했어요. 매주 자동 갱신.")
    lead = f"{label} 등급 종목은 모두 같은 회차 일정으로 시행돼요. 아래 표 하나로 전 종목 일정을 확인할 수 있어요."
    sched_html, events = schedule_section(label, grade, rows, today, lead=lead)
    sched_html = sched_html.replace(f"<h2>{esc(label)} 시험일정", f"<h2>{esc(label)} 회차별 시험일정", 1)
    chips = "".join(f'<a href="../{esc(n)}/">{esc(n)}</a>' for n in members)
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title,
                     "description": desc, "url": url, "dateModified": updated}, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
{HEAD_META}
<script type="application/ld+json">{ld}</script>
{ga_tag()}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<div class="crumb"><a href="../../">마감 캘린더</a> › <a href="../">자격증</a> › {esc(label)} 시험일정</div>
<h1>{esc(y)} <span>{esc(label)}</span> 시험일정</h1>
<p class="lead">한국산업인력공단 공개 데이터로 매주 자동 갱신해요. 기준일 {updated}</p>

{NEXT_BOX if events else ""}
<div class="btns"><a href="https://www.q-net.or.kr" target="_blank" rel="noopener">Q-net 원서접수 바로가기</a><a class="sub" href="../">자격증별 페이지 보기</a></div>

{sched_html}

{f"<h2>{esc(label)} 종목별 합격률·시험 정보</h2><p class='lead'>응시자가 많은 종목부터 정리했어요. 종목을 누르면 회차별 합격률과 시험 과목을 볼 수 있어요.</p><div class='chips'>{chips}</div>" if chips else ""}

<footer>
출처: 한국산업인력공단(공공데이터포털 국가자격 시험일정 조회 서비스).
일정은 공단 사정에 따라 바뀔 수 있으니 접수 전에 반드시 <a href="https://www.q-net.or.kr" target="_blank" rel="noopener">Q-net</a>에서 다시 확인하세요.<br><a href="../../privacy/" style="color:inherit">개인정보처리방침</a>
</footer>
</div>
{dday_js(events)}
</body>
</html>
"""


def build_page(name, q, info, schedules, related, today, updated):
    grade = q["grade"]
    rows = schedules.get(SCHEDULE_GROUP.get(grade, ""), [])
    sched_html, events = schedule_section(name, grade, rows, today)
    years = rate_years(q)
    sched_years = sorted({x["year"] for x in rows})
    title_year = sched_years[-1] if sched_years else (years[-1] if years else "")
    title = f"{name} 시험일정·합격률 {title_year} | 접수 D-day 정리"
    desc = (f"{name} 원서접수·시험·합격 발표 일정을 D-day로 정리하고, "
            f"{years[0] if years else ''}~{years[-1] if years else ''}년 회차별 필기·실기 합격률과 응시자 수, "
            "수행직무·진로·시험 과목까지 한 페이지에 모았어요.")
    url = f"{SITE}/qual/{name}/"
    if events:
        next_box = ('<div class="next none" id="next"><div class="dday" id="nd">-</div><div>'
                    '<div class="t" id="nt">다가오는 일정을 불러오는 중</div><div class="s" id="ns"></div>'
                    '</div></div><ul class="upcoming" id="up"></ul>')
    else:
        next_box = ('<div class="next none"><div><div class="t">이 종목은 별도 일정으로 시행돼요</div>'
                    '<div class="s">원서접수·시험 일정은 Q-net 종목별 시험일정에서 확인해 주세요.</div></div></div>')
    chips = "".join(f'<a href="../{esc(r)}/">{esc(r)}</a>' for r in related)
    hub_slug = next((h[0] for h in HUBS if grade in h[3]), "")
    hub_label = next((h[1] for h in HUBS if grade in h[3]), "")
    if hub_slug and rows:
        chips = f'<a href="../{esc(hub_slug)}/"><b>{esc(hub_label)} 전체 시험일정</b></a>' + chips
    related_html = (f"<h2>같이 많이 보는 {esc(grade)} 자격증</h2><div class='chips'>{chips}</div>"
                    if chips else "")
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebPage", "name": title,
                     "description": desc, "url": url, "dateModified": updated},
                    ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
{HEAD_META}
<script type="application/ld+json">{ld}</script>
{ga_tag()}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<div class="crumb"><a href="../../">마감 캘린더</a> › 자격증 › {esc(grade)}</div>
<h1><span>{esc(name)}</span> 시험일정·합격률</h1>
<p class="lead">공단 공개 데이터로 매주 자동 갱신해요. 기준일 {updated}</p>

{next_box}
<div class="btns"><a href="https://www.q-net.or.kr" target="_blank" rel="noopener">Q-net 원서접수 바로가기</a><a class="sub" href="../../">전체 마감 캘린더 보기</a></div>

{sched_html}
{pass_rate_section(name, q)}
{info_section(name, info)}
{related_html}

<footer>
출처: 한국산업인력공단(공공데이터포털 국가자격 시험일정·연도별 회별 국가기술자격 합격률·국가기술자격 종목별 시험정보). 데이터는 이용허락범위 제한 없음으로 제공돼요.<br>
일정은 공단 사정에 따라 바뀔 수 있으니 접수 전에 반드시 <a href="https://www.q-net.or.kr" target="_blank" rel="noopener">Q-net</a>에서 다시 확인하세요.<br><a href="../../privacy/" style="color:inherit">개인정보처리방침</a>
</footer>
</div>
{dday_js(events)}
</body>
</html>
"""


INDEX_CSS = CSS + """
.grade h2 { margin-top:26px; } .grade .chips a small { color:var(--sub); margin-left:4px; }
"""


def build_index(names, rates, updated, manual=None, pro=None, hubs=None, rounds=None):
    manual = manual or {}
    rounds = rounds or {}
    pro = pro or []
    hubs = hubs or []
    by_grade = defaultdict(list)
    for n in names:
        by_grade[rates[n]["grade"]].append(n)
    order = ["대한상공회의소", "기사", "산업기사", "기능사", "기능장", "기술사", "1급", "2급", "단일등급"]
    secs = []
    for g in sorted(by_grade, key=lambda g: order.index(g) if g in order else 99):
        chips = "".join(f'<a href="{esc(n)}/">{esc(n)}</a>'
                        for n in sorted(by_grade[g], key=lambda n: -latest_applicants(rates[n])))
        secs.append(f'<section class="grade"><h2>{esc(g)}</h2><div class="chips">{chips}</div></section>')
    secs_api, secs = secs, []
    if hubs:
        chips = "".join(f'<a href="{esc(h["slug"])}/">{esc(h["name"])} 총정리</a>' for h in hubs)
        secs.append(f'<section class="grade"><h2>등급별 시험일정 한눈에 보기</h2><div class="chips">{chips}</div></section>')
    if rounds:
        chips = "".join(f'<a href="{esc(n)}/">{esc(m.get("short") or n)}</a>' for n, m in rounds.items())
        secs.append(f'<section class="grade"><h2>한국사, 한국어, 데이터 자격</h2><div class="chips">{chips}</div></section>')
    if manual:
        chips = "".join(f'<a href="{esc(n)}/">{esc(n)}</a>' for n in manual)
        secs.append(f'<section class="grade"><h2>대한상공회의소 (상시시험)</h2><div class="chips">{chips}</div></section>')
    if pro:
        chips = "".join(f'<a href="{esc(n)}/">{esc(n)}</a>' for n in pro)
        secs.append(f'<section class="grade"><h2>국가전문자격</h2><div class="chips">{chips}</div></section>')
    secs += secs_api
    title = "국가기술자격 시험일정·합격률 모음 | 자격증별 D-day"
    desc = "응시자가 많은 국가기술자격 자격증의 시험일정, 접수 D-day, 회차별 합격률을 자격증별로 정리했어요. 매주 자동 갱신."
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{SITE}/qual/">{HEAD_META}{ga_tag()}<style>{INDEX_CSS}</style></head>
<body><div class="wrap">
<div class="crumb"><a href="../">마감 캘린더</a> › 자격증</div>
<h1><span>자격증별</span> 시험일정·합격률</h1>
<p class="lead">작년 응시자가 많은 순서로 정리했어요. 공단 공개 데이터로 매주 자동 갱신해요. 기준일 {updated}</p>
{''.join(secs)}
<footer>출처: 한국산업인력공단(공공데이터포털), 대한상공회의소 자격평가사업단, 국사편찬위원회, KBS한국어진흥원, 한국데이터산업진흥원. 접수 전에 반드시 공식 홈페이지에서 일정을 다시 확인하세요.<br><a href="../privacy/" style="color:inherit">개인정보처리방침</a></footer>
</div></body></html>
"""


def build_sitemap(names, updated):
    urls = [f"{SITE}/", f"{SITE}/qual/", f"{SITE}/privacy/"] + [f"{SITE}/qual/{urllib.parse.quote(n)}/" for n in names]
    body = "".join(f"<url><loc>{esc(u)}</loc><lastmod>{updated}</lastmod></url>" for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default="qual")
    a = ap.parse_args()

    info = load_json(os.path.join(DATA, "qual_info.json"), {})
    rates = load_pass_rates()
    schedules = load_schedules()
    today = datetime.now(KST).strftime("%Y-%m-%d")
    ranked = sorted(rates, key=lambda n: latest_applicants(rates[n]), reverse=True)

    if a.only:
        chosen = [a.only]
    else:
        # 한 번 만든 페이지는 순위에서 밀려도 계속 유지 (검색에 잡힌 주소가 사라지지 않게)
        list_path = os.path.join(DATA, "qual_pages.json")
        kept = [n for n in load_json(list_path, []) if n in rates]
        chosen = kept + [n for n in ranked[: a.top] if n not in kept]
        with open(list_path, "w", encoding="utf-8") as f:
            json.dump(chosen, f, ensure_ascii=False, indent=1)
    chosen_set = set(chosen)

    for name in chosen:
        q = rates.get(name)
        if not q:
            print(f"건너뜀 (합격률 데이터 없음): {name}")
            continue
        related = [n for n in ranked if n != name and n in chosen_set
                   and rates[n]["grade"] == q["grade"]][:8]
        page = build_page(name, q, info.get(name), schedules, related, today, today)
        d = os.path.join(a.out, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
            f.write(page)
    manual = {k: v for k, v in load_json(os.path.join(DATA, "manual_quals.json"), {}).items()
              if not k.startswith("_")}
    if not a.only:
        for name, m in manual.items():
            d = os.path.join(a.out, name)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
                f.write(build_manual_page(name, m, today))
    rounds = {k: v for k, v in load_json(os.path.join(DATA, "round_quals.json"), {}).items()
              if not k.startswith("_")}
    pro_meta = {k: v for k, v in load_json(os.path.join(DATA, "pro_quals.json"), {}).items()
                if not k.startswith("_") and isinstance(v, dict)}
    pro_rows = load_pro_schedules()
    pro = [n for n in pro_meta if pro_rows.get(n)]
    if not a.only:
        for name in pro:
            related = [n for n in pro if n != name][:8]
            d = os.path.join(a.out, name)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
                f.write(build_pro_page(name, pro_meta[name], pro_rows[name], related, today, today))
    if not a.only:
        existing = set(chosen) | set(manual) | set(pro) | set(rounds)
        for name, m in rounds.items():
            d = os.path.join(a.out, name)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
                f.write(build_round_page(name, m, existing, today))
    hubs = []
    if not a.only:
        for slug, label, grade, grades, kws in HUBS:
            rows = schedules.get(grade, [])
            if not rows:
                continue
            members = [n for n in ranked if n in chosen_set and rates[n]["grade"] in grades]
            d = os.path.join(a.out, slug)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
                f.write(build_hub_page(slug, label, grade, grades, rows, members, today, today))
            hubs.append({"slug": slug, "name": f"{label} 시험일정", "keywords": kws,
                         "url": f"{SITE}/qual/{urllib.parse.quote(slug)}/"})
        with open(os.path.join(a.out, "hubs.json"), "w", encoding="utf-8") as f:
            json.dump(hubs, f, ensure_ascii=False, indent=1)
    print(f"페이지 {len(chosen)}개 + 직접 관리 {len(manual)}개 + 회차형 {len(rounds)}개 + 국가전문자격 {len(pro)}개 + 등급별 모음 {len(hubs)}개 생성")

    if not a.only:
        names = [n for n in chosen if n in rates]
        with open(os.path.join(a.out, "index.html"), "w", encoding="utf-8") as f:
            f.write(build_index(names, rates, today, manual, pro, hubs, rounds))
        with open("sitemap.xml", "w", encoding="utf-8") as f:
            f.write(build_sitemap([h["slug"] for h in hubs] + list(rounds) + list(manual) + pro + names, today))
        # 블로그 자동화가 읽어 가는 링크 목록 (종목명 → 페이지 주소)
        links = [{"name": n, "grade": m.get("grade", ""), "aliases": m.get("aliases", []),
                  "loose_aliases": m.get("loose_aliases", []),
                  "url": f"{SITE}/qual/{urllib.parse.quote(n)}/"} for n, m in list(manual.items()) + list(rounds.items())]
        links += [{"name": n, "grade": "국가전문자격", "aliases": pro_meta[n].get("aliases", []),
                   "url": f"{SITE}/qual/{urllib.parse.quote(n)}/"} for n in pro]
        links += [{"name": n, "grade": rates[n]["grade"],
                   "url": f"{SITE}/qual/{urllib.parse.quote(n)}/"} for n in names]
        with open(os.path.join(a.out, "links.json"), "w", encoding="utf-8") as f:
            json.dump({"updated": today, "items": links}, f, ensure_ascii=False, indent=1)
        print("목록 페이지·sitemap.xml·links.json 생성")


if __name__ == "__main__":
    main()
