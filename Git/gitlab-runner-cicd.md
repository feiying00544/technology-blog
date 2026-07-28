# GitLab Runner and CI/CD

使用 Docker 部署 GitLab Runner、注册到 GitLab、配置 `config.toml`，并通过 `.gitlab-ci.yml` 触发 CI/CD 流水线。

---

## Overview

```mermaid
flowchart TD
    A[Docker 部署 gitlab-runner] --> B[在 GitLab 创建 Runner<br>获取 authentication token]
    B --> C[register 注册 Runner]
    C --> D[编辑 config.toml<br>挂载/缓存/并发]
    D --> E[项目根目录添加 .gitlab-ci.yml]
    E --> F[推送触发流水线]
```

## Deploy Runner with Docker

拉取镜像：

```bash
docker pull gitlab/gitlab-runner
```

用 Docker Compose 部署（提前建好挂载目录）：

```yaml
services:
  gitlab-runner:
    image: gitlab/gitlab-runner:latest
    restart: always
    container_name: gitlab-runner
    volumes:
      - /opt/local/docker_data/gitlab-runner/config:/etc/gitlab-runner
      - /var/run/docker.sock:/var/run/docker.sock
    environment:
      - TZ=Asia/Shanghai
```

```bash
docker compose up -d
```

> 其他安装方式见官方文档：<https://docs.gitlab.com/runner/install/docker.html>

## Register the Runner

### 获取注册凭据

在 GitLab UI 中创建 Runner 并获取凭据：

- **项目级：** 项目 → Settings → CI/CD → Runners → New project runner
- **实例级：** Admin Area → CI/CD → Runners → New instance runner

创建后 GitLab 会生成一个 **authentication token**（形如 `glrt-xxxxxxxx`）。

> **版本变更（重要）：** GitLab **16.0** 起注册流程改版。旧的 `--registration-token`（registration token，形如 `GR1348941...` 或项目页展示的 token）已被弃用，**17.0 起移除**。现代流程改为：先在 UI 创建 Runner 得到 **authentication token**，再用它注册。下文命令基于新流程。

### 注册命令（authentication token 流程）

```bash
docker run --rm \
  -v /opt/local/docker_data/gitlab-runner/config:/etc/gitlab-runner \
  gitlab/gitlab-runner register \
  --non-interactive \
  --url "https://gitlab.example.com/" \
  --token "glrt-your-authentication-token" \
  --executor "shell" \
  --description "docker-runner"
```

> **executor 选择：** `shell` 直接在宿主/容器环境执行脚本，简单稳定；`docker` executor 每个作业起独立容器，隔离性好但可能遇到网络、socket 权限等问题。按需选择——需要环境隔离用 `docker`，追求简单可用用 `shell`。
>
> 注：`--tag-list`、`--run-untagged`、`--locked`、`--access-level` 等属性在新流程中已改为**创建 Runner 时**在 UI 设置，注册命令不再需要传这些参数。

### Runner 管理命令

```bash
gitlab-runner list                 # 查看已注册 Runner
gitlab-runner verify               # 校验 Runner 是否仍有效
gitlab-runner unregister --name "runner-name"   # 注销指定 Runner
gitlab-runner start | stop | restart            # 服务控制
```

> 旧的 `gitlab-ci-multi-runner` 命令已废弃，统一使用 `gitlab-runner`。

## Configure `config.toml`

编辑 Runner 配置文件：

```bash
vim /opt/local/docker_data/gitlab-runner/config/config.toml
```

`docker` executor 下常用的挂载配置（挂载宿主 docker、缓存 Maven `.m2` 提速）：

```toml
[[runners]]
  [runners.docker]
    volumes = ["/cache", "/var/run/docker.sock:/var/run/docker.sock", "/data/.m2/:/.m2/"]
    pull_policy = "if-not-present"   # 避免每次作业重复拉取镜像
```

全局并发作业数：

```toml
concurrent = 10                      # 可同时运行的作业数
```

修改后重启 Runner 生效：

```bash
docker restart gitlab-runner
```

## Enable Runner for Projects

- 实例级 Runner 在 Admin Area → CI/CD → Runners 中管理，可编辑其标签、锁定、保护分支等属性。
- 共享 Runner 需在具体项目的 Settings → CI/CD → Runners 中**启用**，之后该项目的流水线才会被自动调度。

## Define the Pipeline (`.gitlab-ci.yml`)

在项目根目录添加 `.gitlab-ci.yml`。示例：仅在 `master` 分支触发部署作业：

```yaml
stages:
  - deploy

deploy:
  stage: deploy
  rules:
    - if: '$CI_COMMIT_BRANCH == "master"'
  script:
    - curl "https://deploy.example.com/deploy" -H "Content-Type: application/json" -X POST -d '{"project":"your-project"}'
```

> 上例用 `rules:` 替代旧的 `only:`。GitLab 12.3+ 推荐用 `rules` 控制作业触发条件，`only/except` 虽仍可用但已不再演进。

流水线状态可在项目的 **Build → Pipelines / Jobs** 页面查看。完整语法参考[官方 CI/CD YAML reference](https://docs.gitlab.com/ci/yaml/)。
