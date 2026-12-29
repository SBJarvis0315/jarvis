"""python -m monthlyreport <명령>

    clients                              위키의 프로젝트 목록(고객사 이름)
    notion  <고객사> <YYYY-MM>           플래너에서 발행·예정 글과 순위 캡처를 읽어 소스 파일로 저장
    soha    <고객사> <YYYY-MM> <원본.json>   정규화한 Soha 두 분석을 계산해 소스 파일로 저장
    google  <고객사> <YYYY-MM> <원본.json>   Search Console·GA4 실측값을 표로 바꿔 소스 파일로 저장
    web     <고객사> <YYYY-MM> <증빙.json>   AI 서비스에서 직접 확인한 답변 캡처(최대 3장)를 소스 파일로 저장
    prose   <고객사> <YYYY-MM> <문안.json>   요약·계획 문안(AI 초안)을 소스 파일로 저장
    brief-facts <고객사> <YYYY-MM>       성과·운영계획 양식: 답변 단위 사실표를 만들어 보여 줌(문안의 근거)
    brief   <고객사> <YYYY-MM> <본문.json>   성과·운영계획 양식: 본문·목표 표를 소스 파일로 저장(이 소스가 있으면 그 양식으로 만듦)
    build   <고객사> <YYYY-MM>           소스 파일을 합쳐 작업 파일과 편집본 HTML 을 만듦
    check   <작업.json|편집본.html>       검사만 (PASS 0 / FAIL 1 / REVIEW 2)
    export  <작업.json|편집본.html> [폴더]  고객용 HTML 을 바로 저장
    studio  <작업.json|편집본.html> [폴더]  편집본 HTML 만 다시 만듦
    adopt   <편집본.html>                 담당자가 고친 편집본을 작업 폴더에 되돌려 놓음(다시 수집해도 문구 유지)

  Notion 'Client Report' 표의 요청 처리(루틴용)
    queue [--limit 2]                     상태가 '요청'·'다시 생성'인 행 목록(한 번에 최대 2행)
    start   <행 ID>                       '생성 중'으로 잡고, 올려 둔 고친 편집본을 되돌려 놓음
    deliver <행 ID> <고객사> <YYYY-MM>    편집본을 만들어 행에 첨부하고 '검수 대기'로 바꿈
    fail    <행 ID> <사유>                '오류'로 바꾸고 사유를 적음

  소하 '지금 분석 실행'(1일·말일 루틴용)
    soha-now [--dry]                      팀 계정으로 진행 중 고객사마다 누름. --dry 는 확인 창에서 취소(시험)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import render, tables, validate, workspace


def _report(result: validate.Result, extra: dict[str, object] | None = None) -> int:
    print(json.dumps({"status": result.status, **(extra or {})}, ensure_ascii=False))
    for item in result.fails:
        print("FAIL   " + item)
    for item in result.reviews:
        print("REVIEW " + item)
    return result.exit_code


def notion_source_error() -> type[Exception]:
    from .notion_source import NotionError

    return NotionError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="monthlyreport", description="리드젠랩 월간 리포트")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("clients")
    for name in ("notion", "build"):
        sub = commands.add_parser(name)
        sub.add_argument("client")
        sub.add_argument("period")
        if name == "notion":
            sub.add_argument("--form", choices=("auto", "setup", "regular"), default="auto",
                             help="양식. auto: 누적 발행 0건이면 콘텐츠 발행 전 양식 / setup·regular: 요청 메모로 정한 경우")
    sub = commands.add_parser("brief-facts")
    sub.add_argument("client")
    sub.add_argument("period")
    for name in ("soha", "google", "web", "prose", "brief"):
        sub = commands.add_parser(name)
        sub.add_argument("client")
        sub.add_argument("period")
        # soha·google 은 원본 파일을 생략하면 직접 읽어 옵니다.
        sub.add_argument("source", type=Path, nargs="?" if name in ("soha", "google", "web") else None)
        if name == "soha":
            # 요청 메모가 기준일을 정했을 때만 씁니다(예: --previous 11/1). 없으면 말일 → 익월 1일 → 그 달 마지막 분석 순서.
            sub.add_argument("--current", default="", metavar="날짜", help="당월 말 값으로 쓸 분석일 (예: 12/1, 2026-12-01)")
            sub.add_argument("--previous", default="", metavar="날짜", help="전월 말 값으로 쓸 분석일 (예: 11/1)")
        if name == "web":
            # 원본 파일 대신 변형 질문을 주면 AI 서비스에 직접 물어 실제 답변 화면을 찍습니다.
            sub.add_argument("--ask", action="append", default=[], metavar="질문")
    for name in ("check", "export", "studio", "adopt"):
        sub = commands.add_parser(name)
        sub.add_argument("file", type=Path)
        if name in ("export", "studio"):
            sub.add_argument("out", type=Path, nargs="?", default=Path("."))
    sub = commands.add_parser("soha-now")
    sub.add_argument("--dry", action="store_true")
    sub = commands.add_parser("queue")
    sub.add_argument("--limit", type=int, default=2, help="한 번에 처리할 최대 행 수(기본 2)")
    sub = commands.add_parser("enqueue")
    sub.add_argument("period", nargs="?", default="")
    sub.add_argument("--dry", action="store_true", help="행을 만들지 않고 대상만 보여 줍니다")
    sub = commands.add_parser("start")
    sub.add_argument("row")
    sub = commands.add_parser("deliver")
    sub.add_argument("row")
    sub.add_argument("client")
    sub.add_argument("period")
    sub.add_argument("--note", action="append", default=[], help="요청 메모를 확인한 결과(확인할 항목 맨 위에 적힘)")
    sub = commands.add_parser("fail")
    sub.add_argument("row")
    sub.add_argument("message")
    sub = commands.add_parser("quarter-enqueue")
    sub.add_argument("quarter", nargs="?", default="", help="예: 2026-Q4 (비우면 지난 분기)")
    sub.add_argument("--dry", action="store_true", help="행을 만들지 않고 대상만 보여 줍니다")
    sub = commands.add_parser("quarter-start")
    sub.add_argument("row")
    for name in ("quarter-collect", "quarter-read", "quarter-facts", "quarter-capture"):
        sub = commands.add_parser(name)
        sub.add_argument("client")
        sub.add_argument("quarter")
        if name == "quarter-capture":
            sub.add_argument("keys", nargs="*", metavar="날짜|AI|질문ID", help="비우면 captures.json 에서 화면이 없는 사례를 다시 찍습니다")
    sub = commands.add_parser("quarter-deliver")
    sub.add_argument("row")
    sub.add_argument("client")
    sub.add_argument("quarter")
    sub.add_argument("--note", action="append", default=[], help="요청 메모를 확인한 결과(확인할 항목 맨 위에 적힘)")
    args = parser.parse_args(argv)

    try:
        if args.command in ("queue", "enqueue", "start", "deliver", "fail"):
            from . import notion_source, requests_queue

            notion = notion_source.client()
            if args.command == "queue":
                rows = requests_queue.pending(notion)
                limit = max(1, args.limit)
                picked = requests_queue.batch(rows, limit)
                if len(rows) > len(picked):  # 한 번에 많이 돌리면 과부하가 걸립니다. 남은 행은 다음 실행이 가져갑니다.
                    print(f"요청 {len(rows)}건 중 {len(picked)}건만 이번에 처리합니다. 나머지는 다음 실행 몫입니다.", file=sys.stderr)
                out: object = picked
            elif args.command == "enqueue":
                out = requests_queue.enqueue(notion, args.period, args.dry)
            elif args.command == "start":
                out = requests_queue.start(notion, args.row)
            elif args.command == "deliver":
                out = requests_queue.deliver(notion, args.row, args.client, args.period, args.note)
            else:
                requests_queue.fail(notion, args.row, args.message)
                out = {"row": args.row, "status": "오류"}
            print(json.dumps(out, ensure_ascii=False, indent=1))
            return 0
        if args.command.startswith("quarter-"):
            from . import notion_source, quarter_flow, quarter_source

            if args.command == "quarter-enqueue":
                out = quarter_flow.enqueue(notion_source.client(), args.quarter, args.dry)
            elif args.command == "quarter-start":
                out = quarter_flow.start(notion_source.client(), args.row)
            else:
                quarter = quarter_source.parse_quarter(args.quarter)
                if args.command == "quarter-collect":
                    out = quarter_flow.collect(args.client, quarter)
                elif args.command == "quarter-read":
                    out = quarter_flow.reading_list(args.client, quarter)
                elif args.command == "quarter-facts":
                    out = quarter_flow.facts(args.client, quarter)
                elif args.command == "quarter-capture":
                    out = quarter_flow.capture(args.client, quarter, args.keys)
                else:
                    out = quarter_flow.deliver(notion_source.client(), args.row, args.client, quarter, args.note)
            print(json.dumps(out, ensure_ascii=False, indent=1))
            return 0
        if args.command == "soha-now":
            from . import notion_source, soha_now

            notion = notion_source.client()
            out = soha_now.log(notion, soha_now.run(soha_now.targets(notion), args.dry))
            print(json.dumps(out, ensure_ascii=False, indent=1))
            return 0
        if args.command == "clients":
            from . import notion_source

            for name, state in notion_source.projects(notion_source.client()):
                print(f"{name}\t{state}")
            return 0
        if args.command == "notion":
            from . import notion_source

            tables.split_period(args.period)
            source = notion_source.collect(notion_source.client(), args.client, args.period, args.form)
            if workspace.profile(source["client"]).get("roadmap") is False and source["data"].get("upcomingPlan"):
                # 월별 로드맵을 두지 않는 고객사: 발행 예정 안내에 ‘로드맵’을 쓰지 않습니다.
                source["data"]["upcomingPlan"] = source["data"]["upcomingPlan"].replace(tables.UNPLANNED_NOTE, tables.NO_ROADMAP_NOTE)
            path = workspace.save_source(source["client"], args.period, "notion", source)
            setup = source["data"].get("mode") == tables.SETUP
            brief = not setup and workspace.brief_settings(source["client"], args.period) is not None
            print(json.dumps({"saved": str(path), "form": "콘텐츠 발행 전" if setup else "성과·운영계획" if brief else "정규",
                              "published": source["counts"]["published"],
                              "published_ever": source["counts"]["published_ever"],
                              "upcoming": source["counts"]["upcoming"], "captures": len(source["assets"]),
                              **({"start": source["data"].get("startDate", ""), "planning": source["counts"]["planning"],
                                  "timeline": source["timeline"]} if setup else {}),
                              "warnings": source["warnings"]}, ensure_ascii=False, indent=1))
            return 0
        if args.command == "soha" and args.source is None:
            from . import soha_source

            domain = workspace.profile(args.client).get("domain", "")  # 비어 있으면 소하 계정의 사이트에서 알아냅니다.
            try:
                folder = workspace.folder(args.client, args.period)
                days = [tables.parse_day(text, args.period) if text else None for text in (args.current, args.previous)]
                signals = workspace.profile(args.client).get("mixups")  # 혼입 확인이 필요한 고객사만
                brief = workspace.brief_settings(args.client, args.period) is not None
                # 성과·운영계획 양식은 사실표를 만들려고 전월·당월 답변 내보내기를 모두 받습니다.
                raw = soha_source.fetch(args.client, args.period, domain, folder, *days, signals=signals,
                                        answers=brief or bool(workspace.profile(args.client).get("answer_file")), both=brief)
            except (soha_source.SohaAccessError, notion_source_error()) as exc:
                # 읽지 못한 이유를 소스로 남겨 편집본의 '확인이 필요한 항목'에 나오게 합니다.
                path = workspace.save_source(args.client, args.period, "soha", {"warnings": [f"Soha: {exc}"]})
                print(json.dumps({"saved": str(path), "skipped": str(exc)}, ensure_ascii=False, indent=1))
                return 2
            folder = workspace.folder(args.client, args.period)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "soha-raw.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            source = workspace.convert("soha", raw, args.client, args.period, folder)
            path = workspace.save_source(args.client, args.period, "soha", source)
            current = raw["current"]
            print(json.dumps({"saved": str(path), "domain": source.get("domain"), "current": current["date"],
                              "previous": (raw.get("previous") or {}).get("date"),
                              "questions": len(current["prompts"]), "summary": current["summary"],
                              "captures": len(raw.get("evidence") or []),
                              "warnings": source["warnings"]}, ensure_ascii=False, indent=1))
            return 0
        if args.command == "google" and args.source is None:
            from . import google_source

            try:
                settings = {**workspace.profile(args.client), "domain": workspace.domain_of(args.client, args.period)}
                if not settings["domain"]:
                    raise google_source.GoogleAccessError(
                        "이 고객사의 공식 도메인을 알 수 없어 Google 속성을 찾지 못했습니다. 소하 수집이 먼저 성공해야 합니다.")
                raw = google_source.collect(google_source.accounts(), args.period, settings)
            except google_source.GoogleAccessError as exc:
                path = workspace.save_source(args.client, args.period, "google", {"warnings": [f"Google: {exc}"]})
                print(json.dumps({"saved": str(path), "skipped": str(exc)}, ensure_ascii=False, indent=1))
                return 2
            source = workspace.convert("google", raw, args.client, args.period)
            path = workspace.save_source(args.client, args.period, "google", source)
            print(json.dumps({"saved": str(path), "fields": sorted(source["data"]),
                              "search": raw.get("search", {}).get("property") or "없음",
                              "ga": raw.get("ga", {}).get("property_id") or "없음",
                              "warnings": source["warnings"]}, ensure_ascii=False, indent=1))
            return 2 if source["warnings"] else 0
        if args.command == "web" and args.source is None:
            from . import web_source

            folder = workspace.folder(args.client, args.period)
            if not (folder / "soha-raw.json").exists():
                print("먼저 soha 를 수집하세요(브랜드명·도메인·KPI 질문이 거기서 나옵니다).", file=sys.stderr)
                return 1
            current = json.loads((folder / "soha-raw.json").read_text(encoding="utf-8"))["current"]
            brand = next((str(item["name"]) for item in current.get("competitors", []) if item.get("own")), "")
            domain = workspace.domain_of(args.client, args.period)
            kpi = [prompt["text"] for prompt in current["prompts"]]
            if not args.ask:
                # 변형 질문의 바탕이 되는, 이번 달 브랜드가 언급된 KPI 질문을 보여 줍니다.
                basis = [p["text"] for p in current["prompts"] if any(a.get("mentioned") for a in p["answers"])]
                print(json.dumps({"need": "--ask 로 같은 의도의 변형 질문 3~6개(고객사명·주소 없이)", "mentioned_kpi": basis},
                                 ensure_ascii=False, indent=1))
                return 2
            try:
                jobs = web_source.plan(args.ask, brand, domain, kpi)
            except web_source.WebQuestionError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            evidence, notes = web_source.capture(jobs, brand, domain, folder)
            source = workspace.convert("web", {"evidence": evidence}, args.client, args.period, folder)
            source["warnings"] += notes
            path = workspace.save_source(args.client, args.period, "web", source)
            print(json.dumps({"saved": str(path), "asked": len(jobs), "captures": len(evidence),
                              "used": [[item["channel"], item["question"]] for item in evidence],
                              "warnings": source["warnings"]}, ensure_ascii=False, indent=1))
            return 2 if source["warnings"] else 0
        if args.command == "brief-facts":
            from . import brief_math

            folder = workspace.folder(args.client, args.period)
            work, _ = workspace.assemble(args.client, args.period)
            days = (tables.parse("sohaSource", work["data"].get("sohaSource", "")) or [["", ""]])[0]
            paths = [folder / "soha-csv" / f"{day}.csv" if day else None for day in days[:2]]
            if not paths[1] or not paths[1].exists():
                print("당월 기준 분석의 답변 내보내기(soha-csv/<분석일>.csv)가 없습니다. 먼저 soha 를 수집하세요.", file=sys.stderr)
                return 1
            excluded = (workspace.profile(args.client).get("mixups") or {}).get("excluded", [])
            previous = brief_math.load(paths[0], excluded) if paths[0] and paths[0].exists() else None
            overview = folder / "soha-overview.json"
            found = brief_math.facts(previous, brief_math.load(paths[1], excluded), work["data"],
                                     json.loads(overview.read_text(encoding="utf-8")) if overview.exists() else None)
            preset = workspace.brief_settings(args.client, args.period) or {}
            targets, source = [], ""
            try:  # 지난달 리포트(요청 표의 최종본·초안)에 적힌 ‘다음 달 목표’가 이번 달 목표입니다.
                from . import notion_source, requests_queue

                targets = requests_queue.last_targets(notion_source.client(), work["data"]["client"], args.period)
                source = "지난달 리포트"
            except Exception as exc:  # 표를 읽지 못해도 사실표는 만듭니다.
                print(f"지난달 리포트의 목표를 읽지 못했습니다: {exc}", file=sys.stderr)
            if not targets:
                targets, source = (preset.get("targets") or {}).get(args.period) or [], "설정에 적어 둔 값"
            text = brief_math.sheet(found, work["data"], targets, (preset.get("facts") or {}).get(args.period))
            (folder / "brief-facts.txt").write_text(text, encoding="utf-8")
            print(text)
            print(f"이번 달 목표: {source} {len(targets)}개" if targets else
                  "이번 달 목표를 찾지 못했습니다. 목표 표의 ‘이번 달 목표’ 칸은 비우고, 기획 매니저가 확인하도록 남깁니다.", file=sys.stderr)
            if not previous:
                print("전월 기준 분석의 내보내기가 없어 변화 항목은 비웠습니다.", file=sys.stderr)
            return 0
        if args.command in ("soha", "google", "web", "prose", "brief"):
            raw = json.loads(args.source.read_text(encoding="utf-8-sig"))
            if args.command == "brief":
                sheet = workspace.folder(args.client, args.period) / "brief-facts.txt"
                if sheet.exists():
                    raw["facts"] = sheet.read_text(encoding="utf-8")
            source = workspace.convert(args.command, raw, args.client, args.period, args.source.resolve().parent)
            path = workspace.save_source(args.client, args.period, args.command, source)
            print(json.dumps({"saved": str(path), "fields": sorted(source["data"]),
                              "warnings": source["warnings"]}, ensure_ascii=False, indent=1))
            return 0
        if args.command == "build":
            work, folder = workspace.assemble(args.client, args.period)
            result = validate.validate(work)
            name = tables.output_name(work["data"]["client"], args.period)
            (folder / "work.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
            studio = folder / f"{name} (초안).html"
            studio.write_text(render.studio_html(work), encoding="utf-8")
            answers = workspace.answer_file(work, folder)
            return _report(result, {"studio": str(studio), "work": str(folder / "work.json"),
                                    **({"answers": str(answers)} if answers else {})})

        work = render.load_work(args.file)
        result = validate.validate(work)
        if args.command == "check":
            data = work.get("data", {}) if isinstance(work, dict) else {}
            return _report(result, {
                "published": len(tables.parse("published", data.get("published", ""))),
                "upcoming": len(tables.parse("upcoming", data.get("upcoming", ""))),
                "assets": len(work.get("assets", {})) if isinstance(work, dict) else 0,
            })
        if args.command == "adopt":
            if result.fails and not isinstance(work.get("data"), dict):
                return _report(result)
            return _report(result, {"adopted": str(workspace.adopt(work))})
        name = tables.output_name(work["data"]["client"], work["data"]["period"])
        args.out.mkdir(parents=True, exist_ok=True)
        if args.command == "studio":
            target = args.out / f"{name} (초안).html"
            target.write_text(render.studio_html(work), encoding="utf-8")
        else:
            target = args.out / f"{name}.html"
            target.write_text(render.client_html(work), encoding="utf-8")
        return _report(result, {"file": str(target)})
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"FAIL\n{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
