"""Model interface. The agent depends on this, so tests can swap in a fake model.

Inside the app, messages and content blocks use one shape (plain dicts):
  {"type": "text", "text": ...}
  {"type": "tool_use", "id": ..., "name": ..., "input": {...}}
  {"type": "tool_result", "tool_use_id": ..., "content": "<json string>"}
Each provider class converts to and from its own API format.
"""
import json
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import httpx

from . import config


@dataclass
class LLMResponse:
    content: list[dict]
    stop_reason: str


class LLM(Protocol):
    model: str

    def complete(self, system: str, messages: list[dict], tools: list[dict] | None = None,
                 max_tokens: int = 2048, tool_choice: str = "auto") -> LLMResponse:
        """tool_choice: "auto" (model decides), "any" (must call some tool),
        or a tool name (must call exactly that tool). Ignored when no tools are given."""
        ...


class LLMError(RuntimeError):
    pass


class ToolCallError(LLMError):
    """The provider rejected the model's tool call as malformed (e.g. arguments not matching the schema).
    `detail` is a short explanation that can be shown to the model so it can try again."""

    def __init__(self, message: str, detail: str):
        super().__init__(message)
        self.detail = detail


# ---------------------------------------------------------------- Groq
class GroqLLM:
    """Groq's OpenAI-compatible Chat Completions API (https://api.groq.com/openai/v1).

    Format checked against Groq's docs on 5 Dec 2026:
    - tools: {"type": "function", "function": {"name", "description", "parameters"}}
    - the model replies with message.tool_calls[] whose function.arguments is a JSON string
    - results go back as {"role": "tool", "tool_call_id": ..., "content": ...}
    - `messages[].name` is NOT supported (400 error), so it is never sent.
    """

    def __init__(self, model: str | None = None, api_key: str | None = None,
                 transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):
        key = api_key or config.GROQ_API_KEY
        if not key:
            raise RuntimeError("GROQ_API_KEY is not set.")
        self.model = model or config.LLM_MODEL
        self.sleep = sleep
        self.client = httpx.Client(
            base_url=config.GROQ_BASE_URL, transport=transport, timeout=60,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )

    @staticmethod
    def to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for m in messages:
            content = m["content"]
            if isinstance(content, str):
                out.append({"role": m["role"], "content": content})
                continue
            if m["role"] == "assistant":
                text = "".join(b["text"] for b in content if b["type"] == "text")
                calls = [
                    {"id": b["id"], "type": "function",
                     "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                    for b in content if b["type"] == "tool_use"
                ]
                msg: dict = {"role": "assistant", "content": text or None}
                if calls:
                    msg["tool_calls"] = calls
                out.append(msg)
            else:  # user turn: tool results and/or text
                for b in content:
                    if b["type"] == "tool_result":
                        out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]})
                    elif b["type"] == "text":
                        out.append({"role": "user", "content": b["text"]})
        return out

    @staticmethod
    def to_openai_tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                  "parameters": t["input_schema"]}} for t in tools]

    @staticmethod
    def from_openai_message(msg: dict) -> list[dict]:
        blocks: list[dict] = []
        if msg.get("content"):
            blocks.append({"type": "text", "text": msg["content"]})
        for call in msg.get("tool_calls") or []:
            fn = call.get("function", {})
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError
            except ValueError:
                # Passed through so the agent replies "missing argument" and the model can retry.
                args = {"_unparseable_arguments": fn.get("arguments")}
            blocks.append({"type": "tool_use", "id": call["id"], "name": fn.get("name", ""), "input": args})
        return blocks

    @staticmethod
    def to_openai_tool_choice(tool_choice: str):
        # Values from Groq's docs (checked 6 Dec 2026): "auto", "required",
        # or {"type": "function", "function": {"name": ...}} to force one tool.
        if tool_choice == "auto":
            return "auto"
        if tool_choice == "any":
            return "required"
        return {"type": "function", "function": {"name": tool_choice}}

    @staticmethod
    def tool_call_error_detail(r: httpx.Response) -> str | None:
        """If this 400 is Groq rejecting the model's tool call, return its explanation, else None.
        Groq returns code "tool_use_failed" and puts the model's attempt in "failed_generation"."""
        try:
            err = r.json().get("error", {})
        except ValueError:
            return None
        if err.get("code") != "tool_use_failed" and "failed_generation" not in err:
            return None
        return str(err.get("message") or "invalid tool call")[:400]

    def complete(self, system, messages, tools=None, max_tokens=2048, tool_choice="auto") -> LLMResponse:
        body: dict = {
            "model": self.model,
            "messages": self.to_openai_messages(system, messages),
            "max_tokens": max_tokens,
            "temperature": 0.1,
        }
        if tools:
            body["tools"] = self.to_openai_tools(tools)
            body["tool_choice"] = self.to_openai_tool_choice(tool_choice)

        for attempt in range(config.LLM_MAX_RETRIES + 1):
            r = self.client.post("/chat/completions", json=body)
            if r.status_code == 429 and attempt == config.LLM_MAX_RETRIES:
                break
            if r.status_code == 429:
                # Groq sets retry-after (seconds) on 429 responses.
                try:
                    wait = float(r.headers.get("retry-after", "2"))
                except ValueError:
                    wait = 2.0
                self.sleep(min(wait, config.LLM_MAX_WAIT_SECONDS))
                continue
            if r.status_code == 400:
                detail = self.tool_call_error_detail(r)
                if detail is not None:
                    # Raised to the caller, which tells the model what was wrong so the next request
                    # differs. Re-sending the identical request did not help in a live run (6 Dec 2026):
                    # three identical attempts failed the same way.
                    raise ToolCallError(f"Groq API error 400: {r.text[:300]}", detail)
            if r.status_code == 413:
                raise LLMError("Groq API error 413: this request is larger than your plan allows per minute for "
                               "this model. Lower MAX_REQUEST_TOKENS in .env (see config.py). " + r.text[:300])
            if r.status_code >= 400:
                raise LLMError(f"Groq API error {r.status_code}: {r.text[:300]}")
            choice = r.json()["choices"][0]
            return LLMResponse(self.from_openai_message(choice["message"]), choice.get("finish_reason") or "")
        raise LLMError("Groq API: still rate-limited after retries. Check your limits at console.groq.com/settings/limits.")


