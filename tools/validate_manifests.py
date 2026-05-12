from __future__ import annotations

from collections import Counter
from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from tools.registry import ToolRegistry
else:
    from .registry import ToolRegistry


def main() -> int:
    manifest_dir = Path(__file__).resolve().parent / "manifests"
    registry = ToolRegistry()
    manifests = registry.load_manifests_dir(manifest_dir)

    source_counter = Counter(spec.source.value for spec in registry.list_specs())
    category_counter = Counter(spec.category.value for spec in registry.list_specs())
    execution_mode_counter = Counter(spec.execution.execution_mode.value for spec in registry.list_specs())
    concurrency_group_counter = Counter(spec.execution.concurrency_group.value for spec in registry.list_specs())
    for manifest in manifests:
        category_counter.setdefault(manifest.tool_group.value, 0)

    print(f"loaded_manifests={len(manifests)}")
    print(f"loaded_tools={len(registry.list_specs())}")
    print("manifest_status:")
    for manifest in sorted(manifests, key=lambda item: item.manifest_name):
        print(
            f"  - {manifest.manifest_name}: group={manifest.tool_group.value}, "
            f"status={manifest.status}, tools={len(manifest.tools)}"
        )
    print("by_source:")
    for source, count in sorted(source_counter.items()):
        print(f"  - {source}: {count}")
    print("by_category:")
    for category, count in sorted(category_counter.items()):
        print(f"  - {category}: {count}")
    print("by_execution_mode:")
    for mode, count in sorted(execution_mode_counter.items()):
        print(f"  - {mode}: {count}")
    print("by_concurrency_group:")
    for group, count in sorted(concurrency_group_counter.items()):
        print(f"  - {group}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
