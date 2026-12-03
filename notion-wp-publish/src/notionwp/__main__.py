"""명령줄 진입점.

고객사 발행 설정은 노션 '고객사 설정표'에서 읽어옵니다. 저장소에 고객사별
설정 파일을 만들 필요가 없습니다.

    python -m notionwp --dry-run                     # 활성 고객사 전부
    python -m notionwp --client 클리어톤 --dry-run    # 한 곳만
    python -m notionwp --config config/기타.json      # 표를 거치지 않고 파일로
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from dataclasses import replace
from pathlib import Path

from . import thumbnails as thumbs
from .board import BoardClient, BoardError, BoardProfile
from .board_publish import BoardPublisher
from .config import Config, ConfigError, board_credentials, load_secrets
from .notion_api import NotionClient
from .publish import Publisher, summarize
from .registry import load_clients
from .runlog import RunLogger

log = logging.getLogger(__name__)



def run_thumbnails(configs, secrets, *, dry_run: bool = False, exclude_types=()) -> int:
    """썸네일 단계. 각 고객사 플래너를 훑어 빈 썸네일 칸을 채웁니다."""
    failed = False

    for cfg in configs:
        if len(configs) > 1:
            print()
            print(f"━━━ {cfg.client} ━━━")

        started = time.monotonic()
        notion = NotionClient(secrets.notion_token, cfg.notion)
        types = thumbs.types_for(cfg, exclude_types)
        if not types:
            print("  썸네일 대상 유형 없음 (설정표 '썸네일' 칸)")
            continue
        print(f"  대상 유형: {', '.join(types)}")
        report = thumbs.run(cfg, notion, types=types, dry_run=dry_run)

        for outcome in report.made:
            print(f"  ✅ {outcome.title[:60]}")
        for outcome in report.failed:
            print(f"  ❌ {outcome.title[:60] or '(제목 없음)'} — {outcome.error}")
            failed = True

        if dry_run:
            for outcome in report.outcomes:
                if outcome.skipped.startswith("미리보기"):
                    print(f"  · {outcome.title[:60]} — {outcome.skipped}")

        made = len(report.made)
        waiting = sum(1 for o in report.outcomes if o.skipped.startswith("미리보기"))
        print(f"  썸네일 {made}건" + (f" · 미리보기 {waiting}건" if waiting else ""))

        # 미리보기는 아무것도 바꾸지 않았으므로 로그도 남기지 않습니다.
        if not dry_run:
            log_cfg = replace(cfg.run_log, stage="썸네일 생성")
            RunLogger(log_cfg, cfg.client, notion).write(
                report.outcomes,
                summary=report.summarize(),
                duration_min=(time.monotonic() - started) / 60,
            )

    return 1 if failed else 0


def run_board(configs, secrets, args) -> int:
    """자체 게시판 발행. 워드프레스 대신 관리자 화면을 브라우저로 조작합니다."""
    failed = False
    for cfg in configs:
        if len(configs) > 1:
            print()
            print(f"━━━ {cfg.client} ━━━")

        try:
            if args.board_inspect:
                out_dir = Path(args.board_inspect) / cfg.client
                profile = BoardProfile.load(cfg.board.admin_url)
                user, password = board_credentials(cfg.board.admin_url)
                with BoardClient(profile, user, password, artifacts=out_dir) as client:
                    report = client.inspect(out_dir)
                print(f"  관리자 화면을 떠 두었습니다: {report}")
                continue

            publisher = BoardPublisher(
                cfg,
                secrets,
                dry_run=args.dry_run,
                plan_root=Path(args.plan) if args.plan else None,
            )
            outcomes = (
                publisher.prepare(Path(args.prepare)) if args.prepare else publisher.run()
            )
        except (BoardError, ConfigError) as exc:
            print(f"[{cfg.client}] {exc}", file=sys.stderr)
            failed = True
            continue
        except Exception as exc:
            print(f"[{cfg.client}] 실행 중단: {exc}", file=sys.stderr)
            failed = True
            continue

        print()
        print(summarize(outcomes))
        failed = failed or any(o.error for o in outcomes)

    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="notionwp",
        description="노션 콘텐츠 플래너에서 발행 조건을 만족한 원고를 워드프레스에 발행합니다.",
    )
    parser.add_argument(
        "--config",
        help=(
            "설정표를 쓰지 않고 이 JSON 파일 하나로 실행합니다. "
            "평소에는 쓸 일이 없고, 표에 없는 임시 대상을 돌릴 때만 씁니다."
        ),
    )
    parser.add_argument(
        "--client",
        default="",
        help="설정표의 고객사 중 이름에 이 문자열이 들어가는 곳만 처리합니다.",
    )
    parser.add_argument(
        "--defaults",
        help="공통 설정 파일 경로 (기본: config/defaults.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="워드프레스·노션을 건드리지 않고 어떤 원고가 조건을 통과하는지만 확인합니다.",
    )
    parser.add_argument(
        "--draft",
        action="store_true",
        help=(
            "임시저장까지만 합니다. 워드프레스에 초안을 만들고 이미지·Rank Math 까지 "
            "채우되 공개하지 않고, 노션 상태도 바꾸지 않습니다."
        ),
    )
    parser.add_argument(
        "--prepare",
        metavar="DIR",
        help=(
            "발행하지 않고, 발행 대상 원고의 이미지를 DIR 에 내려받고 plan.json 을 만듭니다. "
            "이미지를 보고 ALT를 채우기 위한 준비 단계입니다."
        ),
    )
    parser.add_argument(
        "--plan",
        metavar="DIR",
        help=(
            "--prepare 로 만든 DIR 의 plan.json 을 써서 발행합니다. "
            "검수된 ALT와 배치가 그대로 적용됩니다."
        ),
    )
    parser.add_argument(
        "--thumbnails",
        action="store_true",
        help=(
            "발행하지 않고 썸네일만 만듭니다. 제목이 있고 썸네일이 비어 있는 행에 "
            "고객사 확정 디자인으로 만들어 붙입니다. 워드프레스를 건드리지 않으므로 "
            "원고 생성 전용 고객사도 함께 처리합니다."
        ),
    )
    parser.add_argument(
        "--board",
        action="store_true",
        help=(
            "워드프레스가 아니라 자체 홈페이지 게시판에 발행합니다. 설정표에 '게시판 주소'가 "
            "적힌 고객사만 대상이며, 브라우저로 관리자 화면에 로그인해 글을 올립니다. "
            "--dry-run · --prepare · --plan 과 함께 씁니다."
        ),
    )
    parser.add_argument(
        "--board-inspect",
        metavar="DIR",
        help=(
            "게시판 관리자에 로그인해 목록·글쓰기 화면의 스크린샷과 폼 구조를 DIR 에 떠 둡니다. "
            "새 사이트의 프로파일(boards/<호스트>.json)을 만들거나 고칠 때 씁니다. 발행하지 않습니다."
        ),
    )
    parser.add_argument(
        "--exclude-type",
        action="append",
        default=[],
        metavar="유형",
        help=(
            "--thumbnails 와 함께: 설정표 '썸네일' 칸에 있어도 이 유형은 만들지 않습니다. "
            "여러 번 쓸 수 있습니다. 롱폼·엔티티 고도화 루틴이 그 유형을 맡으므로 17:00 루틴은 "
            "롱폼·브랜드 엔티티·제품 엔티티 세 가지를 이 플래그로 뺀 채 돌립니다."
        ),
    )
    parser.add_argument(
        "--skip",
        action="append",
        default=[],
        metavar="고객사",
        help="이름에 이 문자열이 든 고객사를 건너뜁니다. 여러 번 쓸 수 있습니다.",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="자세한 로그")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )

    if args.dry_run and args.draft:
        print("--dry-run 과 --draft 는 함께 쓸 수 없습니다.", file=sys.stderr)
        return 2
    if args.prepare and (args.plan or args.draft or args.dry_run):
        print("--prepare 는 단독으로 실행하세요.", file=sys.stderr)
        return 2
    if args.thumbnails and (args.prepare or args.plan or args.draft):
        print("--thumbnails 는 발행 옵션과 함께 쓸 수 없습니다.", file=sys.stderr)
        return 2
    if args.board_inspect:
        args.board = True
    if args.board and args.draft:
        print(
            "자체 게시판에는 임시저장이 없습니다. --board 는 --draft 와 함께 쓸 수 없습니다.",
            file=sys.stderr,
        )
        return 2
    if args.board and args.thumbnails:
        print("--board 와 --thumbnails 는 함께 쓸 수 없습니다.", file=sys.stderr)
        return 2

    platform: str | None = "wordpress"
    if args.thumbnails:
        platform = None  # 노션만 건드리므로 발행처를 따지지 않습니다.
    elif args.board:
        platform = "board"

    try:
        secrets = load_secrets()
        if args.config:
            configs = [Config.load(Path(args.config))]
        else:
            configs = load_clients(
                secrets.notion_token,
                defaults_path=args.defaults,
                only=args.client,
                platform=platform,
                skip=args.skip,
            )
    except ConfigError as exc:
        print(f"설정 오류\n{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"고객사 설정표를 읽지 못했습니다: {exc}", file=sys.stderr)
        return 1

    if not configs:
        print()
        if args.thumbnails:
            print("대상 고객사가 없습니다. 설정표의 상태를 확인하세요.")
        elif args.board:
            print("게시판 발행 대상 고객사가 없습니다. 설정표의 상태·게시판 주소를 확인하세요.")
        else:
            print("발행 대상 고객사가 없습니다. 설정표의 상태·워드프레스 주소를 확인하세요.")
        return 0

    if args.thumbnails:
        return run_thumbnails(
            configs, secrets, dry_run=args.dry_run, exclude_types=args.exclude_type
        )
    if args.board:
        return run_board(configs, secrets, args)

    failed = False
    for cfg in configs:
        if len(configs) > 1:
            print()
            print(f"━━━ {cfg.client} ━━━")

        publisher = Publisher(
            cfg,
            secrets,
            dry_run=args.dry_run,
            draft=args.draft,
            plan_root=Path(args.plan) if args.plan else None,
        )

        try:
            outcomes = (
                publisher.prepare(Path(args.prepare)) if args.prepare else publisher.run()
            )
        except Exception as exc:
            # 한 고객사가 넘어져도 나머지는 계속 진행합니다. 다만 로그에는
            # 반드시 한 줄 남깁니다 — 줄이 통째로 빠지면 '대상이 없었다'와
            # 구분이 안 되어 원인을 찾을 수가 없습니다.
            print(f"[{cfg.client}] 실행 중단: {exc}", file=sys.stderr)
            publisher.log_abort(exc)
            failed = True
            continue

        print()
        print(summarize(outcomes))
        failed = failed or any(o.error for o in outcomes)

    # 한 건이라도 실패했으면 0이 아닌 코드로 끝내 루틴 로그에서 눈에 띄게 합니다.
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
