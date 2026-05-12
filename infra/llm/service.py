from __future__ import annotations

import asyncio
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class LLMRetryConfig:
    max_attempts: int = 3
    backoff_ms: int = 1000

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "LLMRetryConfig":
        return cls(
            max_attempts=_coerce_positive_int(payload.get("max_attempts", 3), "retry.max_attempts"),
            backoff_ms=max(0, int(payload.get("backoff_ms", 1000))),
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "max_attempts": self.max_attempts,
            "backoff_ms": self.backoff_ms,
        }


@dataclass(frozen=True)
class LLMClientConfig:
    name: str
    api_key: str
    base_url: str
    model: str
    provider: str = ""

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any], index: int) -> "LLMClientConfig":
        name = str(payload.get("name", "")).strip() or f"client_{index + 1}"
        api_key = _require_non_empty_string(payload.get("api_key"), f"clients[{index}].api_key")
        base_url = _require_non_empty_string(payload.get("base_url"), f"clients[{index}].base_url")
        model = _require_non_empty_string(payload.get("model"), f"clients[{index}].model")
        provider = str(payload.get("provider", "")).strip()
        return cls(
            name=name,
            api_key=api_key,
            base_url=base_url,
            model=model,
            provider=provider,
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "api_key": self.api_key,
            "base_url": self.base_url,
            "model": self.model,
            "provider": self.provider,
        }

    def resolve_api_key(self) -> str:
        if self.api_key.lower().startswith("env:"):
            env_name = self.api_key[4:].strip()
            return os.getenv(env_name, "")
        return self.api_key

    def infer_provider(self) -> str:
        if self.provider.strip():
            return self.provider.strip().lower()
        base_url_lower = self.base_url.lower()
        model_lower = self.model.lower()
        if model_lower.startswith("qwen") or "dashscope" in base_url_lower:
            return "qwen"
        if model_lower.startswith("gpt") or "openai" in base_url_lower:
            return "openai_compatible"
        if "minimax" in model_lower or "minimax" in base_url_lower:
            return "openai_compatible"
        return "openai_compatible"


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    clients_config_path: str
    routing_mode: str
    routing_family: str
    sticky_client_name: str
    retry_strategy: str
    enable_live_calls: bool = False
    clients: tuple[LLMClientConfig, ...] = ()
    temperature: float = 0.2
    max_tokens: int = 2500
    timeout_ms: int = 30000
    retry: LLMRetryConfig = LLMRetryConfig()

    @classmethod
    def from_dict(
        cls,
        payload: Mapping[str, Any],
        *,
        clients_config_path: str,
        clients: Sequence[LLMClientConfig],
    ) -> "LLMConfig":
        provider = str(payload.get("provider", "")).strip().lower() or "openai_compatible"
        sticky_client_name = str(payload.get("sticky_client_name", "")).strip()
        model = str(payload.get("model", "")).strip()
        if not model:
            sticky = _find_client_by_name(clients, sticky_client_name)
            if sticky is not None:
                model = sticky.model
            elif clients:
                model = clients[0].model
            else:
                raise ValueError("model must be provided when clients list is empty")

        timeout_ms = _parse_timeout_ms(payload)
        retry = _parse_retry_config(payload)

        return cls(
            provider=provider,
            model=model,
            clients_config_path=_require_non_empty_string(clients_config_path, "clients_config_path"),
            routing_mode=str(payload.get("routing_mode", "sticky")).strip() or "sticky",
            routing_family=str(payload.get("routing_family", "")).strip(),
            sticky_client_name=sticky_client_name,
            retry_strategy=str(payload.get("retry_strategy", "auto")).strip() or "auto",
            enable_live_calls=bool(payload.get("enable_live_calls", False)),
            clients=tuple(clients),
            temperature=float(payload.get("temperature", 0.2)),
            max_tokens=_coerce_positive_int(payload.get("max_tokens", 2500), "max_tokens"),
            timeout_ms=timeout_ms,
            retry=retry,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "clients_config_path": self.clients_config_path,
            "routing_mode": self.routing_mode,
            "routing_family": self.routing_family,
            "sticky_client_name": self.sticky_client_name,
            "retry_strategy": self.retry_strategy,
            "enable_live_calls": self.enable_live_calls,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "timeout_ms": self.timeout_ms,
            "retry": self.retry.to_dict(),
            "clients": [client.to_dict() for client in self.clients],
        }


