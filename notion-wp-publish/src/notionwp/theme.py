"""테마가 대표 이미지를 글 상단에 직접 찍는 고객사.

숏폼은 썸네일 한 장을 대표 이미지로 쓰면서 본문 맨 위에도 넣습니다
(`render.hero_image_types`). 대부분의 테마는 글 화면에 대표 이미지를 찍지 않아
이렇게 해야 사진이 보입니다. 그런데 법무법인 대세(daese-blog)처럼 **테마가 글
상단에 대표 이미지를 이미 찍는** 사이트에서는 같은 그림이 위아래로 두 번 나옵니다.

그런 고객사를 여기 적어 두면 본문 맨 위 삽입만 건너뜁니다. 대표 이미지 지정과
'숏폼은 본문 이미지 없이도 발행' 조건은 그대로입니다.

    themes/
      법무법인 대세.json   {"client": "...", "shows_featured_image": true, "note": "..."}

설정표에 칸을 늘리지 않으려고 저장소에 둡니다. `tails/`·`authors/` 와 같은
방식입니다. 파일이 없는 고객사는 지금까지처럼 본문 맨 위에도 넣습니다.
"""

from __future__ import annotations

import json
from pathlib import Path

from .designs import safe_name

THEME_DIR = Path(__file__).resolve().parents[2] / "themes"


class ThemeError(RuntimeError):
    pass


def shows_featured_image(client: str, directory: Path | None = None) -> bool:
    """이 고객사 테마가 글 상단에 대표 이미지를 직접 찍는가. 파일이 없으면 False."""
    path = (directory or THEME_DIR) / f"{safe_name(client)}.json"
    if not path.exists():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ThemeError(f"테마 파일을 읽지 못했습니다 ({path}): {exc}") from exc
    return bool(raw.get("shows_featured_image", False))
