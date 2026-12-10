"""발행 게이트와 오케스트레이터.

게이트(요구사항 2번)는 아래를 전부 만족해야 통과합니다. 하나라도 빠지면 발행하지 않습니다.
    · 진행 상황 = 컨펌 진행 중
    · 제목에 텍스트가 있을 것
    · 페이지 안에 원고가 있을 것 (콘텐츠 가이드 토글·검수용 섹션 제외하고도 내용이 남을 것)
    · 발행 예정일이 기재되어 있고, 오늘 이하일 것
    · 썸네일 · 본문 이미지 · 메타타이틀 · 메타디스크립션 · 슬러그가 모두 기재되어 있을 것

발행 순서는 '초안 생성 → 노션 ID 각인 → SEO 기입 → 공개' 입니다.
중간에 실패해도 공개되지 않고, 각인된 ID 덕분에 다음 회차에서 중복 발행이 나지 않습니다.
"""

from __future__ import annotations

import logging
import posixpath
import re
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

from . import authors as authors_mod
from . import theme as theme_mod
from . import notion_api as napi
from .config import Config, Secrets, credential_key, wp_credentials
from .extract import Extracted, extract
from .gutenberg import RenderOptions, image_block, render, video_block
from .images import (
    Placement,
    iter_files,
    plan_placements,
    spread_evenly,
    target_filename,
    to_web_format,
)
from .notion_api import NotionClient
from .plan import (
    PLAN_FILENAME,
    PagePlan,
    PlannedImage,
    VideoCandidate,
    make_preview,
    outline,
    plan_dir_for,
)
from .posttype import load as load_routing
from .posttype import Target, target_for
from .category_pick import guess, same_name
from .runlog import RunLogger, summarize_abort
from .links import apply as apply_links
from .links import load as load_links
from .links import make_related_resolver
from .tail import append as append_tail
from .tail import load as load_tail
from .schema import build_schemas, extract_faqs, has_faq_heading
from .wordpress import WordPressClient, WordPressError, download
from .youtube import api_key as youtube_key
from .youtube import embeddable, video_id_of
from .youtube import list_videos


def _suffix(url: str, name: str = "") -> str:
    """원본 파일의 확장자를 그대로 살립니다 (없으면 .jpg)."""
    for value in (url, name):
        if not value:
            continue
        path = urlparse(value).path if "://" in value else value
        ext = posixpath.splitext(unquote(path))[1].lower()
        if re.fullmatch(r"\.[a-z0-9]{2,5}", ext or ""):
            return ext
    return ".jpg"

log = logging.getLogger(__name__)

#: 브리지 플러그인이 없을 때 실행 로그 맨 앞에 붙는 줄. 조용히 넘어가면 안 되는
#: 상태라, 매 회차 로그에 남겨 사람이 알아채게 합니다.
BRIDGE_MISSING_NOTE = (
    "브리지 플러그인 없음 — 제한 모드로 발행했습니다. "
    "Rank Math 메타와 스키마는 기입되지 않았고, 중복 확인은 노션 페이지 ID 대신 "
    "슬러그로 했습니다. 플러그인을 넣으면 다음 회차부터 저절로 원래대로 돌아갑니다."
)

KST = ZoneInfo("Asia/Seoul")


@dataclass
class Candidate:
    page_id: str
    title: str
    props: dict[str, Any]
    reasons: list[str] = field(default_factory=list)
    extracted: Extracted | None = None

    @property
    def ok(self) -> bool:
        return not self.reasons


@dataclass
class Route:
    """원고가 올라갈 곳: 글 종류와 그 안의 분류."""

    target: Target
    category_ids: list[int]
    #: 사람이 알아야 할 일(다른 글 종류로 옮겨 감, 분류를 못 고름 등). 로그 경고로 남습니다.
    warning: str = ""
    #: 카테고리가 메뉴 이름이라 분류를 골라야 했던 경우의 후보 목록.
    choices: list[str] = field(default_factory=list)
    #: 그때 고른 분류 이름.
    picked: str = ""


@dataclass
class Outcome:
    page_id: str
    title: str
    published: bool = False
    skipped: bool = False
    link: str = ""
    post_id: int | None = None
    reasons: list[str] = field(default_factory=list)
    error: str = ""
    #: 발행은 됐지만 사람이 봐야 하는 것. 막지는 않습니다.
    warnings: list[str] = field(default_factory=list)
    #: --draft 로 돌려 임시저장까지만 한 경우. 공개되지 않았고 노션도 건드리지 않았습니다.
    drafted: bool = False
    edit_link: str = ""
    #: --prepare 로 이미지 내려받기와 plan.json 생성까지만 한 경우.
    prepared: bool = False
    plan_path: str = ""


def today_kst() -> date:
    return datetime.now(KST).date()


# ------------------------------------------------------------------------ 게이트


def uses_hero_image(cfg: Config, props: dict[str, Any]) -> bool:
    """썸네일을 본문 맨 위에도 넣는 유형인가.

    숏폼처럼 사진이 한 장뿐인 글에서 쓰입니다. 이 유형은 썸네일만 올리면 되고,
    같은 미디어를 재사용하므로 워드프레스에 같은 파일이 두 번 올라가지 않습니다.
    """
    types = cfg.render.hero_image_types
    if not types:
        return False
    return napi.read_select((props or {}).get(cfg.notion.prop("type"))) in types


