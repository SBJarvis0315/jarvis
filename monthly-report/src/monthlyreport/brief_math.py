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


def _brands(data: dict[str, str]) -> dict[str, dict[str, Any]]:
    """병원별 비교표(brandTable) → 이름별 값. 세지 못한 칸은 None 입니다."""
    names = ("kind", "said_before", "said", "rate", "cited_before", "cited", "channels", "covered_before", "covered", "questions")
    out = {}
    for row in tables.parse("brandTable", data.get("brandTable", "")):
        out[row[0]] = {"kind": row[1], **{name: tables.number(cell) for name, cell in zip(names[1:], row[2:], strict=False)}}
    return out


def _gap(counts: dict[str, dict[str, Any]], other: str, own: str, column: str, answers: int | None) -> float | None:
    """언급 건수 차이를 전체 답변 수로 나눈 뒤 반올림한 격차(%p). 건수를 모르면 None."""
    theirs, mine = (counts.get(other) or {}).get(column), (counts.get(own) or {}).get(column)
    if theirs is None or mine is None or not answers:
        return None
    return _pct(int(theirs - mine), answers)


def _groups(data: dict[str, str], answers: tuple[int | None, int | None] = (None, None)) -> list[dict[str, Any]]:
    """비교 그룹(없으면 전체 한 묶음)마다 우리 순위와 바로 위·1위와의 언급률 격차.

    격차는 언급 건수 차이를 전체 답변 수로 나눈 뒤 반올림합니다(반올림한 언급률끼리 빼면 0.1%p 어긋날 수 있습니다).
    건수를 모를 때만 화면에 적힌 언급률의 차이를 씁니다."""
    rows = [(row[0], tables.number(row[1]), tables.number(row[2])) for row in tables.parse("competitors", data.get("competitors", ""))]
    if not rows:
        return []
    own = rows[0][0]
    counts = _brands(data)
    named = [(row[0], row[1].split("|")) for row in tables.parse("competitorGroups", data.get("competitorGroups", ""))]
    out = []
    for name, members in named or [("", [row[0] for row in rows])]:
        entry: dict[str, Any] = {"name": name, "size": len(members)}
        for label, column, said, whole in (("previous", 1, "said_before", answers[0]), ("current", 2, "said", answers[1])):
            listed = sorted(((row[column], row[0]) for row in rows if row[0] in members and row[column] is not None),
                            key=lambda item: (-item[0], item[1] != own))
            position = next((i for i, item in enumerate(listed) if item[1] == own), None)
            if position is None:
                continue
            mine = listed[position][0]

            def other(at: int, mine: float = mine, listed: list = listed, said: str = said, whole: int | None = whole) -> dict[str, Any]:
                exact = _gap(counts, listed[at][1], own, said, whole)
                return {"name": listed[at][1], "rate": listed[at][0],
                        "gap": round(listed[at][0] - mine, 1) if exact is None else exact}

            entry[label] = {"rank": position + 1, "rate": mine,
                            "above": None if position == 0 else other(position - 1),
                            "top": None if position == 0 else other(0)}
        # 그룹 안에서 홈페이지가 출처로 쓰인 답변 수의 순위(셀 수 있는 곳만)
        cited = sorted(((item["cited"], name) for name, item in counts.items() if name in members and item.get("cited") is not None),
                       key=lambda item: (-item[0], item[1] != own))
        if any(name == own for _, name in cited) and len(cited) == len(members):
            entry["cited"] = [{"name": name, "answers": int(count), "before": counts[name].get("cited_before")} for count, name in cited]
        entry["table"] = [(name, counts[name]) for name in sorted((m for m in members if m in counts), key=lambda m: -(counts[m].get("said") or 0))]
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
    out["groups"] = _groups(data, (before["total"]["answers"] if before else None, now["total"]["answers"]))
    # 등록 브랜드 전체에서 질문 커버리지(이름이 불리거나 홈페이지가 인용된 질문 수)의 순위
    covered = sorted(((item["covered"], name) for name, item in _brands(data).items() if item.get("covered") is not None), reverse=True)
    brands = _brands(data)
    if covered and len(covered) == len(brands):
        out["coverage_rank"] = [{"name": name, "covered": int(count), "questions": int(brands[name]["questions"] or 0),
                                 "kind": brands[name]["kind"]} for count, name in covered]
    out["single"] = listing([(i, q) for i, q in asked.items() if len(q["exposed"]) == 1])
    out["upcoming"] = [row for row in tables.parse("upcoming", data.get("upcoming", "")) if len(row) > 1]
    return out


