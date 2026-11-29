"""Copy skills to the folders each assistant reads. Copies avoid Windows symlinks."""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USAGE = "linkedin-usage"
DEVELOPMENT = ("linkedin-architecture", "linkedin-publishing-safety", "linkedin-test-gate")


def copies() -> list[tuple[Path, Path]]:
    """List `(source, copy)` skill files that must stay identical."""
    usage = ROOT / "plugin" / "skills" / USAGE / "SKILL.md"
    pairs = [(usage, ROOT / folder / "skills" / USAGE / "SKILL.md") for folder in (".agents", ".claude")]
    pairs += [
        (ROOT / ".agents" / "skills" / name / "SKILL.md", ROOT / ".claude" / "skills" / name / "SKILL.md")
        for name in DEVELOPMENT
    ]
    return pairs


def main() -> int:
    """Refresh every copy from its source."""
    for source, target in copies():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        print(target.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
