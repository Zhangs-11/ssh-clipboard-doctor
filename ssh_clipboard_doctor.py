import argparse
import json
import os
import platform
import shutil
import subprocess
import sys


def inspect():
    system = platform.system()
    checks = {
        "system": system,
        "ssh_session": bool(os.getenv("SSH_CONNECTION")),
        "tmux": bool(os.getenv("TMUX")),
    }
    tools = ["ssh", "cc-clip", "tmux"]
    hints = []
    if system == "Darwin":
        tools += ["pbcopy", "pbpaste"]
    else:
        tools += ["xclip", "xdpyinfo", "Xvfb", "wl-paste"]
        checks["display"] = bool(os.getenv("DISPLAY"))
        checks["wayland"] = bool(os.getenv("WAYLAND_DISPLAY"))
        if not checks["display"] and not checks["wayland"]:
            hints.append("当前 shell 没有图形显示环境。检查桥接服务或剪贴板代理。")
        if checks["display"] and shutil.which("xdpyinfo"):
            checks["x11_access"] = (
                subprocess.run(
                    ["xdpyinfo"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                ).returncode
                == 0
            )
            if not checks["x11_access"]:
                hints.append("DISPLAY 存在但无法访问。检查 X11 服务与 XAUTHORITY。")
        if checks["display"] and not shutil.which("xclip"):
            hints.append("检查远端 xclip 是否安装并位于 PATH。")
    checks["commands"] = {name: bool(shutil.which(name)) for name in tools}
    if checks["tmux"] and shutil.which("tmux"):
        for key in ["DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY"]:
            result = subprocess.run(
                ["tmux", "show-environment", key],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
            value = result.stdout.rstrip("\n").partition("=")[2]
            if result.returncode and "unknown variable" not in result.stderr:
                result.check_returncode()
            if value != os.getenv(key, ""):
                hints.append(
                    f"tmux 会话与当前 shell 的 {key} 不同。请先比较新旧终端环境。"
                )
    if not checks["commands"]["cc-clip"]:
        hints.append("未找到可选的 cc-clip。仅在使用该桥接方案时需要。")
    return {"checks": checks, "hints": hints}


def remote(host):
    if not host or host.startswith("-") or any(ch.isspace() for ch in host):
        raise ValueError("请使用单个 SSH 配置别名")
    result = subprocess.run(
        [
            "ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ClearAllForwardings=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=8",
            "--",
            host,
            "python3 - --json",
        ],
        input=open_source(),
        stdout=subprocess.PIPE,
        timeout=25,
        check=True,
    )
    return json.loads(result.stdout)


def open_source():
    from pathlib import Path

    return Path(__file__).read_bytes()


def main():
    parser = argparse.ArgumentParser(
        description="诊断当前终端和可选的可信 SSH 主机，不读取剪贴板"
    )
    parser.add_argument("--host", help="已配置的可信 SSH 别名")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = {"local": inspect()}
    if args.host:
        report["remote"] = remote(args.host)["local"]
    print(
        json.dumps(
            report,
            ensure_ascii=not sys.stdout.isatty(),
            indent=None if args.json else 2,
        )
    )


if __name__ == "__main__":
    main()
