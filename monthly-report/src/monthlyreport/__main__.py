"""python -m monthlyreport <명령>

    clients                              위키의 프로젝트 목록(고객사 이름)
    notion  <고객사> <YYYY-MM>           플래너에서 발행·예정 글과 순위 캡처를 읽어 소스 파일로 저장
    soha    <고객사> <YYYY-MM> <원본.json>   정규화한 Soha 두 분석을 계산해 소스 파일로 저장
    google  <고객사> <YYYY-MM> <원본.json>   Search Console·GA4 실측값을 표로 바꿔 소스 파일로 저장
    web     <고객사> <YYYY-MM> <증빙.json>   AI 서비스에서 직접 확인한 답변 캡처(최대 3장)를 소스 파일로 저장
    prose   <고객사> <YYYY-MM> <문안.json>   요약·계획 문안(AI 초안)을 소스 파일로 저장
    build   <고객사> <YYYY-MM>           소스 파일을 합쳐 작업 파일과 편집본 HTML 을 만듦
    check   <작업.json|편집본.html>       검사만 (PASS 0 / FAIL 1 / REVIEW 2)
    export  <작업.json|편집본.html> [폴더]  고객용 HTML 을 바로 저장
    studio  <작업.json|편집본.html> [폴더]  편집본 HTML 만 다시 만듦
    adopt   <편집본.html>                 담당자가 고친 편집본을 작업 폴더에 되돌려 놓음(다시 수집해도 문구 유지)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="monthlyreport", description="리드젠랩 월간 리포트")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("clients")
    for name in ("notion", "build"):
        sub = commands.add_parser(name)
        sub.add_argument("client")
        sub.add_argument("period")
    for name in ("soha", "google", "web", "prose"):
        sub = commands.add_parser(name)
        sub.add_argument("client")
        sub.add_argument("period")
        sub.add_argument("source", type=Path)
    for name in ("check", "export", "studio", "adopt"):
        sub = commands.add_parser(name)
        sub.add_argument("file", type=Path)
        if name in ("export", "studio"):
            sub.add_argument("out", type=Path, nargs="?", default=Path("."))
    args = parser.parse_args(argv)

    try:
        if args.command == "clients":
            from . import notion_source

            for name, state in notion_source.projects(notion_source.client()):
                print(f"{name}\t{state}")
            return 0
        if args.command == "notion":
            from . import notion_source

            tables.split_period(args.period)
            source = notion_source.collect(notion_source.client(), args.client, args.period)
            path = workspace.save_source(source["client"], args.period, "notion", source)
            print(json.dumps({"saved": str(path), "published": source["counts"]["published"],
                              "upcoming": source["counts"]["upcoming"], "captures": len(source["assets"]),
                              "warnings": source["warnings"]}, ensure_ascii=False, indent=1))
            return 0
        if args.command in ("soha", "google", "web", "prose"):
            raw = json.loads(args.source.read_text(encoding="utf-8-sig"))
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
            studio = folder / f"{name} (편집본).html"
            studio.write_text(render.studio_html(work), encoding="utf-8")
            return _report(result, {"studio": str(studio), "work": str(folder / "work.json")})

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
            target = args.out / f"{name} (편집본).html"
            target.write_text(render.studio_html(work), encoding="utf-8")
        else:
            target = args.out / f"{name}.html"
            target.write_text(render.client_html(work), encoding="utf-8")
        return _report(result, {"file": str(target)})
    except (OSError, ValueError, KeyError) as exc:
        print(f"FAIL\n{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