def check_properties(
    cfg: Config, page: dict[str, Any], *, on: date, require_slug: bool = True
) -> Candidate:
    """블록을 내려받기 전에, 속성만으로 판별할 수 있는 조건을 먼저 봅니다.

    `require_slug` 는 워드프레스에만 해당합니다. 자체 게시판은 글 번호로 주소가
    정해지므로 슬러그가 없어도 발행합니다.
    """
    nc = cfg.notion
    props = page.get("properties") or {}

    def prop(key: str) -> dict[str, Any] | None:
        return props.get(nc.prop(key))

    title = napi.read_text(prop("title"))
    cand = Candidate(page_id=page["id"], title=title, props=props)

    status = napi.read_select(prop("status"))
    if status != nc.status_ready:
        cand.reasons.append(f"진행 상황이 '{nc.status_ready}'가 아님 (현재: {status or '비어 있음'})")

    if nc.type_filter:
        kind = napi.read_select(prop("type"))
        if kind not in nc.type_filter:
            cand.reasons.append(f"유형이 대상이 아님 (현재: {kind or '비어 있음'})")

    if not title.strip():
        cand.reasons.append("제목이 비어 있음")

    raw_date = napi.read_date(prop("publish_date"))
    if not raw_date:
        cand.reasons.append("발행 예정일이 비어 있음")
    else:
        try:
            scheduled = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).date()
        except ValueError:
            cand.reasons.append(f"발행 예정일을 읽을 수 없음: {raw_date}")
        else:
            if scheduled > on:
                cand.reasons.append(f"발행 예정일이 아직 오지 않음 ({scheduled} > {on})")

    if not iter_files(prop("thumbnail")):
        cand.reasons.append("썸네일이 비어 있음")
    if not iter_files(prop("body_images")) and not uses_hero_image(cfg, props):
        cand.reasons.append("본문 이미지가 비어 있음")

    required = [("meta_title", "메타타이틀"), ("meta_description", "메타디스크립션")]
    if require_slug:
        required.append(("slug", "슬러그"))
    for key, label in required:
        if not napi.read_text(prop(key)).strip():
            cand.reasons.append(f"{label}이(가) 비어 있음")

    return cand


def check_body(cand: Candidate, blocks: list[dict[str, Any]]) -> Candidate:
    """원고 본문이 실제로 있는지 확인합니다."""
    cand.extracted = extract(blocks)
    if cand.extracted.is_empty:
        cand.reasons.append("페이지에 발행할 원고가 없음 (콘텐츠 가이드·검수용 섹션 제외 후 비어 있음)")
    return cand


def iter_candidates(
    cfg: Config, notion: Any, *, on: date, require_slug: bool = True
) -> Iterator[Candidate]:
    """플래너의 모든 행을 게이트에 통과시켜 차례로 돌려줍니다.

    속성 조건에 걸린 행은 본문을 내려받지 않습니다. 통과한 행만 블록을 받아
    본문 유무까지 봅니다. 워드프레스·자체 게시판 발행이 같은 게이트를 씁니다.
    """
    for page in notion.query_planner():
        cand = check_properties(cfg, page, on=on, require_slug=require_slug)
        if not cand.ok:
            log.debug("건너뜀 [%s] %s", cand.title[:30], "; ".join(cand.reasons))
            yield cand
            continue

        cand = check_body(cand, notion.fetch_blocks(cand.page_id))
        if not cand.ok:
            log.info("건너뜀 [%s] %s", cand.title[:30], "; ".join(cand.reasons))
        yield cand


def skipped_outcome(cand: Candidate) -> Outcome:
    return Outcome(page_id=cand.page_id, title=cand.title, skipped=True, reasons=list(cand.reasons))


# ------------------------------------------------------------- 준비 (plan.json)


def prepare_page(
    cfg: Config,
    cand: Candidate,
    root: Path,
    *,
    video_candidates: Sequence[VideoCandidate] = (),
    route: Route | None = None,
) -> Outcome:
    """원고 한 편의 이미지를 내려받고 plan.json 을 만듭니다.

    스크립트는 이미지를 볼 수 없으므로, 여기까지만 하고 ALT 는 비워 둡니다.
    이어서 사람이나 루틴 안의 Claude 가 이미지를 보고 채웁니다.
    """
    nc = cfg.notion
    assert cand.extracted is not None

    def prop(key: str) -> dict[str, Any] | None:
        return cand.props.get(nc.prop(key))

    slug = napi.read_text(prop("slug")).strip()
    directory = plan_dir_for(root, cand.page_id)
    (directory / "images").mkdir(parents=True, exist_ok=True)

    body_files = iter_files(prop("body_images"))
    thumb_files = iter_files(prop("thumbnail"))

    # 원고에 `::IMG-01::` 마커가 있으면 글쓴이가 정한 그 자리를 씁니다.
    # 없으면 H2/H3 구간에 고르게 배분합니다.
    body_markers = [m for m in cand.extracted.markers if not m.is_thumbnail]
    if body_markers:
        ordered = sorted(body_markers, key=lambda m: (m.number or 0, m.index))
        anchors = [m.index for m in ordered]
        hints = [m.alt_hint or m.note for m in ordered]
        log.info("본문 마커 %d개를 배치 기준으로 씁니다", len(anchors))
    else:
        anchors = spread_evenly(cand.extracted.body, len(body_files))
        hints = []

    page_plan = PagePlan(
        page_id=cand.page_id,
        title=cand.title,
        slug=slug,
        sections=outline(cand.extracted.body),
        video_candidates=list(video_candidates),
    )
    if route is not None:
        target = route.target
        page_plan.destination = (
            f"{target.label or ('일반 글' if target.is_default else target.rest_base)}"
            f" ({target.rest_base})"
        )
        # 카테고리가 메뉴 이름이라 분류를 골라야 하는 원고만 후보를 둡니다.
        if route.choices:
            page_plan.category_choices = list(route.choices)
            page_plan.category = route.picked

    # 썸네일
    thumb_data, thumb_name = to_web_format(
        download(thumb_files[0].url),
        f"thumbnail{_suffix(thumb_files[0].url, thumb_files[0].name)}",
    )
    thumb_path = Path("images") / thumb_name
    (directory / thumb_path).write_bytes(thumb_data)
    page_plan.thumbnail = str(thumb_path)
    thumb_marker = next((m for m in cand.extracted.markers if m.is_thumbnail), None)
    if thumb_marker:
        page_plan.thumbnail_hint = thumb_marker.alt_hint or thumb_marker.note
    preview = Path("images") / "thumbnail-preview.jpg"
    if make_preview(directory / thumb_path, directory / preview):
        page_plan.thumbnail_preview = str(preview)

    # 본문 이미지
    for n, file in enumerate(body_files, start=1):
        # HEIC 같은 비웹 형식은 여기서 JPEG 로 바꿔 둡니다. 미리보기도, 업로드도 그 파일을 씁니다.
        data, name = to_web_format(download(file.url), f"{n}{_suffix(file.url, file.name)}")
        original = Path("images") / name
        (directory / original).write_bytes(data)

        preview = Path("images") / f"{n}-preview.jpg"
        has_preview = make_preview(directory / original, directory / preview)

        page_plan.images.append(
            PlannedImage(
                n=n,
                original=str(original),
                preview=str(preview) if has_preview else str(original),
                anchor=anchors[n - 1] if n - 1 < len(anchors) else len(cand.extracted.body),
                alt="",
                source_name=file.name,
                hint=hints[n - 1] if n - 1 < len(hints) else "",
            )
        )

    path = page_plan.save(directory)
    log.info("준비 완료: %s → %s (이미지 %d장)", cand.title[:40], path, len(body_files))

    return Outcome(page_id=cand.page_id, title=cand.title, prepared=True, plan_path=str(path))