def _move(before: Any, after: Any, unit: str = "") -> str:
    return f"{after}{unit}" if before is None else f"{before}{unit} → {after}{unit}"


def _first_page(rank: str) -> int | None:
    """"3위" 처럼 구글 순위만 적힌 칸 → 순위. 첫 페이지는 10위까지로 봅니다. 네이버(통합검색·블로그탭) 표기는 세지 않습니다."""
    found = re.fullmatch(r"\s*(\d+)\s*위\s*", rank or "")
    return int(found[1]) if found else None


def sheet(found: dict[str, Any], data: dict[str, str], targets: list[list[str]] | None = None,
          fixed: list[str] | None = None) -> str:
    """문안을 쓰는 쪽이 읽는 사실표(글). 고객용 리포트에는 들어가지 않습니다.

    targets: 지난달 리포트에서 정한 이번 달 목표([지표, 목표]). fixed: 설정에 적어 둔 이 달의 고정 사실(자료로 다시 셀 수 없는 값)."""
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
    ranks = (tables.parse("sourceRank", data.get("sourceRank", "")) or [[]])[0]
    stats = found["overview"]
    if len(ranks) == 4 and ranks[1]:
        lines.append(f"- GEO 출처 순위: {_move(ranks[0] or None, ranks[1], '위')} "
                     f"(전체 출처 도메인 {_move(ranks[2] or None, ranks[3], '개')} 중)")
    elif (stats.get("current") or {}).get("geoRank"):
        now, old = stats["current"], stats.get("previous") or {}
        lines.append(f"- GEO 출처 순위: {_move(old.get('geoRank'), now['geoRank'], '위')} "
                     f"(전체 출처 도메인 {_move(old.get('uniqueSourceDomains'), now.get('uniqueSourceDomains'), '개')} 중)")
    ranked = found.get("coverage_rank") or []
    own = next((row[0] for row in tables.parse("competitors", data.get("competitors", ""))), "")
    place = next((i for i, item in enumerate(ranked) if item["name"] == own), None)
    if place is not None:
        other = ranked[1] if place == 0 and len(ranked) > 1 else ranked[0]
        lines.append(f"- 질문 커버리지 순위: 등록 브랜드 {len(ranked)}곳 중 {place + 1}위 "
                     f"({'2위' if place == 0 else '1위'} {other['name']} {_pct(other['covered'], other['questions'])}%, "
                     f"{other['questions']}개 중 {other['covered']}개)")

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
        lines.append(f"- 우리 순위(언급 답변 수 기준): {_move(old['rank'] if old else None, now['rank'], '위')}, 언급률 {_move(old['rate'] if old else None, now['rate'], '%')}")
        for label, key in (("바로 위", "above"), ("1위", "top")):
            if now[key] and not (key == "top" and now["above"] and now["above"]["name"] == now["top"]["name"]):
                was = f"{old[key]['gap']}%p → " if old and old.get(key) and old[key]["name"] == now[key]["name"] else ""
                lines.append(f"- {label} {now[key]['name']} {now[key]['rate']}%, 언급률 격차 {was}{now[key]['gap']}%p "
                             "(언급 건수 차이를 전체 답변 수로 나눈 값)")
        cited = group.get("cited") or []
        spot = next((i for i, item in enumerate(cited) if item["name"] == own), None)
        if spot is not None:
            mine, rival = cited[spot], cited[1] if spot == 0 and len(cited) > 1 else cited[0]
            ratio = f", 우리가 약 {mine['answers'] / rival['answers']:.1f}배" if spot == 0 and rival["answers"] else ""
            lines.append(f"- 홈페이지 인용 답변 수: {len(cited)}곳 중 {spot + 1}위({mine['answers']}건). "
                         f"{'2위' if spot == 0 else '1위'} {rival['name']} {rival['answers']}건{ratio}")
        if group.get("table"):
            lines.append("- 병원별(전월 → 당월): 언급 답변 / 당월 언급률 / 홈페이지 인용 답변 / 당월 언급 채널 수")

            def cell(before: Any, after: Any, unit: str) -> str:
                return "?" if after is None else _move(None if before is None else int(before), int(after), unit)

            for name, item in group["table"]:
                lines.append(f"  - {name}({item['kind']}): {cell(item['said_before'], item['said'], '건')} / "
                             f"{'?' if item['rate'] is None else item['rate']}% / {cell(item['cited_before'], item['cited'], '건')} / "
                             f"{'?' if item['channels'] is None else int(item['channels'])}개")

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

    if found.get("single"):
        lines += ["", f"## 당월 한 채널에서만 노출된 질문 {len(found['single'])}개"]
        lines += [f"- [{item['category']}] {item['question']}" for item in found["single"]]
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
            google = [place for place in (_first_page(post["rank"]) for post in posts) if place is not None]
            if google:
                lines.append(f"  - 구글 첫 페이지(10위 이내): {len(posts)}건 중 {sum(place <= 10 for place in google)}건 "
                             f"(1위 {sum(place == 1 for place in google)}건). 순위 확인일은 플래너에 기록이 없어 여기에 없습니다.")
            lines += [f"  - 전체 제목: {post['title']}" for post in posts if kind == "롱폼"]
    if found.get("upcoming"):
        lines += ["", "## 다음 달 발행 예정 글 (질문과의 연결은 제목으로 직접 확인합니다)"]
        lines += [f"- [{kind}] {title}" for kind, title in found["upcoming"]]
        lines += ["- 위 글을 ‘전월·당월 모두 노출되지 않은 질문’, ‘노출이 끊긴 질문’, ‘한 채널에서만 노출된 질문’ 목록과 하나씩 맞춰 봅니다.",
                  "- 이번 달에 이미 발행한 글이 다루는 질문은 ‘다음 달 글이 대응한다’고 쓰지 않습니다(발행했지만 아직 인용되지 않은 것으로 씁니다)."]
    for name, title in (("search", "구글 검색(Search Console)"), ("ga", "홈페이지 유입(GA4)")):
        rows = tables.parse(name, data.get(name, ""))
        if rows:
            lines += ["", f"## {title}: 전월 → 당월 (증감)"]
            lines += [f"- {row[0]}: {row[1]} → {row[2]} ({row[3]})" for row in rows if len(row) > 3]
    if targets:
        lines += ["", "## 지난달 리포트에서 정한 이번 달 목표 (목표 표의 둘째 칸에 그대로 옮깁니다)"]
        lines += [f"- {row[0]}: {row[1]}" for row in targets if len(row) > 1 and row[0]]
    if fixed:
        lines += ["", "## 이 달의 고정 사실 (자료로 다시 셀 수 없어 설정에 적어 둔 값)"]
        lines += [f"- {line}" for line in fixed]
    return "\n".join(lines) + "\n"


