"""색인 요청 루틴 — 노션·서치콘솔을 가짜로 두고 aside 규칙을 확인합니다."""

from __future__ import annotations

from pathlib import Path

import pytest

from notionwp import gsc
from notionwp import index_run as ir
from notionwp import index_targets as it
from notionwp.gsc import Inspection, LoginError, RequestResult
from notionwp.notion_api import NotionError

PLANNER = "plan1"


def _row(pid, url, index="대기", kind="숏폼", title="글"):
    return {
        "id": pid,
        "properties": {
            "제목": {"type": "title", "title": [{"plain_text": title, "text": {"content": title}}]},
            "URL": {"type": "url", "url": url},
            "색인 요청": {"type": "select", "select": {"name": index} if index else None},
            "유형": {"type": "select", "select": {"name": kind}},
        },
    }


class FakeNotion:
    def __init__(self, rows, *, comments_ok=True, projects=None, blocks=None):
        self.rows = {r["id"]: r for r in rows}
        self.comments: list[dict] = []
        self.old_comments: list[dict] = []  # aside 시절 댓글
        self.updates: list[tuple[str, str]] = []
        self.comments_ok = comments_ok
        self.uploads = 0
        self.projects = projects or [{"id": "proj1", "properties": {"프로젝트 이름": {"type": "title", "title": [{"plain_text": "클리어서울안과"}]}}}]
        self.blocks = blocks or {"proj1": [{"id": PLANNER, "type": "child_database", "child_database": {"title": "피드백 플래너"}, "has_children": False}]}

    def _request(self, method, path, **kw):
        if method == "POST" and path == f"/databases/{it.PROJECTS_DB}/query":
            self.project_filter = kw["json"]["filter"]
            return {"results": self.projects, "has_more": False}
        if method == "GET" and path.startswith("/blocks/"):
            return {"results": self.blocks.get(path.split("/")[2], []), "has_more": False}
        if method == "GET" and path == f"/databases/{PLANNER}":
            return {"properties": {"색인 요청": {"type": "select"}, "URL": {"type": "url"}}}
        if method == "GET" and path.startswith("/pages/"):
            return self.rows[path.split("/")[2]]
        if method == "POST" and path == "/comments":
            if not self.comments_ok:
                raise NotionError("노션 요청 실패 POST /comments: 403 restricted_resource")
            self.comments.append(kw["json"])
            return {}
        if method == "GET" and path == "/comments":
            pid = kw["params"]["block_id"]
            found = [
                {"rich_text": [{"plain_text": c["rich_text"][0]["text"]["content"]}]}
                for c in self.comments + self.old_comments if c["parent"]["page_id"] == pid
            ]
            return {"results": found, "has_more": False}
        raise AssertionError(f"예상 못한 요청 {method} {path}")

    def query_database(self, db_id):
        assert db_id == PLANNER
        return list(self.rows.values())

    def update_page(self, pid, props):
        value = props["색인 요청"]["select"]["name"]
        self.rows[pid]["properties"]["색인 요청"]["select"] = {"name": value}
        self.updates.append((pid, value))
        return {}

    def upload_file(self, data, name, ctype):
        self.uploads += 1
        return "up1"

    def text(self, i=0):
        return self.comments[i]["rich_text"][0]["text"]["content"]

    def add_old_comment(self, pid, text):
        self.old_comments.append({"parent": {"page_id": pid}, "rich_text": [{"text": {"content": text}}]})

    def status(self, pid):
        return self.rows[pid]["properties"]["색인 요청"]["select"]["name"]


class FakeConsole:
    """resources: {(resource): state 또는 callable(url)} · requests: 차례로 돌려줄 요청 결과."""

    def __init__(self, key, script):
        self.key = key
        self.script = script
        self.inspected: list[tuple[str, str]] = []
        self.requested = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def ensure_login(self):
        if self.script.get("login_error", {}).get(self.key):
            raise LoginError("휴대폰 승인 시간 초과")

    def inspect(self, resource, url):
        self.inspected.append((resource, url))
        state = self.script.get("props", {}).get((self.key, resource), "no_access")
        if callable(state):
            state = state(url)
        return Inspection(state, state, "")

    def request_indexing(self):
        self.requested += 1
        queue = self.script.setdefault("requests", {}).setdefault(self.key, [])
        state = queue.pop(0) if queue else "requested"
        return RequestResult(state, state, "")


