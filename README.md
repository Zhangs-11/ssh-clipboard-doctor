# ssh-clipboard-doctor

Why does image paste fail in an SSH terminal? 从 Mac 连接 Linux 后，截图无法粘贴到远程 AI 编程终端时，先定位显示环境、命令路径和 tmux 环境差异。

```sh
python3 ssh_clipboard_doctor.py
python3 ssh_clipboard_doctor.py --host my-linux
```

默认只检查本机。--host 需要 OpenSSH、已信任且配置好免交互登录的主机和远端 python3。它通过标准输入将本脚本发到指定服务器执行，不安装文件。远端结果代表新开的非交互 shell。要检查原 tmux 窗格，请在那个窗格中直接运行第一条命令。

- display 为真但 x11_access 为假时检查显示服务与认证文件。未安装 xdpyinfo 时无法判断连接。
- tmux 的环境与 shell 不同，可能是重连后保留了旧值。cc-clip、Xvfb、Wayland 等是可选方案，不必全部安装。
- 不读取剪贴板，不传输图片，不修改 SSH 配置，不重启服务。命令存在不能证明端到端传输成功。AGY 桌面聊天框快捷键问题可查看 [agy-clipboard](https://github.com/Zhangs-11/agy-clipboard)。

## 运行与检查

在安装了 Python 3.11+ 和 pipx 的机器上，可直接从 GitHub 安装。

```sh
pipx install git+https://github.com/Zhangs-11/ssh-clipboard-doctor.git
ssh-clipboard-doctor --help
```

需要 Python 3.11 或更新版本。下载源码并进入目录后，可直接运行以下命令。

```sh
python3 ssh_clipboard_doctor.py --help
python3 -m unittest -v
```

也可以用 `pipx install .` 安装命令 `ssh-clipboard-doctor`。提交问题前请去掉报告中的本机路径、主机名和个人信息。