def load_plan(plan_root: Path | None, page_id: str) -> PagePlan | None:
    """검수된 plan.json. 없으면 None (원고의 ALT 가이드로 진행), ALT 가 비면 오류."""
    if not plan_root:
        return None
    directory = plan_dir_for(plan_root, page_id)
    if not (directory / PLAN_FILENAME).exists():
        log.warning("plan.json 이 없어 원고의 ALT 가이드로 진행합니다: %s", directory)
        return None

    plan = PagePlan.load(directory)
    if plan.missing_alts:
        raise PublishError(
            f"plan.json 의 ALT가 비어 있습니다 (이미지 {plan.missing_alts}). "
            "이미지를 확인하고 alt 를 채운 뒤 다시 실행해 주세요."
        )
    return plan


def thumbnail_source(
    prop_value: dict[str, Any] | None,
    plan: PagePlan | None,
    plan_root: Path | None,
    slug: str,
    default_alt: str,
) -> tuple[str, bytes, str]:
    """썸네일 파일 (이름, 바이트, ALT). plan.json 이 있으면 그 파일과 ALT 를 씁니다."""
    if plan and plan.thumbnail:
        path = plan_dir_for(plan_root, plan.page_id) / plan.thumbnail  # type: ignore[arg-type]
        return (
            target_filename(slug, None, path.name),
            path.read_bytes(),
            plan.thumbnail_alt or default_alt,
        )

    files = iter_files(prop_value)
    return (
        target_filename(slug, None, files[0].url, files[0].name),
        download(files[0].url),
        default_alt,
    )


def body_image_sources(
    prop_value: dict[str, Any] | None,
    plan: PagePlan | None,
    plan_root: Path | None,
    cand: Candidate,
    slug: str,
) -> list[tuple[str, bytes, Placement]]:
    """본문 이미지들 (이름, 바이트, 배치). 배치 순서대로 정렬되어 나옵니다."""
    assert cand.extracted is not None

    if plan and plan.images:
        out = []
        for img in sorted(plan.images, key=lambda i: (i.anchor, i.n)):
            path = plan_dir_for(plan_root, plan.page_id) / img.original  # type: ignore[arg-type]
            out.append(
                (
                    target_filename(slug, img.n, path.name),
                    path.read_bytes(),
                    Placement(index=img.anchor, alt=img.alt),
                )
            )
        return out

    files = iter_files(prop_value)
    placements = plan_placements(
        cand.extracted.body,
        cand.extracted.image_hints,
        image_count=len(files),
        fallback_alt_prefix=cand.title,
    )
    return [
        (target_filename(slug, n, f.url, f.name), download(f.url), p)
        for n, (f, p) in enumerate(zip(files, placements, strict=True), start=1)
    ]


def mark_error(cfg: Config, notion: Any, page_id: str) -> None:
    """실패한 행을 '발행 오류'로 표시합니다. 상태 옵션이 없으면 조용히 넘어갑니다."""
    if not cfg.notion.status_error:
        return
    try:
        notion.update_page(
            page_id,
            {cfg.notion.prop("status"): napi.write_status(cfg.notion.status_error)},
        )
    except Exception as exc:
        log.warning(
            "'%s' 상태로 바꾸지 못했습니다. 플래너 진행 상황에 해당 옵션이 있는지 확인해 주세요: %s",
            cfg.notion.status_error,
            exc,
        )


class PublishError(RuntimeError):
    """발행처와 무관한 발행 단계 오류 (plan.json 누락 등)."""


# ------------------------------------------------------------------ 오케스트레이터


