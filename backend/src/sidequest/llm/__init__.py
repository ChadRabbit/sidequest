"""One model interface, three providers. Agents only ever call `structured()` or `chat()`."""

from __future__ import annotations

import copy
import json
import re
import subprocess
from typing import TypeVar

import httpx
from pydantic import BaseModel

from ..config import Settings

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic JSON schema with additionalProperties=false on every object."""
    schema = copy.deepcopy(model.model_json_schema())

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
            node.pop("title", None)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    return schema


def _first_json(text: str) -> str:
    """Pull the JSON object out of a reply that may carry prose or code fences."""
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        return fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMError(f"no JSON object in reply: {text[:200]}")
    return text[start : end + 1]


class LLM:
    def __init__(self, provider: str, model: str, settings: Settings):
        self.provider = provider
        self.model = model
        self.settings = settings
        self._client = None

    # ---------- public ----------
    def structured(self, system: str, prompt: str, schema: type[T], effort: str = "medium") -> T:
        js = strict_schema(schema)
        if self.provider == "anthropic":
            text = self._anthropic(system, [{"role": "user", "content": prompt}], effort, js)
        elif self.provider == "ollama":
            text = self._ollama(system, [{"role": "user", "content": prompt}], js)
        elif self.provider == "claude_cli":
            text = self._claude_cli(system, prompt, js)
        else:
            raise LLMError(f"unknown provider {self.provider}")
        try:
            return schema.model_validate_json(_first_json(text))
        except Exception as e:  # noqa: BLE001 - surface the bad payload
            raise LLMError(f"{self.provider} returned output that failed {schema.__name__}: {e}\n{text[:500]}") from e

    def chat(self, system: str, messages: list[dict], effort: str = "medium") -> str:
        if self.provider == "anthropic":
            return self._anthropic(system, messages, effort, None)
        if self.provider == "ollama":
            return self._ollama(system, messages, None)
        if self.provider == "claude_cli":
            transcript = "\n\n".join(f"{m['role'].upper()}: {m['content']}" for m in messages)
            return self._claude_cli(system, transcript + "\n\nASSISTANT:", None)
        raise LLMError(f"unknown provider {self.provider}")

    # ---------- providers ----------
    def _anthropic(self, system: str, messages: list[dict], effort: str, schema: dict | None) -> str:
        import anthropic

        if self._client is None:
            self._client = anthropic.Anthropic()
        output_config: dict = {"effort": effort}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        try:
            resp = self._client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                messages=messages,
                output_config=output_config,
                # server-side refusal fallback: a declined request is retried on another model
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise LLMError("Anthropic auth failed: set ANTHROPIC_API_KEY or use provider claude_cli/ollama") from e
        except anthropic.RateLimitError as e:
            raise LLMError("Anthropic rate limit hit; retry later") from e
        except anthropic.APIStatusError as e:
            raise LLMError(f"Anthropic API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("cannot reach the Anthropic API") from e
        if resp.stop_reason == "refusal":
            raise LLMError("model declined this request")
        return "".join(b.text for b in resp.content if b.type == "text")

    def _ollama(self, system: str, messages: list[dict], schema: dict | None) -> str:
        body = {
            "model": self.model if ":" in self.model else self.settings["ollama_model"],
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": False,
            "options": {"temperature": 0},
        }
        if schema:
            body["format"] = schema
        try:
            r = httpx.post(f"{self.settings['ollama_url']}/api/chat", json=body, timeout=600)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama call failed: {e}") from e
        return r.json()["message"]["content"]

    def _claude_cli(self, system: str, prompt: str, schema: dict | None) -> str:
        cmd = [
            "claude", "-p", "--output-format", "json", "--no-session-persistence",
            "--tools", "", "--strict-mcp-config", "--system-prompt", system,
        ]
        if schema:
            cmd += ["--json-schema", json.dumps(schema)]
        if self.model.startswith("claude-"):
            cmd += ["--model", self.model]
        try:
            out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=900)
        except FileNotFoundError as e:
            raise LLMError("the `claude` CLI is not on PATH") from e
        if out.returncode != 0:
            raise LLMError(f"claude CLI failed: {out.stderr[:500] or out.stdout[:500]}")
        payload = json.loads(out.stdout)
        if payload.get("is_error"):
            raise LLMError(f"claude CLI error: {str(payload.get('result'))[:500]}")
        if schema and payload.get("structured_output") is not None:
            return json.dumps(payload["structured_output"])
        return payload.get("result", "")


def for_agent(settings: Settings, agent: str) -> LLM:
    cfg = settings.agent(agent)
    model = cfg["model"]
    if cfg["provider"] == "ollama" and model.startswith("claude-"):
        model = settings["ollama_model"]
    return LLM(cfg["provider"], model, settings)
