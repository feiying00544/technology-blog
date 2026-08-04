# Linux Server Security and SSH

Linux 服务器安全加固：SSH 免密登录、防暴力破解、DDoS 防护要点。

> 适用发行版：RHEL 系继任发行版 **Rocky Linux / AlmaLinux / RHEL 9+**（CentOS 已 EOL）。服务管理统一使用 `systemctl`。

---

## 一、SSH 免密（公钥）登录

免密登录基于非对称密钥：私钥留在客户端，公钥放到服务器的 `~/.ssh/authorized_keys`。

```mermaid
flowchart LR
    A[客户端: ssh-keygen<br>生成 id_ed25519 / id_ed25519.pub] --> B[ssh-copy-id 上传公钥]
    B --> C[服务器: 写入 ~/.ssh/authorized_keys]
    C --> D[客户端发起连接]
    D --> E[服务器用公钥验证客户端签名]
    E --> F[验证通过, 免密登录]
```

### 1. 生成密钥对（推荐 ed25519）

```bash
# ed25519 is shorter and stronger than the legacy RSA default
ssh-keygen -t ed25519 -C "your-comment"
# For hosts that only support RSA, use at least 4096 bits:
# ssh-keygen -t rsa -b 4096
```

一路回车即可（passphrase 可留空，也可设置以增强私钥安全性）。生成的文件：

- 私钥：`~/.ssh/id_ed25519`（**切勿外泄**）
- 公钥：`~/.ssh/id_ed25519.pub`

### 2. 分发公钥到目标主机

优先使用 `ssh-copy-id`，它会自动创建 `~/.ssh`、设置正确权限并追加公钥：

```bash
ssh-copy-id user@target-host
```

> 若没有 `ssh-copy-id`，可手动追加，并确保权限正确（否则 SSH 会拒绝）：
> ```bash
> cat ~/.ssh/id_ed25519.pub | ssh user@target-host \
>   'umask 077; mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys'
> ```
> 权限要求：`~/.ssh` 为 `700`，`authorized_keys` 为 `600`。

### 3. 验证并切换为仅密钥登录

确认可以免密登录后，在服务器 `/etc/ssh/sshd_config` 中关闭密码登录：

```ini
PubkeyAuthentication yes
PasswordAuthentication no
```

```bash
systemctl restart sshd
```

## 二、防 SSH 暴力破解

公网主机常被扫描并对 `22` 端口反复尝试 root 口令。若登录时出现
`There were N failed login attempts since the last successful login`，说明正在被爆破。加固思路：

```mermaid
flowchart TD
    A[主机暴露公网 22 端口] --> B[被扫描并爆破 root 口令]
    B --> C1[新建普通用户并授予 sudo]
    B --> C2[禁用 root 直接 SSH 登录]
    B --> C3[禁用密码登录, 仅用密钥]
    B --> C4[fail2ban 自动封禁恶意 IP]
    B --> C5[可选: 更换 SSH 端口]
    C1 --> D[攻击面显著收敛]
    C2 --> D
    C3 --> D
    C4 --> D
    C5 --> D
```

### 1. 新建普通用户并授予 sudo

```bash
useradd ops
passwd ops
# Prefer a drop-in file over editing /etc/sudoers directly:
echo 'ops ALL=(ALL) ALL' > /etc/sudoers.d/ops
chmod 440 /etc/sudoers.d/ops
```

### 2. 禁用 root 登录 / 限制用户

编辑 `/etc/ssh/sshd_config`：

```ini
PermitRootLogin no          # disallow direct root login over SSH
PasswordAuthentication no   # key-only login
# Optionally restrict who may log in:
# AllowUsers ops
# DenyUsers  guest
```

```bash
systemctl restart sshd
```

### 3. fail2ban 自动封禁

`fail2ban` 监控日志，对多次失败的来源 IP 自动加防火墙封禁：

```bash
dnf install -y epel-release
dnf install -y fail2ban
systemctl enable --now fail2ban

# Enable the sshd jail, e.g. /etc/fail2ban/jail.d/sshd.local:
#   [sshd]
#   enabled = true
#   maxretry = 5
#   bantime = 1h
fail2ban-client status sshd
```

## 三、DDoS 防护要点

DDoS（分布式拒绝服务）通过海量流量或请求耗尽目标资源。单机层面难以硬抗，核心思路是**流量清洗 + 隐藏源站 + 精准识别**，通常依赖云厂商的高防服务：

| 手段 | 说明 |
|------|------|
| 流量清洗 | 实时监控入向流量，识别并丢弃异常流量，不影响正常业务 |
| 高防 IP / 隐藏源站 | 用高防 IP 对外，隐藏真实源站资源，使攻击者无法直连源站 |
| 定期扫描 + 黑名单 | 扫描网络主节点，按特征值将恶意源加入黑名单 |
| 应用层精准防护 | 针对七层应用、加密类、交易类等业务做精细化识别与限流 |

> 单机可辅以 `iptables`/`nftables` 限速、`nginx` 的 `limit_req`/`limit_conn` 做应用层限流，但大规模 DDoS 仍需上游/云端清洗能力。
