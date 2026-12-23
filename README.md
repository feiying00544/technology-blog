# Technology Blog

Personal knowledge base covering DevOps, backend development, and system administration.

---

## AI

Codex 和 Claude Code 技能中文指南：按场景选择 project-orchestrator（跨项目协调）、scoped-commit（确认范围后提交）、task-handoff（核对进度后续做）、delivery-verification（分层验证）、visual-design-review（UI 概念审批与实现复核）或 dev-runtime-manager（本地开发进程管理）；安装或更新前先看 [共享 Skills 使用指南](AI/README.md) 并盘点已有安装，避免覆盖和重复链接。

AI Toolbox 离线页：[AI Toolbox Offline Catalog](AI/index.html) 是生成的静态页面，点击可在浏览器打开；若文件尚未生成或需要刷新，可在仓库根目录运行 `python -B AI\tools\build_catalog.py --open`，更多维护说明见 [AI Toolbox 使用说明](AI/catalog/README.md)。

| Title | Description |
|-------|-------------|
| [Agent / Skill / MCP / Workflow Guide](AI/agent-skill-mcp-workflow-guide.md) | Compare AI coding-tool extension mechanisms across Claude Code, Codex, and Copilot |
| [AI Coding Collaboration Rules](AI/ai-coding-collaboration-rules.md) | Personal coding collaboration rules and how to apply them globally in Claude Code, Codex, and Copilot |
| [Task-Based Model Routing](AI/task-based-model-routing.md) | Route tasks to specific models and effort tiers via subagents (Claude Code) and custom agents (Copilot) |
| [AI Toolbox Offline Catalog](AI/index.html) | Offline index of repository-maintained AI skills and tools; open the generated HTML file directly |
| [AI Toolbox Catalog Guide](AI/catalog/README.md) | Build, check, and maintain the offline AI toolbox catalog from the repository root |
| [Shared Skills Guide](AI/README.md) | Chinese guide to the repository's shared Codex and Claude Code skills, helper tools, checks, and installation management |
| [Project Orchestrator Skill](AI/skills/project-orchestrator/SKILL.md) | Coordinate authorized cross-project software work and agent responsibilities |
| [Scoped Commit Skill](AI/skills/scoped-commit/SKILL.md) | Prepare user-confirmed commits while preserving pre-existing staged changes |
| [Task Handoff Skill](AI/skills/task-handoff/SKILL.md) | Resume work from current project state and existing evidence |
| [Delivery Verification Skill](AI/skills/delivery-verification/SKILL.md) | Verify scoped changes and report evidence by acceptance layer |
| [Visual Design Review Skill](AI/skills/visual-design-review/SKILL.md) | Review an approved UI concept and implementation without treating pixel metrics as design approval |
| [Development Runtime Manager Skill](AI/skills/dev-runtime-manager/SKILL.md) | Manage authorized local development processes through recorded ownership |
| [AI Video 01 · Portrait Match](AI/skills/ai-video-portrait-match/SKILL.md) | Match selected portrait attributes and record approved views |
| [AI Video 02 · Character Boards](AI/skills/ai-video-character-boards/SKILL.md) | Prepare separate face and headless wardrobe boards or revise an overview |
| [AI Video 03 · Storyboard](AI/skills/ai-video-storyboard/SKILL.md) | Plan shot continuity, masked first frames and both video prompt formats |
| [Asset Workflow Skill](AI/skills/asset-workflow/SKILL.md) | Track asset provenance, versions, references, import acceptance and archive review handoffs |
| [Storage Audit and Archive Skill](AI/skills/storage-audit-and-archive/SKILL.md) | Review storage and archive candidates from explicit manifests without treating reports as movement approval |
| [Data Change Review Skill](AI/skills/data-change-review/SKILL.md) | Review keyed CSV or JSON changes and reverify an approved diff before application |
| [Asset Inspector Tool](AI/tools/asset_inspector.py) | Inspect explicit media roots and check manifest references, version conflicts, hashes and media metadata |
| [Storage Inspector Tool](AI/tools/storage_inspector.py) | Compare a complete root-relative manifest with local file metadata and report non-actionable archive review candidates |
| [Code Review Skill](AI/skills/code-review/SKILL.md) | Review scoped Git or Perforce changes |
| [Developer Language Polisher](AI/skills/dev-language-polisher/USAGE.md) | Translate or polish developer communication |
| [Scoped Commit Hook Guide](AI/skills/scoped-commit/README.md) | Configure the optional Claude Code message-format hook for scoped commits |
| [Skill Manager](AI/tools/skill_manager.py) | Inspect shared skills, diagnose dependencies and check local client discovery |

## Docker

