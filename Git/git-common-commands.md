# Git Common Commands

Git 常用命令速查：仓库初始化、多 remote 协作、分支管理、pull 冲突处理与误提交清理。

---

## Repository Initialization

新建本地仓库并关联远端后首次推送：

```bash
mkdir your-project
cd your-project
git init --initial-branch=main
touch README.md
git add README.md
git commit -m "first commit"
git remote add origin git@gitlab.example.com:your-group/your-project.git
git branch -M main
git push -u origin main
```

将**已有目录**接入 Git：

```bash
cd existing_folder
git init --initial-branch=main
git remote add origin ssh://git@gitlab.example.com:your-group/your-project.git
git add .
git commit -m "Initial commit"
git push -u origin main
```

> Git 2.28+ 支持 `git init --initial-branch=<name>`（或 `-b`）直接指定初始分支名。也可用 `git config --global init.defaultBranch main` 设为全局默认。

首次使用需配置身份信息（写入提交作者）：

```bash
git config --global user.name "your-username"
git config --global user.email "user@example.com"
```

> SSH key 的生成与多账号配置见 [Git Multiple SSH Keys](git-multiple-ssh-keys.md)。

## Multiple Remotes

同一本地仓库可关联多个远端，实现在不同平台/仓库间同步代码：

```bash
git remote add originA git@gitlab.example.com:group-a/server.git
git remote add originB git@gitlab.example.com:group-b/server.git
```

从一个远端取分支、推到另一个远端的不同分支：

```bash
# 将 originA 的 featureA 分支取到本地 main
git pull originA featureA:main

# 将本地 main 推到 originB 的 featureB 分支
git push originB main:featureB
```

查看、重命名与移除远端：

```bash
git remote -v                    # 列出所有远端
git remote rename origin old-origin
git remote rm old-origin         # 移除远端
git remote set-url origin git@gitlab.example.com:group/new.git
```

一次性推送全部分支与标签（常用于仓库整体迁移）：

```bash
git push -u origin --all
git push -u origin --tags
```

## Branch Operations

```bash
git branch -a                    # 显示所有本地与远程分支
git switch -c develop origin/develop   # 基于远程分支创建并切换（Git 2.23+）
git checkout -b develop origin/develop # 等价旧写法
git branch -D <branch>           # 强制删除本地分支
```

> Git 2.23+ 推荐用 `git switch`（切换分支）与 `git restore`（还原文件）替代职责过重的 `git checkout`，语义更清晰。

清理已在远端删除、但本地仍残留的远程跟踪分支引用：

```bash
git fetch -p                     # 等价于 git fetch --prune
git remote prune origin          # 仅清理指定远端的失效引用
```

从其他分支检出单个目录/文件到当前工作区：

```bash
# 取 originA/featureA 分支上的 web 目录到本地
git restore --source=originA/featureA -- web   # Git 2.23+ 推荐
git checkout originA/featureA -- web           # 旧写法
```

## Everyday Commands

```bash
git add <path>                   # 添加改动到暂存区
git commit -m "message"          # 提交
git log -1                       # 显示最近一条提交
git log --oneline -5             # 精简显示最近 5 条
git pull origin main             # 拉取并合并远端
git clone git@gitlab.example.com:group/project.git
git clone -b dev git@gitlab.example.com:group/project.git   # 克隆指定分支
```

删除已被 Git 追踪的目录/文件（同时删除工作区文件）：

```bash
git rm -r -f .idea
git commit -m "[Remove][IDE]Drop .idea from tracking"
git push origin main
```

> 若只想**停止追踪但保留本地文件**（如误提交本地配置），用 `git rm --cached`，详见 [Git Remove Wrongly Committed Files](git-remove-wrongly-committed-files.md)。

## Resolving `git pull` Conflicts

本地有未提交修改时执行 `git pull`，常见报错：

```text
error: Your local changes to the following files would be overwritten by merge:
    path/to/File.java
Please commit your changes or stash them before you can merge.
Aborting
```

三种处理方案：

```mermaid
flowchart TD
    A[git pull 报本地修改冲突] --> B{如何处理本地修改}
    B -->|想保留并提交| C[git commit 后再 pull]
    B -->|想暂存不提交| D[git stash → git pull → git stash pop]
    B -->|放弃本地修改| E[git reset --hard + git clean -fd → git pull]
```

### 方案一：提交后再拉取

```bash
git add .
git commit -m "wip: local changes"
git pull
```

### 方案二：暂存（推荐，可保留改动）

`git stash` 将工作区改动存入栈，使工作区回到上次提交的干净状态：

```bash
git stash          # 备份当前工作区改动
git pull
git stash pop      # 恢复最近一次暂存的改动
```

其他暂存栈操作：

```bash
git stash list     # 列出所有暂存条目
git stash clear    # 清空暂存栈
```

### 方案三：放弃本地修改（危险，改动不可恢复）

```bash
git reset --hard   # 丢弃已跟踪文件的本地修改
git clean -fd      # 删除未跟踪的文件与目录
git pull
```

> `git reset --hard` 与 `git clean -fd` 会**永久丢弃**未提交内容，执行前务必确认无需保留。
