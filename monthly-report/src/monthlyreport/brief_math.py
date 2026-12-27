"""성과·운영계획 양식의 사실표.

Soha AI 답변 내보내기(CSV) 두 회차(전월 기준일·당월 기준일)를 답변 단위로 읽어, 글로 풀어 쓸 사실만 계산합니다.
문안은 이 사실표에 있는 숫자만 씁니다. 여기서 계산하지 못한 값은 사실표에 없고, 문안에도 쓰지 않습니다.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import tables

TRUE = ("true", "1", "y", "yes")
#: 병원·업체를 골라 달라는 질문의 유형 이름(Soha 카테고리)
RECOMMEND = "추천"


def load(path: Path, excluded: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """내보내기 한 회차 → 답변 목록. excluded 는 다른 곳과 섞인 답변으로 확인돼 언급에서 빼는 것(날짜·채널·질문)."""
    skip = {(str(item.get("date")), str(item.get("channel")), str(item.get("question"))) for item in excluded or []}
    out = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            day, channel, question = row.get("분석 날짜", ""), row.get("분석 모델", ""), row.get("프롬프트 내용", "")
            mentioned = row.get("언급 여부", "").strip().lower() in TRUE and (day, channel, question) not in skip
            rank = row.get("언급 순위", "").strip()
            urls = [part.strip() for part in (row.get("인용 출처") or "").split(" | ") if part.strip()]
            out.append({
                "id": row.get("프롬프트 ID", ""), "question": question, "category": row.get("카테고리", "") or "기타",
                "channel": channel, "mentioned": mentioned,
                "cited": row.get("인용 여부", "").strip().lower() in TRUE,
                "rank": int(rank) if mentioned and rank.isdigit() else None,
                "sources": int(row["출처 수"]) if (row.get("출처 수") or "").strip().isdigit() else len(urls),
                "urls": urls,
            })
    if not out:
        raise ValueError(f"{path.name}: 답변이 한 줄도 없습니다.")
    return out


def _pct(part: int, whole: int) -> float | None:
    return round(part / whole * 100 + 1e-9, 1) if whole else None


def _key(url: str) -> str:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    return (host[4:] if host.startswith("www.") else host) + parts.path.rstrip("/").lower()


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """한 회차의 전체·채널별·질문별 집계."""
    channels: dict[str, dict[str, int]] = {}
    questions: dict[str, dict[str, Any]] = {}
    for row in rows:
        channel = channels.setdefault(row["channel"], dict.fromkeys(
            ("answers", "exposed", "mentioned", "cited", "both", "first", "sourced"), 0))
        channel["answers"] += 1
        channel["exposed"] += row["mentioned"] or row["cited"]
        channel["mentioned"] += row["mentioned"]
        channel["cited"] += row["cited"]
        channel["both"] += row["mentioned"] and row["cited"]
        channel["first"] += row["rank"] == 1
        channel["sourced"] += row["sources"] > 0
        question = questions.setdefault(row["id"], {"question": row["question"], "category": row["category"],
                                                    "exposed": [], "mentioned": {}, "cited": []})
        if row["mentioned"] or row["cited"]:
            question["exposed"].append(row["channel"])
        if row["mentioned"]:
            question["mentioned"][row["channel"]] = row["rank"]
        if row["cited"]:
            question["cited"].append(row["channel"])
    total = {name: sum(channel[name] for channel in channels.values())
             for name in ("answers", "mentioned", "cited", "both", "first", "sourced")}
    total["questions"] = len(questions)
    total["covered"] = sum(bool(item["exposed"]) for item in questions.values())
    total["mention_questions"] = sum(bool(item["mentioned"]) for item in questions.values())
    total["single"] = sum(len(item["exposed"]) == 1 for item in questions.values())
    return {"total": total, "channels": channels, "questions": questions}


def _groups(data: dict[str, str]) -> list[dict[str, Any]]:
    """비교 그룹(없으면 전체 한 묶음)마다 우리 순위와 바로 위·1위와의 언급률 격차. 화면에 적힌 언급률로 계산합니다."""
    rows = [(row[0], tables.number(row[1]), tables.number(row[2])) for row in tables.parse("competitors", data.get("competitors", ""))]
    if not rows:
        return []
    own = rows[0][0]
    named = [(row[0], row[1].split("|")) for row in tables.parse("competitorGroups", data.get("competitorGroups", ""))]
    out = []
    for name, members in named or [("", [row[0] for row in rows])]:
        entry: dict[str, Any] = {"name": name, "size": len(members)}
        for label, column in (("previous", 1), ("current", 2)):
            listed = sorted(((row[column], row[0]) for row in rows if row[0] in members and row[column] is not None),
                            key=lambda item: (-item[0], item[1] != own))
            position = next((i for i, item in enumerate(listed) if item[1] == own), None)
            if position is None:
                continue
            mine = listed[position][0]
            entry[label] = {
                "rank": position + 1, "rate": mine,
                "above": None if position == 0 else {"name": listed[position - 1][1], "rate": listed[position - 1][0],
                                                     "gap": round(listed[position - 1][0] - mine, 1)},
                "top": None if position == 0 else {"name": listed[0][1], "rate": listed[0][0],
                                                   "gap": round(listed[0][0] - mine, 1)},
            }
        out.append(entry)
    return out


def facts(previous: list[dict[str, Any]] | None, current: list[dict[str, Any]], data: dict[str, str],
          overview: dict[str, Any] | None = None) -> dict[str, Any]:
    """두 회차와 이미 계산해 둔 리포트 표(data)에서 문안의 근거를 뽑습니다. previous 가 없으면 변화 항목은 비웁니다."""
    now, before = summarize(current), summarize(previous) if previous else None
    out: dict[str, Any] = {"current": now["total"], "previous": before["total"] if before else None,
                           "channels": [], "overview": overview or {}}
    for name, channel in now["channels"].items():
        old = before["channels"].get(name) if before else None
        out["channels"].append({"name": name, "current": channel, "previous": old})

    def listing(items: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
        return [{"question": item["question"], "category": item["category"]} for _, item in items]

    asked = now["questions"]
    if before:
        old = before["questions"]
        out["newly"] = listing([(i, q) for i, q in asked.items() if q["exposed"] and i in old and not old[i]["exposed"]])
        out["lost"] = [{"question": old[i]["question"], "category": old[i]["category"], "channels": len(old[i]["exposed"])}
                       for i, q in asked.items() if not q["exposed"] and i in old and old[i]["exposed"]]
        out["still_unexposed"] = listing([(i, q) for i, q in asked.items() if not q["exposed"] and i in old and not old[i]["exposed"]])
    out["unexposed"] = Counter(q["category"] for q in asked.values() if not q["exposed"])

    # 이름이 불린 질문: 추천 질문과 그 밖(증상·치료·비교 등)을 나눠 봅니다.
    def mention_split(source: dict[str, Any]) -> dict[str, int]:
        named = [q for q in source["questions"].values() if q["mentioned"]]
        return {"all": len(named), "recommend": sum(q["category"] == RECOMMEND for q in named),
                "other": sum(q["category"] != RECOMMEND for q in named)}

    out["mention_questions"] = {"current": mention_split(now), "previous": mention_split(before) if before else None}
    out["mention_other"] = [
        {"question": q["question"], "category": q["category"],
         "channels": [f"{channel} {rank}순위" if rank else channel for channel, rank in q["mentioned"].items()],
         "new": bool(before) and i in before["questions"] and not before["questions"][i]["mentioned"],
         "cited_before": bool(before) and i in before["questions"] and bool(before["questions"][i]["cited"])}
        for i, q in asked.items() if q["mentioned"] and q["category"] != RECOMMEND]

    # 채널마다 이름이 새로 불린 질문과 빠진 질문
    moves = []
    for name in now["channels"]:
        gained = [{"question": q["question"], "category": q["category"], "rank": q["mentioned"][name]}
                  for i, q in asked.items() if name in q["mentioned"]
                  and before and i in before["questions"] and name not in before["questions"][i]["mentioned"]]
        dropped = [{"question": before["questions"][i]["question"], "category": before["questions"][i]["category"],
                    "rank": before["questions"][i]["mentioned"][name], "still_cited": name in q["cited"]}
                   for i, q in asked.items() if before and i in before["questions"]
                   and name in before["questions"][i]["mentioned"] and name not in q["mentioned"]]
        if gained or dropped:
            moves.append({"channel": name, "gained": gained, "dropped": dropped})
    out["mention_moves"] = moves

    # 이번 달 발행 글이 답변의 출처로 쓰인 횟수
    cited_urls = Counter(_key(url) for row in current if row["cited"] or row["urls"] for url in set(row["urls"]))
    posts = []
    for row in tables.parse("published", data.get("published", "")):
        row = row + [""] * (5 - len(row))
        if not row[2]:
            continue
        posts.append({"kind": row[0], "title": row[1], "answers": cited_urls.get(_key(row[2]), 0), "rank": row[3]})
    out["posts"] = posts
    out["groups"] = _groups(data)
    return out


def _move(before: Any, after: Any, unit: str = "") -> str:
    return f"{after}{unit}" if before is None else f"{before}{unit} → {after}{unit}"


def sheet(found: dict[str, Any], data: dict[str, str]) -> str:
    """문안을 쓰는 쪽이 읽는 사실표(글). 고객용 리포트에는 들어가지 않습니다."""
    cur, prev = found["current"], found["previous"]
    year, month = tables.split_period(data["period"])
    lines = [f"# {data.get('client', '')} {year}년 {month}월 사실표", "", "## 전체(Soha AI 당월 기준 분석, 괄호 앞은 전월 기준 분석)"]

    def both(name: str, label: str, whole: str = "answers") -> None:
        now = f"{cur[name]}건({_pct(cur[name], cur[whole])}%, {cur[whole]}건 중)"
        was = f"{prev[name]}건({_pct(prev[name], prev[whole])}%) → " if prev else ""
        lines.append(f"- {label}: {was}{now}")

    both("mentioned", "이름이 불린 답변(브랜드 언급)")
    both("cited", "우리 사이트가 출처로 쓰인 답변(자사 인용)")
    was = f"{prev['covered']}개({_pct(prev['covered'], prev['questions'])}%) → " if prev else ""
    lines.append(f"- 질문 커버리지: {was}{cur['covered']}개({_pct(cur['covered'], cur['questions'])}%, {cur['questions']}개 질문 중)")
    was = f"{prev['both']}건({_pct(prev['both'], prev['cited'])}%) → " if prev and prev["cited"] else ""
    lines.append(f"- 자사 인용 답변 중 이름도 함께 불린 답변: {was}{cur['both']}건({_pct(cur['both'], cur['cited'])}%, 인용 {cur['cited']}건 중)")
    if cur["mentioned"]:
        was = f"{prev['first']}건({_pct(prev['first'], prev['mentioned'])}%, 언급 {prev['mentioned']}건 중) → " if prev and prev["mentioned"] else ""
        lines.append(f"- 언급 중 첫 번째로 불린 답변(1순위 언급): {was}{cur['first']}건({_pct(cur['first'], cur['mentioned'])}%, 언급 {cur['mentioned']}건 중)")
    lines.append(f"- 한 채널에서만 노출되는 질문: {_move(prev['single'] if prev else None, cur['single'], '개')}")
    names = found["mention_questions"]
    lines.append("- 이름이 불린 질문 수: " + _move(names["previous"]["all"] if names["previous"] else None, names["current"]["all"], "개")
                 + f" (추천 질문 {_move(names['previous']['recommend'] if names['previous'] else None, names['current']['recommend'], '개')},"
                 f" 추천 밖 질문 {_move(names['previous']['other'] if names['previous'] else None, names['current']['other'], '개')})")
    stats = found["overview"]
    if (stats.get("current") or {}).get("geoRank"):
        now, old = stats["current"], stats.get("previous") or {}
        lines.append(f"- 출처 순위(GEO 순위): {_move(old.get('geoRank'), now['geoRank'], '위')} "
                     f"(전체 출처 도메인 {_move(old.get('uniqueSourceDomains'), now.get('uniqueSourceDomains'), '개')} 중)")

    lines += ["", "## 채널별 (노출률 = 이름이 불리거나 자사 글이 인용된 답변 비율)"]
    for channel in sorted(found["channels"], key=lambda item: -item["current"]["exposed"]):
        now, old = channel["current"], channel["previous"]
        parts = [f"노출률 {_move(_pct(old['exposed'], old['answers']) if old else None, _pct(now['exposed'], now['answers']), '%')}",
                 f"언급 {_move(old['mentioned'] if old else None, now['mentioned'], '건')}",
                 f"1순위 언급 {_move(old['first'] if old else None, now['first'], '건')}",
                 f"자사 인용 {_move(old['cited'] if old else None, now['cited'], '건')}",
                 f"인용과 언급이 함께 {_move(old['both'] if old else None, now['both'], '건')}",
                 f"출처를 제시한 답변 {_move(old['sourced'] if old else None, now['sourced'], '건')}"]
        if now["sourced"]:
            was = f"{_pct(old['cited'], old['sourced'])}% → " if old and old["sourced"] else ""
            parts.append(f"출처를 제시한 답변 중 자사 인용 {was}{_pct(now['cited'], now['sourced'])}%")
        lines.append(f"- {channel['name']}: " + ", ".join(parts))

    for group in found["groups"]:
        now, old = group.get("current"), group.get("previous")
        if not now:
            continue
        lines += ["", f"## 경쟁 비교 · {group['name'] or '전체'} ({group['size']}곳)"]
        lines.append(f"- 우리 순위: {_move(old['rank'] if old else None, now['rank'], '위')}, 언급률 {_move(old['rate'] if old else None, now['rate'], '%')}")
        for label, key in (("바로 위", "above"), ("1위", "top")):
            if now[key] and not (key == "top" and now["above"] and now["above"]["name"] == now["top"]["name"]):
                was = f"{old[key]['gap']}%p → " if old and old.get(key) and old[key]["name"] == now[key]["name"] else ""
                lines.append(f"- {label} {now[key]['name']} {now[key]['rate']}%, 격차 {was}{now[key]['gap']}%p")

    if prev:
        lines += ["", f"## 새로 노출된 질문 {len(found['newly'])}개"]
        lines += [f"- [{item['category']}] {item['question']}" for item in found["newly"]]
        lines += ["", f"## 노출이 끊긴 질문 {len(found['lost'])}개 (괄호는 전월에 노출되던 채널 수)"]
        lines += [f"- [{item['category']}] {item['question']} ({item['channels']}개 채널)" for item in found["lost"]]
        lines += ["", f"## 전월·당월 모두 노출되지 않은 질문 {len(found['still_unexposed'])}개"]
        lines += [f"- [{item['category']}] {item['question']}" for item in found["still_unexposed"]]
    if found["unexposed"]:
        lines += ["", "## 당월 미노출 질문의 유형별 개수",
                  "- " + ", ".join(f"{name} {count}개" for name, count in found["unexposed"].most_common())]

    lines += ["", f"## 추천 질문 밖에서 이름이 불린 질문 {len(found['mention_other'])}개"]
    for item in found["mention_other"]:
        tags = [tag for tag, on in (("이번 달 새로 언급", item["new"]), ("전월에는 인용만", item["new"] and item["cited_before"])) if on]
        lines.append(f"- [{item['category']}] {item['question']}: {', '.join(item['channels'])}" + (f" ({', '.join(tags)})" if tags else ""))
    for move in found["mention_moves"]:
        lines += ["", f"## {move['channel']}: 이름이 새로 불린 질문 {len(move['gained'])}개, 빠진 질문 {len(move['dropped'])}개"]
        lines += [f"- 새로 [{item['category']}] {item['question']}" + (f" ({item['rank']}순위)" if item["rank"] else "") for item in move["gained"]]
        lines += [f"- 빠짐 [{item['category']}] {item['question']}" + (f" (전월 {item['rank']}순위)" if item["rank"] else "")
                  + (", 자사 인용은 유지" if item["still_cited"] else "") for item in move["dropped"]]

    if found["posts"]:
        lines += ["", "## 이번 달 발행 글"]
        for kind in tables.CONTENT_TYPES:
            posts = [post for post in found["posts"] if post["kind"] == kind]
            if not posts:
                continue
            used = [post for post in posts if post["answers"]]
            lines.append(f"- {kind} {len(posts)}건 중 {len(used)}건이 당월 분석에서 답변의 출처로 인용됨")
            for post in sorted(used, key=lambda item: -item["answers"])[:5]:
                lines.append(f"  - {post['title']}: {post['answers']}건")
            ranks = Counter(post["rank"] for post in posts if post["rank"])
            if ranks:
                lines.append("  - 검색 순위 기록: " + ", ".join(f"{rank} {count}건" for rank, count in sorted(ranks.items())))
    for name, title in (("search", "구글 검색(Search Console)"), ("ga", "홈페이지 유입(GA4)")):
        rows = tables.parse(name, data.get(name, ""))
        if rows:
            lines += ["", f"## {title}: 전월 → 당월 (증감)"]
            lines += [f"- {row[0]}: {row[1]} → {row[2]} ({row[3]})" for row in rows if len(row) > 3]
    return "\n".join(lines) + "\n"


# ── 목표 ──────────────────────────────────────────────────────────────────
_TARGET = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*(%p|%|위|건|개)?\s*(이상|이내|이하|유지)\s*(?:\([^)]*\))?\s*$")
_FIRST = re.compile(r"\d[\d,]*(?:\.\d+)?")


#: ‘이상’ 목표에서 목표치의 이 비율 이상이면 ‘근접’으로 적습니다.
NEAR = 0.95


def judge(target: str, actual: str) -> str:
    """"3.0% 이상", "7위 이내" 같은 한 가지 조건의 목표만 판정합니다. 조건이 둘 이상이거나 읽을 수 없으면 비웁니다."""
    found, value = _TARGET.match(target or ""), _FIRST.search(actual or "")
    if not found or not value:
        return ""
    goal, got = float(found[1].replace(",", "")), float(value[0].replace(",", ""))
    if found[3] != "이상":  # 순위·격차처럼 작을수록 좋은 목표
        return "달성" if got <= goal else "미달"
    return "달성" if got >= goal else "근접" if got >= goal * NEAR else "미달"


def goal_rows(rows: list[list[Any]]) -> list[list[str]]:
    """[지표, 이번 달 목표, 이번 달 실적, 결과, 다음 달 목표]. 결과가 비어 있으면 판정할 수 있는 것만 채웁니다."""
    out = []
    for row in rows:
        cells = [tables.clean_cell(cell) for cell in [*row, "", "", "", "", ""][:5]]
        if not cells[0]:
            continue
        if not cells[3] and cells[1] and cells[2]:
            cells[3] = judge(cells[1], cells[2])
        out.append(cells)
    return out