| Title | Description |
|-------|-------------|
| [Docker Installation and Common Commands](Docker/docker-installation-and-commands.md) | Install Docker CE on RHEL-family and Ubuntu, configure mirrors, and everyday CLI reference |
| [Dockerfile Guide](Docker/dockerfile-guide.md) | Dockerfile instruction reference, a full example, and image build best practices |
| [Docker Compose Guide](Docker/docker-compose-guide.md) | Install Compose V2 plugin and common `docker compose` commands |
| [Docker Registry and Nexus Deployment](Docker/docker-registry-and-nexus.md) | Run a private image registry and a Nexus3 artifact repository with Docker |

## Git

| Title | Description |
|-------|-------------|
| [Git Common Commands](Git/git-common-commands.md) | Repo init, multiple remotes, branch ops and upstream pitfalls, branch diffing (`..` vs `...`), inspecting history without checkout, trial merges via merge-tree/worktree, and resolving pull / checkout conflicts |
| [GitLab Docker Deployment](Git/gitlab-docker-deployment.md) | Deploy GitLab CE using Docker and Docker Compose |
| [GitLab Backup, Upgrade and Migration](Git/gitlab-backup-upgrade-migration.md) | Back up, migrate across servers, and upgrade GitLab (Docker-first), with admin commands |
| [GitLab Runner and CI/CD](Git/gitlab-runner-cicd.md) | Deploy GitLab Runner via Docker, register it, tune config.toml, and define .gitlab-ci.yml |
| [GitLab SMTP Configuration](Git/gitlab-smtp-configuration.md) | Configure SMTP email notifications for GitLab |
| [Git Multiple SSH Keys](Git/git-multiple-ssh-keys.md) | Add SSH keys for multiple Git accounts on one machine |
| [Git Remove Wrongly Committed Files](Git/git-remove-wrongly-committed-files.md) | Remove already-pushed files from tracking without rewriting history |

## SVN

| Title | Description |
|-------|-------------|
| [SVN Usage and Migration to Git](SVN/svn-usage-and-git-migration.md) | SVN commands, repo creation with access control, server migration, and migrating an SVN repo to Git via git-svn |

## Perforce

| Title | Description |
|-------|-------------|
| [Perforce Basics](Perforce/perforce-basics.md) | Helix Core core concepts, connection setup, .p4ignore, workspaces, and the changelist workflow |

## Java

| Title | Description |
|-------|-------------|
| [JDK Multi-Version Switch on Windows](Java/jdk-multi-version-switch.md) | Install and switch between multiple JDK versions using batch scripts |
| [Java Build Tools and Environment Setup](Java/java-build-tools-and-environment.md) | Linux/macOS JDK environment, Maven installation, and Gradle project build configuration |
| [JVM Internals and GC Tuning](Java/jvm-internals-and-gc-tuning.md) | JVM memory model, class loading, GC algorithms (G1/ZGC), tuning parameters, NMT, VisualVM diagnostics |
| [Java Concurrency and Network Programming](Java/java-concurrency-and-network.md) | Synchronized/AQS/ThreadPool, Virtual Threads (bounded fan-out, ThreadLocal pitfalls, pinning), BIO/NIO, TCP/UDP, HTTPS, Netty, HttpClient |
| [Jetty Deployment and Configuration](Java/jetty-deployment-and-configuration.md) | Jetty 12 architecture, thread model, standalone deployment, multi-instance and TLS setup |
| [Algorithms and Data Structures](Java/algorithms-and-data-structures.md) | Sorting algorithms, Red-Black/AVL trees, and bit manipulation tricks |

## Golang

| Title | Description |
|-------|-------------|
| [Golang Complete Tutorial](Golang/golang-complete-tutorial.md) | Comprehensive Go language tutorial for Java developers |
| [Go Modules and Tooling](Golang/go-modules-and-tooling.md) | Go Modules, go work workspaces, tool installation, and protobuf code generation |
| [Go Garbage Collector](Golang/go-garbage-collector.md) | How Go's GC works and how to tune it with GOGC and GOMEMLIMIT |

## Linux

