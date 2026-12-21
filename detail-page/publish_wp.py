"""상세페이지 → 워드프레스 발행.

    python3 detail-page/publish_wp.py detail-page/content/<원고>.json            # 점검만 (기본, 아무것도 쓰지 않음)
    python3 detail-page/publish_wp.py detail-page/content/<원고>.json --draft    # 이미지 업로드 + 초안 생성
    python3 detail-page/publish_wp.py detail-page/content/<원고>.json --publish  # 공개 발행 (초안 확인 뒤에만)

같은 주소(slug)에 글이 이미 있으면 새 글을 만들지 않고 멈춥니다. 그 글의 본문을 상세페이지로
바꾸려면 `--into-post <글ID>` 를 함께 넘깁니다.

발행 경로
1. render.py 로 조각(fragment)을 만들고, 쓰인 assets 를 미디어 라이브러리에 올려 주소를 바꿉니다.
2. 조각을 `<!-- wp:html -->` 블록 하나로 감쌉니다 (블록 안은 wpautop 이 손대지 않음).
3. 글을 만들고(대표 이미지 = 히어로 사진), 브리지 플러그인으로 Rank Math 제목·설명·키워드와
   스키마(MedicalWebPage·FAQPage)를 넣습니다. 본문에 JSON-LD 를 따로 넣지 않아 중복이 없습니다.

점검 모드에서 확인하는 것: 계정 권한(unfiltered_html·upload_files·publish_posts), 브리지·Rank Math,
주소 중복, 카테고리, 업로드할 이미지, 최종 본문 크기. 결과는 out/<원고>.wp-plan.json 에 남깁니다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "notion-wp-publish" / "src"))

import render  # noqa: E402
from notionwp.config import WordPressConfig, load_secrets, wp_credentials  # noqa: E402
from notionwp.wordpress import WordPressClient  # noqa: E402

REQUIRED_CAPS = ["unfiltered_html", "upload_files", "publish_posts", "edit_posts"]


def client_site(client: str) -> str:
    """고객사 워드프레스 주소. 디자인 파일의 detail_page.wp_base_url 을 씁니다."""
    design = json.loads((render.DESIGNS / f"{client}.json").read_text())
    url = design.get("detail_page", {}).get("wp_base_url")
    if not url:
        raise SystemExit(f"{client}: designs/{client}.json 에 detail_page.wp_base_url 이 없습니다.")
    return url


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("content")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--draft", action="store_true", help="이미지 업로드 + 초안 생성 (공개 안 함)")
    mode.add_argument("--publish", action="store_true", help="공개 발행")
    ap.add_argument("--into-post", type=int, help="이 글 ID 의 본문을 상세페이지로 교체")
    ap.add_argument("--category", default="", help="카테고리 이름 (예: 척추질환)")
    a = ap.parse_args()
    write = a.draft or a.publish

    path = Path(a.content)
    content = json.loads(path.read_text())
    seo = content["seo"]
    slug = seo.get("slug") or path.stem
    render._used.clear()
    fragment, _ = render.render(content, embed_jsonld=False)
    schemas = render.jsonld_graph(content)

    wp = WordPressClient(WordPressConfig(base_url=client_site(content["client"])),
                         *wp_credentials(client_site(content["client"]), load_secrets()))
    report: dict = {"mode": "publish" if a.publish else "draft" if a.draft else "check",
                    "client": content["client"], "slug": slug, "problems": [], "notes": []}

    # 1) 권한·플러그인 (읽기만)
    me = wp.current_user()
    caps = me.get("capabilities", {})
    report["account"] = {"roles": me.get("roles"), **{c: bool(caps.get(c)) for c in REQUIRED_CAPS}}
    for c in REQUIRED_CAPS:
        if not caps.get(c):
            report["problems"].append(f"계정에 {c} 권한이 없습니다" +
                                      (" — <style>/<script> 가 지워져 디자인이 깨집니다" if c == "unfiltered_html" else ""))
    bridge = wp.bridge_ping(required=False)
    report["bridge"] = bridge
    if not bridge or not bridge.get("rank_math_active"):
        report["problems"].append("브리지 플러그인 또는 Rank Math 가 없어 SEO 메타·스키마를 넣을 수 없습니다")

    # 2) 주소 중복
    existing = wp.lookup_by_slug(slug)
    report["slug_existing"] = existing
    if existing.get("found") and existing.get("post_id") != a.into_post:
        report["problems"].append(
            f"같은 주소의 글이 이미 있습니다 (ID {existing['post_id']}, {existing.get('status')}, {existing.get('link')}). "
            f"그 글을 상세페이지로 바꾸려면 --into-post {existing['post_id']}, 새 글이면 원고의 seo.slug 를 바꾸세요.")

    # 3) 카테고리
    cat_id = None
    if a.category:
        cat_id = wp.resolve_category(a.category)
        if not cat_id:
            report["problems"].append(f"카테고리 '{a.category}' 를 찾지 못했습니다")
    report["category"] = {"name": a.category, "id": cat_id}

    # 4) 이미지
    assets = sorted(render._used)
    alts = {}
    for m in re.finditer(r'<img class="[^"]*" src="assets/([\w-]+)\.webp" alt="([^"]*)"', fragment):
        alts.setdefault(m.group(1), m.group(2))
    hero = next((s["bg"][6:] for s in content["sections"] if s["type"] == "hero"), None)
    if hero and not alts.get(hero):
        alts[hero] = next(s["title"] for s in content["sections"] if s["type"] == "hero").replace("\n", " ")
    report["media"] = [{"asset": n, "alt": alts.get(n, ""), "kb": round((render.ASSETS / f"{n}.webp").stat().st_size / 1024)}
                       for n in assets]
    missing = [n for n in assets if not (render.ASSETS / f"{n}.webp").exists()]
    if missing:
        report["problems"].append(f"이미지 파일 없음: {missing}")

    if write and report["problems"]:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print("\n문제가 있어 발행하지 않았습니다.")
        return 1

    urls, media_ids = {}, {}
    for n in assets:
        if write:
            m = wp.upload_media(f"dp-{slug}-{n}.webp", (render.ASSETS / f"{n}.webp").read_bytes(), alts.get(n, ""))
            urls[n], media_ids[n] = m.url, m.id
        else:
            urls[n] = f"https://(업로드 후 주소)/dp-{slug}-{n}.webp"
    body = re.sub(r'src="assets/([\w-]+)\.webp"', lambda m: f'src="{urls[m.group(1)]}"', fragment)
    post_content = f"<!-- wp:html -->\n{body}\n<!-- /wp:html -->"
    report["content_kb"] = round(len(post_content.encode()) / 1024)

    seo_payload = {
        "rank_math_title": seo["title"],
        "rank_math_description": seo["description"],
        "rank_math_focus_keyword": ", ".join(seo.get("keywords", [])),
        "schema_mode": "jsonld",
        "schemas": schemas,
    }
    report["seo_payload_keys"] = list(seo_payload)

    out = ROOT / "out" / f"{path.stem}.wp-plan.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    (out.with_suffix(".content.html")).write_text(post_content)

    if write:
        status = "publish" if a.publish else "draft"
        title = next(s["title"] for s in content["sections"] if s["type"] == "hero").replace("\n", " ")
        fields = {"title": title, "content": post_content, "slug": slug, "status": status}
        if hero in media_ids:
            fields["featured_media"] = media_ids[hero]
        if cat_id:
            fields["categories"] = [cat_id]
        if a.into_post:
            post = wp.update_post(a.into_post, fields)
        else:
            post = wp.create_post(title=title, content=post_content, slug=slug, status=status,
                                  categories=[cat_id] if cat_id else None,
                                  featured_media=media_ids.get(hero))
        seo_payload["schemas"] = [dict(g, url=post.link) if g.get("@type") == "MedicalWebPage" else g for g in schemas]
        report["seo_result"] = wp.apply_seo(post.id, seo_payload)
        report["post"] = {"id": post.id, "status": post.status, "link": post.link}

    out.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n기록: {out}")
    return 0 if not report["problems"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
