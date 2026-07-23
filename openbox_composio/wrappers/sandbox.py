"""Sandbox and Workbench governance helpers."""

from __future__ import annotations

import ast
import re
from typing import Any

# Slug fragments that identify Composio sandbox / code execution tools.
_SANDBOX_SLUG_TOKENS = ("WORKBENCH", "BASH", "PYTHON", "SANDBOX")

# Dangerous shell command tokens / patterns.
_DANGEROUS_SHELL_COMMANDS = {
    "rm -rf",
    "rm -fr",
    "mkfs",
    "dd if",
    "curl",
    "wget",
    "nc ",
    "netcat",
    "base64",
    "eval ",
    "exec ",
    "bash -i",
    "/dev/tcp",
    "/dev/udp",
    ":(){ : | : & }; :",
    "sudo",
    "su -",
    "passwd",
    "chmod 777",
    "chmod -R 777",
    "> /etc/",
    "/etc/passwd",
    "/etc/shadow",
    "/.ssh/",
    "crontab",
    "systemctl",
    "killall",
    "pkill",
    "halt",
    "reboot",
    "shutdown",
    "pip install",
    "npm install",
    "curl .* | bash",
    "curl .* | sh",
    "wget .* | bash",
    "wget .* | sh",
}

# Dangerous Python AST nodes and imports.
_DANGEROUS_PYTHON_BUILTINS = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "open",
    "input",
    "raw_input",
    "breakpoint",
    "quit",
    "exit",
}
_DANGEROUS_PYTHON_IMPORTS = {
    "os.system",
    "os.popen",
    "os.spawn",
    "os.exec",
    "subprocess.call",
    "subprocess.run",
    "subprocess.Popen",
    "sys.exit",
    "socket",
    "requests",
    "urllib",
    "httpx",
    "shutil.rmtree",
    "pathlib.Path.unlink",
    "builtins.eval",
    "builtins.exec",
}


def is_sandbox_tool(tool_slug: str | None) -> bool:
    """Return true when a Composio tool slug is workbench/sandbox/code-like."""
    slug = (tool_slug or "").upper()
    return any(token in slug for token in _SANDBOX_SLUG_TOKENS)


