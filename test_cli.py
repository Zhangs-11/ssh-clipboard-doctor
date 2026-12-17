import ast
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import ssh_clipboard_doctor as tool


def _completed(args, returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args=args,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


class Checks(unittest.TestCase):
    def test_remote_entry_via_stdin(self):
        out = subprocess.check_output(
            [sys.executable, "-", "--json"], input=tool.open_source()
        )
        self.assertEqual(
            json.loads(out)["local"]["checks"]["system"], tool.platform.system()
        )

    def test_help(self):
        out = subprocess.check_output([sys.executable, tool.__file__, "--help"])
        self.assertIn(b"--help", out)
        self.assertIn(b"--timeout", out)
        self.assertIn(b"--version", out)

    def test_version(self):
        out = subprocess.check_output(
            [sys.executable, tool.__file__, "--version"]
        ).decode("utf-8")
        self.assertIn(tool.__version__, out)

    def test_local(self):
        result = tool.inspect()
        self.assertTrue(result["checks"]["system"])
        self.assertEqual(tool.open_source(), Path(tool.__file__).read_bytes())
        with self.assertRaises(ValueError):
            tool.remote("-v")

    def test_python38_syntax_compatible(self):
        source = Path(tool.__file__).read_text(encoding="utf-8")
        ast.parse(source, feature_version=(3, 8))

    def test_macos_local_healthy(self):
        env = {"TERM": "xterm-256color", "TERM_PROGRAM": "Apple_Terminal"}
        available = {"ssh", "tmux", "pbcopy", "pbpaste", "cc-clip"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Darwin"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertEqual(checks["system"], "Darwin")
        self.assertFalse(checks["wsl"])
        self.assertFalse(checks["ssh_session"])
        self.assertTrue(checks["commands"]["pbcopy"])
        self.assertTrue(checks["commands"]["pbpaste"])
        self.assertNotIn("xclip", checks["commands"])
        self.assertEqual(res["hints"], [])

    def test_linux_x11_healthy(self):
        env = {
            "DISPLAY": ":0",
            "XAUTHORITY": "/tmp/fake-xauth",
            "XDG_SESSION_TYPE": "x11",
            "TERM": "xterm-256color",
        }
        available = {"ssh", "tmux", "xclip", "xsel", "xdpyinfo", "cc-clip"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.os.path, "isfile", return_value=True),
            mock.patch.object(tool.os, "access", return_value=True),
            mock.patch.object(
                tool.subprocess,
                "run",
                return_value=_completed(["xdpyinfo"], returncode=0),
            ),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertEqual(checks["system"], "Linux")
        self.assertEqual(checks["xdg_session_type"], "x11")
        self.assertTrue(checks["display"])
        self.assertTrue(checks["x11_access"])
        self.assertTrue(checks["xauthority_exists"])
        self.assertTrue(checks["xauthority_readable"])
        self.assertEqual(res["hints"], [])

    def test_linux_x11_broken_xdpyinfo_and_missing_tools(self):
        env = {
            "DISPLAY": ":10.0",
            "XDG_SESSION_TYPE": "x11",
            "SSH_CONNECTION": "192.0.2.1 50000 192.0.2.2 22",
            "SSH_TTY": "/dev/pts/1",
        }
        available = {"ssh", "xdpyinfo"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.os.path, "isfile", return_value=False),
            mock.patch.object(
                tool.subprocess,
                "run",
                return_value=_completed(["xdpyinfo"], returncode=1),
            ),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertTrue(checks["ssh_session"])
        self.assertTrue(checks["ssh_tty"])
        self.assertFalse(checks["x11_access"])
        self.assertFalse(checks["xauthority_exists"])
        self.assertFalse(checks["xauthority_readable"])
        joined = "\n".join(res["hints"])
        self.assertIn("xauth list", joined)
        self.assertIn("ForwardX11", joined)
        self.assertIn("xclip", joined)
        self.assertIn("xsel", joined)

    def test_linux_x11_xsel_only_hint(self):
        env = {"DISPLAY": ":0"}
        available = {"ssh", "xsel", "xdpyinfo", "cc-clip"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.os.path, "isfile", return_value=True),
            mock.patch.object(tool.os, "access", return_value=True),
            mock.patch.object(
                tool.subprocess,
                "run",
                return_value=_completed(["xdpyinfo"], returncode=0),
            ),
        ):
            res = tool.inspect()

        self.assertTrue(res["checks"]["commands"]["xsel"])
        self.assertFalse(res["checks"]["commands"]["xclip"])
        self.assertTrue(any("xsel" in h and "xclip" in h for h in res["hints"]))

    def test_linux_wayland_missing_wl_clipboard(self):
        env = {
            "WAYLAND_DISPLAY": "wayland-0",
            "XDG_SESSION_TYPE": "wayland",
        }
        available = {"ssh", "wl-paste"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertTrue(checks["wayland"])
        self.assertFalse(checks["display"])
        self.assertEqual(checks["xdg_session_type"], "wayland")
        self.assertFalse(checks["commands"]["wl-copy"])
        self.assertTrue(checks["commands"]["wl-paste"])
        self.assertTrue(any("wl-clipboard" in h for h in res["hints"]))

    def test_headless_ssh_linux_osc52_guidance(self):
        env = {
            "SSH_CONNECTION": "192.0.2.1 51234 192.0.2.2 22",
            "SSH_TTY": "/dev/pts/0",
            "TERM": "xterm-256color",
        }
        available = {"ssh", "tmux"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
        ):
            res = tool.inspect()

        joined = "\n".join(res["hints"])
        self.assertIn("OSC 52", joined)
        self.assertIn("osc52-ok", joined)
        self.assertIn("cc-clip", joined)
        self.assertIn("ssh -X", joined)

    def test_wsl_environment(self):
        env = {
            "WSL_DISTRO_NAME": "Ubuntu",
            "WSL_INTEROP": "/run/WSL/100_interop",
            "TERM": "xterm-256color",
        }
        available = {"ssh", "tmux", "clip.exe", "powershell.exe", "win32yank.exe"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/mnt/c/{name}" if name in available else None,
            ),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertTrue(checks["wsl"])
        self.assertTrue(checks["wsl_interop"])
        self.assertTrue(checks["commands"]["clip.exe"])
        self.assertTrue(checks["commands"]["powershell.exe"])
        self.assertTrue(checks["commands"]["win32yank.exe"])
        joined = "\n".join(res["hints"])
        self.assertIn("WSL", joined)
        self.assertIn("clip.exe", joined)

    def test_windows_environment(self):
        env = {"TERM_PROGRAM": "vscode"}
        available = {"ssh", "clip", "powershell", "win32yank"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Windows"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"C:/Windows/{name}.exe" if name in available else None,
            ),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertEqual(checks["system"], "Windows")
        self.assertFalse(checks["wsl"])
        self.assertTrue(checks["commands"]["clip"])
        self.assertTrue(checks["commands"]["powershell"])
        self.assertTrue(checks["commands"]["win32yank"])
        self.assertNotIn("xclip", checks["commands"])
        self.assertNotIn("xdpyinfo", checks["commands"])
        self.assertNotIn("display", checks)

    def test_tmux_env_mismatch_unset_and_options_off(self):
        env = {
            "TMUX": "/tmp/tmux-1000/default,123,0",
            "DISPLAY": ":10.0",
            "XAUTHORITY": "/tmp/fake-xauth",
            "WAYLAND_DISPLAY": "wayland-0",
        }
        available = {"ssh", "tmux", "xclip", "wl-copy", "wl-paste", "xdpyinfo", "cc-clip"}

        def fake_run(args, **kwargs):
            if args == ["xdpyinfo"]:
                return _completed(args, returncode=0)
            if args == ["tmux", "show-environment", "DISPLAY"]:
                return _completed(args, returncode=0, stdout="-DISPLAY\n")
            if args == ["tmux", "show-environment", "XAUTHORITY"]:
                return _completed(args, returncode=0, stdout="XAUTHORITY=/tmp/other-xauth\n")
            if args == ["tmux", "show-environment", "WAYLAND_DISPLAY"]:
                return _completed(args, returncode=0, stdout="WAYLAND_DISPLAY=wayland-0\n")
            if args == ["tmux", "show-options", "-gv", "set-clipboard"]:
                return _completed(args, returncode=0, stdout="off\n")
            if args == ["tmux", "show-options", "-gv", "allow-passthrough"]:
                return _completed(args, returncode=0, stdout="off\n")
            raise AssertionError(f"Unexpected command: {args}")

        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.os.path, "isfile", return_value=True),
            mock.patch.object(tool.os, "access", return_value=True),
            mock.patch.object(tool.subprocess, "run", side_effect=fake_run),
        ):
            res = tool.inspect()

        checks = res["checks"]
        self.assertTrue(checks["tmux_reachable"])
        self.assertEqual(checks["tmux_env"]["DISPLAY"], "unset_in_tmux")
        self.assertEqual(checks["tmux_env"]["XAUTHORITY"], "mismatch")
        self.assertEqual(checks["tmux_env"]["WAYLAND_DISPLAY"], "match")
        self.assertEqual(checks["tmux_options"]["set-clipboard"], "off")
        self.assertEqual(checks["tmux_options"]["allow-passthrough"], "off")
        joined = "\n".join(res["hints"])
        self.assertIn("-DISPLAY", joined)
        self.assertIn("set -g set-clipboard on", joined)
        self.assertIn("set -g allow-passthrough on", joined)

    def test_tmux_stale_socket_does_not_crash(self):
        env = {"TMUX": "/tmp/tmux-1000/dead,999,0"}
        available = {"ssh", "tmux", "pbcopy", "pbpaste", "cc-clip"}

        def fake_run(args, **kwargs):
            return _completed(
                args,
                returncode=1,
                stderr="no server running on /tmp/tmux-1000/dead\n",
            )

        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Darwin"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.subprocess, "run", side_effect=fake_run),
        ):
            res = tool.inspect()

        self.assertFalse(res["checks"]["tmux_reachable"])
        self.assertNotIn("tmux_options", res["checks"])
        self.assertTrue(any("stale $TMUX" in h for h in res["hints"]))

    def test_tmux_unset_var_both_unset_and_unsupported_option(self):
        env = {"TMUX": "/tmp/tmux-1000/default,123,0"}
        available = {"ssh", "tmux", "pbcopy", "pbpaste", "cc-clip"}

        def fake_run(args, **kwargs):
            if args == ["tmux", "show-environment", "DISPLAY"]:
                return _completed(args, returncode=0, stdout="-DISPLAY\n")
            if args[:2] == ["tmux", "show-environment"]:
                return _completed(args, returncode=1, stderr="unknown variable\n")
            if args == ["tmux", "show-options", "-gv", "set-clipboard"]:
                return _completed(args, returncode=0, stdout="external\n")
            if args == ["tmux", "show-options", "-gv", "allow-passthrough"]:
                return _completed(args, returncode=1, stderr="invalid option: allow-passthrough\n")
            raise AssertionError(f"Unexpected command: {args}")

        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Darwin"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.subprocess, "run", side_effect=fake_run),
        ):
            res = tool.inspect()

        self.assertTrue(res["checks"]["tmux_reachable"])
        self.assertEqual(res["checks"]["tmux_env"]["DISPLAY"], "match")
        self.assertEqual(res["checks"]["tmux_options"]["set-clipboard"], "external")
        self.assertEqual(res["checks"]["tmux_options"]["allow-passthrough"], "unsupported")
        self.assertEqual(res["hints"], [])

    def test_linux_xauthority_unreadable(self):
        env = {"DISPLAY": ":0", "XAUTHORITY": "/tmp/unreadable-xauth"}
        available = {"ssh", "xclip", "xdpyinfo", "cc-clip"}
        with (
            mock.patch.dict(tool.os.environ, env, clear=True),
            mock.patch.object(tool.platform, "system", return_value="Linux"),
            mock.patch.object(
                tool.shutil,
                "which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in available else None,
            ),
            mock.patch.object(tool.os.path, "isfile", return_value=True),
            mock.patch.object(tool.os, "access", return_value=False),
            mock.patch.object(
                tool.subprocess,
                "run",
                return_value=_completed(["xdpyinfo"], returncode=1),
            ),
        ):
            res = tool.inspect()

        self.assertTrue(res["checks"]["xauthority_exists"])
        self.assertFalse(res["checks"]["xauthority_readable"])
        self.assertTrue(any("not readable" in h for h in res["hints"]))

    def test_remote_happy_path_and_non_json_error(self):
        remote_payload = {
            "local": {
                "checks": {"system": "Linux", "commands": {"ssh": True}},
                "hints": [],
            }
        }
        with (
            mock.patch.object(tool.shutil, "which", return_value="/usr/bin/ssh"),
            mock.patch.object(
                tool.subprocess,
                "run",
                return_value=_completed(
                    ["ssh"],
                    returncode=0,
                    stdout=json.dumps(remote_payload).encode("utf-8"),
                    stderr=b"",
                ),
            ),
        ):
            got = tool.remote("devbox", timeout=15)
        self.assertEqual(got, remote_payload)

        with (
            mock.patch.object(tool.shutil, "which", return_value="/usr/bin/ssh"),
            mock.patch.object(
                tool.subprocess,
                "run",
                return_value=_completed(
                    ["ssh"],
                    returncode=0,
                    stdout=b"Welcome MOTD\nnot-json",
                    stderr=b"",
                ),
            ),
        ):
            with self.assertRaises(tool.RemoteDiagnosticError) as ctx:
                tool.remote("devbox")
            self.assertIn("non-JSON", str(ctx.exception))

        with mock.patch.object(tool.shutil, "which", return_value=None):
            with self.assertRaises(tool.RemoteDiagnosticError) as ctx:
                tool.remote("devbox")
            self.assertIn("OpenSSH client", str(ctx.exception))

        buf = io.StringIO()
        with (
            mock.patch.object(tool, "inspect", return_value=remote_payload["local"]),
            mock.patch.object(tool, "remote", return_value=remote_payload),
            redirect_stdout(buf),
        ):
            rc = tool.main(["--host", "devbox"])
        self.assertEqual(rc, 0)
        self.assertIn("== Remote Environment (devbox) ==", buf.getvalue())

    def test_remote_host_and_timeout_validation(self):
        for bad_host in ["", "-oProxyCommand=id", "host name", "host\n", "bad\x00host"]:
            with self.assertRaises(ValueError):
                tool.remote(bad_host)

        for bad_timeout in [0, -5, True]:
            with self.assertRaises(ValueError):
                tool.remote("devbox", timeout=bad_timeout)

    def test_remote_ssh_failure_messages_and_cli_exit_code(self):
        cases = [
            (255, "Host key verification failed.\n", "StrictHostKeyChecking=yes"),
            (255, "Permission denied (publickey).\n", "BatchMode=yes"),
            (255, "ssh: connect to host devbox port 22: Connection refused\n", "refused"),
            (127, "bash: python3: command not found\n", "python3"),
        ]
        for code, stderr, expected_text in cases:
            with (
                mock.patch.object(tool.shutil, "which", return_value="/usr/bin/ssh"),
                mock.patch.object(
                    tool.subprocess,
                    "run",
                    return_value=_completed(
                        ["ssh"],
                        returncode=code,
                        stdout=b"",
                        stderr=stderr.encode("utf-8"),
                    ),
                ),
            ):
                with self.assertRaises(tool.RemoteDiagnosticError) as ctx:
                    tool.remote("devbox", timeout=10)
                self.assertIn(expected_text, str(ctx.exception))

        # Verify CLI exits cleanly with code 1 and no traceback on stderr
        stderr_buf = io.StringIO()
        stdout_buf = io.StringIO()
        with (
            mock.patch.object(tool, "inspect", return_value={"checks": {"system": "Darwin"}, "hints": []}),
            mock.patch.object(
                tool,
                "remote",
                side_effect=tool.RemoteDiagnosticError("SSH connection refused by 'devbox'"),
            ),
            redirect_stdout(stdout_buf),
            redirect_stderr(stderr_buf),
        ):
            exit_code = tool.main(["--host", "devbox", "--timeout", "10"])
        self.assertEqual(exit_code, 1)
        self.assertIn("Error: SSH connection refused", stderr_buf.getvalue())
        self.assertNotIn("Traceback", stderr_buf.getvalue())

    def test_remote_timeout_error(self):
        with (
            mock.patch.object(tool.shutil, "which", return_value="/usr/bin/ssh"),
            mock.patch.object(
                tool.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired(cmd=["ssh"], timeout=5),
            ),
        ):
            with self.assertRaises(tool.RemoteDiagnosticError) as ctx:
                tool.remote("devbox", timeout=5)
            self.assertIn("timed out after 5s", str(ctx.exception))

    def test_human_readable_vs_json_output(self):
        fake_local = {
            "checks": {
                "system": "Linux",
                "wsl": False,
                "ssh_session": True,
                "ssh_tty": True,
                "tmux": True,
                "term": "tmux-256color",
                "term_program": "",
                "xdg_session_type": "x11",
                "display": True,
                "wayland": False,
                "x11_access": True,
                "xauthority_env": False,
                "xauthority_exists": True,
                "xauthority_readable": True,
                "tmux_reachable": True,
                "tmux_env": {"DISPLAY": "match"},
                "tmux_options": {"set-clipboard": "on", "allow-passthrough": "on"},
                "commands": {"ssh": True, "xclip": True, "cc-clip": False},
            },
            "hints": ["Optional bridge 'cc-clip' is not installed."],
        }

        human_buf = io.StringIO()
        with (
            mock.patch.object(tool, "inspect", return_value=fake_local),
            redirect_stdout(human_buf),
        ):
            rc = tool.main([])
        self.assertEqual(rc, 0)
        human_out = human_buf.getvalue()
        self.assertIn("== Local Environment ==", human_out)
        self.assertIn("Clipboard & Diagnostic Commands:", human_out)
        self.assertIn("Tmux Checks:", human_out)
        self.assertIn("Actionable Hints:", human_out)
        self.assertIn("[ok] xclip", human_out)
        self.assertIn("[--] cc-clip", human_out)

        json_buf = io.StringIO()
        with (
            mock.patch.object(tool, "inspect", return_value=fake_local),
            redirect_stdout(json_buf),
        ):
            rc = tool.main(["--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(json_buf.getvalue())
        self.assertEqual(parsed, {"local": fake_local})

        pretty_buf = io.StringIO()
        with (
            mock.patch.object(tool, "inspect", return_value=fake_local),
            redirect_stdout(pretty_buf),
        ):
            rc = tool.main(["--pretty"])
        self.assertEqual(rc, 0)
        self.assertIn("\n  \"local\": {", pretty_buf.getvalue())
        self.assertEqual(json.loads(pretty_buf.getvalue()), {"local": fake_local})


if __name__ == "__main__":
    unittest.main()
