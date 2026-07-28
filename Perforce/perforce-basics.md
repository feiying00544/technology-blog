# Perforce Basics

Perforce Helix Core(P4) 的核心概念与常用命令：连接配置、workspace、ignore 文件、日常改动与提交（changelist）流程。

> 命令基于 Perforce Helix Core 的 `p4` 命令行客户端。Perforce 采用中心化的 changelist 模型，工作方式与 Git 差异较大。

---

## Core Concepts

| 概念 | 说明 |
|------|------|
| **Depot** | 服务端仓库，存放所有受版本控制的文件 |
| **Workspace / Client** | 客户端映射（client spec），定义 depot 与本地磁盘路径的对应关系 |
| **Changelist (CL)** | 一组待提交的改动，是 Perforce 的提交单元；提交后获得唯一 CL 号 |
| **Sync** | 从服务端拉取文件到 workspace（相当于 checkout 最新版本） |
| **Open for edit/add/delete** | Perforce 需先“打开”文件才能改动，改动会挂到某个 changelist 上 |

## Connection Configuration

Perforce 客户端通过环境变量（或 `P4CONFIG` 文件）定位服务端与身份：

```bash
p4 set P4PORT=ssl:perforce.example.com:1666   # 服务端地址:端口
p4 set P4USER=your-username                    # 用户名
p4 set P4CLIENT=your-workspace                 # workspace(client) 名
p4 set                                         # 查看当前所有 P4 设置
```

登录与信息查看：

```bash
p4 login             # 登录（获取会话 ticket）
p4 info              # 显示当前连接、用户、workspace 等信息
```

## Ignore Files

在工程目录创建 `.p4ignore` 文件，声明不纳入版本控制的路径，语法与 `.gitignore` 类似：

```gitignore
**/.idea/**
*.iml
**/target/**
```

启用 ignore 机制（告知 p4 使用该文件名作为 ignore 规则来源）：

```bash
p4 set P4IGNORE=.p4ignore
```

> 设置后，`p4 add` 时匹配 `.p4ignore` 规则的文件会被自动跳过，避免误将构建产物、IDE 配置纳入 depot。

## Workspace (Client)

```bash
p4 client            # 创建/编辑当前 workspace 的映射规格（client spec）
p4 clients           # 列出所有 workspace
p4 sync              # 同步全部文件到最新版本
p4 sync //depot/path/...@<CL>   # 同步指定路径到指定 changelist 版本
```

## Everyday Workflow

Perforce 修改文件的典型流程：打开 → 改动 → 提交。

```mermaid
flowchart TD
    A[p4 sync 获取最新] --> B[p4 edit / add / delete<br>打开待改文件]
    B --> C[本地修改文件]
    C --> D[p4 submit 提交为一个 changelist]
    D --> E[获得 CL 号]
```

打开文件以便改动：

```bash
p4 edit <file>       # 打开已存在文件以编辑
p4 add <file>        # 新增文件纳入版本控制
p4 delete <file>     # 标记删除
p4 revert <file>     # 放弃改动，恢复到 depot 版本
```

查看与提交：

```bash
p4 opened            # 查看当前已打开（待提交）的文件
p4 diff              # 对比本地改动与 depot 版本
p4 submit            # 提交已打开文件，生成一个 changelist
p4 submit -d "描述信息"   # 直接带提交说明提交
```

历史与状态：

```bash
p4 changes -m 5 //depot/path/...   # 查看最近 5 个 changelist
p4 filelog <file>                  # 查看单个文件的修订历史
p4 describe <CL>                   # 查看指定 changelist 的详情
```

> Perforce 官方文档：<https://help.perforce.com/helix-core/>
