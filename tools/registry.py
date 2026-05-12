from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from .schemas import ToolCategory, ToolManifest, ToolSpec


class ToolRegistry:
    """In-memory registry for tool metadata loaded from manifest files."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        existing = self._tools.get(spec.name)
        if existing is not None:
            raise ValueError(f"duplicate tool name: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, tool_name: str) -> ToolSpec:
        spec = self._tools.get(tool_name)
        if spec is None:
            raise KeyError(f"tool not found: {tool_name}")
        return spec

    def has(self, tool_name: str) -> bool:
        return tool_name in self._tools

    def list_names(self) -> list[str]:
        return sorted(self._tools.keys())

    def list_specs(self) -> list[ToolSpec]:
        return [self._tools[name] for name in self.list_names()]

    def list_by_category(self, category: ToolCategory) -> list[ToolSpec]:
        return sorted(
            (spec for spec in self._tools.values() if spec.category == category),
            key=lambda spec: spec.name,
        )

    def load_manifest(self, manifest_path: str | Path) -> ToolManifest:
        path = Path(manifest_path)
        raw = _read_json(path)
        manifest = ToolManifest.from_dict(raw)
        for spec in manifest.tools:
            self.register(spec)
        return manifest

    def load_manifests(self, manifest_paths: Iterable[str | Path]) -> list[ToolManifest]:
        manifests: list[ToolManifest] = []
        for manifest_path in manifest_paths:
            manifests.append(self.load_manifest(manifest_path))
        return manifests

    def load_manifests_dir(self, manifest_dir: str | Path) -> list[ToolManifest]:
        directory = Path(manifest_dir)
        if not directory.exists():
            raise FileNotFoundError(f"manifest directory not found: {directory}")
        manifest_paths = sorted(directory.glob("*.json"))
        return self.load_manifests(manifest_paths)


def _read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"manifest must be a mapping at top-level: {path}")
    return payload