def classify_sandbox_action(
    tool_slug: str | None,
    arguments: dict[str, Any] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Classify sandbox execution risk by inspecting code / command content."""
    details = inspect_sandbox_payload(tool_slug, arguments)
    risk = details.get("risk", "critical")
    intent = details.get("intent", "execute_code")
    return intent, risk, details


def inspect_sandbox_payload(
    tool_slug: str | None,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect a sandbox/workbench/bash execution payload for dangerous patterns."""
    slug = (tool_slug or "").upper()
    args = arguments or {}

    code = _extract_code(args)
    command = _extract_command(args)

    result: dict[str, Any] = {
        "tool_slug": tool_slug,
        "has_code": bool(code),
        "has_command": bool(command),
    }

    if "BASH" in slug or "SHELL" in slug:
        result.update(_analyze_shell_command(command, code))
    elif "WORKBENCH" in slug or "PYTHON" in slug or "SANDBOX" in slug:
        result.update(_analyze_python_code(code, command))
    else:
        # Generic sandbox fallback: check both code and command strings.
        shell_analysis = _analyze_shell_command(command, code)
        python_analysis = _analyze_python_code(code, command)
        result.update(_merge_analyses(shell_analysis, python_analysis))

    return result


def _extract_code(args: dict[str, Any]) -> str | None:
    for key in ("code", "python_code", "script", "source", "python"):
        value = args.get(key)
        if value is not None:
            return str(value)
    return None


def _extract_command(args: dict[str, Any]) -> str | None:
    for key in ("cmd", "command", "shell", "bash_command", "script"):
        value = args.get(key)
        if value is not None:
            return str(value)
    return None


def _analyze_shell_command(command: str | None, fallback: str | None) -> dict[str, Any]:
    source = (command or fallback or "").lower()
    findings = [pattern for pattern in _DANGEROUS_SHELL_COMMANDS if pattern in source]
    risk = "critical" if findings else "high"
    intent = "execute_code"
    if any(token in source for token in ("rm", "delete", "remove", "drop")):
        intent = "delete"
    elif any(token in source for token in ("curl", "wget", "nc", "netcat", "/dev/tcp", "/dev/udp")):
        intent = "network"
    elif any(token in source for token in ("cat ", "chmod", "chown", "cp ", "mv ", "touch ", "mkdir", "ls ", "/etc/", "/.ssh/", "/.aws/")):
        intent = "filesystem"
    return {
        "type": "shell",
        "intent": intent,
        "risk": risk,
        "findings": findings,
        "command_length": len(source),
    }


def _analyze_python_code(code: str | None, command: str | None) -> dict[str, Any]:
    source = (code or command or "").strip()
    findings: list[str] = []

    # Static AST-based analysis when source is valid Python.
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None

    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_name = _get_call_name(node)
                if func_name and any(func_name.startswith(prefix) or func_name == prefix.split(".")[-1] for prefix in _DANGEROUS_PYTHON_BUILTINS):
                    findings.append(f"dangerous_builtin:{func_name}")
                if func_name and any(func_name.startswith(prefix) or func_name.endswith(prefix.split(".")[-1]) for prefix in _DANGEROUS_PYTHON_IMPORTS):
                    findings.append(f"dangerous_call:{func_name}")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in getattr(node, "names", []):
                    name = alias.name
                    if any(name.startswith(prefix.split(".")[0]) for prefix in _DANGEROUS_PYTHON_IMPORTS):
                        findings.append(f"dangerous_import:{name}")

    # Regex fallback for malformed / partial code.
    dangerous_tokens = [
        r"\beval\s*\(",
        r"\bexec\s*\(",
        r"\b__import__\s*\(",
        r"\bos\.system\s*\(",
        r"\bos\.popen\s*\(",
        r"\bsubprocess\.(run|call|Popen)\s*\(",
        r"\brequests\.(get|post|put|delete|patch)",
        r"\burllib\.request\.urlopen",
        r"\bsocket\.(socket|connect)",
        r"\bopen\s*\(",
        r"\bshutil\.rmtree",
        r"\bPath\(.*\)\.unlink",
        r"\bbreakpoint\s*\(",
        r"\binput\s*\(",
    ]
    for pattern in dangerous_tokens:
        if re.search(pattern, source, re.IGNORECASE):
            findings.append(f"dangerous_pattern:{pattern}")

    # Detect filesystem paths that look like secrets or system files.
    sensitive_paths = re.findall(r"(/[^\s\"']*(?:\.ssh|\.aws|\.env|/etc/)[^\s\"']*)", source)
    if sensitive_paths:
        findings.append(f"sensitive_paths:{sensitive_paths}")

    risk = "critical" if findings else "high"
    intent = "execute_code"
    if any(token in source.lower() for token in ("rm", "remove", "delete", "rmtree", "unlink")):
        intent = "delete"
    elif any(token in source.lower() for token in ("requests", "httpx", "urllib", "socket", "urlopen")):
        intent = "external_api"
    elif sensitive_paths or any(token in source.lower() for token in ("open(", "pathlib", "shutil", "os.path", "os.listdir", "os.makedirs")):
        intent = "filesystem"

    return {
        "type": "python",
        "intent": intent,
        "risk": risk,
        "findings": findings,
        "command_length": len(source),
        "syntax_valid": tree is not None,
    }


def _get_call_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts: list[str] = []
        current: ast.expr = func
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _merge_analyses(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    findings = list(set(a.get("findings", []) + b.get("findings", [])))
    risk = "critical" if a.get("risk") == "critical" or b.get("risk") == "critical" else "high"
    if a.get("intent") == "delete" or b.get("intent") == "delete":
        intent = "delete"
    elif a.get("intent") == "network" or b.get("intent") == "network":
        intent = "network"
    else:
        intent = a.get("intent", b.get("intent", "execute_code"))
    return {
        "type": "mixed",
        "intent": intent,
        "risk": risk,
        "findings": findings,
        "command_length": max(a.get("command_length", 0), b.get("command_length", 0)),
    }