# ---------------------------------------------------------------- Anthropic (optional)
class AnthropicLLM:
    def __init__(self, model: str | None = None, api_key: str | None = None):
        import anthropic

        key = api_key or config.ANTHROPIC_API_KEY
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")
        self.client = anthropic.Anthropic(api_key=key)
        self.model = model or config.LLM_MODEL

    def complete(self, system, messages, tools=None, max_tokens=2048, tool_choice="auto") -> LLMResponse:
        kwargs = dict(model=self.model, system=system, messages=messages, max_tokens=max_tokens)
        if tools:
            kwargs["tools"] = tools
            if tool_choice == "any":
                kwargs["tool_choice"] = {"type": "any"}
            elif tool_choice != "auto":
                kwargs["tool_choice"] = {"type": "tool", "name": tool_choice}
        resp = self.client.messages.create(**kwargs)
        blocks: list[dict] = []
        for b in resp.content:
            if b.type == "text":
                blocks.append({"type": "text", "text": b.text})
            elif b.type == "tool_use":
                blocks.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
        return LLMResponse(blocks, resp.stop_reason or "")


def make_llm() -> LLM:
    if config.LLM_PROVIDER == "groq":
        return GroqLLM()
    if config.LLM_PROVIDER == "anthropic":
        return AnthropicLLM()
    raise RuntimeError(f"Unknown LLM_PROVIDER '{config.LLM_PROVIDER}'. Use 'groq' or 'anthropic'.")