@dataclass(frozen=True)
class LLMToolPlanStep:
    tool_name: str
    reason: str


@dataclass(frozen=True)
class LLMToolPlanResult:
    ok: bool
    steps: tuple[LLMToolPlanStep, ...]
    used_live_call: bool
    source: str
    raw_text: str = ""
    error: str | None = None


class LLMService:
    """
    Lightweight LLM infrastructure wrapper.

    Current scope:
    - Provide JSON-based config loading.
    - Build normalized request payloads.
    - Expose basic health metadata for runtime diagnostics.
    """

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    @classmethod
    def from_json(cls, config_path: str | Path | None = None) -> "LLMService":
        return cls(load_llm_config(config_path))

    def build_request(
        self,
        prompt: str,
        system_prompt: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized_prompt = _require_non_empty_string(prompt, "prompt")
        active_client = _resolve_active_client(self.config.clients, self.config.sticky_client_name)
        provider = self.config.provider
        model = self.config.model
        base_url = ""
        api_key_configured = False
        if active_client is not None:
            provider = active_client.infer_provider()
            model = active_client.model
            base_url = active_client.base_url
            api_key_configured = bool(active_client.resolve_api_key())

        return {
            "provider": provider,
            "model": model,
            "input": {
                "system": system_prompt or "",
                "user": normalized_prompt,
            },
            "parameters": {
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
                "timeout_ms": self.config.timeout_ms,
                "retry": self.config.retry.to_dict(),
                "routing_mode": self.config.routing_mode,
                "routing_family": self.config.routing_family,
                "retry_strategy": self.config.retry_strategy,
                "sticky_client_name": self.config.sticky_client_name,
            },
            "transport": {
                "base_url": base_url,
                "api_key_configured": api_key_configured,
            },
            "metadata": dict(metadata or {}),
        }

    async def plan_tools_for_react_async(
        self,
        *,
        task_payload: Mapping[str, Any],
        skill_payload: Mapping[str, Any],
        candidate_tools: Sequence[str],
        max_reasoning_rounds: int,
        max_tool_calls: int,
    ) -> LLMToolPlanResult:
        normalized_candidates = [str(item) for item in candidate_tools if str(item).strip()]
        if not normalized_candidates:
            return LLMToolPlanResult(
                ok=False,
                steps=tuple(),
                used_live_call=False,
                source="fallback",
                error="no_candidate_tools",
            )

        limit = max(1, min(int(max_reasoning_rounds), int(max_tool_calls), len(normalized_candidates)))
        fallback_steps = _fallback_plan_steps(normalized_candidates, limit, reason_prefix="priority_order")
        active_client = _resolve_active_client(self.config.clients, self.config.sticky_client_name)
        if not self.config.enable_live_calls:
            return LLMToolPlanResult(
                ok=True,
                steps=fallback_steps,
                used_live_call=False,
                source="fallback",
                error="live_calls_disabled",
            )
        if active_client is None:
            return LLMToolPlanResult(
                ok=True,
                steps=fallback_steps,
                used_live_call=False,
                source="fallback",
                error="no_active_client",
            )

        api_key = active_client.resolve_api_key()
        if not api_key:
            return LLMToolPlanResult(
                ok=True,
                steps=fallback_steps,
                used_live_call=False,
                source="fallback",
                error="active_client_api_key_missing",
            )

        system_prompt = (
            "You are a strict SC2 tool planner. "
            "Return JSON only: {\"plan\": [{\"tool\": \"...\", \"reason\": \"...\"}], \"termination_reason\": \"...\"}. "
            "Only use tools from candidate_tools."
        )
        user_prompt = json.dumps(
            {
                "task": dict(task_payload),
                "skill": dict(skill_payload),
                "candidate_tools": normalized_candidates,
                "max_reasoning_rounds": int(max_reasoning_rounds),
                "max_tool_calls": int(max_tool_calls),
                "required_plan_length": limit,
            },
            ensure_ascii=False,
        )

        try:
            text = await self._request_chat_completion_async(
                client=active_client,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except Exception as exc:
            return LLMToolPlanResult(
                ok=True,
                steps=fallback_steps,
                used_live_call=False,
                source="fallback",
                error=f"live_call_failed: {exc}",
            )

        parsed_steps = _parse_plan_steps_from_text(text, allowed_tools=set(normalized_candidates), limit=limit)
        if parsed_steps:
            return LLMToolPlanResult(
                ok=True,
                steps=parsed_steps,
                used_live_call=True,
                source="live_llm",
                raw_text=text,
            )
        return LLMToolPlanResult(
            ok=True,
            steps=fallback_steps,
            used_live_call=False,
            source="fallback",
            raw_text=text,
            error="llm_plan_parse_failed",
        )

    async def chat_json_async(
        self,
        *,
        system_prompt: str,
        user_payload: Mapping[str, Any] | Sequence[Any] | str,
    ) -> dict[str, Any] | None:
        if not self.config.enable_live_calls:
            return None
        active_client = _resolve_active_client(self.config.clients, self.config.sticky_client_name)
        if active_client is None:
            return None
        if not active_client.resolve_api_key():
            return None

        if isinstance(user_payload, str):
            user_prompt = user_payload
        else:
            try:
                user_prompt = json.dumps(user_payload, ensure_ascii=False)
            except Exception:
                user_prompt = str(user_payload)

        try:
            text = await self._request_chat_completion_async(
                client=active_client,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except Exception:
            return None
        parsed = _extract_json_object(text)
        if isinstance(parsed, Mapping):
            return dict(parsed)
        return None

    def plan_tools_for_react(
        self,
        *,
        task_payload: Mapping[str, Any],
        skill_payload: Mapping[str, Any],
        candidate_tools: Sequence[str],
        max_reasoning_rounds: int,
        max_tool_calls: int,
    ) -> LLMToolPlanResult:
        return _run_sync(
            self.plan_tools_for_react_async(
                task_payload=task_payload,
                skill_payload=skill_payload,
                candidate_tools=candidate_tools,
                max_reasoning_rounds=max_reasoning_rounds,
                max_tool_calls=max_tool_calls,
            )
        )

    async def _request_chat_completion_async(
        self,
        *,
        client: LLMClientConfig,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        """
        Async chat completion request path.

        Strategy:
        1. Try native async HTTP via `httpx.AsyncClient` when available.
        2. Fall back to thread-bridged sync urllib path for compatibility.
        """
        endpoint = _build_chat_endpoint(client.base_url)
        payload = {
            "model": client.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {client.resolve_api_key()}",
            "Content-Type": "application/json",
        }
        timeout_sec = self.config.timeout_ms / 1000.0

        httpx_async = _try_import_httpx_async_client()
        if httpx_async is not None:
            try:
                raw_text = await _httpx_post_json_async(
                    async_client_cls=httpx_async,
                    endpoint=endpoint,
                    payload=payload,
                    headers=headers,
                    timeout_sec=timeout_sec,
                )
                payload_obj = json.loads(raw_text or "{}")
                message_text = _extract_chat_message_text(payload_obj)
                if not message_text.strip():
                    raise RuntimeError("chat_completion_empty_message")
                return message_text
            except Exception:
                # Keep compatibility by falling back to urllib bridge.
                pass

        return await asyncio.to_thread(
            self._request_chat_completion,
            client=client,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )

    def _request_chat_completion(
        self,
        *,
        client: LLMClientConfig,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        endpoint = _build_chat_endpoint(client.base_url)
        payload = {
            "model": client.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            endpoint,
            data=body,
            headers={
                "Authorization": f"Bearer {client.resolve_api_key()}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_ms / 1000.0) as response:
                raw_text = response.read().decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as exc:
            error_body = ""
            try:
                error_body = exc.read().decode("utf-8", errors="ignore")
            except Exception:
                error_body = str(exc)
            raise RuntimeError(f"http_error status={exc.code} body={error_body}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"url_error: {exc}") from exc

        payload_obj = json.loads(raw_text or "{}")
        message_text = _extract_chat_message_text(payload_obj)
        if not message_text.strip():
            raise RuntimeError("chat_completion_empty_message")
        return message_text

    def healthcheck(self) -> dict[str, Any]:
        active_client = _resolve_active_client(self.config.clients, self.config.sticky_client_name)
        configured_client_count = sum(1 for client in self.config.clients if client.resolve_api_key())
        return {
            "ok": True,
            "provider": self.config.provider,
            "model": self.config.model,
            "timeout_ms": self.config.timeout_ms,
            "retry_attempts": self.config.retry.max_attempts,
            "routing_mode": self.config.routing_mode,
            "retry_strategy": self.config.retry_strategy,
            "clients_config_path": self.config.clients_config_path,
            "clients_loaded": len(self.config.clients),
            "clients_with_api_key": configured_client_count,
            "active_client_name": active_client.name if active_client is not None else "",
            "enable_live_calls": self.config.enable_live_calls,
        }


def load_llm_config(config_path: str | Path | None = None) -> LLMConfig:
    path = Path(config_path) if config_path is not None else Path(__file__).resolve().parent / "config.json"
    payload = _load_json_object(path)
    clients_config_path = str(payload.get("clients_config_path", "infra/llm/clients.json")).strip()
    clients_file = _resolve_clients_config_path(path.parent, clients_config_path)
    clients = load_llm_clients_config(clients_file)
    return LLMConfig.from_dict(
        payload,
        clients_config_path=clients_config_path,
        clients=clients,
    )


def load_llm_clients_config(config_path: str | Path) -> tuple[LLMClientConfig, ...]:
    path = Path(config_path)
    payload = _load_json_object(path)
    raw_clients = payload.get("clients", [])
    if not isinstance(raw_clients, list):
        raise TypeError("clients must be a list")
    parsed_clients: list[LLMClientConfig] = []
    for index, item in enumerate(raw_clients):
        if not isinstance(item, Mapping):
            continue
        parsed_clients.append(LLMClientConfig.from_dict(item, index))
    return tuple(parsed_clients)


def _load_json_object(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise TypeError(f"json root must be object: {path}")
    return payload


def _require_non_empty_string(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return raw.strip()


def _coerce_positive_int(raw: Any, field_name: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a positive integer") from exc
    if value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return value


def _parse_timeout_ms(payload: Mapping[str, Any]) -> int:
    if "timeout_ms" in payload:
        return _coerce_positive_int(payload.get("timeout_ms"), "timeout_ms")
    timeout_seconds = float(payload.get("timeout_seconds", 30.0))
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    return int(timeout_seconds * 1000)


def _parse_retry_config(payload: Mapping[str, Any]) -> LLMRetryConfig:
    raw_retry = payload.get("retry")
    if isinstance(raw_retry, Mapping):
        return LLMRetryConfig.from_dict(raw_retry)

    max_attempts = _coerce_positive_int(payload.get("max_retries", 3), "max_retries")
    backoff_seconds = float(payload.get("retry_backoff_seconds", 1.0))
    if backoff_seconds < 0:
        raise ValueError("retry_backoff_seconds must be >= 0")
    return LLMRetryConfig(
        max_attempts=max_attempts,
        backoff_ms=int(backoff_seconds * 1000),
    )


def _resolve_clients_config_path(config_dir: Path, clients_config_path: str) -> Path:
    raw = _require_non_empty_string(clients_config_path, "clients_config_path")
    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate

    by_config_dir = config_dir / candidate
    if by_config_dir.exists():
        return by_config_dir

    by_cwd = Path.cwd() / candidate
    if by_cwd.exists():
        return by_cwd

    if len(config_dir.parents) >= 2:
        by_repo_root = config_dir.parents[1] / candidate
        if by_repo_root.exists():
            return by_repo_root

    return by_cwd


def _find_client_by_name(clients: Sequence[LLMClientConfig], client_name: str) -> LLMClientConfig | None:
    if not client_name:
        return None
    for client in clients:
        if client.name == client_name:
            return client
    return None


def _resolve_active_client(clients: Sequence[LLMClientConfig], sticky_name: str) -> LLMClientConfig | None:
    sticky = _find_client_by_name(clients, sticky_name)
    if sticky is not None:
        return sticky
    return clients[0] if clients else None


def _build_chat_endpoint(base_url: str) -> str:
    normalized = _require_non_empty_string(base_url, "base_url").rstrip("/")
    if normalized.endswith("/chat/completions"):
        return normalized
    return f"{normalized}/chat/completions"


def _extract_chat_message_text(payload: Mapping[str, Any]) -> str:
    choices = payload.get("choices", [])
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, Mapping):
        return ""
    message = first.get("message", {})
    if not isinstance(message, Mapping):
        return ""
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for item in content:
            if isinstance(item, Mapping):
                text = item.get("text")
                if isinstance(text, str):
                    pieces.append(text)
            elif isinstance(item, str):
                pieces.append(item)
        return "".join(pieces)
    return str(content)


def _fallback_plan_steps(
    candidate_tools: Sequence[str],
    limit: int,
    reason_prefix: str,
) -> tuple[LLMToolPlanStep, ...]:
    steps: list[LLMToolPlanStep] = []
    for index, tool_name in enumerate(candidate_tools[:limit]):
        steps.append(
            LLMToolPlanStep(
                tool_name=tool_name,
                reason=f"fallback:{reason_prefix}:rank={index + 1}",
            )
        )
    return tuple(steps)


def _parse_plan_steps_from_text(
    raw_text: str,
    *,
    allowed_tools: set[str],
    limit: int,
) -> tuple[LLMToolPlanStep, ...]:
    if not raw_text.strip():
        return tuple()
    payload = _extract_json_object(raw_text)
    if not isinstance(payload, Mapping):
        return tuple()
    raw_plan = payload.get("plan", [])
    if not isinstance(raw_plan, list):
        return tuple()

    parsed: list[LLMToolPlanStep] = []
    seen: set[str] = set()
    for item in raw_plan:
        if len(parsed) >= limit:
            break
        if not isinstance(item, Mapping):
            continue
        tool_name = str(item.get("tool", "")).strip()
        if not tool_name or tool_name in seen or tool_name not in allowed_tools:
            continue
        reason = str(item.get("reason", "")).strip() or "planned_by_llm"
        parsed.append(LLMToolPlanStep(tool_name=tool_name, reason=reason))
        seen.add(tool_name)
    return tuple(parsed)


def _extract_json_object(raw_text: str) -> Mapping[str, Any] | None:
    text = raw_text.strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
        return payload if isinstance(payload, Mapping) else None
    except json.JSONDecodeError:
        pass

    code_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if code_match:
        candidate = code_match.group(1)
        try:
            payload = json.loads(candidate)
            return payload if isinstance(payload, Mapping) else None
        except json.JSONDecodeError:
            pass

    brace_match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if brace_match:
        candidate = brace_match.group(0)
        try:
            payload = json.loads(candidate)
            return payload if isinstance(payload, Mapping) else None
        except json.JSONDecodeError:
            return None
    return None


def _try_import_httpx_async_client() -> Any | None:
    try:
        import httpx  # type: ignore
    except Exception:
        return None
    return getattr(httpx, "AsyncClient", None)


async def _httpx_post_json_async(
    *,
    async_client_cls: Any,
    endpoint: str,
    payload: Mapping[str, Any],
    headers: Mapping[str, str],
    timeout_sec: float,
) -> str:
    async with async_client_cls(timeout=timeout_sec) as client:
        response = await client.post(endpoint, json=dict(payload), headers=dict(headers))
        response.raise_for_status()
        return str(response.text)


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "LLMService sync API cannot run inside an active event loop; "
        "use plan_tools_for_react_async instead."
    )


def _run_self_test() -> int:
    report: dict[str, Any]
    try:
        config = load_llm_config()
        service = LLMService(config)
        request = service.build_request(
            prompt="self-test prompt",
            system_prompt="self-test system",
            metadata={"source": "infra.llm.service.__main__"},
        )
        plan_result = service.plan_tools_for_react(
            task_payload={"task_id": "self-test", "goal": "collect then act"},
            skill_payload={"skill_name": "build"},
            candidate_tools=("botai_get_minerals", "botai_build"),
            max_reasoning_rounds=2,
            max_tool_calls=2,
        )
        health = service.healthcheck()
        checks = {
            "provider_present": bool(request.get("provider")),
            "model_present": bool(request.get("model")),
            "clients_loaded": int(health.get("clients_loaded", 0)) >= 1,
            "timeout_positive": int(config.timeout_ms) > 0,
            "plan_steps_present": len(plan_result.steps) >= 1,
        }
        passed = all(checks.values())
        report = {
            "ok": passed,
            "module": "infra.llm.service",
            "checks": checks,
            "active_provider": request.get("provider"),
            "active_model": request.get("model"),
            "routing_mode": config.routing_mode,
            "clients_loaded": health.get("clients_loaded"),
            "clients_with_api_key": health.get("clients_with_api_key"),
            "enable_live_calls": health.get("enable_live_calls"),
            "plan_source": plan_result.source,
            "plan_step_count": len(plan_result.steps),
        }
    except Exception as exc:
        report = {
            "ok": False,
            "module": "infra.llm.service",
            "error": f"{type(exc).__name__}: {exc}",
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(_run_self_test())
