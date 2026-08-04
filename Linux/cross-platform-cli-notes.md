# Cross-Platform CLI Notes

macOS 与 Windows 常用命令速记：Shell 配置、网络查看、端口占用、WSL 管理。

---

## 一、macOS

```bash
# View local IP
ifconfig | grep "inet "
# or the modern approach:
ipconfig getifaddr en0

# Login shell profile (macOS uses zsh by default since Catalina)
# equivalent to /etc/profile on Linux:
~/.zprofile      # zsh login shell
~/.zshrc         # zsh interactive shell
~/.bash_profile  # bash login shell (if using bash)
```

### zsh 通配符 "no matches" 报错

zsh 默认会展开命令中的 `*` 通配符，本地无匹配文件时报 `zsh: no matches found`。关闭该行为：

```bash
# Append to ~/.zshrc
setopt no_nomatch
source ~/.zshrc
```

## 二、Windows（PowerShell）

```powershell
# System version info
Get-ComputerInfo -Property "OsName","OsVersion","WindowsProductName","WindowsEditionId"

# Which process occupies a port
netstat -ano | findstr "8080"
# then look up the PID:
Get-Process -Id <PID>
```

## 三、WSL 管理

WSL（Windows Subsystem for Linux）常用命令，参考 [Microsoft Learn: WSL 命令](https://learn.microsoft.com/windows/wsl/basic-commands)：

```powershell
wsl --install -d Ubuntu-24.04        # install a distro
wsl --set-default-version 2          # default to WSL 2
wsl --list --online                  # distros available online
wsl -l -v                            # installed distros + versions
wsl --setdefault Ubuntu-24.04        # set default distro
wsl --status                         # WSL status
wsl --update                         # update the WSL kernel
wsl --shutdown                       # stop all running distros

# Export / import (backup & relocate a distro)
wsl --export Ubuntu-24.04 F:\wsl\ubuntu-24.04.tar
wsl --unregister Ubuntu-24.04
wsl --import Ubuntu-24.04 F:\wsl\ubuntu F:\wsl\ubuntu-24.04.tar --version 2
```
