from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any, Callable

from server.agent_runner import ACTION_ALLOW, AgentRunner, build_sandbox, decide_tool


SECRET_ENV_MARKERS = ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")
SECRET_FILE_NAMES = {".env", "credentials.dpapi.json"}


class GeminiToolExecutor:
    def __init__(
        self,
        repo_root: Path,
        projects_dir: Path,
        runner: AgentRunner,
        project_resolver: Callable[[str], Path],
    ) -> None:
        self.repo_root = repo_root
        self.projects_dir = projects_dir
        self.runner = runner
        self.project_resolver = project_resolver

    @staticmethod
    def safe_command_env() -> dict[str, str]:
        return {
            key: value
            for key, value in os.environ.items()
            if not any(marker in key.upper() for marker in SECRET_ENV_MARKERS)
        }

    @staticmethod
    def _is_secret_path(path: Path) -> bool:
        return path.name.lower() in SECRET_FILE_NAMES or path.suffix.lower() in {
            ".pem",
            ".p12",
            ".pfx",
        }

    @staticmethod
    def _command_reads_secret(command: str) -> bool:
        return bool(
            re.search(
                r"(?:^|[\\/\s'\"])(?:\.env|credentials\.dpapi\.json)(?:$|[\s'\"])",
                command,
                re.I,
            )
            or re.search(r"\.(?:pem|p12|pfx)(?:$|[\s'\"])", command, re.I)
        )

    async def execute(self, project_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
        project = self.project_resolver(project_id)
        if name == "list_project_files":
            root = (project / str(args.get("path") or ".")).resolve()
            if root != project and project not in root.parents:
                return {"success": False, "error": "path outside project"}
            files = [
                path.relative_to(project).as_posix()
                for path in root.rglob("*")
                if path.is_file()
            ][:500]
            return {"success": True, "files": files}
        if name == "read_workspace_file":
            path = Path(str(args.get("path") or ""))
            path = path.resolve() if path.is_absolute() else (self.repo_root / path).resolve()
            if not any(path == root or root in path.parents for root in (self.repo_root, project)):
                return {"success": False, "error": "path outside workspace"}
            if self._is_secret_path(path):
                return {"success": False, "error": "credential files cannot be read by the agent"}
            return {"success": True, "content": path.read_text(encoding="utf-8")[:500_000]}
        if name == "write_project_file":
            path = (project / str(args.get("path") or "")).resolve()
            allowed = {".json", ".md", ".txt", ".srt", ".vtt", ".yaml", ".yml"}
            if project not in path.parents or path.suffix.lower() not in allowed:
                return {"success": False, "error": "invalid project file path"}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(args.get("content") or ""), encoding="utf-8")
            return {"success": True, "path": path.relative_to(project).as_posix()}
        if name == "run_command":
            return await self._run_command(project_id, args)
        if name == "run_media_op":
            return await self.runner._run_media_op(
                project_id,
                str(args.get("tool") or ""),
                args.get("input") or {},
            )
        if name == "render":
            return await self.runner._run_render(project_id, args)
        if name == "store_asset":
            return await self.runner._store_asset(project_id, args)
        return {"success": False, "error": f"unknown tool {name}"}

    async def _run_command(self, project_id: str, args: dict[str, Any]) -> dict[str, Any]:
        command = str(args.get("command") or "")
        if self._command_reads_secret(command):
            return {"success": False, "error": "commands cannot read credential files"}
        sandbox = build_sandbox(self.repo_root, self.projects_dir)
        decision = decide_tool("Bash", {"command": command}, sandbox)
        if decision.action != ACTION_ALLOW:
            approved = await self.runner._confirm(
                project_id,
                "Bash",
                {"command": command},
                decision.reason,
            )
            if not approved:
                return {"success": False, "error": "command denied"}
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=self.repo_root,
            env=self.safe_command_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            timeout = min(int(args.get("timeout_s") or 120), 900)
            output, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return {"success": False, "error": "command timed out"}
        return {
            "success": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": output.decode("utf-8", errors="replace")[-20_000:],
        }
