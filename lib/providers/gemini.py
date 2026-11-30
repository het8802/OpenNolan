from __future__ import annotations

import asyncio
import json
import mimetypes
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from google.genai import types

from lib.providers.base import EventHandler, ProviderUnavailable
from lib.providers.gemini_contract import SYSTEM_PROMPT, TOOL_DECLARATIONS
from lib.providers.gemini_tools import GeminiToolExecutor
from server.agent_runner import AgentRunner
from server.google_auth import GoogleAIAuth, classify_google_error


DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"

@dataclass
class GeminiTurnResult:
    text: str
    is_error: bool = False
    num_turns: int = 1
    total_cost_usd: None = None
    session_id: Optional[str] = None


class GeminiProvider:
    provider_id = "gemini"

    def __init__(
        self,
        repo_root,
        projects_dir,
        *,
        auth=None,
        model=DEFAULT_GEMINI_MODEL,
        timeout_s=300,
        max_tool_rounds=12,
        render_store=None,
    ):
        self.repo_root = Path(repo_root).resolve()
        self.projects_dir = Path(projects_dir).resolve()
        self.auth = auth or GoogleAIAuth()
        self.model = model
        self.timeout_s = timeout_s
        self.max_tool_rounds = max_tool_rounds
        self._models: dict[str, str] = {}
        self._cached_models: list[dict[str, str]] = []
        self._sessions: dict[str, str] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._tools = AgentRunner(
            repo_root=self.repo_root,
            projects_dir=self.projects_dir,
            render_store=render_store,
        )
        self._tool_executor = GeminiToolExecutor(
            self.repo_root,
            self.projects_dir,
            self._tools,
            self._project,
        )

    def status(self) -> dict[str, Any]:
        state = self.auth.status()
        if state.get("connected") and not self._cached_models:
            try:
                self._cached_models = self.auth.list_models()
            except Exception:
                self._cached_models = []
        return {"id": self.provider_id, "label": "Google Gemini", "configured": bool(state.get("connected")),
                "connected": bool(state.get("connected")), "models": self._cached_models, **state}

    def _project(self, project_id: str) -> Path:
        project = (self.projects_dir / project_id).resolve()
        if self.projects_dir not in project.parents or not project.is_dir():
            raise ProviderUnavailable(f"project {project_id!r} not found")
        return project

    def _history_path(self, project_id: str) -> Path:
        session = self._sessions.get(project_id)
        name = "gemini-session.json" if not session else f"gemini-{re.sub(r'[^A-Za-z0-9_-]', '_', session)}.json"
        return self._project(project_id) / ".mc" / name

    def _load_history(self, project_id: str) -> list[dict[str, str]]:
        try:
            data = json.loads(self._history_path(project_id).read_text(encoding="utf-8"))
            return data.get("messages", []) if isinstance(data.get("messages"), list) else []
        except (OSError, ValueError, TypeError):
            return []

    def _save_history(self, project_id: str, messages: list[dict[str, str]]) -> None:
        path = self._history_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"messages": messages[-80:]}, ensure_ascii=False), encoding="utf-8")

    async def _emit(self, handler: Optional[EventHandler], event: dict[str, Any]) -> None:
        if handler is None:
            return
        value = handler(event)
        if asyncio.iscoroutine(value):
            await value

    async def _uploads(self, client, project: Path, message: str) -> list[Any]:
        uploaded = []
        for raw in re.findall(r"(?m)^\s{3}(.+\.(?:mp4|mov))\]?\s*$", message, re.IGNORECASE):
            path = Path(raw.strip()).resolve()
            if project not in path.parents or not path.is_file():
                continue
            mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
            uploaded.append(await client.aio.files.upload(file=path, config={"mime_type": mime}))
        return uploaded

    def _contents(self, history: list[dict[str, str]], message: str, uploads: list[Any]) -> list[Any]:
        contents: list[Any] = [
            types.Content(role=item["role"], parts=[types.Part(text=item["text"])])
            for item in history if item.get("role") in ("user", "model") and item.get("text")
        ]
        user_parts = [types.Part(text=message)]
        for upload in uploads:
            user_parts.append(
                types.Part.from_uri(
                    file_uri=upload.uri,
                    mime_type=getattr(upload, "mime_type", None) or "video/mp4",
                )
            )
        contents.append(types.Content(role="user", parts=user_parts))
        return contents

    async def _tool(self, project_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
        return await self._tool_executor.execute(project_id, name, args)

    async def _run(self, project_id: str, message: str, handler: Optional[EventHandler]) -> GeminiTurnResult:
        client = self.auth.client()
        history = self._load_history(project_id)
        contents = self._contents(history, message, await self._uploads(client, self._project(project_id), message))
        config = types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT,
            tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)])
        answer = ""
        for round_index in range(self.max_tool_rounds):
            calls = []
            model_parts = []
            async for chunk in client.aio.models.generate_content_stream(
                model=self._models.get(project_id, self.model), contents=contents, config=config):
                text = str(getattr(chunk, "text", "") or "")
                if text:
                    answer += text
                    await self._emit(handler, {"type": "assistant", "items": [{"kind": "text", "text": text}]})
                candidate_parts = []
                for candidate in getattr(chunk, "candidates", None) or []:
                    content = getattr(candidate, "content", None)
                    candidate_parts.extend(getattr(content, "parts", None) or [])
                if candidate_parts:
                    model_parts.extend(candidate_parts)
                    chunk_calls = [
                        part.function_call
                        for part in candidate_parts
                        if getattr(part, "function_call", None)
                    ]
                else:
                    if text:
                        model_parts.append(types.Part(text=text))
                    chunk_calls = getattr(chunk, "function_calls", None) or []
                for call in chunk_calls:
                    calls.append(call)
                    if not candidate_parts:
                        model_parts.append(types.Part.from_function_call(name=call.name, args=dict(call.args or {})))
            if not calls:
                session = self._sessions.setdefault(project_id, uuid.uuid4().hex)
                updated = history + [
                    {"role": "user", "text": message},
                    {"role": "model", "text": answer},
                ]
                self._save_history(project_id, updated)
                result = GeminiTurnResult(text=answer, num_turns=round_index + 1, session_id=session)
                await self._emit(handler, {"type": "result", "is_error": False, "session_id": session,
                                           "num_turns": result.num_turns, "total_cost_usd": None})
                return result
            contents.append(types.Content(role="model", parts=model_parts))
            responses = []
            for call in calls:
                tool_id = getattr(call, "id", None) or uuid.uuid4().hex[:12]
                tool_args = dict(call.args or {})
                await self._emit(handler, {"type": "assistant", "items": [{"kind": "tool_use", "id": tool_id,
                    "name": call.name, "input": tool_args, "detail": call.name}]})
                try:
                    payload = await self._tool(project_id, call.name, tool_args)
                except Exception as exc:
                    payload = {
                        "success": False,
                        "error": f"{type(exc).__name__}: tool execution failed",
                    }
                await self._emit(handler, {"type": "assistant", "items": [{"kind": "tool_result",
                    "tool_use_id": tool_id, "is_error": not payload.get("success", False), "content": payload}]})
                responses.append(types.Part.from_function_response(name=call.name, response=payload))
            contents.append(types.Content(role="user", parts=responses))
        raise RuntimeError("Gemini tool-call limit reached")

    async def run_turn(self, project_id: str, message: str, *, on_event=None, session_id=None):
        task = asyncio.create_task(self._run(project_id, message, on_event))
        self._tasks[project_id] = task
        self._tools._emit[project_id] = on_event
        try:
            return await asyncio.wait_for(task, timeout=self.timeout_s)
        except asyncio.TimeoutError as exc:
            raise TimeoutError("Gemini request timed out") from exc
        except Exception as exc:
            if isinstance(exc, (RuntimeError, ProviderUnavailable, TimeoutError)):
                raise
            safe = classify_google_error(exc)
            raise RuntimeError(safe["message"]) from exc
        finally:
            self._tasks.pop(project_id, None)
            self._tools._emit.pop(project_id, None)

    async def switch_session(self, project_id: str, session_id: Optional[str]) -> None:
        if session_id:
            self._sessions[project_id] = session_id
        else:
            self._sessions.pop(project_id, None)

    async def set_model(self, project_id: str, model: Optional[str]) -> None:
        if not self._cached_models:
            self._cached_models = self.auth.list_models()
        valid = {item["id"] for item in self._cached_models}
        if model in valid:
            self._models[project_id] = str(model)

    async def interrupt(self, project_id: str) -> bool:
        task = self._tasks.get(project_id)
        if task is None:
            return False
        task.cancel()
        return True

    def resolve_confirm(self, *args, **kwargs):
        return self._tools.resolve_confirm(*args, **kwargs)

    def resolve_answer(self, *args, **kwargs):
        return self._tools.resolve_answer(*args, **kwargs)

    def resolve_key_request(self, *args, **kwargs):
        return self._tools.resolve_key_request(*args, **kwargs)

    def resolve_capability_request(self, *args, **kwargs):
        return self._tools.resolve_capability_request(*args, **kwargs)

    async def aclose(self) -> None:
        await self._tools.aclose()