class Publisher:
    def __init__(
        self,
        cfg: Config,
        secrets: Secrets | None = None,
        *,
        dry_run: bool = False,
        draft: bool = False,
        plan_root: Path | None = None,
        notion: NotionClient | None = None,
        wp: WordPressClient | None = None,
    ):
        if secrets is None and (notion is None or wp is None):
            raise ValueError("secrets 없이 만들려면 notion·wp 클라이언트를 모두 넘겨야 합니다.")

        self.cfg = cfg
        self.dry_run = dry_run
        # 임시저장 모드: 워드프레스에 초안까지 만들고 Rank Math 까지 채우되
        # 공개하지 않고, 노션 상태도 건드리지 않습니다.
        self.draft = draft
        # plan.json 이 있는 작업 폴더. 있으면 검수된 ALT·배치를 그대로 씁니다.
        self.plan_root = plan_root
        self.notion = notion or NotionClient(secrets.notion_token, cfg.notion)  # type: ignore[union-attr]

        if wp is None:
            # 고객사마다 워드프레스 계정이 다릅니다. 주소에서 뽑은 키로 그 고객사
            # 전용 환경변수를 먼저 찾고, 없으면 공용 값으로 물러납니다.
            user, password = wp_credentials(cfg.wordpress.base_url, secrets)  # type: ignore[arg-type]
            log.debug(
                "%s 자격증명 키: %s", cfg.client, credential_key(cfg.wordpress.base_url) or "(없음)"
            )
            wp = WordPressClient(cfg.wordpress, user, password)
        self.wp = wp
        self.runlog = RunLogger(cfg.run_log, cfg.client, self.notion)
        self.tail = load_tail(cfg.client)
        # 테마가 대표 이미지를 글 상단에 직접 찍는 고객사는 본문 맨 위에 또 넣지 않습니다.
        self.theme_shows_featured = theme_mod.shows_featured_image(cfg.client)
        # 글 작성자. 지정이 없거나 작업 계정이면 발행하지 않습니다(authors.py).
        self.author = authors_mod.load(cfg.client)
        self.author_id: int | None = None
        self.author_resolved = False
        self.author_warning = ""
        # 글 끝 '참고 자료'·'관련 글' 줄에 링크를 거는 규칙. 파일이 없으면 None.
        self.links = load_links(cfg.client)
        self._related_resolver = None
        self.routing = load_routing(cfg.client)

    # -------------------------------------------------------------------- 실행

    def log_abort(self, exc: BaseException) -> None:
        """고객사 실행이 통째로 중단된 것을 로그에 남깁니다.

        이 호출이 또 실패해도 다른 고객사 처리를 막지 않습니다.
        """
        try:
            self.runlog.write([], summary=summarize_abort(str(exc)))
        except Exception:  # noqa: BLE001 - 로그 쓰기는 부가 기능입니다.
            log.warning("'%s' 실행 중단을 로그에 남기지 못했습니다.", self.cfg.client)

    def run(self) -> list[Outcome]:
        started = time.monotonic()

        # 브리지가 없어도 발행은 계속합니다. 고객사 서버가 플러그인 설치를
        # 막아 넣지 못하는 곳이 있어서, 그런 곳은 브리지가 하던 일만 빼고
        # 돕니다. 사람이 설정할 값은 없습니다 — 사이트가 알려 주는 대로 갈립니다.
        self.bridge = self.wp.bridge_ping(required=False) is not None
        if not self.bridge:
            log.warning("%s: %s", self.cfg.client, BRIDGE_MISSING_NOTE)

        on = today_kst()
        log.info("기준 날짜 %s (Asia/Seoul) · 대상 플래너 %s", on, self.cfg.client)

        outcomes: list[Outcome] = []
        for cand in iter_candidates(self.cfg, self.notion, on=on):
            if not cand.ok:
                outcomes.append(skipped_outcome(cand))
                continue
            if not self.author_resolved:
                # 글을 만들기 전에 한 번 정합니다. Growth 밖에 없어도 멈추지 않고,
                # 이유를 경고로 남겨 각 글의 로그에 붙입니다.
                choice = authors_mod.resolve(self.wp, self.author, self.cfg.client)
                self.author_id, self.author_warning = choice.user_id, choice.warning
                self.author_resolved = True
            outcomes.append(self._publish(cand))

        # --dry-run 은 아무것도 하지 않았고, --draft 는 공개하지도 노션을 건드리지도
        # 않았으므로 운영 로그에 남기지 않습니다.
        if not self.dry_run and not self.draft:
            self.runlog.write(
                outcomes,
                note="" if self.bridge else BRIDGE_MISSING_NOTE,
                duration_min=(time.monotonic() - started) / 60,
            )

        return outcomes

    # -------------------------------------------------------------------- 준비

    def prepare(self, root: Path) -> list[Outcome]:
        """발행 대상 원고의 이미지를 내려받고 plan.json 을 만듭니다.

        스크립트는 이미지를 볼 수 없으므로, 여기까지만 하고 ALT 는 비워 둡니다.
        이어서 사람이나 루틴 안의 Claude 가 이미지를 보고 채웁니다.
        """
        on = today_kst()
        log.info("준비 · 기준 날짜 %s (Asia/Seoul) · %s", on, self.cfg.client)

        outcomes: list[Outcome] = []
        videos = None
        for cand in iter_candidates(self.cfg, self.notion, on=on):
            if not cand.ok:
                outcomes.append(skipped_outcome(cand))
                continue

            try:
                if videos is None:
                    videos = self._video_candidates()
                outcomes.append(
                    prepare_page(
                        self.cfg, cand, root,
                        video_candidates=videos,
                        route=self._prepare_route(cand),
                    )
                )
            except Exception as exc:
                log.error("준비 실패 [%s] %s", cand.title[:40], exc)
                outcomes.append(
                    Outcome(page_id=cand.page_id, title=cand.title, error=str(exc))
                )

        # 준비 단계는 보통 뒤이어 --plan 이 돌면서 로그를 남깁니다. 다만 대상이 0건이면
        # --plan 을 돌릴 일이 없어 그날 기록이 통째로 비므로, 그 경우만 여기서 남깁니다.
        if not any(o.prepared for o in outcomes):
            self.runlog.write(outcomes, note="준비 단계에서 발행 대상 없음")

        return outcomes

    def _prepare_route(self, cand: Candidate) -> Route | None:
        """준비 단계에서 미리 정해 보는 행선지. 실패해도 준비는 계속합니다.

        분류를 골라야 하는 원고면 후보와 첫 제안이 plan.json 에 들어가고,
        Claude 가 원고를 읽고 확정합니다. 발행 단계가 같은 판단을 다시 합니다.
        """
        try:
            return self._route_candidate(cand)
        except WordPressError as exc:
            log.warning("행선지를 미리 정하지 못했습니다 [%s]: %s", cand.title[:40], exc)
            return None

    # ------------------------------------------------------------------ 단건 발행

    def _related(self):
        """'관련 글' 항목을 이 고객사의 게재완료 글로 잇는 함수. 회차당 한 번만 만듭니다."""
        if not (self.links and self.links.related):
            return None
        if self._related_resolver is None:
            nc = self.cfg.notion
            self._related_resolver = make_related_resolver(
                self.notion.query_planner(),
                title_prop=nc.prop("title"),
                url_prop=nc.prop("url"),
                status_prop=nc.prop("status"),
                done=nc.status_done,
                site=self.cfg.wordpress.base_url,
            )
        return self._related_resolver

    def _target_for_board(self, board: str) -> Target:
        """플래너의 게시판(홈페이지 대분류 메뉴 이름) → 워드프레스 글 종류.

        `posttypes/<고객사>.json` 에 적어 둔 대응이 있으면 그것을 씁니다. 없으면
        사이트의 글 종류 중 이름이 맞는 것을 찾습니다('법률백과' ↔ '법률 백과사전').
        그것도 없으면 일반 글입니다.
        """
        target = target_for(self.routing, board)
        if not target.is_default or not (board or "").strip():
            return target
        found = self.wp.find_target_for_board(board)
        if found is None:
            return target
        log.info("게시판 '%s' → '%s'(%s) 글 종류로 올립니다", board, found.label, found.rest_base)
        return found

    def _route(
        self,
        target: Target,
        category_name: str,
        *,
        chosen: str = "",
        context: str = "",
    ) -> Route:
        """카테고리(홈페이지 소분류 메뉴 이름)로 실제 워드프레스 분류를 정합니다.

        플래너에는 홈페이지 화면에 보이는 이름을 적습니다. 워드프레스 안쪽 분류를
        팀원이 알 필요는 없습니다. 그래서 순서대로 봅니다.

          1. 그 글 종류에 같은 이름의 분류가 있으면 그것.
          2. 일반 글인데 그 이름이 다른 글 종류의 분류면 그쪽으로 옮겨 갑니다
             (비컴·쉬즈메디처럼 대응표 없이 붙인 고객사).
          3. 그래도 없으면 카테고리는 '블로그' 같은 메뉴 이름입니다. 그 글 종류의
             분류 중에서 글 주제에 맞는 것을 고릅니다(_pick_category).

        분류는 새로 만들지 않습니다. 고를 수 없으면 분류 없이 올리고 경고를 남깁니다.
        """
        if not category_name:
            return Route(target, [])

        try:
            found = self.wp.resolve_category(category_name, target=target)
            return Route(target, [found] if found is not None else [])
        except WordPressError:
            pass

        if target.is_default:
            discovered = self.wp.find_target_for_category(category_name)
            if discovered is not None:
                elsewhere, category_id = discovered
                note = (
                    f"'{category_name}' 은 일반 카테고리에 없고 "
                    f"'{elsewhere.label}'({elsewhere.rest_base}) 글 종류의 분류라, "
                    f"그쪽에 올렸습니다."
                )
                log.info(note)
                return Route(elsewhere, [category_id], warning=note)

        return self._pick_category(target, category_name, chosen=chosen, context=context)

    def _pick_category(
        self, target: Target, menu_name: str, *, chosen: str, context: str
    ) -> Route:
        """메뉴 이름이 분류가 아닐 때, 그 글 종류의 분류 중에서 하나를 고릅니다.

        루틴에서는 준비 단계가 plan.json 에 후보(category_choices)를 적어 두고,
        Claude 가 원고를 읽고 하나를 고릅니다(category). plan.json 이 없으면
        제목·키워드에서 맞는 분류를 찾고, 애매하면 비워 둡니다.
        """
        terms = self.wp.list_categories(target=target)
        where = target.label or ("일반 글" if target.is_default else target.rest_base)
        choices = sorted(terms)

        if not terms:
            log.info("'%s' 에는 분류가 없어 분류 없이 올립니다", where)
            return Route(target, [])

        same = same_name(menu_name, terms)
        if same is not None:
            log.info("카테고리 '%s' → '%s' 분류 (띄어쓰기·기호만 다름)", menu_name, same)
            return Route(target, [terms[same]])

        warning = ""
        if chosen:
            if chosen in terms:
                log.info("카테고리 '%s' 는 메뉴 이름 — 고른 분류 '%s'", menu_name, chosen)
                return Route(target, [terms[chosen]], choices=choices, picked=chosen)
            warning = (
                f"plan.json 에서 고른 분류 '{chosen}' 가 '{where}' 에 없어 다시 골랐습니다. "
            )

        pick = guess(terms, context)
        if pick is not None:
            log.info("카테고리 '%s' 는 메뉴 이름 — 글 주제로 '%s' 분류를 골랐습니다", menu_name, pick)
            return Route(
                target, [terms[pick]], warning=warning.strip(), choices=choices, picked=pick
            )

        return Route(
            target,
            [],
            warning=(
                warning
                + f"카테고리 '{menu_name}' 에 맞는 분류를 '{where}' 에서 고르지 못해 "
                f"분류 없이 올렸습니다. 있는 분류: {', '.join(choices)}"
            ),
            choices=choices,
        )

    def _planned_category(self, page_id: str) -> str:
        """plan.json 에서 Claude 가 고른 분류. 없으면 빈 문자열."""
        if self.plan_root is None:
            return ""
        directory = plan_dir_for(self.plan_root, page_id)
        if not (directory / PLAN_FILENAME).exists():
            return ""
        try:
            return PagePlan.load(directory).category.strip()
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    def _route_candidate(self, cand: Candidate, *, chosen: str = "") -> Route:
        """원고 한 편이 어느 글 종류의 어느 분류로 갈지."""
        nc = self.cfg.notion

        def prop(key: str) -> dict[str, Any] | None:
            return cand.props.get(nc.prop(key))

        category = napi.read_select(prop("category"))
        category_name = self.cfg.wordpress.category_map.get(
            category, category or self.cfg.wordpress.default_category
        )
        target = self._target_for_board(napi.read_select(prop("board")))
        context = " ".join(
            [
                cand.title,
                napi.read_text(prop("meta_title")),
                napi.read_text(prop("keywords")),
                napi.read_text(prop("meta_description")),
            ]
        )
        return self._route(target, category_name, chosen=chosen, context=context)

    def _publish(self, cand: Candidate) -> Outcome:
        nc = self.cfg.notion
        out = Outcome(page_id=cand.page_id, title=cand.title)
        if self.author_warning:
            out.warnings.append(self.author_warning)

        def prop(key: str) -> dict[str, Any] | None:
            return cand.props.get(nc.prop(key))

        slug = napi.read_text(prop("slug")).strip()
        meta_title = napi.read_text(prop("meta_title")).strip()
        meta_desc = napi.read_text(prop("meta_description")).strip()
        keywords = napi.read_text(prop("keywords")).strip()

        try:
            # 0) 어디에 올릴지부터 확정합니다. 중복 확인·슬러그 확인이 모두
            #    글 종류마다 따로이므로, 이것이 먼저 정해져야 합니다.
            #    게시판·카테고리는 홈페이지 메뉴 이름이고, 실제 분류는 여기서 정합니다.
            route = self._route_candidate(cand, chosen=self._planned_category(cand.page_id))
            target, category_ids = route.target, route.category_ids
            if route.warning:
                out.warnings.append(route.warning)

            # 1) 이미 발행된 적이 있는지 — 하루 두 번 도는 구조라 중복 방지가 필수입니다.
            #    브리지가 없으면 노션 ID 를 글에 심어 둘 수 없으므로 슬러그로 찾습니다.
            existing = (
                self.wp.lookup_by_notion_id(cand.page_id)
                if self.bridge
                else self.wp.lookup_by_slug(slug)
            )
            post_id: int | None = None

            if existing.get("found"):
                if existing.get("status") == "publish":
                    log.info("이미 발행됨, 건너뜀: %s", cand.title[:40])
                    out.skipped = True
                    out.reasons = [
                        "이미 발행된 원고 "
                        + ("(워드프레스에 노션 페이지 ID가 남아 있음)" if self.bridge
                           else "(같은 슬러그의 글이 워드프레스에 이미 있음)")
                    ]
                    out.link = existing.get("link", "")
                    out.post_id = existing.get("post_id")
                    return out
                # 지난 회차에 초안까지만 만들어졌다면 이어서 진행합니다.
                post_id = int(existing["post_id"])
                log.info(
                    "남아 있는 초안을 %s (post %s)",
                    "다시 씁니다" if self.draft else "이어서 발행합니다",
                    post_id,
                )

            if self.dry_run:
                out.reasons = ["dry-run — 실제 발행하지 않음"]
                out.skipped = True
                return out

            # 2) 이미지 업로드.
            #    plan.json 이 있으면 미리 내려받아둔 파일과 사람이 검수한 ALT를 씁니다.
            #    없으면 지금 노션에서 내려받고 원고의 ALT 가이드를 폴백으로 씁니다.
            assert cand.extracted is not None
            page_plan = self._load_plan(cand.page_id)

            thumb_name, thumb_bytes, thumb_alt = self._thumbnail_source(
                prop("thumbnail"), page_plan, slug, meta_title or cand.title
            )
            thumb = self.wp.upload_media(thumb_name, thumb_bytes, alt=thumb_alt)

            body = list(cand.extracted.body)
            uploaded: list[tuple[Placement, int, str]] = []

            for n, (name, data, placement) in enumerate(
                self._body_image_sources(prop("body_images"), page_plan, cand, slug), start=1
            ):
                media = self.wp.upload_media(name, data, alt=placement.alt)
                uploaded.append((placement, media.id, media.url))
                log.debug("이미지 %d → %s (%s)", n, media.url, placement.alt[:30])

            if uses_hero_image(self.cfg, cand.props):
                if self.theme_shows_featured:
                    log.info("테마가 대표 이미지를 글 상단에 찍으므로 본문 맨 위에는 넣지 않습니다")
                else:
                    uploaded.insert(0, (Placement(index=0, alt=thumb_alt), thumb.id, thumb.url))
                    log.info("썸네일을 본문 맨 위에 재사용합니다 (재업로드 없음)")

            for offset, (placement, media_id, media_url) in enumerate(uploaded):
                body.insert(
                    placement.index + offset,
                    image_block(url=media_url, media_id=media_id, alt=placement.alt),
                )

            # 검수 단계에서 고른 영상이 있으면 그 자리에 끼워 넣습니다.
            # 고르지 않았으면 아무것도 넣지 않습니다 — 주제가 어긋나는 영상을
            # 억지로 붙이는 것보다 없는 편이 낫습니다.
            video = page_plan.video if page_plan else None
            if video and video.url.strip():
                url = video.url.strip()
                at = video.anchor if video.anchor >= 0 else len(body) // 2
                at = max(0, min(at + len(uploaded), len(body)))

                # 고른 주소가 후보 목록에 없으면 옮겨 적다 틀렸을 가능성이 큽니다
                # (I/l 처럼 헷갈리는 글자). 막지는 않되 눈에 띄게 남깁니다.
                known = {video_id_of(c.url) for c in page_plan.video_candidates}
                if known and video_id_of(url) not in known:
                    out.warnings.append(f"고른 영상이 후보 목록에 없습니다 — 주소를 옮겨 적다 틀렸는지 확인하세요: {url}")

                # 퍼가기가 막힌 영상은 embed 로 넣으면 빈 상자만 남습니다. 후보 단계에서
                # 이미 표시된 영상이면 바로 링크로, 아니면 유튜브에 먼저 물어보고 안 되면
                # 같은 자리에 링크로 넣습니다.
                flagged = {video_id_of(c.url) for c in page_plan.video_candidates if not c.embeddable}
                link_only = video_id_of(url) in flagged or embeddable(url) is False
                body.insert(at, video_block(url=url, note=video.note, link_only=link_only))
                if link_only:
                    out.warnings.append(f"영상이 임베드를 허용하지 않아 링크로 넣었습니다 (채널에서 '퍼가기 허용'을 켜면 임베드됩니다): {url}")
                    log.warning("임베드 불가 영상 → 링크로 대체: %s", url)
                else:
                    log.info("영상을 본문에 넣었습니다: %s", url)

            # 글 끝 '참고 자료'·'관련 글' 줄에 링크를 겁니다. 원고는 글자로만 쓰고,
            # 지금까지는 사람이 발행 뒤 손으로 걸어 빠지거나 엇나갔습니다. 규칙 파일이
            # 없는 고객사는 그대로 지나갑니다.
            body, link_warnings = apply_links(body, self.links, resolve_related=self._related())
            out.warnings.extend(link_warnings)

            content = render(
                body,
                RenderOptions(
                    spacer_height=self.cfg.render.spacer_height,
                    spacer_before_headings=self.cfg.render.spacer_before_headings,
                    center_tables=self.cfg.render.center_tables,
                ),
            )

            # 고객사에 따라 글 맨 아래에 늘 같은 블록이 붙습니다(의료진 프로필 등).
            # 원고와 무관한 것이라 원고 생성이 아니라 여기서 붙입니다.
            content = append_tail(content, self.tail, napi.read_select(prop("type")))

            # 3) 슬러그 충돌 확인. 방치하면 워드프레스가 말없이 -2 를 붙입니다.
            if post_id is None and self.wp.slug_taken(slug, target=target):
                raise WordPressError(
                    f"슬러그 '{slug}' 가 이미 사용 중입니다. 플래너에서 슬러그를 바꿔 주세요."
                )

            # 4) 먼저 초안으로 만듭니다. SEO 기입까지 끝난 뒤에 공개합니다.
            if post_id is None:
                post = self.wp.create_post(
                    title=cand.title,
                    content=content,
                    slug=slug,
                    status="draft",
                    categories=category_ids,
                    featured_media=thumb.id,
                    author=self.author_id,
                    target=target,
                )
                post_id = post.id
                out.post_id = post_id

                # 노션 페이지 ID를 곧바로 각인해 둡니다. 이후 단계가 실패해도
                # 다음 회차가 이 초안을 찾아내 이어서 진행합니다.
                # 브리지가 없으면 각인할 수 없고, 대신 슬러그가 그 몫을 합니다.
                if self.bridge:
                    self.wp.apply_seo(post_id, {"notion_page_id": cand.page_id})
            else:
                out.post_id = post_id
                self.wp.update_post(
                    post_id,
                    {
                        "title": cand.title,
                        "content": content,
                        "slug": slug,
                        "categories": category_ids,
                        "featured_media": thumb.id,
                        # 작성자를 못 정한 사이트(사용자 API 막힘)는 기존 작성자를 그대로 둡니다.
                        **({"author": self.author_id} if self.author_id else {}),
                    },
                    target=target,
                )

            guessed_permalink = f"{self.cfg.wordpress.base_url.rstrip('/')}/{slug}/"
            published_iso = datetime.now(KST).isoformat(timespec="seconds")

            # FAQ 섹션이 있는데 문답을 하나도 못 뽑았다면 형식이 어긋난 것입니다.
            # BlogPosting 은 정상이라 발행 자체는 성공하고, FAQ 스키마만 조용히
            # 빠집니다. 막지는 않되 반드시 눈에 띄게 남깁니다.
            if has_faq_heading(cand.extracted.body) and not extract_faqs(cand.extracted.body):
                warning = (
                    "원고에 FAQ 섹션이 있는데 문답을 뽑지 못해 FAQ 스키마가 빠졌습니다. "
                    "질문이 FAQ 제목보다 한 단계 깊은 헤딩인지 확인해 주세요"
                )
                out.warnings.append(warning)
                log.warning("[%s] %s", cand.title[:40], warning)

            def seo_payload(permalink: str) -> dict[str, Any]:
                return {
                    "notion_page_id": cand.page_id,
                    "rank_math_title": meta_title,
                    "rank_math_description": meta_desc,
                    "rank_math_focus_keyword": keywords,
                    "schema_mode": self.cfg.wordpress.schema_mode,
                    "schemas": build_schemas(
                        body=cand.extracted.body,  # type: ignore[union-attr]
                        headline=meta_title or cand.title,
                        description=meta_desc,
                        permalink=permalink,
                        published_iso=published_iso,
                        image_url=thumb.url,
                        keywords=keywords,
                        publisher_name=self.cfg.wordpress.publisher_name,
                        publisher_logo=self.cfg.wordpress.publisher_logo,
                        author_name=self.cfg.wordpress.author_name,
                    ),
                }

            # 5) Rank Math — 가이드 ⑤ 에 해당하는 부분. 공개 전에 채워둡니다.
            if self.bridge:
                self.wp.apply_seo(post_id, seo_payload(guessed_permalink))
            else:
                out.warnings.append(
                    "브리지 플러그인이 없어 Rank Math 메타(메타타이틀·메타디스크립션·"
                    "포커스 키워드)와 스키마를 기입하지 못했습니다. 워드프레스에서 "
                    "직접 채워 주세요"
                )

            out.edit_link = (
                f"{self.cfg.wordpress.base_url.rstrip('/')}"
                f"/wp-admin/post.php?post={post_id}&action=edit"
            )

            # 임시저장 모드는 여기서 멈춥니다.
            # 글은 초안으로 남고, 노션 상태도 '컨펌 진행 중' 그대로 둡니다.
            if self.draft:
                out.drafted = True
                out.link = guessed_permalink
                log.info("임시저장 완료(비공개): %s → %s", cand.title[:40], out.edit_link)
                return out

            # 6) 공개.
            published = self.wp.update_post(post_id, {"status": "publish"}, target=target)
            out.link = published.link or guessed_permalink
            out.published = True

            # 6b) 고유주소 설정에 따라 실제 주소가 추측과 다를 수 있습니다.
            #     그 경우 스키마의 @id·url 이 어긋나므로 진짜 주소로 다시 써줍니다.
            #     (mu-plugin 이 매번 기존 스키마를 비우고 다시 쓰므로 중복되지 않습니다.)
            if (
                self.bridge
                and out.link
                and out.link.rstrip("/") != guessed_permalink.rstrip("/")
            ):
                log.info("고유주소가 예상과 달라 스키마를 실제 주소로 보정합니다: %s", out.link)
                self.wp.apply_seo(post_id, seo_payload(out.link))

            # 7) 노션 되돌려 쓰기 (요구사항 3번).
            self.notion.update_page(
                cand.page_id,
                {
                    nc.prop("status"): napi.write_status(nc.status_done),
                    nc.prop("url"): napi.write_url(out.link),
                },
            )

            log.info("발행 완료: %s → %s", cand.title[:40], out.link)
            return out

        except Exception as exc:
            out.error = str(exc)
            log.error("발행 실패 [%s] %s", cand.title[:40], exc)
            self._mark_error(cand.page_id)
            return out

    # ------------------------------------------------------- 이미지 출처 결정

    def _video_candidates(self) -> list[VideoCandidate]:
        """고객사 채널의 영상 목록. 채널이 없거나 조회에 실패하면 빈 목록입니다."""
        channel = self.cfg.wordpress.youtube_channel
        if not channel:
            return []

        videos = list_videos(channel, key=youtube_key())
        if videos:
            log.info("유튜브 영상 후보 %d개를 담았습니다", len(videos))
        return [
            VideoCandidate(title=v.title, url=v.url, published=v.published, embeddable=v.embeddable)
            for v in videos
        ]

    def _load_plan(self, page_id: str) -> PagePlan | None:
        try:
            return load_plan(self.plan_root, page_id)
        except PublishError as exc:
            raise WordPressError(str(exc)) from exc

    def _thumbnail_source(self, prop_value, plan, slug, default_alt):
        return thumbnail_source(prop_value, plan, self.plan_root, slug, default_alt)

    def _body_image_sources(self, prop_value, plan, cand, slug):
        return body_image_sources(prop_value, plan, self.plan_root, cand, slug)

    def _mark_error(self, page_id: str) -> None:
        # 임시저장 테스트는 노션을 일절 건드리지 않습니다.
        if self.dry_run or self.draft:
            return
        mark_error(self.cfg, self.notion, page_id)


