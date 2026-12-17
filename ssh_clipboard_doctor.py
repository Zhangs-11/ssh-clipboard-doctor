from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

__version__ = "0.2.0"

OSC52_TEST_CMD = (
    "printf '\\033]52;c;%s\\a' \"$(printf 'osc52-ok' | base64 | tr -d '\\n')\""
)


class RemoteDiagnosticError(RuntimeError):
    """Raised when running the diagnostic script over SSH fails."""


def _run_cmd(
    args: list[str],
    timeout: int = 5,
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.SubprocessError, OSError):
        return None


def _check_xauthority() -> tuple[bool, bool, bool]:
    """Check XAUTHORITY existence and readability without reading contents."""
    xauth_env = os.getenv("XAUTHORITY", "")
    xauth_path = xauth_env if xauth_env else os.path.expanduser("~/.Xauthority")
    exists = os.path.isfile(xauth_path)
    readable = bool(exists and os.access(xauth_path, os.R_OK))
    return bool(xauth_env), exists, readable


def _inspect_tmux(checks: dict[str, Any], hints: list[str]) -> None:
    if not shutil.which("tmux"):
        checks["tmux_reachable"] = False
        hints.append(
            "$TMUX is set, but the 'tmux' executable was not found in PATH."
        )
        return

    tmux_env: dict[str, str] = {}
    reachable = True
    for key in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"):
        result = _run_cmd(["tmux", "show-environment", key], timeout=5)
        if result is None:
            reachable = False
            break

        stderr_lower = (result.stderr or "").lower()
        if result.returncode != 0:
            if "unknown variable" in stderr_lower:
                tmux_state = "unknown"
                tmux_val = ""
            else:
                reachable = False
                break
        else:
            line = result.stdout.strip()
            if line == f"-{key}" or line.startswith(f"-{key}="):
                tmux_state = "unset"
                tmux_val = ""
            elif "=" in line:
                _, _, tmux_val = line.partition("=")
                tmux_state = "set"
            else:
                tmux_state = "unknown"
                tmux_val = ""

        shell_val = os.getenv(key, "")
        if tmux_state == "unset":
            if shell_val:
                tmux_env[key] = "unset_in_tmux"
                hints.append(
                    f"tmux explicitly unsets {key} (-{key}), while the current "
                    f"shell has it set. Compare 'tmux show-environment {key}' "
                    "and refresh the pane environment."
                )
            else:
                tmux_env[key] = "match"
        elif tmux_state == "set":
            if tmux_val == shell_val:
                tmux_env[key] = "match"
            else:
                tmux_env[key] = "mismatch"
                hints.append(
                    f"tmux session and current shell disagree on {key} "
                    "(often stale after an SSH reconnect). Refresh the pane "
                    "environment or check tmux 'update-environment'."
                )
        else:
            if shell_val:
                tmux_env[key] = "only_in_shell"
                hints.append(
                    f"{key} is set in the current shell but not present in "
                    "tmux's session environment. Check 'tmux show-environment' "
                    "and 'update-environment'."
                )
            else:
                tmux_env[key] = "match"

    checks["tmux_reachable"] = reachable
    if not reachable:
        hints.append(
            "$TMUX is set, but 'tmux' could not reach the server (stale $TMUX "
            "socket or exited session). Unset $TMUX in non-tmux shells or "
            "re-attach to an active session."
        )
        return

    checks["tmux_env"] = tmux_env

    tmux_options: dict[str, str] = {}
    for opt in ("set-clipboard", "allow-passthrough"):
        res = _run_cmd(["tmux", "show-options", "-gv", opt], timeout=5)
        if res is None:
            tmux_options[opt] = "unavailable"
            continue
        if res.returncode == 0:
            tmux_options[opt] = res.stdout.strip() or "unset"
        else:
            err_lower = (res.stderr or "").lower()
            if "invalid option" in err_lower or "unknown option" in err_lower:
                tmux_options[opt] = "unsupported"
            elif (
                "no server running" in err_lower
                or "error connecting" in err_lower
                or "can't find" in err_lower
            ):
                tmux_options[opt] = "unavailable"
            else:
                tmux_options[opt] = "unset"

    checks["tmux_options"] = tmux_options
    if tmux_options.get("set-clipboard") == "off":
        hints.append(
            "tmux option 'set-clipboard' is 'off' (blocks OSC 52 clipboard "
            "integration). Add 'set -g set-clipboard on' to ~/.tmux.conf and "
            "reload tmux."
        )
    if tmux_options.get("allow-passthrough") == "off":
        hints.append(
            "tmux option 'allow-passthrough' is 'off' (blocks terminal escape "
            "passthrough such as OSC 52). Add 'set -g allow-passthrough on' "
            "to ~/.tmux.conf and reload tmux."
        )


