"""고객사·집계 월별 작업 폴더.

    work/<고객사>/<YYYY-MM>/sources/notion.json   소스별 수집 결과(상태·경고 포함)
                                    soha.json · google.json · web.json · prose.json
    work/<고객사>/<YYYY-MM>/work.json             합친 작업 파일(v8 호환)

소스마다 따로 저장하므로 실패한 소스만 다시 수집하면 됩니다. 다시 합칠 때
사람이 고친 문구는 그대로 둡니다. 다른 고객사·다른 달의 소스는 섞지 않습니다.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import googlemath, sohamath, tables

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "work"
SOURCES = ("notion", "soha", "google", "web", "prose")
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def profiles() -> dict[str, dict[str, str]]:
    path = ROOT / "clients.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def profile(client: str) -> dict[str, str]:
    squashed = re.sub(r"\s+", "", client)
    for name, value in profiles().items():
        if re.sub(r"\s+", "", name) == squashed:
            return value
    return {}


def domain_of(client: str, period: str) -> str:
    """공식 도메인. clients.json 에 정해 둔 값이 먼저이고, 없으면 이번 달 소하 수집이 알아낸 값입니다."""
    fixed = profile(client).get("domain", "")
    if fixed:
        return fixed
    source = folder(client, period) / "sources" / "soha.json"
    if source.exists():
        return str(json.loads(source.read_text(encoding="utf-8")).get("domain") or "")
    return ""


def folder(client: str, period: str) -> Path:
    tables.split_period(period)
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f.]', "_", client).strip()
    if not safe:
        raise ValueError("고객사명이 필요합니다.")
    return WORK / safe / period


def save_source(client: str, period: str, name: str, source: dict[str, Any]) -> Path:
    target = folder(client, period) / "sources" / f"{name}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    source = {"client": client, "period": period, "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "data": {}, "assets": {}, "warnings": [], **source}
    target.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    return target


def data_url(path: Path) -> str:
    kind = MIME.get(path.suffix.lower())
    if not kind:
        raise ValueError(f"PNG·JPEG·WebP 이미지만 넣을 수 있습니다: {path.name}")
    return f"data:{kind};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _evidence(items: list[dict[str, Any]], base: Path) -> tuple[str, dict[str, str]]:
    """실제 답변 화면 캡처만 받습니다. 최대 3장."""
    rows, assets = [], {}
    for item in items[:3]:
        image = (base / str(item["image"])).resolve()
        assets[image.name] = data_url(image)
        rows.append([item["channel"], item["question"], item["date"], image.name,
                     "1" if item.get("mentioned") else "0", item.get("cited_url") or ""])
    return tables.serialize(rows, trim_tail=False), assets


def convert(kind: str, raw: dict[str, Any], client: str, period: str, base: Path | None = None) -> dict[str, Any]:
    """Claude 가 읽어 온 원본(raw) → 소스 파일. 계산은 전부 여기서 합니다."""
    base = base or Path.cwd()
    settings = profile(client)
    data: dict[str, str] = {}
    assets: dict[str, str] = {}
    warnings: list[str] = []
    if kind == "prose":
        for name in tables.PROSE_FIELDS:
            data[name] = tables.clean_cell(raw.get(name, ""))
        data["plans"] = tables.serialize([list(row)[:3] for row in raw.get("plans", [])])
        # 담당자가 고친 문구라도 이번 요청이 고쳐 달라고 한 칸은 새 문안으로 바꿉니다.
        forced = [name for name in raw.get("force", []) if name in (*tables.PROSE_FIELDS, "plans")]
        return {"data": data, "assets": {}, "warnings": [], "force": forced}
    elif kind == "soha":
        domain = settings.get("domain") or raw.get("expected_domain") or ""
        if not domain:
            raise ValueError("이 고객사의 공식 도메인을 알 수 없습니다. 소하 원본에 expected_domain 을 적어 주세요.")
        try:
            result = sohamath.compute(raw.get("previous"), raw["current"], period=period, domain=domain,
                                      site_id=settings.get("soha_site_id", ""))
            data, warnings = result.data, result.warnings
        except sohamath.SohaError as exc:
            warnings.append(f"Soha: {exc} 이 소스를 보류했습니다.")
        if raw.get("evidence") and data:
            data["soha"], assets = _evidence(raw["evidence"], base)
    elif kind == "web":
        data["web"], assets = _evidence(raw.get("evidence", []), base)
    elif kind == "google":
        scope = settings.get("google", "auto")
        for name, wanted, build in (("search", scope in ("auto", "search"), googlemath.search_table),
                                    ("ga", scope in ("auto", "ga"), googlemath.ga_tables)):
            if not wanted or not raw.get(name) or raw[name].get("absent"):
                continue  # 초대받지 않은 서비스는 경고 없이 그 영역만 비웁니다.
            if raw[name].get("error"):
                warnings.append(f"{'Search Console' if name == 'search' else 'GA4'}: {raw[name]['error']}")
                continue
            try:
                fields, notes = build(raw[name], period)
                data.update(fields)
                warnings += notes
            except (ValueError, KeyError) as exc:
                warnings.append(f"{'Search Console' if name == 'search' else 'GA4'}: {exc}")
    else:
        raise ValueError(f"모르는 소스입니다: {kind}")
    out: dict[str, Any] = {"data": data, "assets": assets, "warnings": warnings}
    if kind == "soha" and data:
        out["domain"] = tables.bare_domain(domain)  # Google 수집이 이 값을 씁니다.
    return out


def assemble(client: str, period: str) -> tuple[dict[str, Any], Path]:
    home = folder(client, period)
    data: dict[str, str] = {"client": client, "period": period}
    assets: dict[str, str] = {}
    warnings: list[str] = []
    settings = profile(client)
    if settings.get("industry"):
        data["industry"] = settings["industry"]
    found = []
    forced: list[str] = []
    for name in SOURCES:
        path = home / "sources" / f"{name}.json"
        if not path.exists():
            continue
        source = json.loads(path.read_text(encoding="utf-8"))
        if source.get("period") != period or _squash(source.get("client", "")) != _squash(client):
            warnings.append(f"{name}: 다른 고객사·다른 달의 소스라 쓰지 않았습니다.")
            continue
        found.append(name)
        if name == "notion":
            data["client"] = source["client"]  # 프로젝트에 등록된 공식 명칭
        data.update({key: value for key, value in source["data"].items() if key not in ("client", "period")})
        assets.update(source["assets"])
        warnings += source["warnings"]
        forced += source.get("force", [])
    if not found:
        raise ValueError(f"{home} 에 수집한 소스가 없습니다.")
    for name in ("soha", "google"):
        if name not in found and settings.get(name, "auto") != "none":
            warnings.append(f"{'Soha' if name == 'soha' else 'Google'}: 아직 수집하지 않았습니다.")

    draft = {name: data.get(name, "") for name in (*tables.PROSE_FIELDS, "plans")}
    previous = home / "work.json"
    if previous.exists():  # 사람이 고친 문구는 다시 합쳐도 남깁니다.
        old = json.loads(previous.read_text(encoding="utf-8"))
        for name in draft:
            before, original = old.get("data", {}).get(name, ""), old.get("draft", {}).get(name, "")
            if before != original and name not in forced:
                data[name] = before
    work = {"version": 1, "data": data, "assets": assets, "warnings": list(dict.fromkeys(warnings)), "draft": draft}
    return work, home


def adopt(work: dict[str, Any]) -> Path:
    """담당자가 고친 편집본을 작업 폴더에 되돌려 놓습니다."""
    home = folder(work["data"]["client"], work["data"]["period"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "work.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    return home


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()