class Clock:
    def __init__(self):
        self.t = 1_700_000_000.0
        self.slept: list[float] = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def make_runner(tmp_path, notion, script, **kw):
    clock = Clock()
    consoles: dict[str, FakeConsole] = {}

    def factory(key):
        consoles[key] = FakeConsole(key, script)
        return consoles[key]

    runner = ir.Runner(notion, factory, ir.State(tmp_path / "state.json"), sleep=clock.sleep, now=clock.now, **kw)
    return runner, consoles, clock


# ── 대상 찾기 ────────────────────────────────────────────────────────────────


def test_scan_reads_projects_and_filters_rows():
    notion = FakeNotion([
        _row("a", "https://clearseouleye.com/blog/1"),
        _row("b", "https://clearseouleye.com/blog/2", index="완료"),
        _row("c", "https://blog.naver.com/x/1"),
        _row("d", "https://clearseouleye.com/blog/3", kind="네이버 블로그"),
        _row("e", "", index="대기"),
        _row("f", "https://clearseouleye.com/blog/4", index="개수 제한"),
        {**_row("g", "https://clearseouleye.com/blog/5"),
         "properties": {**_row("g", "https://clearseouleye.com/blog/5")["properties"],
                        "게시판": {"type": "select", "select": {"name": "네이버"}}}},
    ])
    projects = it.scan(notion)
    assert notion.project_filter["and"][0]["multi_select"]["contains"] == "Medical"
    assert notion.project_filter["and"][1]["status"]["equals"] == "진행 중"
    planner = projects[0].planners[0]
    assert planner.rows_total == 7
    assert [r.page_id for r in planner.eligible] == ["a", "f"]


def test_planner_found_inside_toggle_and_content_planner_ignored():
    blocks = {
        "proj1": [
            {"id": "cp", "type": "child_database", "child_database": {"title": "콘텐츠 플래너"}, "has_children": False},
            {"id": "tg", "type": "toggle", "has_children": True},
            {"id": "sub", "type": "child_page", "has_children": True},
        ],
        "tg": [{"id": PLANNER, "type": "child_database", "child_database": {"title": "피드백플래너 (자동화용)"}, "has_children": False}],
        "sub": [{"id": "other", "type": "child_database", "child_database": {"title": "피드백 플래너"}, "has_children": False}],
    }
    notion = FakeNotion([], blocks=blocks)
    assert it.find_planners(notion, "proj1") == [(PLANNER, "피드백플래너 (자동화용)")]


def test_project_without_planner_is_reported():
    notion = FakeNotion([], blocks={"proj1": []})
    projects = it.scan(notion)
    assert "피드백 플래너" in projects[0].problem


# ── 속성 규칙 ────────────────────────────────────────────────────────────────


def test_covers_and_candidates():
    assert ir.covers("sc-domain:cheongdam.group", "https://blog.cheongdam.group/a")
    assert not ir.covers("sc-domain:cheongdam.group", "https://notcheongdam.group/a")
    assert ir.covers("https://www.shesmedi.co.kr/blog/", "https://www.shesmedi.co.kr/blog/x")
    assert not ir.covers("https://www.shesmedi.co.kr/blog/", "https://www.shesmedi.co.kr/news/x")
    assert ir.root_domain("www.gemma.co.kr") == "gemma.co.kr"
    assert ir.candidates("https://www.gemma.co.kr/blog/post-1") == [
        "https://www.gemma.co.kr/blog/",
        "https://www.gemma.co.kr/",
        "https://gemma.co.kr/",
        "sc-domain:gemma.co.kr",
    ]