def inspect() -> dict[str, Any]:
    """Run strictly read-only environment and clipboard-tool diagnostics."""
    system = platform.system()
    is_wsl = system == "Linux" and bool(
        os.getenv("WSL_DISTRO_NAME") or os.getenv("WSL_INTEROP")
    )
    checks: dict[str, Any] = {
        "system": system,
        "wsl": is_wsl,
        "ssh_session": bool(os.getenv("SSH_CONNECTION")),
        "ssh_tty": bool(os.getenv("SSH_TTY")),
        "tmux": bool(os.getenv("TMUX")),
        "term": os.getenv("TERM", ""),
        "term_program": os.getenv("TERM_PROGRAM", ""),
        "xdg_session_type": os.getenv("XDG_SESSION_TYPE", ""),
    }

    tools: list[str] = ["ssh", "cc-clip"]
    hints: list[str] = []

    if system == "Darwin":
        tools += ["tmux", "pbcopy", "pbpaste"]
        if not (shutil.which("pbcopy") and shutil.which("pbpaste")):
            hints.append(
                "macOS clipboard commands 'pbcopy'/'pbpaste' were not both "
                "found in PATH."
            )
        if checks["ssh_session"]:
            hints.append(
                "Running inside an SSH session on macOS. Text copy can use "
                "OSC 52; GUI/image clipboard operations over SSH require a "
                "logged-in desktop session or a clipboard bridge."
            )
    elif system == "Windows":
        tools += ["clip", "powershell", "pwsh", "win32yank"]
        has_win_clip = any(
            shutil.which(cmd)
            for cmd in ("clip", "powershell", "pwsh", "win32yank")
        )
        if not has_win_clip:
            hints.append(
                "No Windows clipboard command (clip, powershell, pwsh, "
                "win32yank) was found in PATH."
            )
        if checks["ssh_session"]:
            hints.append(
                "Running inside a Windows SSH session. Text copy can use "
                f"OSC 52 (test with: {OSC52_TEST_CMD}); image paste across SSH "
                "requires a dedicated clipboard bridge."
            )
    else:
        tools += [
            "tmux",
            "xclip",
            "xsel",
            "wl-copy",
            "wl-paste",
            "xdpyinfo",
            "Xvfb",
        ]
        if is_wsl:
            checks["wsl_interop"] = bool(os.getenv("WSL_INTEROP"))
            tools += ["clip.exe", "powershell.exe", "win32yank.exe"]

        checks["display"] = bool(os.getenv("DISPLAY"))
        checks["wayland"] = bool(os.getenv("WAYLAND_DISPLAY"))

        if checks["display"]:
            xauth_env, xauth_exists, xauth_readable = _check_xauthority()
            checks["xauthority_env"] = xauth_env
            checks["xauthority_exists"] = xauth_exists
            checks["xauthority_readable"] = xauth_readable

            if not xauth_exists:
                hints.append(
                    "DISPLAY is set, but no Xauthority file exists at "
                    "$XAUTHORITY or ~/.Xauthority. Check 'xauth list' and SSH "
                    "'ForwardX11' settings."
                )
            elif not xauth_readable:
                hints.append(
                    "Xauthority file exists but is not readable by the current "
                    "user. Check file permissions and $XAUTHORITY."
                )

            if shutil.which("xdpyinfo"):
                res = _run_cmd(["xdpyinfo"], timeout=5)
                checks["x11_access"] = bool(res is not None and res.returncode == 0)
                if not checks["x11_access"]:
                    hints.append(
                        "DISPLAY is set but X11 server access failed. Verify "
                        "'xauth list', SSH 'ForwardX11' / 'ForwardX11Trusted' "
                        "(ssh -X / ssh -Y) and your local X server, or switch "
                        "to 'cc-clip' (images) / OSC 52 (text)."
                    )
            else:
                checks["x11_access"] = None

            if not (shutil.which("xclip") or shutil.which("xsel")):
                hints.append(
                    "DISPLAY is set, but neither 'xclip' nor 'xsel' is "
                    "installed in PATH. Install 'xclip' (recommended for image "
                    "paste) or 'xsel'."
                )
            elif not shutil.which("xclip"):
                hints.append(
                    "Found 'xsel' but not 'xclip'. Text clipboard works with "
                    "'xsel', while screenshot/image paste tools typically "
                    "require 'xclip'."
                )

        if checks["wayland"] and not (
            shutil.which("wl-copy") and shutil.which("wl-paste")
        ):
            hints.append(
                "WAYLAND_DISPLAY is set, but 'wl-copy'/'wl-paste' "
                "(wl-clipboard) are not both available in PATH."
            )

        if is_wsl:
            has_wsl_win_clip = any(
                shutil.which(cmd)
                for cmd in ("clip.exe", "powershell.exe", "win32yank.exe")
            )
            if not has_wsl_win_clip:
                hints.append(
                    "WSL detected, but Windows interop clipboard tools "
                    "(clip.exe, powershell.exe, win32yank.exe) were not found "
                    "in PATH. Check [interop] enabled/appendWindowsPath in "
                    "/etc/wsl.conf."
                )
            if not checks["display"] and not checks["wayland"]:
                hints.append(
                    "WSL shell has no DISPLAY or WAYLAND_DISPLAY (WSLg not "
                    "detected). Text copy works via clip.exe / win32yank.exe "
                    "or OSC 52; Linux GUI/image paste requires WSLg or a "
                    "clipboard bridge."
                )
        elif not checks["display"] and not checks["wayland"]:
            if checks["ssh_session"]:
                hints.append(
                    "Headless SSH session (no DISPLAY or WAYLAND_DISPLAY). "
                    "Plain-text copy works without X11 via terminal OSC 52 "
                    f"(manual test: {OSC52_TEST_CMD}). Image/screenshot paste "
                    "cannot use OSC 52 and requires X11 forwarding "
                    "(ssh -X / ssh -Y + local X server) or a clipboard bridge "
                    "such as 'cc-clip'."
                )
            else:
                hints.append(
                    "No DISPLAY or WAYLAND_DISPLAY is set in this shell. "
                    "Check your desktop session, OSC 52 terminal support, or "
                    "clipboard bridge."
                )

    checks["commands"] = {name: bool(shutil.which(name)) for name in tools}

    if checks["tmux"]:
        _inspect_tmux(checks, hints)

    if not checks["commands"].get("cc-clip"):
        hints.append(
            "Optional bridge 'cc-clip' is not installed (only needed if you "
            "use cc-clip for remote clipboard/image bridging)."
        )

    return {"checks": checks, "hints": hints}


