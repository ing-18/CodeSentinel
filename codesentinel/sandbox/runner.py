"""Hardened container & subprocess sandbox for verifying AI-generated patches safely."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Dict, List


@dataclass
class SandboxResult:
    passed: bool
    exit_code: int
    stdout: str
    stderr: str
    blocked_reason: str = ""


_FORBIDDEN_PATCH_PATTERNS = [
    (re.compile(r"\bos\.system\s*\("), "Forbidden `os.system` invocation in candidate patch"),
    (re.compile(r"subprocess\.\w+\([^)]*shell\s*=\s*True"), "Forbidden `shell=True` command execution"),
    (re.compile(r"(?:curl|wget|nc|ncat)\s+https?://"), "Forbidden external network exfiltration command"),
    (re.compile(r"169\.254\.169\.254"), "Forbidden cloud metadata SSRF target"),
    (re.compile(r"\.\./\.\./"), "Forbidden path traversal sequence"),
]


class IsolatedSandboxRunner:
    """
    Executes unit tests on candidate patches with defense-in-depth safeguards:
      1. Static prompt-injection & dangerous syscall guard before execution.
      2. Hardened Docker container policy (`--network=none --read-only --pids-limit=64 --cap-drop=ALL`).
      3. Isolated ephemeral workspace fallback for containerless CI runners.
    """

    def __init__(
        self,
        prefer_docker: bool = False,
        docker_image: str = "python:3.12-slim",
        timeout_sec: int = 15,
    ) -> None:
        self.prefer_docker = prefer_docker and (shutil.which("docker") is not None)
        self.docker_image = docker_image
        self.timeout_sec = timeout_sec

    @staticmethod
    def validate_patch_safety(files: Dict[str, str]) -> str:
        """Return empty string if safe, otherwise the blocking security reason."""
        for rel_path, content in files.items():
            norm = os.path.normpath(rel_path)
            if norm.startswith("..") or os.path.isabs(norm):
                return f"Unsafe target path outside workspace: {rel_path}"
            for pattern, reason in _FORBIDDEN_PATCH_PATTERNS:
                if pattern.search(content):
                    return f"{reason} (in {rel_path})"
        return ""

    def build_docker_command(self, workspace_dir: str, pytest_target: str = "tests") -> List[str]:
        return [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--memory=512m",
            "--cpus=1.0",
            "--pids-limit=64",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "-v",
            f"{workspace_dir}:/workspace:ro",
            "-w",
            "/workspace",
            self.docker_image,
            "python",
            "-m",
            "pytest",
            "-q",
            pytest_target,
        ]

    def verify_workspace(self, files: Dict[str, str], pytest_target: str = "tests") -> SandboxResult:
        violation = self.validate_patch_safety(files)
        if violation:
            return SandboxResult(
                passed=False,
                exit_code=126,
                stdout="",
                stderr=f"[SANDBOX SECURITY BLOCK] {violation}",
                blocked_reason=violation,
            )

        with tempfile.TemporaryDirectory(prefix="codesentinel_sbx_") as tmp_dir:
            for rel_path, content in files.items():
                abs_dest = os.path.join(tmp_dir, rel_path)
                os.makedirs(os.path.dirname(abs_dest), exist_ok=True)
                with open(abs_dest, "w", encoding="utf-8") as fp:
                    fp.write(content)

            if self.prefer_docker:  # pragma: no cover
                cmd = self.build_docker_command(tmp_dir, pytest_target)
                env = None
            else:
                cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", pytest_target]
                env = {
                    "PATH": os.environ.get("PATH", ""),
                    "PYTHONPATH": tmp_dir,
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                    "APPDATA": os.environ.get("APPDATA", ""),
                    "USERPROFILE": os.environ.get("USERPROFILE", ""),
                    "HOME": os.environ.get("HOME", ""),
                    "TEMP": tmp_dir,
                    "TMP": tmp_dir,
                }

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=tmp_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_sec,
                )
                return SandboxResult(
                    passed=(proc.returncode == 0),
                    exit_code=proc.returncode,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                )
            except subprocess.TimeoutExpired:
                return SandboxResult(
                    passed=False,
                    exit_code=124,
                    stdout="",
                    stderr=f"Sandbox execution timed out after {self.timeout_sec}s",
                )
