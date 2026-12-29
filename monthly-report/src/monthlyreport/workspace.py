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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import brief_math, googlemath, sohamath, tables

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "work"
SOURCES = ("notion", "soha", "google", "web", "prose", "brief")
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


def brief_settings(client: str, period: str) -> dict[str, Any] | None:
    """이 달에 성과·운영계획 양식을 쓰는 고객사면 그 설정(clients.json 의 "brief"), 아니면 None."""
    settings = profile(client).get("brief")
    if not isinstance(settings, dict) or period < str(settings.get("from", "9999-99")):
        return None
    return settings


def _brand_domains(found: dict[str, list[str]], settings: dict[str, Any]) -> dict[str, list[str]]:
    """Soha 에 등록된 브랜드별 도메인에, 설정(brand_domains)에 적어 둔 그 브랜드의 다른 도메인을 더합니다."""
    merged = {name: list(hosts) for name, hosts in found.items()}
    for name, hosts in (settings.get("brand_domains") or {}).items():
        for host in hosts:
            if tables.bare_domain(host) not in merged.setdefault(name, []):
                merged[name].append(tables.bare_domain(host))
    return merged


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
    """실제 답변 화면 캡처만 받습니다. 자동 수집분은 3장까지."""
    rows, assets = [], {}
    for item in items[:tables.AUTO_EVIDENCE]:
        image = (base / str(item["image"])).resolve()
        assets[image.name] = data_url(image)
        rows.append([item["channel"], item["question"], item["date"], image.name,
                     "1" if item.get("mentioned") else "0", _plain_link(item.get("cited_url") or "")])
    return tables.serialize(rows, trim_tail=False), assets


ANSWER_HEAD = ("분석 날짜", "질문 유형", "질문", "AI", "자사 콘텐츠 인용", "브랜드명 언급", "언급 순위", "답변 원문", "인용 출처", "출처 수")


def answer_file(work: dict[str, Any], home: Path) -> Path | None:
    """고객사에 함께 보내는 답변 원자료(CSV). 설정(answer_file)이 있고 당월 기준 분석의 내보내기를 받아 둔 경우에만 만듭니다.

    Soha AI 내보내기에서 고객이 볼 열만 남기고, 질문 유형은 고객사가 정한 분류가 있으면 그 이름으로 적습니다.
    """
    import csv

    data = work["data"]
    settings = profile(data["client"])
    source = str(data.get("sohaSource", "")).split("\t")
    day = source[1] if len(source) > 1 else ""
    path = home / "soha-csv" / f"{day}.csv"
    if not settings.get("answer_file") or not day or not path.exists():
        return None
    typed = settings.get("question_types") or {}
    typed = typed if typed.get("types") and data["period"] >= str(typed.get("from") or "") else {}
    kinds = {"".join(text.split()): kind for kind, texts in (typed.get("types") or {}).items() for text in texts}
    order = {kind: index for index, kind in enumerate(typed.get("types") or {})}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    mark = lambda value: "O" if str(value).strip().lower() == "true" else "X"  # noqa: E731
    out = []
    for row in rows:
        question = row.get("프롬프트 내용", "")
        kind = kinds.get("".join(question.split()), tables.UNTYPED) if typed else row.get("카테고리", "")
        out.append([row.get("분석 날짜", ""), kind, question, row.get("분석 모델", ""), mark(row.get("인용 여부")),
                    mark(row.get("언급 여부")), row.get("언급 순위", ""), row.get("응답 텍스트", ""),
                    "\n".join(part.strip() for part in (row.get("인용 출처") or "").split(" | ") if part.strip()),
                    row.get("출처 수", "")])
    channels = {name: index for index, name in enumerate(sohamath.CHANNEL_ORDER)}
    out.sort(key=lambda item: (order.get(item[1], len(order)), item[2], channels.get(item[3], len(channels))))
    target = home / (tables.output_name(data["client"], data["period"]).replace(" 리포트", "") + " 답변 원자료.csv")
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(ANSWER_HEAD)
        writer.writerows(out)
    return target


