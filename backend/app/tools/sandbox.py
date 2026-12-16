import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from backend.app.schemas.record import RecordCreateRequest
from backend.app.schemas.tool import ToolInvocation
from backend.app.schemas.trust import (
    SandboxCliRequest,
    SandboxExecutionResult,
    SandboxFilesystemRequest,
    SandboxOpenAPIValidateRequest,
    TrustCheckRequest,
    TrustCheckResult,
)


class ToolSandboxExecutor:
    def __init__(self, state: Any, trust_service: Any) -> None:
        self.state = state
        self.trust_service = trust_service
        self.root = Path(__file__).resolve().parents[3]
        self.allowed_roots = [self.root / "samples", self.root / "docs"]
        self.deny_names = {"data", ".git", "config.yml", ".env"}

    def run_filesystem(self, request: SandboxFilesystemRequest) -> SandboxExecutionResult:
        invocation = self._start_invocation("sandbox_filesystem", request.run_id, request.goal_id, request.model_dump(mode="json"))
        start = time.monotonic()
        output: Dict[str, Any] = {}
        error: Optional[str] = None
        try:
            path = self._resolve_sandbox_path(request.path)
            pre = self._trust(invocation, request.goal_id, "sandbox.filesystem", "path:%s" % request.path, request.model_dump(mode="json"), {})
            if not pre.allowed:
                raise PermissionError(pre.blocked_reason or "filesystem sandbox trust check failed")
            if request.operation == "list":
                if not path.is_dir():
                    raise PermissionError("path is not a directory")
                entries = sorted(item.name for item in path.iterdir() if not item.name.startswith("."))
                output = {"operation": "list", "path": request.path, "entries": entries[:200]}
            else:
                if not path.is_file():
                    raise PermissionError("path is not a file")
                data = path.read_text(encoding="utf-8", errors="replace")
                truncated = len(data.encode("utf-8")) > request.max_output_bytes
                output = {
                    "operation": "read",
                    "path": request.path,
                    "text": self._truncate_text(data, request.max_output_bytes),
                    "truncated": truncated,
                }
            post = self._trust(invocation, request.goal_id, "sandbox.filesystem", "path:%s" % request.path, invocation.input, output)
            output = post.redacted_output
            status = "completed"
            trust = post
        except Exception as exc:
            error = str(exc)
            status = "failed"
            output = {}
            trust = self._trust(invocation, request.goal_id, "sandbox.filesystem", "path:%s" % request.path, invocation.input, {"error": error})
        invocation.output = output
        invocation.error = error
        invocation.status = status
        self._finish_invocation(invocation)
        self._write_invocation_record(invocation, request.goal_id)
        return SandboxExecutionResult(
            sandbox_kind="filesystem",
            status=status,
            output=output,
            error=error,
            duration_ms=self._duration_ms(start),
            trust=trust,
            tool_invocation_id=invocation.tool_invocation_id,
            audit_record_id=trust.audit_record_id,
        )

    def run_cli(self, request: SandboxCliRequest) -> SandboxExecutionResult:
        invocation = self._start_invocation("sandbox_cli", request.run_id, request.goal_id, request.model_dump(mode="json"))
        start = time.monotonic()
        output: Dict[str, Any] = {}
        error: Optional[str] = None
        try:
            argv = self._validate_argv(request.argv)
            pre = self._trust(invocation, request.goal_id, "sandbox.cli", " ".join(argv), request.model_dump(mode="json"), {})
            if not pre.allowed:
                raise PermissionError(pre.blocked_reason or "cli sandbox trust check failed")
            completed = subprocess.run(
                argv,
                cwd=str(self.root),
                text=True,
                capture_output=True,
                timeout=max(0.1, min(request.timeout_seconds, 10.0)),
                shell=False,
            )
            stdout = self._truncate_text(completed.stdout, request.max_output_bytes)
            stderr = self._truncate_text(completed.stderr, request.max_output_bytes)
            output = {
                "argv": argv,
                "exit_code": completed.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "stdout_truncated": len(completed.stdout.encode("utf-8")) > request.max_output_bytes,
                "stderr_truncated": len(completed.stderr.encode("utf-8")) > request.max_output_bytes,
            }
            post = self._trust(invocation, request.goal_id, "sandbox.cli", " ".join(argv), invocation.input, output)
            output = post.redacted_output
            status = "completed" if completed.returncode == 0 else "failed"
            trust = post
            if completed.returncode != 0:
                error = "command exited with status %s" % completed.returncode
        except subprocess.TimeoutExpired:
            error = "command timed out"
            status = "failed"
            output = {"timeout": True}
            trust = self._trust(invocation, request.goal_id, "sandbox.cli", " ".join(request.argv), invocation.input, {"error": error})
        except Exception as exc:
            error = str(exc)
            status = "failed"
            output = {}
            trust = self._trust(invocation, request.goal_id, "sandbox.cli", " ".join(request.argv), invocation.input, {"error": error})
        invocation.output = output
        invocation.error = error
        invocation.status = status
        self._finish_invocation(invocation)
        self._write_invocation_record(invocation, request.goal_id)
        return SandboxExecutionResult(
            sandbox_kind="cli",
            status=status,
            output=output,
            error=error,
            duration_ms=self._duration_ms(start),
            trust=trust,
            tool_invocation_id=invocation.tool_invocation_id,
            audit_record_id=trust.audit_record_id,
        )

    def validate_openapi(self, request: SandboxOpenAPIValidateRequest) -> SandboxExecutionResult:
        invocation = self._start_invocation("sandbox_openapi_validate", request.run_id, request.goal_id, request.model_dump(mode="json"))
        start = time.monotonic()
        output: Dict[str, Any] = {}
        error: Optional[str] = None
        try:
            parsed = urlparse(request.url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise PermissionError("url must be absolute http or https")
            encoded_body = str(request.body).encode("utf-8")
            if len(encoded_body) > request.max_body_bytes:
                raise PermissionError("body exceeds max_body_bytes")
            pre = self._trust(
                invocation,
                request.goal_id,
                "sandbox.openapi.validate",
                request.url,
                request.model_dump(mode="json"),
                {},
                permission_level=request.permission_level,
            )
            output = {
                "valid": pre.allowed,
                "network_executed": False,
                "would_require_approval": pre.requires_approval,
                "method": request.method,
                "url": request.url,
            }
            post = self._trust(
                invocation,
                request.goal_id,
                "sandbox.openapi.validate",
                request.url,
                pre.redacted_input,
                output,
                permission_level=request.permission_level,
            )
            output = post.redacted_output
            status = "completed" if pre.allowed else "failed"
            trust = post
            if not pre.allowed:
                error = pre.blocked_reason or "openapi validation failed"
        except Exception as exc:
            error = str(exc)
            status = "failed"
            output = {"network_executed": False}
            trust = self._trust(invocation, request.goal_id, "sandbox.openapi.validate", request.url, invocation.input, {"error": error}, permission_level=request.permission_level)
        invocation.output = output
        invocation.error = error
        invocation.status = status
        self._finish_invocation(invocation)
        self._write_invocation_record(invocation, request.goal_id)
        return SandboxExecutionResult(
            sandbox_kind="openapi",
            status=status,
            output=output,
            error=error,
            duration_ms=self._duration_ms(start),
            trust=trust,
            tool_invocation_id=invocation.tool_invocation_id,
            audit_record_id=trust.audit_record_id,
        )

    def _start_invocation(self, tool_name: str, run_id: str, goal_id: str, input_data: Dict[str, Any]) -> ToolInvocation:
        spec = self.state.tool_specs.get(tool_name)
        invocation = ToolInvocation(
            tool_id=spec.tool_id if spec else None,
            tool_name=tool_name,
            run_id=run_id,
            caller="public_api",
            input=input_data,
            status="running",
        )
        self.state.add_tool_invocation(invocation)
        return invocation

    def _finish_invocation(self, invocation: ToolInvocation) -> None:
        self.state.add_tool_invocation(invocation)

    def _write_invocation_record(self, invocation: ToolInvocation, goal_id: str) -> None:
        record = self.state.add_record(
            RecordCreateRequest(
                run_id=invocation.run_id,
                goal_id=goal_id,
                record_type="tool_invocation",
                phase="act",
                created_by="tool",
                visibility="internal",
                content=invocation.model_dump(mode="json"),
            )
        )
        invocation_entity = self.state.world_store.get_entity_by_external("tool_invocation", invocation.tool_invocation_id)
        record_entity = self.state.world_store.get_entity_by_external("record", record.record_id)
        if invocation_entity is not None and record_entity is not None:
            self.state.world_store.add_relation("produces_record", invocation_entity.entity_id, record_entity.entity_id)

    def _trust(
        self,
        invocation: ToolInvocation,
        goal_id: str,
        action: str,
        resource: str,
        input_data: Dict[str, Any],
        output_data: Dict[str, Any],
        permission_level: str = "safe",
    ) -> TrustCheckResult:
        return self.trust_service.check(
            TrustCheckRequest(
                actor=invocation.caller,
                action=action,
                resource=resource,
                tool_name=invocation.tool_name,
                permission_level=permission_level,
                run_id=invocation.run_id,
                goal_id=goal_id,
                input=input_data,
                output=output_data,
                workspace_id=invocation.workspace_id,
                project_id=invocation.project_id,
                created_by_user_id=invocation.created_by_user_id,
            ),
            tool_invocation_id=invocation.tool_invocation_id,
        )

    def _resolve_sandbox_path(self, value: str) -> Path:
        if "\x00" in value or ".." in Path(value).parts:
            raise PermissionError("path traversal is not allowed")
        path = Path(value)
        if path.is_absolute():
            raise PermissionError("absolute paths are not allowed")
        if any(part.startswith(".") for part in path.parts):
            raise PermissionError("hidden paths are not allowed")
        if any(part in self.deny_names for part in path.parts):
            raise PermissionError("path is denied")
        resolved = (self.root / path).resolve()
        if not any(self._is_relative_to(resolved, root.resolve()) for root in self.allowed_roots):
            raise PermissionError("path is outside sandbox allow roots")
        return resolved

    def _validate_argv(self, argv: List[str]) -> List[str]:
        if not argv:
            raise PermissionError("argv must not be empty")
        for item in argv:
            if any(token in item for token in (";", "&&", "||", "|", "`", "$(", ">", "<")):
                raise PermissionError("shell metacharacters are not allowed")
        command = argv[0]
        if command == "python3":
            if argv == ["python3", "--version"]:
                return argv
            if len(argv) >= 3 and argv[1] == "-c":
                return argv
            raise PermissionError("python3 is limited to --version or -c")
        if command in {"pwd", "echo"}:
            return argv
        if command == "ls":
            if len(argv) == 1:
                return argv
            self._resolve_sandbox_path(argv[-1])
            return argv
        if command == "cat":
            if len(argv) != 2:
                raise PermissionError("cat requires exactly one sandbox path")
            self._resolve_sandbox_path(argv[1])
            return argv
        raise PermissionError("command is not allowed")

    def _truncate_text(self, text: str, max_bytes: int) -> str:
        encoded = text.encode("utf-8")
        if len(encoded) <= max_bytes:
            return text
        return encoded[:max_bytes].decode("utf-8", errors="ignore")

    def _duration_ms(self, start: float) -> int:
        return int((time.monotonic() - start) * 1000)

    def _is_relative_to(self, path: Path, root: Path) -> bool:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            return False