| Title | Description |
|-------|-------------|
| [Linux Command Reference](Linux/linux-command-reference.md) | Everyday commands: users/permissions, files/search, disk/process/port, network, packaging, and cache cleanup |
| [Shell Scripting and I/O Redirection](Linux/shell-scripting-and-redirection.md) | Bash variables, arrays, loops, conditionals, sed/awk, and standard I/O redirection |
| [Vim Cheatsheet](Linux/vim-cheatsheet.md) | Cursor movement, editing, search/replace, visual mode, text objects, and config |
| [Linux Server Security and SSH](Linux/linux-server-security-and-ssh.md) | SSH key-based login, brute-force hardening (disable root, fail2ban), and DDoS defense notes |
| [Linux Installation and Network Configuration](Linux/linux-install-and-network-config.md) | Partition/swap planning and static IP with nmcli (RHEL family) and netplan (Ubuntu) |
| [Cross-Platform CLI Notes](Linux/cross-platform-cli-notes.md) | macOS and Windows quick reference: shell profiles, port lookup, and WSL management |
| [Postfix Mail Server Setup](Linux/postfix-mail-server-setup.md) | Build a Postfix mail system with DNS on CentOS 7 |

## Nginx

| Title | Description |
|-------|-------------|
| [Nginx Reverse Proxy and Logging](Nginx/nginx-reverse-proxy-and-logging.md) | Reverse proxy/upstream config, keeping the port on non-80 forwarding, access_log format, and HTTP 499 troubleshooting |

## Kubernetes

| Title | Description |
|-------|-------------|
| [kubectl Guide](Kubernetes/kubectl-guide.md) | Install kubectl, manage multiple clusters, and everyday ops: deploy, image update, rollout, Service/Ingress, and ConfigMap |

## Architecture

| Title | Description |
|-------|-------------|
| [Distributed and Web Concepts](Architecture/distributed-and-web-concepts.md) | Transaction ACID, distributed CAP/PACELC, Cookie vs Session, and common HTTP 5xx status codes |
| [Game Sync: Lockstep vs State Sync](Architecture/game-sync-frame-vs-state.md) | Compare lockstep and state-sync multiplayer models across traffic, security, latency, and use cases |
| [Service Registry and Coordination](Architecture/service-registry-and-coordination.md) | Nacos (Distro/Raft protocols, installation) and ZooKeeper (ZAB protocol, data model, cluster election) |
| [Java Frameworks and Middleware](Architecture/java-frameworks-and-middleware.md) | Dubbo RPC, MQ comparison (RabbitMQ/RocketMQ/Kafka), Spring IoC/AOP/transactions, HikariCP |

## MySQL

| Title | Description |
|-------|-------------|
| [MySQL Fundamentals and Storage Engine Internals](MySQL/mysql-fundamentals.md) | Index structures, clustered vs secondary indexes, InnoDB vs MyISAM, locking, data type ranges, and SQL injection defense |
| [MySQL Common Commands and Administration](MySQL/mysql-common-commands.md) | Everyday MySQL 8.0 commands: connection, DDL/DML, users and privileges, backup, charset, capacity queries, and 5.x-to-8.0 troubleshooting |
| [MySQL 8 JSON Usage](MySQL/mysql8-json.md) | JSON data type, partial updates, common JSON functions, and multi-valued indexes |
| [MySQL Benchmarking with mysqlslap and sysbench](MySQL/mysql-benchmark.md) | Stress-test MySQL with mysqlslap and sysbench, including OLTP test flow and parameters |

## MongoDB

| Title | Description |
|-------|-------------|
| [MongoDB Architecture and Deployment](MongoDB/mongodb-architecture-and-deployment.md) | Document model, indexing, replica set election, sharded cluster roles, and deploying MongoDB 8.0 on RHEL-family (Rocky/AlmaLinux/RHEL 9+) |
| [MongoDB Shell Operations](MongoDB/mongodb-shell-operations.md) | Connect with mongosh, RBAC users and built-in roles, password management, and everyday database/collection commands |

## AWS

| Title | Description |
|-------|-------------|
| [Amazon DynamoDB Complete Guide](AWS/dynamodb-guide.md) | Core concepts, capacity modes, TTL, Global Tables (MREC/MRSC), API limits, pricing, and best practices |

## Redis

| Title | Description |
|-------|-------------|
| [Redis Data Structures and Internals](Redis/redis-data-structures-and-internals.md) | Underlying encodings (listpack, quicklist, skiplist, intset, hashtable), skiplist internals, and the single/multi-threaded model across Redis 4.0/6.0/8.0 |
| [Redis Cluster Guide](Redis/redis-cluster-guide.md) | Hash slots, failover election and split-brain, and deploying a cluster on RHEL-family (Rocky/AlmaLinux/RHEL 9+) with Redis 8 |
| [Redis Cache Problems and Bloom Filter](Redis/redis-cache-problems-and-bloom-filter.md) | Cache penetration/breakdown/avalanche solutions and Bloom filter theory with Redis 8 native BF.* commands |

## PHP

| Title | Description |
|-------|-------------|
| [PHP-FPM Docker Deployment](PHP/php-fpm-docker-deployment.md) | Deploy PHP-FPM with Docker and Nginx integration |