# ── 처리 ─────────────────────────────────────────────────────────────────────


def test_not_indexed_url_is_requested_and_recorded(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/blog/1")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"}}
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert [o.result for o in out] == [ir.DONE_REQUESTED]
    assert consoles["growth"].requested == 1
    assert "medical" not in consoles  # 필요 없는 계정은 열지 않습니다
    assert notion.status("a") == "완료"
    assert notion.text().startswith("[서버 자동 색인 요청] 완료 / 처리시각: ")
    assert "계정: growth@lead-gen.team / 속성: sc-domain:clearseouleye.com / URL: https://clearseouleye.com/blog/1" in notion.text()
    assert notion.text().endswith("\n색인 생성 요청 완료")


def test_already_indexed_is_not_requested(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/blog/1")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "indexed"}}
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert out[0].result == ir.DONE_ALREADY
    assert consoles["growth"].requested == 0
    assert notion.text().endswith("\n이미 색인된 상태 확인, 재요청 생략")


def test_requests_are_spaced_120_seconds(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1"), _row("b", "https://clearseouleye.com/2")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"}}
    runner, consoles, clock = make_runner(tmp_path, notion, script)
    runner.run()
    assert consoles["growth"].requested == 2
    assert clock.slept == [120]


def test_quota_retries_3_then_5_minutes_then_limited(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    script = {
        "props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"},
        "requests": {"growth": ["quota", "quota", "quota"]},
    }
    runner, consoles, clock = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert out[0].result == ir.LIMITED
    assert consoles["growth"].requested == 3
    assert 180 in clock.slept and 300 in clock.slept
    assert notion.status("a") == "개수 제한"


def test_three_quota_failures_stop_the_account_but_not_the_other(tmp_path):
    rows = [_row(c, f"https://clearseouleye.com/{c}") for c in "abcd"] + [_row("m", "https://peakpilateskr.com/p")]
    notion = FakeNotion(rows)
    script = {
        "props": {
            ("growth", "sc-domain:clearseouleye.com"): "not_indexed",
            ("medical", "https://peakpilateskr.com/"): "not_indexed",
        },
        "requests": {"growth": ["quota"] * 9},
    }
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    out = {o.row.page_id: o for o in runner.run()}
    assert consoles["growth"].requested == 9  # 세 URL × 3번, 네 번째 URL 은 시도하지 않음
    assert out["d"].result == ir.LIMITED and notion.status("d") == "개수 제한"
    assert out["m"].result == ir.DONE_REQUESTED
    # 막힌 URL 을 다른 계정으로 돌리지 않습니다
    assert all("clearseouleye" not in u for _, u in consoles["medical"].inspected)


def test_limited_row_is_retried_next_run_first(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1"), _row("b", "https://clearseouleye.com/2", index="개수 제한")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"}}
    runner, _, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert [o.row.page_id for o in out] == ["b", "a"]
    assert notion.status("b") == "완료"


def test_unknown_domain_is_probed_and_learned(tmp_path):
    notion = FakeNotion([_row("a", "https://www.gemma.co.kr/blog/post")])
    script = {"props": {("medical", "sc-domain:gemma.co.kr"): "not_indexed"}}
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert out[0].result == ir.DONE_REQUESTED
    assert ("medical", "sc-domain:gemma.co.kr") in runner.state.properties()
    # 다음 회차는 바로 그 속성으로 갑니다
    assert ir.State(tmp_path / "state.json").lookup("https://gemma.co.kr/x") == ("medical", "sc-domain:gemma.co.kr")


def test_property_missing_in_both_accounts_marks_error(tmp_path):
    notion = FakeNotion([_row("a", "https://nowhere.kr/x")])
    runner, _, _ = make_runner(tmp_path, notion, {})
    out = runner.run()
    assert out[0].result == ir.MISSING
    assert notion.status("a") == "오류"
    assert notion.text().startswith("[서버 자동 색인 요청] 오류 / ")
    assert "\n속성 없음: nowhere.kr이 growth@lead-gen.team 및 medical@lead-gen.team" in notion.text()


def test_login_failure_is_not_property_missing(tmp_path):
    notion = FakeNotion([_row("a", "https://nowhere.kr/x"), _row("b", "https://clearseouleye.com/1")])
    script = {"login_error": {"growth": True}}
    runner, _, _ = make_runner(tmp_path, notion, script)
    out = {o.row.page_id: o for o in runner.run()}
    assert out["a"].result == ir.AUTH and out["b"].result == ir.AUTH
    assert notion.status("a") == "대기" and notion.status("b") == "대기"
    assert notion.updates == [] and notion.comments == []
    text, summary = ir.summarize(runner)
    assert summary.result == "실패"
    assert "growth@lead-gen.team 로그인 실패" in text


def test_row_changed_by_person_is_left_alone(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])

    def flip(url):
        notion.rows["a"]["properties"]["색인 요청"]["select"] = {"name": "완료"}
        return "not_indexed"

    script = {"props": {("growth", "sc-domain:clearseouleye.com"): flip}}
    runner, _, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert notion.updates == [] and notion.comments == []
    assert "사람이 행을 바꿔서" in out[0].warnings[0]


def test_recent_request_evidence_prevents_duplicate_request(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"}}
    runner, consoles, clock = make_runner(tmp_path, notion, script)
    runner.state.remember("a", "https://clearseouleye.com/1", "requested", "growth", clock.now() - 3600)
    out = runner.run()
    assert out[0].result == ir.DONE_ALREADY
    assert consoles == {}  # 브라우저를 열지도 않습니다
    assert notion.status("a") == "완료"


def test_screenshot_upload_and_comment_permission_fallbacks(tmp_path):
    shot = tmp_path / "s.png"
    shot.write_bytes(b"png")
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    row = it.Row("c", PLANNER, "a", "글", "https://clearseouleye.com/1", "숏폼", "대기")
    rec = ir.Recorder(notion)
    assert rec.record(row, "select", "완료", "메모", str(shot)) == []
    assert notion.comments[0]["attachments"][0]["file_upload_id"] == "up1"

    notion2 = FakeNotion([_row("a", "https://clearseouleye.com/1")], comments_ok=False)
    warns = ir.Recorder(notion2).record(row, "select", "완료", "메모", str(shot))
    assert notion2.status("a") == "완료"  # 댓글을 못 달아도 상태는 남겨 재요청을 막습니다
    assert "댓글 삽입" in warns[0]


def test_twenty_row_cap(tmp_path):
    notion = FakeNotion([_row(f"r{i}", f"https://clearseouleye.com/{i}") for i in range(23)])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "indexed"}}
    runner, _, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert sum(o.result == ir.DONE_ALREADY for o in out) == 20
    assert sum(o.result == ir.DEFERRED for o in out) == 3
    text, _ = ir.summarize(runner)
    assert "당일 총 색인 필요 링크 수: 23개" in text
    assert "- 클리어서울안과: 23개" in text
    assert "다음 회차로 이월 3개" in text


def test_transient_error_retries_once(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    script = {
        "props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"},
        "requests": {"growth": ["transient", "requested"]},
    }
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert out[0].result == ir.DONE_REQUESTED
    assert consoles["growth"].requested == 2


def test_unreadable_screen_becomes_error_after_three_runs(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "unknown"}}
    for n in range(3):
        runner, _, _ = make_runner(tmp_path, notion, script)
        out = runner.run()
    assert out[0].result == ir.ERROR
    assert notion.status("a") == "오류"