# ── 목표 ──────────────────────────────────────────────────────────────────
_TARGET = re.compile(r"^\s*(\d+위와(?:\s*격차)?\s*)?(\d[\d,]*(?:\.\d+)?)\s*(%p|%|위|건|개)?\s*(이상|이내|이하|유지)\s*(?:\([^)]*\))?\s*$")
#: 지난달에 목표를 세우지 않은 지표(이번 달부터 목표를 세움)
NO_TARGET = "목표 없음"
_FIRST = re.compile(r"\d[\d,]*(?:\.\d+)?")


#: ‘이상’ 목표에서 목표치의 이 비율 이상이면 ‘근접’으로 적습니다.
NEAR = 0.95


def judge(target: str, actual: str) -> str:
    """"3.0% 이상", "7위 이내" 같은 한 가지 조건의 목표만 판정합니다. 조건이 둘 이상이거나 읽을 수 없으면 비웁니다."""
    found = _TARGET.match(target or "")
    if not found:
        return ""
    # "1위와 3.0%p 이내" 처럼 견줄 대상이 적힌 목표는 실적에서도 같은 대상 뒤의 값을 읽습니다.
    lead = re.match(r"\d+위", found[1] or "")
    value = (re.search(lead[0] + r"[^\d]*?(\d[\d,]*(?:\.\d+)?)\s*%p", actual or "") if lead else _FIRST.search(actual or ""))
    if not value:
        return ""
    goal, got = float(found[2].replace(",", "")), float(value[value.lastindex or 0].replace(",", ""))
    if found[4] != "이상":  # 순위·격차처럼 작을수록 좋은 목표는 달성과 미달만 씁니다.
        return "달성" if got <= goal else "미달"
    return "달성" if got >= goal else "근접" if got >= goal * NEAR else "미달"


def goal_rows(rows: list[list[Any]]) -> list[list[str]]:
    """[지표, 이번 달 목표, 이번 달 실적, 결과, 다음 달 목표]. 결과가 비어 있으면 판정할 수 있는 것만 채웁니다."""
    out = []
    for row in rows:
        cells = [tables.clean_cell(cell) for cell in [*row, "", "", "", "", ""][:5]]
        if not cells[0]:
            continue
        if not cells[3] and cells[1] == NO_TARGET and cells[2]:
            cells[3] = "신규"
        elif not cells[3] and cells[1] and cells[2]:
            cells[3] = judge(cells[1], cells[2])
        out.append(cells)
    return out
