"""오케스트레이터 종단 검증 — 네트워크 없이 가짜 클라이언트로 돌립니다.

특히 확인하려는 것:
  · 발행 순서가 '초안 → 노션 ID 각인 → SEO → 공개' 인가
  · 하루 두 번 돌아도 같은 원고가 두 번 나가지 않는가
  · 중간에 실패하면 공개되지 않고 '발행 오류'로 표시되는가
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import notionwp.publish as publish_mod
from fixtures import sample_page
from notionwp.publish import Publisher
from notionwp.wordpress import Media, Post, WordPressError
from test_gate_schema import CONFIG, complete_page

#: 가짜 워드프레스가 돌려주는 주소. 설정의 base_url 을 따라가야
#: 고객사 도메인이 바뀌어도 테스트가 같이 흔들리지 않습니다.
BASE = CONFIG.wordpress.base_url.rstrip("/")


class FakeNotion:
    def __init__(self, pages, blocks):
        self.config = CONFIG.notion
        self._pages = pages
        self._blocks = blocks
        self.updates: list[tuple[str, dict]] = []
        self.created: list[tuple[str, dict]] = []

    def query_planner(self):
        return self._pages

    def fetch_blocks(self, page_id, depth=0):
        return self._blocks

    def update_page(self, page_id, properties):
        self.updates.append((page_id, properties))
        return {}

    def create_page(self, database_id, properties):
        self.created.append((database_id, properties))
        return {}


class FakeWordPress:
    def __init__(self, *, existing=None, fail_on: str = ""):
        self.calls: list[str] = []
        self.posts: dict[int, dict] = {}
        self.seo: dict[int, dict] = {}
        self.media: list[dict] = []
        self._existing = existing or {"found": False}
        self._fail_on = fail_on
        self._next_id = 100
        #: 브리지가 없는 고객사(웹방화벽이 플러그인 설치를 막는 곳)를 흉내냅니다.
        self.bridge_installed = True
        self.by_slug: dict[str, dict] = {}

    def _maybe_fail(self, name: str):
        self.calls.append(name)
        if self._fail_on == name:
            raise WordPressError(f"의도적 실패: {name}")

    def bridge_ping(self, *, required=True):
        self._maybe_fail("ping")
        if not self.bridge_installed:
            if required:
                raise WordPressError("브리지 없음")
            return None
        return {"ok": True}

    def lookup_by_notion_id(self, notion_page_id):
        self._maybe_fail("lookup")
        return self._existing

    def lookup_by_slug(self, slug):
        self._maybe_fail("lookup_by_slug")
        return self.by_slug.get(slug, {"found": False})

    def upload_media(self, filename, data, alt=""):
        self._maybe_fail("upload_media")
        self._next_id += 1
        self.media.append({"filename": filename, "alt": alt, "id": self._next_id})
        return Media(id=self._next_id, url=f"{BASE}/uploads/{filename}")

    def slug_taken(self, slug, *, target=None):
        self._maybe_fail("slug_taken")
        return False

    def resolve_category(self, name, *, target=None):
        self._maybe_fail("resolve_category")
        return 7 if name else None

    def find_target_for_board(self, board):
        return None

    def find_target_for_category(self, name):
        return None

    def list_categories(self, *, target=None):
        self._maybe_fail("list_categories")
        return {"테스트": 7}

    # 작업 계정(Growth, id 2) 외에 저자로 쓸 수 있는 사용자 한 명(id 1)이 있는 사이트.
    USERS = [
        {"id": 2, "name": "Growth", "slug": "growth-team"},
        {"id": 1, "name": "테스트 저자", "slug": "author"},
    ]

    def current_user(self):
        return self.USERS[0]

    def list_users(self):
        return self.USERS

    def find_user(self, spec):
        return next(
            (u for u in self.USERS if spec in (u["name"], u["slug"], str(u["id"]))), None
        )

    def create_post(self, *, title, content, slug, status, categories=None,
                    featured_media=None, author=None, target=None):
        self._maybe_fail("create_post")
        self._next_id += 1
        self.posts[self._next_id] = {
            "title": title,
            "content": content,
            "slug": slug,
            "status": status,
            "categories": categories,
            "featured_media": featured_media,
            "author": author,
            # 어느 글 종류로 올렸는지. 용어사전 같은 별도 종류를 확인할 때 씁니다.
            "target": getattr(target, "rest_base", "posts"),
            "taxonomy_field": getattr(target, "taxonomy_field", "categories"),
        }
        return Post(id=self._next_id, link="", status=status)

    def update_post(self, post_id, fields, *, target=None):
        self._maybe_fail("update_post")
        self.posts.setdefault(post_id, {}).update(fields)
        slug = self.posts[post_id].get("slug", "x")
        return Post(
            id=post_id,
            link=f"{BASE}/{slug}/",
            status=self.posts[post_id].get("status", "draft"),
        )

    def apply_seo(self, post_id, payload):
        self._maybe_fail("apply_seo")
        self.seo.setdefault(post_id, {}).update(payload)
        return {"ok": True}


def download_stub(url, session=None):
    return b"\x89PNG\r\n\x1a\n fake"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    monkeypatch.setattr(publish_mod, "download", download_stub)
    monkeypatch.setattr(publish_mod, "today_kst", lambda: __import__("datetime").date(2026, 8, 12))


def build(wp, pages=None, blocks=None, dry_run=False):
    notion = FakeNotion(pages or [complete_page()], blocks or sample_page())
    return Publisher(CONFIG, dry_run=dry_run, notion=notion, wp=wp), notion


# ------------------------------------------------------------------ 정상 경로


def test_happy_path_publishes_and_writes_back():
    wp = FakeWordPress()
    pub, notion = build(wp)

    outcomes = pub.run()

    assert len(outcomes) == 1
    assert outcomes[0].published
    assert outcomes[0].link == f"{BASE}/melasma-laser-sessions/"

    # 노션에 게재완료 + URL 이 기록되어야 합니다 (요구사항 3번).
    page_id, props = notion.updates[-1]
    assert props["진행 상황"]["status"]["name"] == "게재완료"
    assert props["URL"]["url"] == f"{BASE}/melasma-laser-sessions/"


def test_publish_order_is_draft_then_stamp_then_seo_then_publish():
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    order = [c for c in wp.calls if c in ("create_post", "apply_seo", "update_post")]
    assert order[0] == "create_post"
    assert order[1] == "apply_seo"  # 노션 ID 각인이 SEO 본문보다 먼저
    assert order[-1] == "update_post"  # 공개는 맨 마지막

    post_id = next(iter(wp.posts))
    assert wp.posts[post_id]["status"] == "publish"


def test_first_seo_call_stamps_notion_id():
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    post_id = next(iter(wp.posts))
    assert wp.seo[post_id]["notion_page_id"] == "e2868fa2-06ff-8387-a4ce-018c082c51d5"


def test_rank_math_fields_and_schemas_are_sent():
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    payload = wp.seo[next(iter(wp.posts))]
    assert payload["rank_math_title"] == "기미 레이저 횟수 | 클리어톤의원"
    assert payload["rank_math_description"].startswith("기미 레이저 횟수는")
    assert payload["rank_math_focus_keyword"].startswith("기미 레이저 횟수")
    assert [s["@type"] for s in payload["schemas"]] == ["BlogPosting", "FAQPage"]


def test_images_uploaded_with_slug_names_and_guide_alts():
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    names = [m["filename"] for m in wp.media]
    assert names[0] == "melasma-laser-sessions-thumbnail.png"
    assert names[1:] == ["melasma-laser-sessions-1.jpg", "melasma-laser-sessions-2.jpg"]

    alts = [m["alt"] for m in wp.media[1:]]
    assert alts[0] == "기미 레이저 치료 회차를 상담하는 진료 장면"
    assert all(alts), "ALT 없는 이미지가 있으면 안 됩니다"


def test_thumbnail_is_set_as_featured_media():
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    post = wp.posts[next(iter(wp.posts))]
    assert post["featured_media"] == wp.media[0]["id"]


def test_body_excludes_guide_and_review_sections():
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    content = wp.posts[next(iter(wp.posts))]["content"]
    for banned in ("기획안입니다", "작성 메타 정보", "구조화 제안", "셀프 점검", "사용자 확인 요청"):
        assert banned not in content
    assert "핵심 포인트 7가지" in content
    assert content.count("<!-- wp:image") == 2


# ------------------------------------------------------------------ 중복 방지


def test_already_published_is_skipped():
    wp = FakeWordPress(
        existing={
            "found": True,
            "post_id": 55,
            "status": "publish",
            "link": f"{BASE}/melasma-laser-sessions/",
        }
    )
    pub, notion = build(wp)

    outcomes = pub.run()

    assert outcomes[0].skipped
    assert not outcomes[0].published
    assert "create_post" not in wp.calls
    assert notion.updates == []


def test_leftover_draft_is_resumed_not_duplicated():
    wp = FakeWordPress(existing={"found": True, "post_id": 55, "status": "draft", "link": ""})
    pub, _ = build(wp)

    outcomes = pub.run()

    assert outcomes[0].published
    assert "create_post" not in wp.calls  # 새로 만들지 않고 기존 초안을 씁니다
    assert wp.posts[55]["status"] == "publish"


# --------------------------------------------------------------------- 실패 처리


def test_failure_before_publish_leaves_post_unpublished_and_marks_error():
    wp = FakeWordPress(fail_on="apply_seo")
    pub, notion = build(wp)

    outcomes = pub.run()

    assert not outcomes[0].published
    assert "의도적 실패" in outcomes[0].error

    post_id = next(iter(wp.posts))
    assert wp.posts[post_id]["status"] == "draft"  # 공개되지 않아야 합니다

    page_id, props = notion.updates[-1]
    assert props["진행 상황"]["status"]["name"] == "발행 오류"


def test_one_failure_does_not_block_other_rows():
    pages = [complete_page(), complete_page()]
    pages[1]["id"] = "another-page-id"

    wp = FakeWordPress()
    original_upload = wp.upload_media
    state = {"n": 0}

    def flaky(filename, data, alt=""):
        state["n"] += 1
        if state["n"] == 1:
            raise WordPressError("첫 번째 업로드 실패")
        return original_upload(filename, data, alt)

    wp.upload_media = flaky
    pub, _ = build(wp, pages=pages)

    outcomes = pub.run()

    assert len(outcomes) == 2
    assert outcomes[0].error
    assert outcomes[1].published


def test_dry_run_touches_nothing():
    wp = FakeWordPress()
    pub, notion = build(wp, dry_run=True)

    outcomes = pub.run()

    assert outcomes[0].skipped
    assert "create_post" not in wp.calls
    assert "upload_media" not in wp.calls
    assert notion.updates == []


def test_slug_collision_is_reported_not_silently_suffixed():
    wp = FakeWordPress()
    wp.slug_taken = lambda slug, **kw: True
    pub, _ = build(wp)

    outcomes = pub.run()

    assert not outcomes[0].published
    assert "슬러그" in outcomes[0].error


# ----------------------------------------------- 브리지 플러그인이 없는 고객사
#
# 고객사 서버의 웹방화벽이 플러그인 설치를 아예 막는 곳이 있습니다(쉬즈메디).
# 그런 곳은 발행을 포기하는 대신, 브리지가 하던 일만 빼고 계속 돕니다.
# 사람이 설정할 값은 없고, 사이트가 ping 에 답하는지로만 갈립니다.


def test_a_site_without_the_bridge_still_publishes():
    wp = FakeWordPress()
    wp.bridge_installed = False
    pub, _ = build(wp)

    outcomes = pub.run()

    assert [o.published for o in outcomes] == [True]
    assert wp.posts, "글은 올라가야 합니다"


def test_without_the_bridge_no_seo_is_written_and_it_is_reported():
    wp = FakeWordPress()
    wp.bridge_installed = False
    pub, _ = build(wp)

    outcomes = pub.run()

    assert wp.seo == {}, "브리지가 없으면 SEO 기입을 시도조차 하지 않습니다"
    # 조용히 빠지면 안 됩니다. 사람이 채워야 한다는 사실이 남아야 합니다.
    assert any("Rank Math" in w for w in outcomes[0].warnings)


def test_without_the_bridge_duplicates_are_caught_by_slug():
    wp = FakeWordPress()
    wp.bridge_installed = False
    wp.by_slug["melasma-laser-sessions"] = {
        "found": True, "status": "publish", "post_id": 7,
        "link": f"{BASE}/melasma-laser-sessions/",
    }
    pub, _ = build(wp)

    outcomes = pub.run()

    assert outcomes[0].skipped
    assert not wp.posts, "이미 있는 글을 또 만들면 안 됩니다"
    assert "슬러그" in outcomes[0].reasons[0]


def test_with_the_bridge_slug_lookup_is_not_used():
    """브리지가 있는 고객사는 지금까지와 똑같이 노션 ID 로 찾습니다."""
    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.run()

    assert "lookup" in wp.calls
    assert "lookup_by_slug" not in wp.calls


def test_a_client_tail_is_appended_to_the_published_content():
    """참포도나무병원 숏폼처럼 글 맨 아래에 늘 같은 블록이 붙는 고객사.

    원고와 무관하게 발행이 붙입니다. 본문 마지막에, 원고 내용 뒤에 와야 합니다.
    """
    from notionwp.tail import Tail

    wp = FakeWordPress()
    pub, _ = build(wp)
    pub.tail = Tail(client="어떤의원", types=["롱폼"],
                    blocks='<!-- wp:block {"ref":2246} /-->')

    pub.run()

    content = next(iter(wp.posts.values()))["content"]
    assert content.rstrip().endswith('<!-- wp:block {"ref":2246} /-->')
    assert "&lt;!-- wp:block" not in content  # 이스케이프되면 안 됩니다


def test_a_client_without_a_tail_publishes_unchanged():
    wp = FakeWordPress()
    pub, _ = build(wp)
    assert pub.tail is None  # 클리어톤의원은 꼬리말 파일이 없습니다
    pub.run()
    assert "wp:block" not in next(iter(wp.posts.values()))["content"]


def test_a_mapped_board_publishes_into_its_own_post_type():
    """비컴성형외과 숏폼처럼 '용어사전' 게시판은 별도 글 종류로 올라갑니다."""
    from notionwp.posttype import Routing, Target

    page = complete_page(**{"게시판": {"type": "select", "select": {"name": "용어사전"}}})
    wp = FakeWordPress()
    pub, _ = build(wp, pages=[page])
    pub.routing = Routing(
        client="어떤의원",
        boards={"용어사전": Target(rest_base="glossary",
                                taxonomy_rest_base="glossary_cat",
                                taxonomy_field="glossary_cat")},
    )

    pub.run()

    post = next(iter(wp.posts.values()))
    assert post["target"] == "glossary"
    assert post["taxonomy_field"] == "glossary_cat"


def test_without_a_mapping_it_stays_an_ordinary_post():
    wp = FakeWordPress()
    pub, _ = build(wp)
    assert pub.routing is None  # 클리어톤의원은 대응표가 없습니다
    pub.run()
    assert next(iter(wp.posts.values()))["target"] == "posts"


# ------------------------------------------------- 글 끝 '참고 자료'·'관련 글' 링크


def test_reference_and_related_lines_are_linked_at_publish(monkeypatch, tmp_path):
    """원고는 글자로만 쓰고, 발행 단계가 링크를 겁니다. 규칙 파일이 있는 고객사만."""
    from fixtures import para
    from notionwp.links import LinkRules

    done_row = complete_page(**{
        "제목": {"type": "title", "title": [{"plain_text": "신경차단술이란? 적응증·효과", "annotations": {}}]},
        "진행 상황": {"type": "status", "status": {"name": "게재완료"}},
        "URL": {"type": "url", "url": f"{BASE}/nerve-block/"},
    })
    done_row["id"] = "11111111-1111-1111-1111-111111111111"

    blocks = sample_page()
    closing = next(i for i, b in enumerate(blocks) if b["type"] == "divider" and i > 10)
    blocks[closing:closing] = [
        para("참고 자료: 대한신경외과학회, 서울아산병원"),
        para("관련 글: 신경차단술 · 없는 글"),
    ]

    wp = FakeWordPress()
    publisher, _ = build(wp, pages=[complete_page(), done_row], blocks=blocks)
    publisher.links = LinkRules(
        client=CONFIG.client,
        references={"대한신경외과학회": "https://www.neurosurgery.or.kr/", "서울아산병원": "https://www.amc.seoul.kr/"},
        related=True,
    )
    outcomes = publisher.run()

    content = next(iter(wp.posts.values()))["content"]
    assert '<a href="https://www.neurosurgery.or.kr/">대한신경외과학회</a>' in content
    assert '<a href="https://www.amc.seoul.kr/">서울아산병원</a>' in content
    assert f'<a href="{BASE}/nerve-block/">신경차단술</a>' in content
    assert "없는 글" not in content
    assert any("없는 글" in w for o in outcomes for w in o.warnings)


def test_clients_without_link_rules_publish_exactly_as_before():
    from fixtures import para

    blocks = sample_page()
    closing = next(i for i, b in enumerate(blocks) if b["type"] == "divider" and i > 10)
    blocks[closing:closing] = [para("참고 자료: 대한신경외과학회")]

    wp = FakeWordPress()
    publisher, _ = build(wp, blocks=blocks)
    publisher.links = None
    publisher.run()

    content = next(iter(wp.posts.values()))["content"]
    assert "참고 자료: 대한신경외과학회" in content
    assert "neurosurgery" not in content