def test_empty_run_summary(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1", index="완료")])
    runner, _, _ = make_runner(tmp_path, notion, {})
    runner.run()
    text, summary = ir.summarize(runner)
    assert summary.result == "대상 없음"
    assert "- 클리어서울안과: 0개" in text


def test_totp_matches_rfc6238_vector():
    # RFC 6238 SHA1 시험값: 비밀 "12345678901234567890", 59초 → 94287082 (8자리) → 6자리 287082
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    assert gsc.totp(secret, at=59) == "287082"


def test_session_expiring_during_probe_is_auth_not_missing(tmp_path):
    notion = FakeNotion([_row("a", "https://nowhere.kr/x")])

    class Expiring(FakeConsole):
        def inspect(self, resource, url):
            raise LoginError("로그인이 풀렸습니다")

        def ensure_login(self):
            if getattr(self, "opened", False):
                raise LoginError("다시 로그인 실패")
            self.opened = True

    runner = ir.Runner(notion, lambda key: Expiring(key, {}), ir.State(tmp_path / "s.json"),
                       sleep=lambda s: None, now=Clock().now)
    out = runner.run()
    assert out[0].result == ir.AUTH
    assert notion.updates == []


# ── 실행 로그 ────────────────────────────────────────────────────────────────


def test_log_title_and_mention_on_login_failure():
    assert ir.log_title("2026-12-13 09:00") == "2026-12-13 09:00 색인 요청"
    assert ir.log_title("t", auth_failed=["growth"], check=True) == "t 색인 요청 (시험) 🔑 로그인 필요 — growth@lead-gen.team"
    blocks = ir.log_blocks("요약", ["medical"], ["u1"])
    assert blocks[0]["callout"]["rich_text"][0]["mention"]["user"]["id"] == "u1"
    assert "gsc-screen-login.sh medical" in blocks[1]["paragraph"]["rich_text"][0]["text"]["content"]
    assert ir.log_blocks("요약")[0]["paragraph"]["rich_text"][0]["text"]["content"] == "요약"


def test_write_runlog_goes_to_index_log_db_with_mention(monkeypatch):
    from notionwp.runlog import Summary

    class N:
        def __init__(self):
            self.pages = []

        def _request(self, method, path, **kw):
            if path == "/users":
                return {"results": [{"id": "u1", "person": {"email": "Me@Example.com"}}]}
            self.pages.append(kw["json"])
            return {}

    monkeypatch.setenv("MAIL_TO", "me@example.com")
    n = N()
    ir.write_runlog(n, Summary("실패", 0, "상세"), 1.5, auth_failed=["growth"])
    page = n.pages[0]
    assert page["parent"]["database_id"] == "43568fa2-06ff-81d7-8202-e7b7f498e27c"
    assert "🔑 로그인 필요" in page["properties"]["실행"]["title"][0]["text"]["content"]
    assert page["properties"]["단계"]["select"]["name"] == "색인 요청"
    assert page["children"][0]["callout"]["rich_text"][0]["mention"]["user"]["id"] == "u1"

    n2 = N()
    ir.write_runlog(n2, Summary("성공", 2, "상세"), 1.0)
    assert len(n2.pages) == 1 and n2.pages[0]["children"][0]["type"] == "paragraph"  # 평소엔 멘션 없음


# ── '대기'로 되돌린 행 ────────────────────────────────────────────────────────


def test_reverted_row_is_requested_even_if_indexed(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/blog/1/")])
    notion.add_old_comment("a", "[Aside 자동 색인 요청] 완료 / 처리시각: 2026-12-11+09:00 / 계정: growth@lead-gen.team / URL: https://clearseouleye.com/blog/1")
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "indexed"}}
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    out = runner.run()
    assert out[0].result == ir.DONE_REQUESTED
    assert consoles["growth"].requested == 1
    assert "재요청 완료" in notion.text()
    assert notion.status("a") == "완료"


