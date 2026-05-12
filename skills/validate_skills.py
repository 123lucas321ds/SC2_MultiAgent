from __future__ import annotations

from collections import Counter
from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from skills.registry import SkillRegistry
    from tools.registry import ToolRegistry
else:
    from .registry import SkillRegistry
    from tools.registry import ToolRegistry


def main() -> int:
    root = Path(__file__).resolve().parent
    tool_registry = ToolRegistry()
    tool_registry.load_manifests_dir(root.parent / "tools" / "manifests")

    skill_registry = SkillRegistry(tool_registry=tool_registry)
    skill_registry.load_from_dirs(root / "definitions" / "flows", root / "definitions" / "tool_lists")

    skill_specs = skill_registry.list_specs()
    usage_counter = Counter()
    for spec in skill_specs:
        usage_counter.update(spec.allowlist)

    print(f"loaded_skills={len(skill_specs)}")
    for spec in skill_specs:
        print(f"  - {spec.skill_name}: allowlist={len(spec.allowlist)}")
    print(f"total_referenced_tools={len(usage_counter)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
