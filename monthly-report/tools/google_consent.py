#!/usr/bin/env python3
"""Google 운영 계정의 '읽기 전용 연결 값'을 한 번 받아 오는 스크립트 (내 컴퓨터에서 실행).

    python3 google_consent.py

1. Google Cloud 에서 만든 OAuth 클라이언트(데스크톱 앱)의 ID 와 보안 비밀을 물어봅니다.
2. 브라우저가 열리면 연결할 운영 계정(growth 또는 medical)으로 로그인하고 '허용'을 누릅니다.
   요청 권한은 Search Console 보기, Google 애널리틱스 보기 두 가지뿐입니다(수정 권한 없음).
3. 터미널에 나온 값을 Claude 클라우드 환경의 환경변수에 넣습니다. 계정마다 한 번씩 실행합니다.

추가 설치가 필요 없습니다(파이썬 기본 기능만 씁니다). 값은 화면에만 보여 주고 파일로 저장하지 않습니다.
"""

import getpass
import http.server
import json
import secrets
import urllib.parse
import urllib.request
import webbrowser

SCOPES = "https://www.googleapis.com/auth/webmasters.readonly https://www.googleapis.com/auth/analytics.readonly"


def main() -> None:
    client_id = input("클라이언트 ID: ").strip()
    secret = getpass.getpass("클라이언트 보안 비밀(입력해도 화면에 안 보입니다): ").strip()
    state = secrets.token_urlsafe(16)
    received: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if query.get("state", [""])[0] == state:
                received.update({key: values[0] for key, values in query.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<p>끝났습니다. 이 창을 닫고 터미널로 돌아가세요.</p>".encode())

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
        "access_type": "offline", "prompt": "consent select_account", "state": state})
    print("\n브라우저에서 운영 계정으로 로그인해 '허용'을 눌러 주세요. 창이 안 열리면 이 주소를 직접 여세요:\n" + url + "\n")
    webbrowser.open(url)
    while not received:
        server.handle_request()
    if "code" not in received:
        raise SystemExit("동의가 취소됐습니다: " + received.get("error", "알 수 없는 이유"))

    def post(target: str, fields: dict[str, str]) -> dict:
        request = urllib.request.Request(target, data=urllib.parse.urlencode(fields).encode())
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    def get(target: str, token: str) -> dict:
        request = urllib.request.Request(target, headers={"Authorization": "Bearer " + token})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    token = post("https://oauth2.googleapis.com/token", {
        "code": received["code"], "client_id": client_id, "client_secret": secret, "redirect_uri": redirect,
        "grant_type": "authorization_code"})
    if "refresh_token" not in token:
        raise SystemExit("연결 값을 받지 못했습니다. 다시 실행해 '허용'을 눌러 주세요.")

    print("이 계정에서 보이는 것:")
    try:
        sites = get("https://www.googleapis.com/webmasters/v3/sites", token["access_token"]).get("siteEntry", [])
        print(f"  Search Console 속성 {len(sites)}개")
        for site in sites:
            print("   -", site["siteUrl"])
    except Exception as error:  # 확인용 출력일 뿐이라 실패해도 연결 값은 보여 줍니다.
        print("  Search Console 목록을 읽지 못했습니다(API 사용 설정을 확인하세요):", error)
    try:
        summaries = get("https://analyticsadmin.googleapis.com/v1beta/accountSummaries?pageSize=200",
                        token["access_token"]).get("accountSummaries", [])
        names = [item.get("displayName", "") for summary in summaries for item in summary.get("propertySummaries", [])]
        print(f"  GA4 속성 {len(names)}개")
        for name in names:
            print("   -", name)
    except Exception as error:
        print("  GA4 목록을 읽지 못했습니다(API 사용 설정을 확인하세요):", error)

    print("\n아래 한 줄이 이 계정의 연결 값입니다. 환경변수 GOOGLE_REFRESH_GROWTH (또는 GOOGLE_REFRESH_MEDICAL)에 넣으세요.")
    print("채팅·노션·메신저에는 붙여 넣지 마세요.\n")
    print(token["refresh_token"])


if __name__ == "__main__":
    main()