def test_indexed_row_without_history_is_not_requested(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/blog/1")])
    notion.add_old_comment("a", "[Aside 자동 색인 요청] 완료 / URL: https://clearseouleye.com/blog/OTHER")  # 다른 URL
    notion.add_old_comment("a", "원고 확인 부탁드립니다")
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "indexed"}}
    runner, consoles, _ = make_runner(tmp_path, notion, script)
    assert runner.run()[0].result == ir.DONE_ALREADY
    assert consoles["growth"].requested == 0


def test_server_own_completion_then_revert_requests_again(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    script = {"props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"}}
    runner, _, _ = make_runner(tmp_path, notion, script)
    runner.run()
    assert notion.status("a") == "완료"
    # 사람이 글을 고치고 '대기'로 되돌림 → 다음 회차 (구글엔 이미 등록됨)
    notion.rows["a"]["properties"]["색인 요청"]["select"] = {"name": "대기"}
    script["props"][("growth", "sc-domain:clearseouleye.com")] = "indexed"
    runner2, consoles2, _ = make_runner(tmp_path, notion, script)
    out = runner2.run()
    assert out[0].result == ir.DONE_REQUESTED and consoles2["growth"].requested == 1


def test_request_whose_notion_record_failed_is_not_requested_twice(tmp_path):
    notion = FakeNotion([_row("a", "https://clearseouleye.com/1")])
    runner, consoles, clock = make_runner(tmp_path, notion, {})
    # 요청은 했고 댓글도 달렸는데, 상태를 못 바꾸고 끊겼던 경우
    runner.state.remember("a", "https://clearseouleye.com/1", "requested", "growth", clock.now() - 60)
    notion.add_old_comment("a", "[서버 자동 색인 요청] 완료 / URL: https://clearseouleye.com/1\n색인 생성 요청 완료")
    out = runner.run()
    assert out[0].result == ir.DONE_ALREADY and consoles == {}
    assert notion.status("a") == "완료"


