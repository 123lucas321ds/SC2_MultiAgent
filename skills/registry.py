from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from tools.registry import ToolRegistry

from .schemas import SkillFlowSpec, SkillSpec, SkillToolListSpec


class SkillRegistry:
    """Registry for Markdown/JSON dual-file skills (flow + tool-list)."""

    def __init__(self, tool_registry: ToolRegistry | None = None) -> None:
        self._tool_registry = tool_registry
        self._flows: dict[str, SkillFlowSpec] = {}
        self._tool_lists: dict[str, SkillToolListSpec] = {}
        self._skills: dict[str, SkillSpec] = {}

    def register_flow(self, flow: SkillFlowSpec) -> None:
        self._flows[flow.skill_name] = flow
        self._refresh_skill(flow.skill_name)

    def register_tool_list(self, tool_list: SkillToolListSpec) -> None:
        self._tool_lists[tool_list.skill_name] = tool_list
        self._refresh_skill(tool_list.skill_name)

    def get(self, skill_name: str) -> SkillSpec:
        spec = self._skills.get(skill_name)
        if spec is None:
            raise KeyError(f"skill not found or incomplete pair: {skill_name}")
        return spec

    def list_names(self) -> list[str]:
        return sorted(self._skills.keys())

    def list_specs(self) -> list[SkillSpec]:
        return [self._skills[name] for name in self.list_names()]

    def find_by_task_type(self, task_type: str) -> SkillSpec:
        for spec in self.list_specs():
            if task_type in spec.flow.task_types:
                return spec
        raise KeyError(f"no skill mapped for task_type: {task_type}")

    def load_flow(self, path: str | Path) -> SkillFlowSpec:
        payload = _read_skill_payload(Path(path))
        flow = SkillFlowSpec.from_dict(payload)
        self.register_flow(flow)
        return flow

    def load_tool_list(self, path: str | Path) -> SkillToolListSpec:
        payload = _read_skill_payload(Path(path))
        tool_list = SkillToolListSpec.from_dict(payload)
        self.register_tool_list(tool_list)
        return tool_list

    def load_from_dirs(self, flow_dir: str | Path, tool_list_dir: str | Path) -> list[SkillSpec]:
        flow_paths = _collect_skill_paths(Path(flow_dir))
        tool_list_paths = _collect_skill_paths(Path(tool_list_dir))
        for path in flow_paths:
            self.load_flow(path)
        for path in tool_list_paths:
            self.load_tool_list(path)
        return self.list_specs()

    def _refresh_skill(self, skill_name: str) -> None:
        flow = self._flows.get(skill_name)
        tool_list = self._tool_lists.get(skill_name)
        if flow is None or tool_list is None:
            return
        if flow.version != tool_list.version:
            raise ValueError(
                f"version mismatch for skill {skill_name}: "
                f"flow={flow.version}, tool_list={tool_list.version}"
            )
        self._validate_allowlist(tool_list.allowlist, skill_name)
        self._skills[skill_name] = SkillSpec(skill_name=skill_name, flow=flow, tool_list=tool_list)

    def _validate_allowlist(self, allowlist: tuple[str, ...], skill_name: str) -> None:
        if self._tool_registry is None:
            return
        missing = [tool for tool in allowlist if not self._tool_registry.has(tool)]
        if missing:
            missing_text = ", ".join(sorted(missing))
            raise ValueError(f"skill {skill_name} references unknown tools: {missing_text}")


def _collect_skill_paths(root: Path) -> list[Path]:
    # Load JSON first, Markdown later so Markdown definitions can override legacy JSON.
    json_paths = sorted(root.glob("*.json"))
    md_paths = sorted(root.glob("*.md"))
    return json_paths + md_paths


def _read_skill_payload(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".json":
        return _read_json(path)
    if path.suffix.lower() == ".md":
        return _read_markdown_frontmatter(path)
    raise ValueError(f"unsupported skill file extension: {path}")


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"json file must be mapping at top-level: {path}")
    return payload


def _read_markdown_frontmatter(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"markdown skill must start with frontmatter '---': {path}")

    end_index = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end_index = index
            break
    if end_index is None:
        raise ValueError(f"markdown skill frontmatter not terminated by '---': {path}")

    frontmatter = _parse_frontmatter_lines(lines[1:end_index], path=path)
    if "skill_name" not in frontmatter and "name" in frontmatter:
        frontmatter["skill_name"] = frontmatter["name"]
    return frontmatter


def _parse_frontmatter_lines(lines: list[str], *, path: Path) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        if ":" not in line:
            raise ValueError(f"invalid frontmatter line in {path}: {line}")
        key, raw_value = line.split(":", 1)
        key = key.strip()
        value = raw_value.strip()

        if value:
            payload[key] = _parse_frontmatter_scalar(value)
            index += 1
            continue

        block_values: list[Any] = []
        cursor = index + 1
        while cursor < len(lines):
            candidate = lines[cursor]
            candidate_strip = candidate.strip()
            if not candidate_strip:
                cursor += 1
                continue
            if candidate_strip.startswith("- "):
                block_values.append(_parse_frontmatter_scalar(candidate_strip[2:].strip()))
                cursor += 1
                continue
            if candidate.startswith(" ") or candidate.startswith("\t"):
                block_values.append(_parse_frontmatter_scalar(candidate_strip))
                cursor += 1
                continue
            break
        payload[key] = block_values
        index = cursor
    return payload


def _parse_frontmatter_scalar(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return ""
    lower = text.lower()
    if lower in {"true", "false", "null"}:
        return json.loads(lower)
    if text.startswith("[") or text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
        return text[1:-1]
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        return text
