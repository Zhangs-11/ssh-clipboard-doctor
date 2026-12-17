# ssh-clipboard-doctor

[![CI](https://github.com/Zhangs-11/ssh-clipboard-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/Zhangs-11/ssh-clipboard-doctor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Read-only CLI doctor for clipboard, OSC 52, X11/Wayland, WSL, Windows, SSH, and tmux diagnostics — zero runtime dependencies, zero clipboard access.

面向 macOS、Linux (X11/Wayland)、WSL、Windows、SSH 与 tmux 的**只读**剪贴板环境诊断工具：零第三方依赖、不读取剪贴板内容、不修改任何配置文件。

---

## Why This Tool Exists / 为什么要做这个工具

Copying text and pasting screenshots over SSH + tmux fail for completely different reasons:

- **Plain-text copy (OSC 52):** Does **not** require X11 or Wayland forwarding, but silently breaks if your local terminal ignores OSC 52 or if `tmux` has `set-clipboard off` / `allow-passthrough off`.
- **Image / screenshot paste:** **Cannot** use OSC 52. Tools like remote AI coding CLIs need either working X11/Wayland forwarding (`DISPLAY`, readable `XAUTHORITY`, reachable `xdpyinfo`, `xclip`/`wl-paste`) or a dedicated clipboard bridge (such as `cc-clip`).
- **Stale tmux sessions:** After an SSH disconnect and reconnect, a running `tmux` pane often keeps an outdated `DISPLAY` or `XAUTHORITY` (or explicitly unsets `-DISPLAY`), even though a brand-new SSH shell works fine.

在 SSH 终端（尤其是从 Mac/Windows 连到 Linux 服务器并套一层 `tmux`）里粘贴截图或同步剪贴板失败时，常见卡点分散在显示环境变量、X11 认证权限、命令行工具路径和 tmux 透传设置里。`ssh-clipboard-doctor` 帮你一次把本机与远端环境查清楚，给出直接可执行的排查建议。

---

## Installation / 安装

Zero external runtime dependencies. Local CLI packaging targets Python 3.9+, and the script itself stays compatible with **Python 3.8+** so `--host` can stream cleanly to older Linux servers via `stdin`.

### `pipx`

```sh
pipx install git+https://github.com/Zhangs-11/ssh-clipboard-doctor.git
```

### `uv tool`

```sh
uv tool install git+https://github.com/Zhangs-11/ssh-clipboard-doctor.git
```

### `pip`

```sh
python3 -m pip install git+https://github.com/Zhangs-11/ssh-clipboard-doctor.git
```

### Direct run (no install / 免安装直接运行)

```sh
python3 ssh_clipboard_doctor.py
```

---

## Usage / 使用方法

### 1. Diagnose the current terminal / 诊断当前终端

```sh
ssh-clipboard-doctor
```

> **Tip for tmux users / tmux 用户提示:** `--host` runs inside a fresh non-interactive remote shell. To diagnose a specific existing `tmux` pane (including stale `DISPLAY` / `XAUTHORITY` and `set-clipboard` / `allow-passthrough`), run `ssh-clipboard-doctor` directly inside that pane.

### 2. Diagnose local + a trusted SSH host / 同时诊断本机与可信远端主机

```sh
ssh-clipboard-doctor --host my-linux
ssh-clipboard-doctor --host my-linux --timeout 15
```

`--host` uses OpenSSH with `BatchMode=yes`, `ClearAllForwardings=yes`, and `StrictHostKeyChecking=yes`, streaming the script to `python3 - --json` via `stdin` without installing any files on the server.

### 3. Machine-readable JSON output / 输出 JSON

```sh
ssh-clipboard-doctor --json
ssh-clipboard-doctor --json --pretty
ssh-clipboard-doctor --version
```

### Verified CLI Output / 实测输出示例

Human-readable output (`ssh-clipboard-doctor`):

```text
ssh-clipboard-doctor 0.2.0 (read-only diagnostic; clipboard contents are never read)

== Local Environment ==
  Environment:
    System           : Darwin
    SSH session      : no
    SSH TTY          : no
    tmux             : no
    TERM             : xterm-256color

  Clipboard & Diagnostic Commands:
    [ok] ssh
    [ok] cc-clip
    [ok] tmux
    [ok] pbcopy
    [ok] pbpaste

  Tmux Checks:
    Not inside a tmux session.

  Actionable Hints:
    No issues detected.
```

Pretty JSON output (`ssh-clipboard-doctor --json --pretty`):

```json
{
  "local": {
    "checks": {
      "system": "Darwin",
      "wsl": false,
      "ssh_session": false,
      "ssh_tty": false,
      "tmux": false,
      "term": "xterm-256color",
      "term_program": "",
      "xdg_session_type": "",
      "commands": {
        "ssh": true,
        "cc-clip": true,
        "tmux": true,
        "pbcopy": true,
        "pbpaste": true
      }
    },
    "hints": []
  }
}
```

---

## Diagnostic Matrix / 诊断覆盖矩阵

| Environment | What Is Checked (Read-Only) | Actionable Guidance |
| --- | --- | --- |
| **macOS (`Darwin`)** | `pbcopy`, `pbpaste`, `ssh`, `tmux`, `cc-clip`, `SSH_CONNECTION`, `SSH_TTY`, `TERM`, `TERM_PROGRAM` | Missing `pbcopy`/`pbpaste`; remote macOS SSH text vs GUI clipboard differences |
| **Linux X11** | `DISPLAY`, `XDG_SESSION_TYPE`, `XAUTHORITY` / `~/.Xauthority` existence & read permission (metadata only), `xdpyinfo` reachability, `xclip`, `xsel`, `Xvfb` | `xauth list`, `ForwardX11` / `ForwardX11Trusted`, missing `xclip`/`xsel`, `xsel`-only image paste caveat |
| **Linux Wayland** | `WAYLAND_DISPLAY`, `XDG_SESSION_TYPE`, `wl-copy`, `wl-paste` | Missing `wl-clipboard` (`wl-copy` / `wl-paste`) |
| **Headless SSH Linux** | `SSH_CONNECTION`, `SSH_TTY`, absent `DISPLAY` & `WAYLAND_DISPLAY` | Clear split between **OSC 52** (with manual test command) for text copy vs X11 forwarding / `cc-clip` for image paste |
| **WSL** | `WSL_DISTRO_NAME`, `WSL_INTEROP`, `clip.exe`, `powershell.exe`, `win32yank.exe`, plus WSLg `DISPLAY`/`WAYLAND_DISPLAY` | `/etc/wsl.conf` `[interop]` hints; Windows interop clipboard vs WSLg GUI/image paste |
| **Windows** | `clip`, `powershell`, `pwsh`, `win32yank`, `ssh`, `cc-clip`, `SSH_CONNECTION` | Native Windows clipboard tool availability without bogus X11 checks |
| **tmux** | `tmux show-environment` (`DISPLAY`, `XAUTHORITY`, `WAYLAND_DISPLAY`, including `-VAR` unset entries), dead/stale `$TMUX` socket handling, `set-clipboard` & `allow-passthrough` | Exact `~/.tmux.conf` lines (`set -g set-clipboard on`, `set -g allow-passthrough on`), stale reconnect env mismatch alerts, safe handling of dead sockets |

---

## Safety & Honest Boundaries / 安全与能力边界

- **Never reads or writes your clipboard:** It never invokes `pbpaste`, `xclip -o`, `wl-paste`, or `Get-Clipboard`.
- **Never reads secrets or auth files:** For `XAUTHORITY`, it checks file existence (`os.path.isfile`) and readability (`os.access(..., os.R_OK)`) only — it never opens the file or prints paths containing your username.
- **Never modifies configuration or restarts services:** It does not edit `~/.ssh/config`, `~/.tmux.conf`, or restart any daemon.
- **Presence != end-to-end guarantee:** Having `xclip`, `wl-paste`, or `cc-clip` in `PATH` confirms prerequisites, not that your terminal emulator or bridge daemon is currently forwarding payloads end-to-end.
- **Before sharing a report:** Review output and remove any custom host aliases or environment details you prefer not to publish.
- **Desktop chat shortcut issues:** If you are troubleshooting AGY desktop chat shortcut / paste issues rather than SSH terminals, see [agy-clipboard](https://github.com/Zhangs-11/agy-clipboard).

---

## Development & Tests / 开发与测试

```sh
python3 -m unittest discover -v
python3 ssh_clipboard_doctor.py --help
```

---

## Search Keywords / 中英文搜索关键词

`ssh clipboard`, `ssh image paste`, `tmux clipboard`, `tmux osc52`, `tmux set-clipboard`, `tmux allow-passthrough`, `xclip over ssh`, `x11 forwarding clipboard`, `wayland wl-clipboard`, `wsl clipboard clip.exe`, `cc-clip`, `remote terminal screenshot paste`, `SSH 剪贴板诊断`, `SSH 终端无法粘贴截图`, `Mac 连 Linux 粘贴图片失败`, `tmux 剪贴板不生效`, `tmux OSC 52 透传`, `X11 转发 DISPLAY XAUTHORITY 排查`, `WSL 剪贴板排查`
