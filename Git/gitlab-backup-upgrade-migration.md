# GitLab Backup, Upgrade and Migration

GitLab 的备份、跨服务器迁移与版本升级操作，以及日常管理命令。以 Docker 部署方式为主，并附 rpm(Omnibus) 时代的历史升级路线供参考。

> 本文命令基于 GitLab 官方 Omnibus/Docker 发行版。GitLab 版本迭代较快，涉及跨大版本升级时**务必以[官方升级文档](https://docs.gitlab.com/update/)为准**，其中包含强制的中间版本（upgrade path）。

---

## Overview

```mermaid
flowchart TD
    A[备份原实例数据] --> B[新服务器部署<br>相同版本 GitLab]
    B --> C[拷贝备份文件<br>+ gitlab-secrets.json]
    C --> D[恢复备份]
    D --> E[按官方升级路线<br>逐版本升级]
    E --> F[reconfigure + 校验]
    F --> G[可选: 切回原 IP/域名]
```

## Daily Management Commands

服务控制（Omnibus/Docker 内均可用）：

```bash
gitlab-ctl start
gitlab-ctl stop
gitlab-ctl restart
gitlab-ctl status
gitlab-ctl reconfigure    # 修改 gitlab.rb 后重新应用配置
gitlab-ctl tail           # 实时查看全部日志
```

单独控制核心组件（升级/备份前常需停止）：

```bash
gitlab-ctl stop puma      # 应用服务（旧版为 unicorn，见下方说明）
gitlab-ctl stop sidekiq   # 后台任务队列
gitlab-ctl stop nginx
```

> **组件变更说明：** GitLab 13.0 起默认以 **Puma** 替代 Unicorn，14.0 起彻底移除 Unicorn。旧文档中的 `gitlab-ctl stop unicorn`、`/var/opt/gitlab/gitlab-rails/etc/unicorn.rb` 已不适用于现代版本，应改用 `puma`。

### Admin via Rails Console

进入 Rails 控制台管理用户（应急场景，如重置管理员密码）：

```bash
gitlab-rails console        # 现代版本
# 旧版为 gitlab-rails console production
```

重置管理员密码：

```ruby
user = User.find_by(username: 'root')   # 或 User.find_by(email: 'admin@example.com')
user.password = 'your-new-password'     # 至少 8 个字符
user.password_confirmation = 'your-new-password'
user.save!                              # 成功返回 true
```

将已有用户提升为管理员：

```ruby
user = User.find_by(username: 'your-username')
user.admin = true
user.save!
exit
```

> 现代 GitLab 推荐用命令行工具重置密码：`gitlab-rake "gitlab:password:reset[root]"`，比手写 console 更安全。

## Backup

无论迁移还是升级，第一步都是备份，且**备份期间禁止对 GitLab 的任何写操作**。

```bash
# GitLab 12.2 及以后
gitlab-backup create STRATEGY=copy

# GitLab 12.1 及以前（旧命令，现代版本仍保留但已不推荐）
gitlab-rake gitlab:backup:create STRATEGY=copy
```

备份文件默认生成在 `/var/opt/gitlab/backups/`，命名类似 `1626382313_2021_07_16_14.0.5_gitlab_backup.tar`，开头的时间戳部分即备份 ID。

> **重要：** `gitlab-backup create` 只备份仓库、数据库、上传文件等业务数据，**不包含** `/etc/gitlab/` 下的配置与密钥。迁移时必须**单独拷贝** `gitlab.rb` 和 `gitlab-secrets.json`，否则恢复后双因素认证、CI 变量等加密数据将无法解密。

Docker 部署下在容器内执行：

```bash
docker exec -t <container> gitlab-backup create STRATEGY=copy
```

## Migration to a New Server (Docker)

> 新服务器建议使用受支持的现代发行版（见文末 [OS EOL Notice](#os-eol-notice)）。以 Docker 方式部署便于版本管理与升级。

### 1. 部署相同版本的 GitLab

为保证备份可恢复，新服务器必须先部署与原实例**完全相同的版本**：

```bash
docker pull gitlab/gitlab-ce:<same-version>   # 例如 14.0.5-ce.0
```

> 具体可用版本号见 [Docker Hub tags](https://hub.docker.com/r/gitlab/gitlab-ce/tags)。

准备数据目录并运行容器：

```bash
mkdir -p /data/gitlab/{config,logs,data}

docker run --detach \
  --hostname gitlab.example.com \
  --publish 443:443 --publish 80:80 --publish 8022:22 \
  --name gitlab \
  --restart always \
  --volume /data/gitlab/config:/etc/gitlab \
  --volume /data/gitlab/logs:/var/log/gitlab \
  --volume /data/gitlab/data:/var/opt/gitlab \
  gitlab/gitlab-ce:<same-version>
```

> 示例将宿主机 `8022` 映射到容器内 `22`，避免与宿主机自身的 SSH（22 端口）冲突。相应地需在 `gitlab.rb` 中设置 `gitlab_rails['gitlab_shell_ssh_port'] = 8022`。

### 2. 拷贝配置与密钥

```bash
scp /etc/gitlab/gitlab.rb            user@new-server:/data/gitlab/config/
scp /etc/gitlab/gitlab-secrets.json  user@new-server:/data/gitlab/config/
```

### 3. 拷贝并恢复备份

```bash
scp /var/opt/gitlab/backups/<backup>.tar user@new-server:/data/gitlab/data/backups/

# 恢复（容器内执行，BACKUP 取时间戳部分，不含 _gitlab_backup.tar 后缀）
docker exec -it <container> gitlab-backup restore BACKUP=1626382313_2021_07_16_14.0.5
```

恢复过程会提示确认（输入 `yes`）。完成后重启并校验：

```bash
docker restart <container>
docker exec -it <container> gitlab-rake gitlab:check SANITIZE=true
```

> Docker 部署与 rpm 部署的文件权限模型不同，两者的数据目录**不可直接互换**，迁移时应使用对应部署方式生成的备份文件。

## Upgrade

升级前先查阅官方文档确认注意事项与强制中间版本：

- 升级路线图（含各大版本间必经的中间版本）：<https://docs.gitlab.com/update/>
- 官方源码与 changelog：<https://gitlab.com/gitlab-org/gitlab>

> **跨大版本不可跳跃升级。** GitLab 要求沿官方 upgrade path 逐版本升级，直接跨大版本通常会失败（数据库迁移、后台迁移未完成）。

Docker 升级即替换为更高版本镜像重建容器（数据目录挂载不变）：

```bash
docker pull gitlab/gitlab-ce:<next-version>
docker stop <container> && docker rm <container>
docker run --detach \
  --hostname gitlab.example.com \
  --publish 443:443 --publish 80:80 --publish 8022:22 \
  --name gitlab --restart always \
  --volume /data/gitlab/config:/etc/gitlab \
  --volume /data/gitlab/logs:/var/log/gitlab \
  --volume /data/gitlab/data:/var/opt/gitlab \
  gitlab/gitlab-ce:<next-version>

docker exec -it <container> gitlab-ctl status
```

> **每次升级后**都应等待后台迁移（background migrations）完成再升级下一版：
> `docker exec -it <container> gitlab-rake gitlab:background_migrations:status`（或在 Admin → Monitoring → Background Migrations 查看）。

## Change Server IP / Domain (Optional)

迁移后如需沿用原实例的 IP 或域名，关停旧实例后修改 `gitlab.rb`：

```ruby
external_url 'http://gitlab.example.com'
```

重新配置并重启：

```bash
gitlab-ctl reconfigure
gitlab-ctl restart
```

若变更了 SSH 主机地址，客户端首次连接会因 host key 变化报警告，需清理客户端 `known_hosts` 中的旧条目：

```bash
# Mac/Linux
ssh-keygen -R gitlab.example.com
# 或手动编辑 ~/.ssh/known_hosts

# Windows: C:\Users\your-username\.ssh\known_hosts
```

> 若 Git 进程以非 root 用户（如 `www`）运行，需清理**对应用户** home 目录下的 `known_hosts`（如 `/home/www/.ssh/known_hosts`）。

## Cleanup / Uninstall (rpm)

rpm(Omnibus) 部署下彻底移除 GitLab：

```bash
gitlab-ctl stop
rpm -qa | grep -i gitlab                 # 查找已安装包名
rpm -e gitlab-ce-<version>               # 卸载
rm -rf /var/opt/gitlab /etc/gitlab /opt/gitlab   # 清理残余数据
```

> **注意：** `rm -rf` 会永久删除全部 GitLab 数据与配置，务必确认已完成迁移或不再需要这些数据后再执行。

---

## Appendix: Legacy rpm Upgrade Path (Historical)

> ⚠️ **仅供历史参考。** 以下为早期在 CentOS 6/7 上通过 rpm(Omnibus) 从 GitLab 8.x/10.x 升级到 14.x 的实际路线。当时的系统与 GitLab 版本均已 EOL，请勿用于新部署——现代部署应直接采用 Docker 或[官方 apt/yum 源](https://docs.gitlab.com/omnibus/installation/)安装受支持版本。

早期 rpm 升级要点：

- 指定版本的 rpm 包从 <https://packages.gitlab.com/gitlab/gitlab-ce> 下载（按系统选 el6/el7/el8）。
- 升级命令：`rpm -Uvh gitlab-ce-<version>.rpm` → `gitlab-ctl reconfigure` → `gitlab-ctl restart`。
- **PostgreSQL 门槛：** GitLab 10.0 起要求 PostgreSQL ≥ 9.6，需先升级到 9.5.x 过渡（查看版本 `/opt/gitlab/embedded/bin/psql --version`）。
- **存储结构迁移：** GitLab 13 起仓库存储改为 hashed 结构。从 13 之前的版本升到 14 前，必须先迁移存储结构，否则升级失败：

  ```bash
  gitlab-rake gitlab:storage:migrate_to_hashed        # 迁移到 hashed 存储
  gitlab-rake gitlab:storage:list_legacy_projects     # 列出仍为 legacy 结构的项目
  ```

- 实际执行过的逐版本路线（示例）：
  `10.7.1 → 10.8.7 → 11.11.8 → 12.0.12 → 12.1.17 → 12.10.14 → 13.0.14 → 13.1.11 → 13.12.6 → 14.0.5 → 14.1.0`

## OS EOL Notice

本文早期操作基于 CentOS 6.9 / CentOS 7.9，两者均已停止维护：

| 系统 | EOL 日期 | 状态 |
|------|---------|------|
| CentOS 6 | 2020-11-30 | 已 EOL |
| CentOS 7 | 2024-06-30 | 已 EOL |
| CentOS 8 | 2021-12-31 | 已 EOL（提前终止） |

> CentOS Linux 已不再提供安全更新。生产环境应迁移到受支持的 RHEL 系发行版：**Rocky Linux 9+**、**AlmaLinux 9+** 或 RHEL 9+。GitLab 官方也已停止为 el6/el7 构建新包，新部署请使用 Docker 或在受支持系统上通过官方源安装。
