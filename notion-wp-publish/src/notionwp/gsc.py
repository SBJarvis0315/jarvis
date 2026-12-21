"""구글 서치콘솔 — 브라우저로 URL 검사와 '색인 생성 요청' 을 합니다.

'색인 생성 요청' 버튼은 구글이 API 로 열어 두지 않았습니다. 그래서 사람이 하던 것처럼
로그인된 브라우저로 누릅니다(aside 루틴과 같은 방식).

계정마다 브라우저 프로필을 따로 둡니다(`$LG_HOME/browser/growth`, `.../medical`).
한 프로필에 한 계정만 있으니 /u/0·/u/4 같은 슬롯이 꼬일 일이 없습니다.

로그인이 풀리면 스스로 다시 로그인합니다(사람 손을 타지 않게).
  · 비밀번호는 서버의 secrets.env 에만 둡니다: GSC_GROWTH_PASSWORD, GSC_MEDICAL_PASSWORD
  · 계정에 OTP 앱 2단계 인증을 켜 두고 그 비밀키를 GSC_GROWTH_TOTP 처럼 넣으면
    코드도 스스로 넣습니다. 없으면 휴대폰 '예' 승인을 잠시 기다립니다.
  · 그래도 안 되는 화면(새 기기 확인 등)이면 멈추고 이유를 남깁니다. 그때만
    `gsc-screen-login.sh` 로 서버 화면을 열어 한 번 직접 로그인하면 됩니다.

화면 문구는 한국어(구글 계정 언어)·영어 둘 다 봅니다.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, quote, urlparse

log = logging.getLogger(__name__)

ACCOUNTS = {"growth": "growth@lead-gen.team", "medical": "medical@lead-gen.team"}
GSC_HOME = "https://search.google.com/search-console?hl=ko"

# ── 화면 문구 ──────────────────────────────────────────────────────────────
# 순서가 중요합니다: '등록되어 있지 않음' 이 '등록되어 있음' 보다 먼저.
NOT_INDEXED = ("URL이 Google에 등록되어 있지 않음", "URL is not on Google")
INDEXED = ("URL이 Google에 등록되어 있음", "Google에 등록되어 있지만", "URL is on Google")
NOT_IN_PROPERTY = ("현재 속성에 없", "속성에 속하지 않", "not in property", "not in the current property")
NO_ACCESS = ("액세스할 수 없", "액세스 권한이 없", "권한이 없습니다", "don't have access", "don’t have access",
             "You do not have access")
REQUESTED = ("색인 생성 요청됨", "Indexing requested")
QUOTA = ("할당량 초과", "할당량을 모두", "Quota exceeded", "quota")
TRANSIENT = ("문제가 발생했습니다", "Something went wrong", "다시 시도해 주세요")

INSECURE = ("안전하지 않을 수 있습니다", "may not be secure")
WRONG_PASSWORD = ("잘못된 비밀번호", "Wrong password")
PHONE_PROMPT = ("휴대전화를 확인", "기기를 확인", "Google 앱", "Check your phone", "알림을 보냈습니다",
                "Tap Yes", "‘예’를 탭", "'예'를 탭")
EMAIL_INPUT = 'input[name="identifier"], #identifierId, input[type="email"]'
#: 진짜 로그인 화면에만 있는 것(이메일·비밀번호 칸, 계정 고르기).
SIGNIN_FORM = EMAIL_INPUT + ', input[type="password"], [data-identifier]'
SKIP_BUTTONS = ("나중에", "건너뛰기", "지금은 안함", "Not now", "Skip")


class LoginError(RuntimeError):
    """사람이 손대야 하는 로그인 문제. 메시지가 그대로 실행 로그에 남습니다."""


class InspectError(RuntimeError):
    pass


def totp(secret: str, at: float | None = None) -> str:
    """구글 OTP 앱과 같은 6자리 코드 (RFC 6238, 30초)."""
    key = base64.b32decode(secret.replace(" ", "").upper() + "=" * (-len(secret.replace(" ", "")) % 8))
    counter = int((at or time.time()) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"


def lg_home() -> Path:
    return Path(os.environ.get("LG_HOME") or Path.home() / "leadgen-automation")


def profile_dir(key: str) -> Path:
    return lg_home() / "browser" / key


def secret_for(key: str, kind: str) -> str:
    return os.environ.get(f"GSC_{key.upper()}_{kind}", "").strip()


def has_any(text: str, needles: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(n.lower() in low for n in needles)


@dataclass
class Inspection:
    state: str  # indexed | not_indexed | no_access | not_in_property | unknown
    text: str = ""
    screenshot: str = ""


@dataclass
class RequestResult:
    state: str  # requested | quota | transient | error
    text: str = ""
    screenshot: str = ""


class Console:
    """한 계정의 서치콘솔 브라우저. `with Console('growth') as gsc:` 로 씁니다.

    Playwright 동기 API 는 한 프로그램에서 엔진을 하나만 띄울 수 있어(두 번째는
    'Sync API inside the asyncio loop' 오류), 두 계정이 엔진 하나를 같이 씁니다.
    """

    _shared_pw = None
    _users = 0

    def __init__(self, key: str, *, shots: Path | None = None, headless: bool | None = None):
        if key not in ACCOUNTS:
            raise ValueError(f"모르는 계정: {key}")
        self.key = key
        self.email = ACCOUNTS[key]
        self.shots = shots or lg_home() / "logs" / "gsc"
        self.shots.mkdir(parents=True, exist_ok=True)
        # 구글은 화면 없는(headless) 브라우저의 로그인을 자주 막습니다. 서버에서는
        # xvfb-run 이 가상 화면을 주므로 DISPLAY 가 있으면 화면 있는 모드로 띄웁니다.
        self.headless = (not os.environ.get("DISPLAY")) if headless is None else headless
        self._pw = None
        self.context = None
        self.page = None

    # ── 브라우저 ──
    def __enter__(self) -> "Console":
        from playwright.sync_api import sync_playwright

        profile = profile_dir(self.key)
        profile.mkdir(parents=True, exist_ok=True)
        if Console._shared_pw is None:
            Console._shared_pw = sync_playwright().start()
        Console._users += 1
        self._pw = Console._shared_pw
        try:
            self.context = self._launch(profile)
        except BaseException:
            self._release()
            raise
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.set_default_timeout(30_000)
        return self

    def _launch(self, profile: Path):
        return self._pw.chromium.launch_persistent_context(
            str(profile),
            headless=self.headless,
            locale="ko-KR",
            timezone_id="Asia/Seoul",
            viewport={"width": 1366, "height": 900},
            args=["--disable-blink-features=AutomationControlled", "--no-first-run"],
            ignore_default_args=["--enable-automation"],
            # 보통은 Playwright 가 깐 크롬을 씁니다. 다른 자리에 있으면 CHROMIUM_PATH 로 알려 줍니다.
            **({"executable_path": os.environ["CHROMIUM_PATH"]} if os.environ.get("CHROMIUM_PATH") else {}),
        )

    def _release(self) -> None:
        if self._pw is None:
            return
        self._pw = None
        Console._users -= 1
        if Console._users <= 0 and Console._shared_pw is not None:
            Console._shared_pw.stop()
            Console._shared_pw, Console._users = None, 0

    def __exit__(self, *exc) -> None:
        try:
            if self.context:
                self.context.close()
                self.context = None
        finally:
            self._release()

    def shot(self, name: str) -> str:
        path = self.shots / f"{time.strftime('%Y%m%d-%H%M%S')}-{self.key}-{name}.png"
        try:
            self.page.screenshot(path=str(path))
        except Exception as exc:  # noqa: BLE001 - 스크린샷 실패가 작업을 막지 않게
            log.warning("스크린샷 실패: %s", exc)
            return ""
        return str(path)

    def body(self) -> str:
        try:
            return self.page.inner_text("body", timeout=10_000)
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _only_visible(selector: str) -> str:
        # 구글 로그인 화면에는 숨은 비밀번호 칸(hiddenPassword)이 늘 있어 보이는 칸만 고릅니다.
        return ", ".join(part.strip() + ":visible" for part in selector.split(","))

    def _visible(self, selector: str) -> bool:
        try:
            return self.page.locator(self._only_visible(selector)).count() > 0
        except Exception:  # noqa: BLE001
            return False

    def _fill(self, selector: str, value: str) -> None:
        box = self.page.locator(self._only_visible(selector)).first
        box.fill(value)
        box.press("Enter")

    # ── 로그인 ──
    def where(self) -> str:
        """지금 화면의 주소(쿼리 제외). 기록에 남길 때 씁니다."""
        parts = urlparse(self.page.url)
        return f"{parts.netloc}{parts.path}"[:120]

    def on_account_page(self) -> bool:
        return urlparse(self.page.url).netloc.endswith("accounts.google.com")

    def _console_path(self) -> str:
        """서치콘솔 화면이면 그 경로, 아니면 빈 값.

        주소 안 글자만 보면 안 됩니다. 구글 로그인 화면 주소에도
        `continue=https://search.google.com/search-console…` 가 그대로 들어 있어,
        12/19 에는 로그인 화면을 서치콘솔로 잘못 보고 '로그인 완료' 로 판정했습니다."""
        parts = urlparse(self.page.url)
        if parts.netloc == "search.google.com" and parts.path.startswith("/search-console"):
            return parts.path
        return ""

    def on_about(self) -> bool:
        """로그인 안 된 사람에게 보이는 서치콘솔 소개 화면."""
        return self._console_path().startswith("/search-console/about")

    def on_console(self) -> bool:
        """로그인된 서치콘솔 화면(소개 화면 제외)."""
        return bool(self._console_path()) and not self.on_about()

    def signed_out(self, wait: int = 20) -> bool:
        """구글 계정 화면(accounts.google.com)에 와 있을 때, 정말 로그인이 풀린 것인지 봅니다.

        로그인된 세션도 쿠키를 갱신하느라 계정 화면을 잠깐 거쳤다가 원래 화면으로 돌아옵니다.
        그래서 주소만 보고 단정하지 않고, 로그인 칸이 보이거나 `wait` 초가 지나도 돌아오지 않을 때만
        풀린 것으로 봅니다."""
        deadline = time.time() + wait
        while True:
            if self.on_about():
                return True
            if not self.on_account_page():
                return False
            if self._visible(SIGNIN_FORM) or time.time() >= deadline:
                return True
            self.page.wait_for_timeout(1000)

    def account_signed_in(self) -> bool:
        """이 브라우저 프로필에 이 계정이 로그인돼 있는지 구글 계정 목록으로 확인합니다.
        (서치콘솔 화면에 이메일이 안 보여도 정확합니다)"""
        try:
            resp = self.context.request.get(
                "https://accounts.google.com/ListAccounts?gpsia=1&source=ChromiumBrowser&json=standard", timeout=20_000
            )
            text = resp.text().lower().replace("\\u0040", "@").replace("\\x40", "@")
            return self.email.lower() in text
        except Exception as exc:  # noqa: BLE001
            log.warning("계정 목록 확인 실패: %s", exc)
            return False

    def logged_in(self) -> bool:
        self.page.goto(GSC_HOME, wait_until="domcontentloaded")
        self.page.wait_for_timeout(3000)
        if self.on_account_page() and self.signed_out():
            return False
        if not self.on_console():
            return False
        if self.email.lower() in self.page.content().lower():
            return True
        return self.account_signed_in()

    def ensure_login(
        self,
        *,
        approve_wait: int = 180,
        ask: Callable[[str], str] | None = None,
    ) -> None:
        if self.logged_in():
            return
        log.info("[%s] 로그인이 풀려 있어 다시 로그인합니다", self.email)
        self.login(approve_wait=approve_wait, ask=ask)

    def login(
        self, *, approve_wait: int = 180, ask: Callable[[str], str] | None = None, here: bool = False
    ) -> None:
        """비밀번호(+OTP)로 로그인합니다. `ask` 가 있으면(사람이 터미널 앞에 있을 때)
        모르는 코드 입력을 터미널로 물어봅니다.

        `here=True` 면 새로 로그인 주소를 열지 않고 지금 떠 있는 구글 로그인 화면에서 그대로 진행합니다.
        URL 검사 화면이 로그인 화면으로 넘어갔을 때 쓰며, 끝나면 구글이 원래 검사 화면으로 돌려보냅니다."""
        password = secret_for(self.key, "PASSWORD")
        otp_secret = secret_for(self.key, "TOTP")
        if not password:
            raise LoginError(f"{self.email} 비밀번호가 서버 secrets.env 에 없습니다 (GSC_{self.key.upper()}_PASSWORD)")

        page = self.page
        if not here:
            page.goto(
                "https://accounts.google.com/ServiceLogin?hl=ko"
                f"&continue={quote(GSC_HOME, safe='')}&Email={quote(self.email)}",
                wait_until="domcontentloaded",
            )
        deadline = time.time() + approve_wait + 180
        phone_since = 0.0
        last_text, same_since = "", time.time()
        used_otp: set[str] = set()

        while time.time() < deadline:
            page.wait_for_timeout(2500)
            if self.on_console():
                if not (self.email.lower() in page.content().lower() or self.account_signed_in()):
                    # 계정마다 프로필이 따로라 다른 계정일 일은 거의 없습니다. 화면에 이메일이 안 보이는
                    # 경우가 있어(12/20) 멈추지 않고 기록만 남깁니다. 권한은 검사 단계에서 다시 드러납니다.
                    log.warning("[%s] 로그인 뒤 화면에서 계정 이메일을 확인하지 못했습니다", self.email)
                log.info("[%s] 로그인 완료", self.email)
                return

            text = self.body()
            if has_any(text, INSECURE):
                raise LoginError("구글이 이 서버 브라우저의 로그인을 막았습니다 (안전하지 않은 브라우저). 화면 로그인이 필요합니다")
            if has_any(text, WRONG_PASSWORD):
                raise LoginError(f"{self.email} 비밀번호가 틀립니다 — secrets.env 의 GSC_{self.key.upper()}_PASSWORD 확인")

            if self._visible(f'[data-identifier="{self.email}"]'):
                page.locator(f'[data-identifier="{self.email}"]').first.click()
                continue
            if self._visible(EMAIL_INPUT):
                self._fill(EMAIL_INPUT, self.email)
                continue
            if self._visible('input[type="password"]'):
                self._fill('input[type="password"]', password)
                continue
            if self._visible('input[name="totpPin"], #totpPin'):
                code = ""
                if otp_secret:
                    code = totp(otp_secret)
                    if code in used_otp:  # 같은 30초 안에 재입력 방지
                        page.wait_for_timeout(5000)
                        continue
                    used_otp.add(code)
                elif ask:
                    code = ask("OTP 앱의 6자리 코드를 입력하세요: ")
                if not code:
                    raise LoginError(f"{self.email} OTP 코드가 필요합니다 — GSC_{self.key.upper()}_TOTP 를 넣으면 자동으로 됩니다")
                self._fill('input[name="totpPin"], #totpPin', code)
                continue
            if self._visible('input[name="idvPin"], #idvPin, input[type="tel"]'):
                if not ask:
                    raise LoginError(f"{self.email} 문자·전화 인증 코드가 필요합니다 — 화면 로그인이 필요합니다")
                code = ask("구글이 보낸 인증 코드를 입력하세요: ")
                self._fill('input[name="idvPin"], #idvPin, input[type="tel"]', code)
                continue
            if has_any(text, PHONE_PROMPT):
                if not phone_since:
                    phone_since = time.time()
                    log.warning("[%s] 휴대폰 승인 대기 중 (최대 %d초) — 휴대폰에서 '예' 를 눌러 주세요",
                                self.email, approve_wait)
                    if ask:
                        print(f"휴대폰에서 {self.email} 로그인 '예' 를 눌러 주세요 (최대 {approve_wait}초 기다립니다)")
                elif time.time() - phone_since > approve_wait:
                    raise LoginError(f"{self.email} 휴대폰 승인을 기다리다 시간이 지났습니다")
                continue
            # 패스키 만들기·복구 정보 확인 같은 권유 화면은 넘깁니다.
            skipped = False
            for label in SKIP_BUTTONS:
                button = page.get_by_role("button", name=label, exact=True)
                try:
                    if button.first.is_visible(timeout=300):
                        button.first.click()
                        skipped = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            if skipped:
                continue

            if text != last_text:
                last_text, same_since = text, time.time()
            elif time.time() - same_since > 40:
                shot = self.shot("login-unknown")
                raise LoginError(
                    f"{self.email} 알 수 없는 로그인 화면에서 멈췄습니다 (스크린샷 {shot}). 화면 로그인이 필요합니다\n"
                    + text[:300]
                )
        shot = self.shot("login-timeout")
        raise LoginError(f"{self.email} 로그인 시간 초과 (스크린샷 {shot})")

    def screen_login(self, resource: str, url: str, minutes: int = 20) -> bool:
        """서버 화면(VNC)용. 그 계정이 쓰는 속성의 서치콘솔 화면이 열릴 때까지 확인합니다.

        막히면 그 화면에서 먼저 자동 로그인을 해 보고, 안 되면 사람이 마칠 때까지 기다립니다.
        `url` 은 맞춘 뒤 시험 삼아 검사해 볼 주소입니다(main 에서 씀)."""
        target = self.console_url(resource)
        self.page.goto(target, wait_until="domcontentloaded")
        self.page.wait_for_timeout(3000)
        blocked = self.on_account_page() and self.signed_out(wait=10)
        if not blocked and not self.on_about():
            return True
        try:
            if self.on_about():
                self.login(approve_wait=60)
                self.page.goto(target, wait_until="domcontentloaded")
            else:
                self.login(approve_wait=60, here=True)
            self.page.wait_for_timeout(3000)
            if self.on_console():
                return True
            print(f"자동 로그인 뒤에도 검사 화면 대신 {self.where()} 에 있습니다 — "
                  "브라우저 화면에서 직접 마쳐 주세요.")
        except LoginError as exc:
            print(f"자동 로그인이 멈춘 화면입니다 — 브라우저 화면에서 직접 마쳐 주세요. ({str(exc).splitlines()[0]})")
        deadline = time.time() + minutes * 60
        while time.time() < deadline:
            time.sleep(5)
            try:
                if self.on_console():
                    return True
            except Exception:  # noqa: BLE001 - 사람이 창을 옮기는 중일 수 있습니다
                continue
        return False

    # ── URL 검사 ──
    def _must_be_signed_in(self) -> None:
        """검사 화면 대신 로그인 화면에 와 있으면 어디에 왔는지와 함께 알립니다."""
        if self.on_about() or (self.on_account_page() and self.signed_out()):
            where, shot = self.where(), self.shot("inspect-login")
            raise LoginError(f"{self.email} 로그인이 풀렸습니다 (URL 검사 화면 대신 {where} 로 이동, 스크린샷 {shot})")

    @staticmethod
    def console_url(resource: str) -> str:
        """그 속성의 서치콘솔 첫 화면."""
        return f"https://search.google.com/search-console?resource_id={quote(resource, safe='')}&hl=ko"

    def _search_box(self):
        """맨 위 'URL 검사' 검색칸. 화면 구성이 조금 바뀌어도 찾도록 몇 가지로 봅니다."""
        name = re.compile(r"URL 검사|Inspect any URL|inspect", re.I)
        page = self.page
        for loc in (page.get_by_placeholder(name), page.get_by_role("combobox", name=name),
                    page.get_by_role("searchbox", name=name), page.get_by_role("textbox", name=name)):
            try:
                if loc.first.is_visible(timeout=500):
                    return loc.first
            except Exception:  # noqa: BLE001
                continue
        return None

    def open_inspect(self, resource: str, url: str, *, wait: int = 30) -> None:
        """그 속성의 첫 화면을 열고 맨 위 검색칸에 URL 을 넣어 검사 화면으로 갑니다.

        예전처럼 `inspect?resource_id=…&id=<URL>` 주소로 바로 가면 지금은 404 가 납니다
        (12/20 확인: 서치콘솔이 id 에 URL 대신 자체 번호를 씁니다). 그래서 사람이 하던 대로
        검색칸에 URL 을 넣습니다. 구글이 로그인 화면으로 보내면 그 자리에서 한 번 로그인합니다."""
        page = self.page
        page.goto(self.console_url(resource), wait_until="domcontentloaded")
        page.wait_for_timeout(2000)
        if self.on_account_page() and self.signed_out():
            where = self.where()
            log.info("[%s] 서치콘솔이 구글 로그인 화면(%s)으로 넘어가 그 자리에서 로그인합니다",
                     self.email, where)
            try:
                self.login(approve_wait=60, here=True)
            except LoginError as exc:
                raise LoginError(f"{self.email} 서치콘솔 대신 {where} 로 이동해 "
                                 f"그 자리에서 로그인을 시도했지만 막혔습니다 — {exc}") from exc
            page.goto(self.console_url(resource), wait_until="domcontentloaded")
        self._must_be_signed_in()
        # 권한 없는 속성이면 다른 속성·환영 화면으로 갑니다. 그 판정은 inspect 가 합니다.
        current = parse_qs(urlparse(page.url).query).get("resource_id", [""])[0]
        if not self.on_console() or (current and current != resource):
            return
        deadline = time.time() + wait
        box = None
        while time.time() < deadline and box is None:
            box = self._search_box()
            if box is None:
                page.wait_for_timeout(1000)
        if box is not None:
            box.click()
            box.fill(url)
        else:  # 검색칸 이름이 바뀐 경우: 안내 문구를 눌러 초점을 옮기고 타자로 넣습니다.
            hint = page.get_by_text(re.compile(r"에 있는 모든 URL 검사|Inspect any URL", re.I))
            try:
                hint.first.click(timeout=5000)
            except Exception as exc:  # noqa: BLE001
                shot = self.shot("no-search-box")
                raise InspectError(f"URL 검사 검색칸을 찾지 못했습니다 (스크린샷 {shot})") from exc
            page.keyboard.type(url)
        page.keyboard.press("Enter")

    def inspect(self, resource: str, url: str, *, timeout: int = 150) -> Inspection:
        page = self.page
        self.open_inspect(resource, url)
        deadline = time.time() + timeout
        text = ""
        started = time.time()
        while time.time() < deadline:
            page.wait_for_timeout(3000)
            self._must_be_signed_in()
            # 권한이 없는 속성이면 서치콘솔이 다른 속성이나 첫 화면으로 돌려보냅니다.
            current = parse_qs(urlparse(page.url).query).get("resource_id", [""])[0]
            if self.on_console() and current and current != resource:
                return Inspection("no_access", f"다른 속성으로 이동됨: {current}", self.shot("no-access"))
            if self._console_path().startswith(("/search-console/welcome", "/search-console/not-verified")):
                return Inspection("no_access", "속성 목록에 없음", self.shot("no-access"))
            if not self._console_path().startswith("/search-console/inspect"):
                continue  # 검색칸에 넣은 URL 의 검사 화면으로 넘어가는 중
            text = self.body()
            # 검사 화면 맨 위에 검사 중인 URL 이 보입니다. 30초가 지나도 안 보이면 그대로 판정합니다.
            if url.rstrip("/") not in text and time.time() - started < 30:
                continue
            if has_any(text, NOT_INDEXED):
                return Inspection("not_indexed", text[:500], self.shot("not-indexed"))
            if has_any(text, INDEXED):
                return Inspection("indexed", text[:500], self.shot("indexed"))
            if has_any(text, NOT_IN_PROPERTY):
                return Inspection("not_in_property", text[:500], self.shot("not-in-property"))
            if has_any(text, NO_ACCESS):
                return Inspection("no_access", text[:500], self.shot("no-access"))
            if has_any(text, QUOTA):
                return Inspection("quota", text[:500], self.shot("inspect-quota"))
        return Inspection("unknown", text[:500], self.shot("inspect-unknown"))

    # ── 색인 생성 요청 ──
    def request_indexing(self, *, timeout: int = 240) -> RequestResult:
        page = self.page
        button = page.get_by_text(re.compile(r"^\s*(색인 생성 요청|REQUEST INDEXING)\s*$", re.I))
        try:
            button.first.click(timeout=20_000)
        except Exception as exc:  # noqa: BLE001
            return RequestResult("error", f"'색인 생성 요청' 버튼을 찾지 못함: {exc}", self.shot("no-button"))

        deadline = time.time() + timeout
        text = ""
        while time.time() < deadline:
            page.wait_for_timeout(3000)
            # 결과는 대화상자에 뜹니다. 페이지 본문 전체를 보면 검사 결과 화면 어딘가의
            # '문제가 발생했습니다' 같은 문구를 요청 실패로 잘못 읽을 수 있어 대화상자를 먼저 봅니다.
            text = self.dialog_text() or self.body()
            if has_any(text, REQUESTED):
                return RequestResult("requested", "색인 생성 요청됨", self._close_dialog("requested"))
            if has_any(text, QUOTA):
                return RequestResult("quota", "할당량 초과", self._close_dialog("quota"))
            if has_any(text, TRANSIENT):
                # 구글이 띄운 문구를 그대로 남깁니다(실행 로그에서 원인을 가늠하도록).
                said = " ".join(text.split())[:160]
                return RequestResult("transient", f"구글 응답: {said}", self._close_dialog("transient"))
        return RequestResult("error", "요청 결과를 확인하지 못함 (시간 초과)", self.shot("request-timeout"))

    def dialog_text(self) -> str:
        """지금 떠 있는 대화상자의 글. 없으면 빈 문자열."""
        try:
            boxes = self.page.locator('[role="dialog"]:visible, [role="alertdialog"]:visible')
            return "\n".join(boxes.all_inner_texts()).strip()
        except Exception:  # noqa: BLE001
            return ""

    def _close_dialog(self, name: str) -> str:
        shot = self.shot(name)
        for label in ("확인", "닫기", "OK", "Got it", "Dismiss"):
            try:
                button = self.page.get_by_role("button", name=label)
                if button.first.is_visible(timeout=500):
                    button.first.click()
                    break
            except Exception:  # noqa: BLE001
                continue
        return shot


# ── 명령줄: 서버에서 처음 로그인하거나 상태를 볼 때 ─────────────────────────


def screen_target(key: str) -> tuple[str, str]:
    """화면 로그인 때 열어 볼 검사 화면: 그 계정의 첫 속성과 그 사이트 첫 화면."""
    from .index_run import KNOWN_PROPERTIES  # 순환 참조를 피해 여기서 읽습니다

    resource = next(r for k, r in KNOWN_PROPERTIES if k == key)
    if resource.startswith("sc-domain:"):
        return resource, f"https://www.{resource.split(':', 1)[1]}/"
    return resource, resource


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m notionwp.gsc", description="서치콘솔 로그인·확인")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_login = sub.add_parser("login", help="계정에 로그인 (터미널에서 직접)")
    p_login.add_argument("account", choices=sorted(ACCOUNTS))
    p_login.add_argument("--wait", type=int, default=600, help="휴대폰 승인 대기(초)")
    p_screen = sub.add_parser("screen", help="서버 화면(VNC)에서 사람이 로그인 마치기")
    p_screen.add_argument("account", choices=sorted(ACCOUNTS))
    p_screen.add_argument("--minutes", type=int, default=20)
    p_check = sub.add_parser("check", help="로그인 상태와 URL 하나 검사 (요청은 하지 않음)")
    p_check.add_argument("account", choices=sorted(ACCOUNTS))
    p_check.add_argument("--resource", default="")
    p_check.add_argument("--url", default="")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    with Console(args.account, headless=False if args.cmd == "screen" else None) as gsc:
        if args.cmd == "screen":
            resource, url = screen_target(args.account)
            ok = gsc.screen_login(resource, url, args.minutes)
            print(f"{gsc.email} 서치콘솔 {'열림 — 로그인 완료' if ok else '안 열림 — 시간 초과'}")
            if not ok:
                return 1
            try:  # 실제로 쓰는 URL 검사까지 되는지 한 번 확인합니다(요청은 하지 않음).
                result = gsc.inspect(resource, url, timeout=90)
                print(f"시험 검사 ({url}): {result.state} · 스크린샷 {result.screenshot}")
            except (LoginError, InspectError) as exc:
                print(f"시험 검사 실패: {exc}")
                return 1
            return 0
        if args.cmd == "login":
            try:
                gsc.ensure_login(approve_wait=args.wait, ask=input)
            except LoginError as exc:
                print(f"로그인 실패: {exc}")
                return 1
            print(f"{gsc.email} 로그인 상태입니다.")
            return 0
        if not gsc.logged_in():
            print(f"{gsc.email} 로그인이 풀려 있습니다.")
            return 1
        print(f"{gsc.email} 로그인 상태입니다.")
        if args.resource and args.url:
            result = gsc.inspect(args.resource, args.url)
            print(f"검사 결과: {result.state} · 스크린샷 {result.screenshot}")
            print(result.text[:300])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