def validate_host(host: str) -> str:
    if (
        not host
        or host.startswith("-")
        or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in host)
    ):
        raise ValueError(
            "Invalid SSH host alias: provide a single configured host name "
            "without leading '-', whitespace, or control characters."
        )
    return host


def _classify_ssh_error(host: str, returncode: int, stderr: str) -> str:
    lower = stderr.lower()
    detail = stderr.strip().splitlines()[-1] if stderr.strip() else ""
    suffix = f" (ssh stderr: {detail})" if detail else f" (exit code {returncode})"

    if "host key verification failed" in lower:
        return (
            f"SSH host key verification failed for '{host}' under "
            "StrictHostKeyChecking=yes. Connect once manually with "
            f"'ssh {host}' to verify and record the host key{suffix}"
        )
    if "permission denied" in lower or "publickey" in lower:
        return (
            f"SSH authentication failed for '{host}' in non-interactive "
            "BatchMode=yes. Ensure key-based login or ssh-agent is configured"
            f"{suffix}"
        )
    if "connection refused" in lower:
        return (
            f"SSH connection refused by '{host}'. Verify sshd is running and "
            f"the configured port is reachable{suffix}"
        )
    if "could not resolve hostname" in lower or "nodename nor servname" in lower:
        return (
            f"Could not resolve SSH host '{host}'. Check your ~/.ssh/config "
            f"alias or DNS{suffix}"
        )
    if (
        "python3: command not found" in lower
        or "python3: not found" in lower
        or returncode == 127
    ):
        return (
            f"Remote host '{host}' does not appear to have 'python3' in PATH"
            f"{suffix}"
        )
    if "timed out" in lower:
        return (
            f"SSH connection to '{host}' timed out. Check network connectivity "
            f"or increase --timeout{suffix}"
        )
    return f"SSH diagnostic failed for '{host}'{suffix}"