def _plain_link(url: str) -> str:
    """AI 서비스가 인용 주소 뒤에 붙인 유입 표시(utm_source=chatgpt.com 등)를 뗀 글 주소."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url)
    if not parts.query:
        return url
    kept = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if not key.lower().startswith("utm_")]
    return urlunsplit(parts._replace(query=urlencode(kept)))


def _mixup_notes(raw: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    """혼입 의심 답변 안내. 이미 확인해 설정에 적어 둔 답변은 빼고, 나머지는 사람이 원문을 읽고 정하게 남깁니다."""
    if not (settings.get("mixups") or {}).get("text") and not (settings.get("mixups") or {}).get("sources"):
        return []
    if raw.get("mixups_error"):
        return [f"Soha AI 혼입 확인: {raw['mixups_error']} "
                "브랜드가 언급된 답변에 다른 곳과 섞인 답변이 없는지 직접 확인해 주세요."]
    if "mixups" not in raw:
        return ["Soha AI 혼입 확인: 이번 수집에서는 답변 원문을 확인하지 않았습니다."]
    known = {(item.get("date"), item.get("channel"), item.get("question")) for item in settings["mixups"].get("excluded", [])}
    return [
        f"Soha AI 혼입 의심: {item['date']} {item['channel']} ‘{item['question']}’ 답변에 다른 곳과 섞였을 수 있는 "
        "표현이 있습니다. Soha에서 원문을 읽고, 우리 브랜드로 특정되지 않으면 브랜드 언급 수치에서 1건을 빼 주세요."
        for item in raw["mixups"] if (item["date"], item["channel"], item["question"]) not in known
    ]


def convert(kind: str, raw: dict[str, Any], client: str, period: str, base: Path | None = None) -> dict[str, Any]:
    """Claude 가 읽어 온 원본(raw) → 소스 파일. 계산은 전부 여기서 합니다."""
    base = base or Path.cwd()
    settings = profile(client)
    data: dict[str, str] = {}
    assets: dict[str, str] = {}
    warnings: list[str] = []
    if kind == "prose":
        # 비율은 리포트의 다른 칸과 같이 소수 첫째 자리까지 적습니다(28% → 28.0%).
        for name in tables.PROSE_FIELDS:
            data[name] = tables.percent_text(tables.clean_cell(raw.get(name, "")))
        if raw.get("setupWork"):  # 콘텐츠 발행 전 양식의 작업 내역 카드(초안)
            cards = tables.setup_cards(json.dumps(raw["setupWork"]))
            for card in cards:  # 참고 자료 주소(docs)는 건드리지 않습니다.
                card["why"] = tables.percent_text(str(card.get("why", "")))
                card["items"] = [tables.percent_text(str(line)) for line in card.get("items", [])]
            data["setupWork"] = json.dumps(cards, ensure_ascii=False)
        data["plans"] = tables.serialize([[tables.percent_text(str(cell)) for cell in list(row)[:3]]
                                          for row in raw.get("plans", [])])
        # 담당자가 고친 문구라도 이번 요청이 고쳐 달라고 한 칸은 새 문안으로 바꿉니다.
        forced = [name for name in raw.get("force", []) if name in (*tables.PROSE_FIELDS, "plans", "setupWork")]
        return {"data": data, "assets": {}, "warnings": [], "force": forced}
    elif kind == "brief":
        # 성과·운영계획 양식의 본문과 목표 표. 이 소스가 있으면 그 양식으로 만듭니다.
        body = tables.brief(json.dumps(raw))
        body["summary"] = tables.percent_text(str(body["summary"]))
        body["requests"] = tables.percent_text(str(body["requests"]))
        body["sections"] = {key: [[tables.percent_text(title), tables.percent_text(text)] for title, text in items]
                            for key, items in body["sections"].items()}
        data["mode"] = tables.BRIEF
        data["brief"] = json.dumps(body, ensure_ascii=False)
        data["goals"] = tables.serialize(brief_math.goal_rows(raw.get("goals") or []))
        if raw.get("facts"):
            data["briefFacts"] = str(raw["facts"])
        if any(row[4] for row in tables.parse("goals", data["goals"]) if len(row) > 4):
            warnings.append("다음 달 목표는 실적을 바탕으로 한 제안값입니다. 고객사에 약속할 수치로 확정해 주세요.")
        forced = [name for name in raw.get("force", []) if name in ("brief", "goals")]
        return {"data": data, "assets": {}, "warnings": warnings, "force": forced}
    elif kind == "soha":
        domain = settings.get("domain") or raw.get("expected_domain") or ""
        if not domain:
            raise ValueError("이 고객사의 공식 도메인을 알 수 없습니다. 소하 원본에 expected_domain 을 적어 주세요.")
        try:
            result = sohamath.compute(raw.get("previous"), raw["current"], period=period, domain=domain,
                                      site_id=settings.get("soha_site_id", ""),
                                      custom={**settings, "_brand_domains": _brand_domains(raw.get("brand_domains") or {}, settings)})
            data, warnings = result.data, result.warnings
            warnings += _mixup_notes(raw, settings)
        except sohamath.SohaError as exc:
            warnings.append(f"Soha: {exc} 이 소스를 보류했습니다.")
        if raw.get("evidence") and data:
            data["soha"], assets = _evidence(raw["evidence"], base)
        warnings += [str(note) for note in raw.get("evidence_warnings") or []]
        if settings.get("answer_file") and raw.get("answers_error"):
            warnings.append(f"답변 원자료: {raw['answers_error']} 고객사에 함께 보낼 원자료 파일을 만들지 못했으니 "
                            "'다시 생성'하거나 Soha AI 에서 직접 내려받아 주세요.")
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
        if name == "google" and source["data"].get("search") and source.get("collected_at"):
            # 검색 수치는 조회한 날에 따라 조금 달라져, 조회일(한국 시간)을 표 아래에 적습니다.
            stamp = datetime.fromisoformat(source["collected_at"]).astimezone(timezone(timedelta(hours=9)))
            data["searchChecked"] = stamp.date().isoformat()
        data.update({key: value for key, value in source["data"].items() if key not in ("client", "period")})
        assets.update(source["assets"])
        warnings += source["warnings"]
        forced += source.get("force", [])
    if not found:
        raise ValueError(f"{home} 에 수집한 소스가 없습니다.")
    setup = data.get("mode") == tables.SETUP
    brief = data.get("mode") == tables.BRIEF
    if not brief:
        for name in ("brief", "goals", "briefFacts", "searchChecked"):
            data.pop(name, None)
    preset = brief_settings(client, period) if brief else None
    if not brief and not setup and brief_settings(client, period) is not None:
        warnings.append("양식: 성과·운영계획 양식을 쓰는 고객사인데 본문(brief)이 아직 없어 정규 양식으로 만들었습니다. "
                        "brief-facts 로 사실표를 만들고 본문을 써서 다시 생성해 주세요.")
    if preset and preset.get("hidden"):  # 이 고객사가 기본으로 빼는 칸. 사람이 초안에서 다시 넣고 뺀 뒤에는 그 결정이 남습니다.
        data["hiddenBoxes"] = tables.serialize([[str(key), str(label)] for key, label in preset["hidden"]])
    if setup:  # 작업 내역: 기본 카드 위에 문안 단계가 써 온 카드를 얹습니다.
        data["setupWork"] = json.dumps(tables.merge_setup(tables.setup_cards(data.get("setupWork", ""))), ensure_ascii=False)
    else:
        for name in ("setupWork", "planning"):
            data.pop(name, None)
    for name in ("soha", "google"):
        if setup and name == "google":
            continue  # 발행 전 양식에는 검색·유입 영역이 없습니다.
        if name not in found and settings.get(name, "auto") != "none":
            warnings.append(f"{'Soha' if name == 'soha' else 'Google'}: 아직 수집하지 않았습니다.")

    draft = {name: data.get(name, "") for name in (*tables.PROSE_FIELDS, "plans", *(["setupWork"] if setup else []),
                                                   *(["brief", "goals"] if brief else []))}
    previous = home / "work.json"
    if previous.exists():  # 사람이 고친 문구는 다시 합쳐도 남깁니다.
        old = json.loads(previous.read_text(encoding="utf-8"))
        for name in draft:
            before, original = old.get("data", {}).get(name, ""), old.get("draft", {}).get(name, "")
            changed = tables.brief(before) != tables.brief(original) if name == "brief" else before != original
            if changed and name not in forced:
                data[name] = before
        for name in ("remarks", "hiddenBoxes", "naverStats"):  # 특이사항·뺀 칸·네이버 통계는 사람만 정합니다. 다시 생성해도 그대로 둡니다.
            if old.get("data", {}).get(name):
                data[name] = old["data"][name]
        if preset and "hiddenBoxes" in old.get("data", {}):  # 기본으로 빼는 칸을 사람이 다시 넣었으면 그대로 둡니다.
            data["hiddenBoxes"] = old["data"]["hiddenBoxes"]
        for cells in tables.parse("naverStats", data.get("naverStats", ""))[1:]:
            if cells and cells[0] in old.get("assets", {}):
                assets[cells[0]] = old["assets"][cells[0]]
        if old.get("manualWeb"):  # 사람이 넣고 뺀 AI 웹 답변 캡처 목록은 다시 수집해도 그대로 둡니다.
            data["web"] = old.get("data", {}).get("web", "")
            for cells in tables.parse("web", data["web"]):
                if len(cells) > 3 and cells[3] in old.get("assets", {}):
                    assets[cells[3]] = old["assets"][cells[3]]
            warnings = [note for note in warnings if not note.startswith("AI 웹 답변:")]
        if old.get("manualUpcoming"):  # 사람이 고친 발행 예정(건수·글 목록·안내 문구)도 그대로 둡니다.
            for name in ("upcoming", "upcomingPlan"):
                data[name] = old.get("data", {}).get(name, "")
            warnings = [note for note in warnings if not note.startswith("발행 예정:")]
    overrides: list[dict[str, Any]] = []
    if previous.exists():  # 사람이 고친 수치도 남깁니다. 새로 읽은 값이 달라졌으면 알려 줍니다.
        overrides, notes = apply_overrides(data, old.get("overrides", []))
        warnings += notes
    work = {"version": 1, "data": data, "assets": assets, "warnings": list(dict.fromkeys(warnings)), "draft": draft}
    if overrides:
        work["overrides"] = overrides
    for flag in ("manualWeb", "manualUpcoming"):
        if previous.exists() and old.get(flag):
            work[flag] = True
    return work, home


#: 편집본에서 사람이 고칠 수 있는 소하 표와 열(1 전월, 2 당월, 3 설명)
OVERRIDE_FIELDS = {"metrics": "핵심 지표", "channels": "채널별 노출", "categories": "질문 유형별 노출",
                   "competitors": "경쟁 비교"}
OVERRIDE_COLUMNS = {1: "전월", 2: "당월", 3: "설명"}


def apply_overrides(data: dict[str, str], overrides: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """사람이 고친 수치를 새로 합친 data 에 다시 얹습니다. (적용한 기록, 내부 경고)"""
    kept: list[dict[str, Any]] = []
    notes: list[str] = []
    for item in overrides if isinstance(overrides, list) else []:
        if not isinstance(item, dict) or item.get("field") not in OVERRIDE_FIELDS:
            continue
        field, label, column = item["field"], str(item.get("label", "")), item.get("column")
        if column not in OVERRIDE_COLUMNS or (column == 3 and field != "metrics"):
            continue
        where = f"{OVERRIDE_FIELDS[field]} · {label} · {OVERRIDE_COLUMNS[column]}"
        rows = tables.parse(field, data.get(field, ""))
        row = next((cells for cells in rows if cells and cells[0] == label), None)
        if row is None:
            notes.append(f"사람이 고친 수치({where})는 이번 원본에 그 행이 없어 적용하지 않았습니다.")
            continue
        row += [""] * (column + 1 - len(row))
        before, after = str(item.get("from", "")), str(item.get("to", ""))
        if row[column] not in (before, after) and not _same_number(row[column], before):
            notes.append(f"{where}: 새로 읽은 값({row[column] or '빈칸'})이 고칠 당시 값({before or '빈칸'})과 다릅니다. "
                         f"사람이 고친 값({after or '빈칸'})을 유지했습니다.")
        row[column] = after
        data[field] = tables.serialize(rows)
        kept.append({"field": field, "label": label, "column": column, "from": before, "to": after})
    return kept, notes


def _same_number(shown: str, recorded: str) -> bool:
    """예전 초안은 소수 둘째 자리(18.36)로 적었습니다. 첫째 자리로 맞춘 값(18.4)과 같은 수로 봅니다."""
    try:
        return abs(round(float(recorded) + 1e-9, 1) - float(shown)) < 1e-9
    except ValueError:
        return False


def override_notes(work: dict[str, Any]) -> list[str]:
    """노션 '확인할 항목'에 남기는 기록. 검사 결과(통과·확인 필요)는 바꾸지 않습니다."""
    out = []
    for item in work.get("overrides", []) if isinstance(work.get("overrides"), list) else []:
        if isinstance(item, dict) and item.get("field") in OVERRIDE_FIELDS and item.get("column") in OVERRIDE_COLUMNS:
            out.append(f"사람이 고친 수치 — {OVERRIDE_FIELDS[item['field']]} · {item.get('label')} · "
                       f"{OVERRIDE_COLUMNS[item['column']]}: {item.get('from') or '빈칸'} → {item.get('to') or '빈칸'}")
    return out


def adopt(work: dict[str, Any]) -> Path:
    """담당자가 고친 편집본을 작업 폴더에 되돌려 놓습니다."""
    home = folder(work["data"]["client"], work["data"]["period"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "work.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    return home


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()