def summarize(outcomes: list[Outcome]) -> str:
    published = [o for o in outcomes if o.published]
    drafted = [o for o in outcomes if o.drafted]
    prepared = [o for o in outcomes if o.prepared]
    failed = [o for o in outcomes if o.error]
    skipped = [o for o in outcomes if o.skipped]

    if prepared:
        headline = f"준비 {len(prepared)}건"
    elif drafted and not published:
        headline = f"임시저장 {len(drafted)}건"
    else:
        headline = f"발행 {len(published)}건"
    lines = [
        f"{headline} · 실패 {len(failed)}건 · 대기/제외 {len(skipped)}건",
        "",
    ]

    for o in prepared:
        lines.append(f"  📥 {o.title[:50]}\n     {o.plan_path}")
    for o in published:
        lines.append(f"  ✅ {o.title[:50]}\n     {o.link}")
    for o in drafted:
        lines.append(
            f"  📝 {o.title[:50]}  (임시저장, 비공개)\n"
            f"     편집: {o.edit_link}"
        )
    for o in failed:
        lines.append(f"  ❌ {o.title[:50]}\n     {o.error}")

    for o in outcomes:
        for warning in o.warnings:
            lines.append(f"  ⚠️ {o.title[:50]}\n     {warning}")

    # 발행 직전까지 갔다가 걸린 것만 보여줍니다. 아직 작성 중인 행까지 나열하면
    # 로그가 길어져서 정작 봐야 할 것이 묻힙니다.
    near_miss = [
        o
        for o in skipped
        if o.reasons and not any("진행 상황이" in r or "유형이" in r for r in o.reasons)
    ]
    for o in near_miss:
        lines.append(f"  ⏸ {o.title[:50]}\n     {'; '.join(o.reasons)}")

    if prepared:
        lines += [
            "",
            "이미지를 내려받고 plan.json 을 만들었습니다. 아직 아무것도 발행하지 않았습니다.",
            "각 plan.json 의 images[].alt 를 채운 뒤 --plan 으로 다시 실행하세요.",
        ]

    if drafted:
        lines += [
            "",
            "임시저장한 글은 공개되지 않았고 노션도 그대로입니다.",
            "확인 후 --draft 없이 다시 돌리면 이 초안이 그대로 공개됩니다.",
            "버리려면 워드프레스에서 초안을 삭제하세요.",
        ]

    return "\n".join(lines)