def remote(host: str, timeout: int = 25) -> dict[str, Any]:
    """Stream this read-only script to a trusted SSH host via stdin."""
    validate_host(host)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
        raise ValueError("--timeout must be a positive integer.")

    if not shutil.which("ssh"):
        raise RemoteDiagnosticError(
            "OpenSSH client ('ssh') was not found in PATH."
        )

    connect_timeout = min(timeout, 8)
    cmd = [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"ConnectTimeout={connect_timeout}",
        "--",
        host,
        "python3 - --json",
    ]
    try:
        result = subprocess.run(
            cmd,
            input=open_source(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RemoteDiagnosticError(
            f"SSH diagnostic timed out after {timeout}s while running on "
            f"'{host}'. Try increasing --timeout or check connectivity."
        ) from exc
    except OSError as exc:
        raise RemoteDiagnosticError(
            f"Failed to execute 'ssh' for host '{host}': {exc}"
        ) from exc

    stderr_text = (result.stderr or b"").decode("utf-8", errors="replace")
    if result.returncode != 0:
        raise RemoteDiagnosticError(
            _classify_ssh_error(host, result.returncode, stderr_text)
        )

    stdout_text = (result.stdout or b"").decode("utf-8", errors="replace")
    try:
        payload = json.loads(stdout_text)
    except json.JSONDecodeError as exc:
        raise RemoteDiagnosticError(
            f"Remote host '{host}' returned non-JSON output. Check whether "
            "shell startup scripts print extra text on non-interactive login."
        ) from exc

    if not isinstance(payload, dict) or "local" not in payload:
        raise RemoteDiagnosticError(
            f"Remote host '{host}' returned an unexpected diagnostic payload."
        )
    return payload


def open_source() -> bytes:
    return Path(__file__).read_bytes()


def _format_bool(value: bool) -> str:
    return "yes" if value else "no"


def _format_section(title: str, data: dict[str, Any]) -> list[str]:
    checks = data.get("checks", {})
    hints = data.get("hints", [])
    lines: list[str] = [f"== {title} =="]

    system = checks.get("system", "Unknown")
    if checks.get("wsl"):
        system_label = f"{system} (WSL)"
    else:
        system_label = str(system)

    lines.append("  Environment:")
    lines.append(f"    System           : {system_label}")
    lines.append(f"    SSH session      : {_format_bool(bool(checks.get('ssh_session')))}")
    lines.append(f"    SSH TTY          : {_format_bool(bool(checks.get('ssh_tty')))}")
    lines.append(f"    tmux             : {_format_bool(bool(checks.get('tmux')))}")
    if checks.get("xdg_session_type"):
        lines.append(f"    Session type     : {checks['xdg_session_type']}")
    if checks.get("term"):
        lines.append(f"    TERM             : {checks['term']}")
    if checks.get("term_program"):
        lines.append(f"    TERM_PROGRAM     : {checks['term_program']}")
    if "wsl_interop" in checks:
        lines.append(
            f"    WSL interop      : {_format_bool(bool(checks['wsl_interop']))}"
        )
    if "display" in checks:
        lines.append(
            f"    DISPLAY          : {'set' if checks['display'] else 'unset'}"
        )
    if "wayland" in checks:
        lines.append(
            f"    WAYLAND_DISPLAY  : {'set' if checks['wayland'] else 'unset'}"
        )
    if "x11_access" in checks:
        x11_val = checks["x11_access"]
        if x11_val is True:
            x11_str = "ok (xdpyinfo)"
        elif x11_val is False:
            x11_str = "FAILED (xdpyinfo)"
        else:
            x11_str = "unknown (xdpyinfo not installed)"
        lines.append(f"    X11 access       : {x11_str}")
    if "xauthority_exists" in checks:
        if not checks["xauthority_exists"]:
            xauth_str = "missing"
        elif checks.get("xauthority_readable"):
            xauth_str = "exists, readable"
        else:
            xauth_str = "exists, NOT readable"
        lines.append(f"    XAUTHORITY       : {xauth_str}")

    commands = checks.get("commands", {})
    lines.append("")
    lines.append("  Clipboard & Diagnostic Commands:")
    for name, found in commands.items():
        badge = "[ok]" if found else "[--]"
        lines.append(f"    {badge} {name}")

    lines.append("")
    lines.append("  Tmux Checks:")
    if not checks.get("tmux"):
        lines.append("    Not inside a tmux session.")
    else:
        reachable = checks.get("tmux_reachable")
        lines.append(
            f"    Server reachable : {_format_bool(bool(reachable))}"
        )
        tmux_opts = checks.get("tmux_options") or {}
        for opt, val in tmux_opts.items():
            lines.append(f"    {opt:<17}: {val}")
        tmux_env = checks.get("tmux_env") or {}
        for key, status in tmux_env.items():
            lines.append(f"    env {key:<13}: {status}")

    lines.append("")
    lines.append("  Actionable Hints:")
    if hints:
        for hint in hints:
            lines.append(f"    - {hint}")
    else:
        lines.append("    No issues detected.")

    return lines


def format_report(
    report: dict[str, Any], remote_host: str | None = None
) -> str:
    lines: list[str] = [
        f"ssh-clipboard-doctor {__version__} "
        "(read-only diagnostic; clipboard contents are never read)",
        "",
    ]
    lines.extend(_format_section("Local Environment", report["local"]))
    if "remote" in report:
        remote_title = (
            f"Remote Environment ({remote_host})"
            if remote_host
            else "Remote Environment"
        )
        lines.append("")
        lines.extend(_format_section(remote_title, report["remote"]))
    return "\n".join(lines)


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ssh-clipboard-doctor",
        description=(
            "Read-only clipboard diagnostic across macOS, Linux (X11/Wayland), "
            "WSL, Windows, SSH, and tmux. Never reads clipboard contents or "
            "modifies configuration."
        ),
    )
    parser.add_argument(
        "--host",
        help="Configured, trusted SSH host alias to diagnose remotely via stdin",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_int,
        default=25,
        help="Timeout in seconds for remote SSH diagnostics (default: 25)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output diagnostic report as JSON",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output with 2-space indentation (implies --json)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    args = parser.parse_args(argv)

    report: dict[str, Any] = {"local": inspect()}
    if args.host:
        try:
            report["remote"] = remote(args.host, timeout=args.timeout)["local"]
        except (ValueError, RemoteDiagnosticError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.json or args.pretty:
        use_indent = 2 if (args.pretty or sys.stdout.isatty()) else None
        print(
            json.dumps(
                report,
                ensure_ascii=not sys.stdout.isatty(),
                indent=use_indent,
            )
        )
    else:
        print(format_report(report, remote_host=args.host))
    return 0


if __name__ == "__main__":
    sys.exit(main())
