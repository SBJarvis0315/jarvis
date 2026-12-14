"""AI 웹 답변: KPI 질문과 같은 의도의 변형 질문을 AI 서비스에 직접 넣고 실제 답변 화면을 찍습니다.

로그인 없이 열리는 공개 화면만 씁니다(팀 계정·유료 연결을 쓰지 않습니다). 답변에 브랜드 언급이나
자사 인용이 실제로 있을 때만 채택하고, 없으면 그 장은 버립니다. 화면을 지어내지 않습니다.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

from . import tables

CAPTURE_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "web_capture.js"
SERVICES = ("ChatGPT", "Gemini")


class WebQuestionError(ValueError):
    """질문 자체가 규칙에 어긋날 때."""


def plan(asks: list[str], brand: str, domain: str, kpi: list[str]) -> list[dict[str, str]]:
    """'질문' 또는 '서비스: 질문' → 작업 목록. 서비스를 적지 않으면 번갈아 배정합니다."""
    jobs: list[dict[str, str]] = []
    known = {" ".join(text.split()) for text in kpi}
    for index, ask in enumerate(asks):
        service, _, rest = ask.partition(":")
        if service.strip() in SERVICES and rest.strip():
            service, question = service.strip(), rest.strip()
        else:
            service, question = SERVICES[index % len(SERVICES)], ask.strip()
        question = tables.clean_cell(question)
        short = brand.replace("병원", "").replace("의원", "").strip()
        if not question:
            raise WebQuestionError("빈 질문이 있습니다.")
        if (brand and brand in question) or (len(short) >= 2 and short in question) or (domain and domain in question.lower()):
            raise WebQuestionError(f"질문에 고객사명·주소를 넣어 답을 유도하면 안 됩니다: {question}")
        if " ".join(question.split()) in known:
            raise WebQuestionError(f"소하 KPI 질문 원문과 똑같습니다. 같은 의도의 자연스러운 변형으로 바꿔 주세요: {question}")
        if any(job["question"] == question and job["service"] == service for job in jobs):
            continue
        jobs.append({"service": service, "question": question})
    if not jobs:
        raise WebQuestionError("질문이 없습니다. --ask 로 변형 질문을 3~6개 주세요.")
    return jobs[:8]


def capture(jobs: list[dict[str, str]], brand: str, domain: str, folder: Path,
            today: date | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    folder.mkdir(parents=True, exist_ok=True)
    for index, job in enumerate(jobs, 1):
        job["file"] = str(folder / f"web-capture-{index}.jpg")
        Path(job["file"]).unlink(missing_ok=True)
    env = dict(os.environ, BRAND=brand, DOMAIN=domain, JOBS=json.dumps(jobs, ensure_ascii=False))
    try:
        run = subprocess.run(["node", str(CAPTURE_SCRIPT)], env=env, capture_output=True, text=True,
                             timeout=200 * len(jobs) + 60)
        lines = run.stdout.splitlines()
    except subprocess.TimeoutExpired as exc:
        lines = str(exc.stdout or "").splitlines() if isinstance(exc.stdout, str) else []
    shots = {}
    reasons: list[str] = []
    for line in lines:
        if line.startswith("SHOT "):
            shot = json.loads(line[5:])
            shots[shot["file"]] = shot
        elif line.startswith("SKIP "):
            reasons.append(str(json.loads(line[5:]).get("reason", "")))
    observed = (today or date.today()).isoformat()
    evidence: list[dict[str, Any]] = []
    for job in sorted(jobs, key=lambda item: not (shots.get(item["file"]) or {}).get("mentioned")):
        shot = shots.get(job["file"])
        if not shot or not Path(job["file"]).exists() or len(evidence) >= 3:
            continue
        if any(item["question"] == job["question"] for item in evidence):
            continue
        evidence.append({"channel": job["service"], "question": job["question"], "date": observed,
                         "image": Path(job["file"]).name, "mentioned": bool(shot.get("mentioned")),
                         "cited_url": shot.get("cited") or ""})
    if evidence:
        return evidence, []
    reason = reasons[0] if reasons else "화면을 열지 못했습니다."
    return [], [f"AI 웹 답변: 질문 {len(jobs)}개 중 브랜드가 확인된 답변 화면이 없습니다({reason}). "
                "필수 영역이니 다른 변형 질문으로 다시 시도하거나 캡처를 직접 넣어 주세요."]