def test_aside_comment_formats():
    done = [
        "[Aside 자동 색인 요청] 완료 / 처리시각: 2026-12-11+09:00 / URL: x",
        "[Aside 자동 색인 요청] 성공 / 처리시각: … / URL: x",
        "[Aside 자동 색인 확인] 결과: 색인 생성 요청됨 / URL: x",
        "[Aside 자동 색인 확인] 색인 생성 요청 접수 확인 (실제 색인 완료 아님) / URL: x",
        "[Aside 자동 색인 확인] 이미 색인된 상태 확인, 재요청 생략 / URL: x",
        "[Aside 자동 색인 확인] URL: x / 결과: GSC에서 기존 색인 생성 요청됨 상태 확인, 중복 재요청 생략",
        "[Aside 자동 색인 요청] 완료(이미 색인) / URL: x",
        "[서버 자동 색인 요청] 완료 / 처리시각: … / URL: x\n색인 생성 요청 완료",
    ]
    not_done = [
        "[Aside 자동 색인 요청] 오류 / 처리 시각: … / URL: x / 결과: 속성 없음: shesmedi.co",
        "[서버 자동 색인 요청] 개수 제한 / URL: x\n할당량 초과 — 3번 시도 후 다음 회차에 다시 요청",
        "[서버 자동 색인 요청] 오류 / URL: x\n속성 없음: …",
        "원고 확인 부탁드립니다 URL: x",
    ]
    assert all(ir.is_done_comment(t) for t in done)
    assert not any(ir.is_done_comment(t) for t in not_done)


def test_failed_login_browser_is_closed_and_other_account_still_works(tmp_path):
    notion = FakeNotion([_row("m", "https://peakpilateskr.com/p"), _row("g", "https://clearseouleye.com/1")])
    script = {
        "login_error": {"medical": True},
        "props": {("growth", "sc-domain:clearseouleye.com"): "not_indexed"},
    }
    closed = []

    class Tracking(FakeConsole):
        def __exit__(self, *exc):
            closed.append(self.key)

    runner = ir.Runner(notion, lambda k: Tracking(k, script), ir.State(tmp_path / "s.json"),
                       sleep=lambda s: None, now=Clock().now)
    out = {o.row.page_id: o.result for o in runner.run()}
    assert out == {"m": ir.AUTH, "g": ir.DONE_REQUESTED}
    assert closed[0] == "medical"  # 실패 즉시 닫힘 (growth 는 회차 끝에 닫힘)
    assert sorted(closed) == ["growth", "medical"]
