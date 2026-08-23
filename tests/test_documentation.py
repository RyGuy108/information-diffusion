import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
LINK_PATTERN = re.compile(r"\[[^]]*]\(([^)]+)\)")


def test_local_markdown_links_resolve() -> None:
    missing: list[str] = []
    for document in (ROOT / "README.md", *(ROOT / "docs").glob("*.md")):
        for target in LINK_PATTERN.findall(document.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "#", "mailto:")):
                continue
            path_text = target.split("#", maxsplit=1)[0]
            if not (document.parent / path_text).resolve().exists():
                missing.append(f"{document.relative_to(ROOT)} -> {target}")
    assert not missing, f"broken local documentation links: {missing}"
