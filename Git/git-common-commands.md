# Git Common Commands

Git 常用命令速查：仓库初始化、日常基础命令、多 remote 协作、分支管理与上游陷阱、分支差异对比、历史版本检查、合并预演与冲突处理、pull / checkout 冲突处理与误提交清理。

---

> 文档分两部分：前四节（仓库初始化、日常命令、多 remote 协作、分支操作）是按类别整理的基础命令，可当速查表单独查阅；从「Comparing Two Branches」开始的章节是具体场景下的进阶工作流，均由上述基础命令组合、叠加高级用法而成。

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
git branch -vv                   # 查看本地分支及其关联的远程跟踪分支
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

### 上游关联的隐式陷阱

基于**远程分支**创建本地分支时，Git 会自动把上游（upstream）设成那个远程分支——用上文的 `git branch -vv` 即可确认：

```bash
git switch -c feature-x origin/develop
git branch -vv
# * feature-x  a1b2c3d [origin/develop] last commit subject
#                       ^^^^^^^^^^^^^^^^ 上游被设成了 origin/develop
```

这意味着后续一个裸 `git push` 会**直接推到 `origin/develop`**，而不是同名的 `origin/feature-x`。在受保护的主干分支上做实验分支时，这是很容易踩到的事故点。

三种规避方式：

```bash
# 方式一：创建时就不建立跟踪关系
git switch -c feature-x --no-track origin/develop

# 方式二：事后解除已有的上游关联
git branch --unset-upstream           # 作用于当前分支
git branch --unset-upstream feature-x # 指定分支

# 方式三：首次推送时用 -u 把上游改指到同名远程分支
git push -u origin feature-x
```

> `push.default` 默认为 `simple`：分支**无上游**时裸 `git push` 会直接报错而不会误推，所以「解除上游」本身就是一道有效的保险。

不 fetch 直接查看远端有哪些分支及其 commit：

```bash
git ls-remote --heads origin
git ls-remote --heads origin | grep -E "main|develop"
```

## Comparing Two Branches

对比两个分支的差异是合并前评估的第一步。**`..`（两点）与 `...`（三点）在 `git log` 和 `git diff` 里的含义正好是反的**，这是最常见的误用来源：

| 命令 | 含义 |
|---|---|
| `git log A..B` | B 有、A 没有的提交（**单向**） |
| `git log A...B` | 两侧各自独有的提交（**对称差**） |
| `git diff A..B` | A 与 B 两个**端点**直接比较 |
| `git diff A...B` | **共同祖先**与 B 比较，即"B 相对分叉点做了什么" |

评估「把 B 合进 A」的影响面，要用 `git diff A...B` —— 它排除了 A 自己在分叉后的改动，结果才等于合并会带来的净增量。

```bash
git merge-base main feature                    # 查共同祖先
git log --oneline main..feature                # feature 独有的提交
git log --oneline --no-merges --reverse main..feature   # 去掉 merge、按时间正序
git log --left-right --oneline main...feature  # 两侧独有，< 属左侧 / > 属右侧
```

差异统计（注意都用三点）：

```bash
git diff --shortstat main...feature            # 一行汇总：N files changed, +X, -Y
git diff --name-status main...feature          # 每个文件的状态：A/M/D/R
git diff --numstat main...feature | sort -k1 -rn | head -20   # 按新增行数排序
```

按变更类型统计文件数，快速判断「新增为主还是改动为主」：

```bash
git diff --name-status main...feature | awk '{print $1}' | sort | uniq -c
#   135 A     新增
#     3 D     删除
#   108 M     修改
#     3 R     重命名（R055 表示相似度 55%）
```

按目录归类新增文件，定位改动集中在哪个模块：

```bash
git diff --name-only --diff-filter=A main...feature \
  | cut -d/ -f1-2 | sort | uniq -c | sort -rn
```

查某个具体文件在对侧被哪些提交动过（改动归因）：

```bash
git log --oneline main..feature -- path/to/file.ts
```

## Inspecting History Without Checkout

排查历史版本时不必切分支或 stash，用 `<rev>:<path>` 语法直接读取任意版本的内容：

```bash
git show origin/main:path/to/file.ts           # 输出该版本的文件内容
git show origin/main:path/to/file.ts | grep -n "keyword"
git ls-tree --name-only origin/main path/to/dir/   # 列该版本下的目录内容
git ls-tree --name-only -r origin/main path/to/dir/ # 递归列出
```

`git grep` 支持在指定版本里搜索，无需检出：

```bash
git grep -n "pattern" origin/main                    # 在整个版本里搜
git grep -n "pattern" origin/main -- src config      # 限定路径
git grep -c "pattern" origin/main -- src             # 只统计命中数
```

查看单个提交的改动范围与摘要：

```bash
git show --stat --format="%h %an %ad %s" <commit>    # 只看文件清单，不看内容
git show --shortstat --format="" <commit>            # 只要一行汇总
git show <commit> -- path/to/file                    # 只看该提交对某文件的改动
```

> Windows 上路径分隔符要用 `/`，且 `<rev>:<path>` 中的 `:` 不能省略。若在 Git Bash 里被 shell 展开成盘符导致 `ambiguous argument` 报错，用 `git show "origin/main:path"` 加引号。

## Trial Merge Without Touching the Working Tree

合并前想先知道「会冲突在哪里、结果长什么样」，有三种由轻到重的做法：

```mermaid
flowchart TD
    A[需要预演一次合并] --> B{要做到什么程度}
    B -->|只要冲突清单和结果内容| C[git merge-tree<br>完全不落地]
    B -->|要跑构建/测试验证| D[git worktree<br>独立目录，不动当前工作区]
    B -->|就在当前工作区试，随时放弃| E[git merge --no-commit<br>+ git merge --abort]
```

### 方式一：`git merge-tree`（Git 2.38+，最轻量）

不创建提交、不动索引、不动工作区，纯在对象库里算出合并结果：

```bash
git merge-tree --write-tree --name-only main feature
```

输出格式：**第一行是结果 tree 的 OID**，随后是冲突文件路径列表，空行后是合并过程信息。退出码 `0` 表示无冲突、`1` 表示有冲突：

```text
e48dbd40e8c00cc2e661490920cd927b9f57667d
src/api/foo/foo.ts
src/api/bar/bar.ts

Auto-merging src/api/foo/foo.ts
CONFLICT (content): Merge conflict in src/api/foo/foo.ts
```

拿到 tree OID 后，可以直接读合并后的文件内容 —— 这是验证「某处定制有没有被合并冲掉」最快的办法：

```bash
TREE=e48dbd40e8c00cc2e661490920cd927b9f57667d
git show $TREE:path/to/file.ts | grep -n "custom-logic"
```

### 方式二：`git worktree`（需要真跑构建或测试时）

把某个版本检出到**另一个独立目录**，共用同一个 `.git` 对象库，当前工作区完全不受影响：

```bash
git worktree add --detach /tmp/trial origin/main   # 以游离 HEAD 检出
git worktree add -b trial-merge /tmp/trial origin/main  # 同时建分支
git worktree list                                  # 查看所有工作区
git worktree remove --force /tmp/trial             # 清理（--force 忽略未提交改动）
git worktree prune                                 # 清理已被手工删除目录的残留记录
```

在该目录里可以正常 `git merge` / 解冲突 / 跑构建，全程不污染主工作区。

### 方式三：`git merge --no-commit`（在当前工作区试）

```bash
git merge --no-commit origin/main       # 合并但不自动提交
git diff --name-only --diff-filter=U    # 列出处于冲突（Unmerged）状态的文件
git merge --abort                       # 完整回退到合并前状态
```

### 冲突处理常用手法

```bash
git checkout --ours   path/to/file      # 整文件取「当前分支」版本
git checkout --theirs path/to/file      # 整文件取「被合入分支」版本
git checkout --merge  path/to/file      # 撤销上面的选择，恢复带冲突标记的状态
git add path/to/file                    # 标记为已解决
```

只查看冲突块本身，不用在整个文件里翻找：

```bash
awk '/^<<<<<<</,/^>>>>>>>/' path/to/file
grep -rl "^<<<<<<<" .                   # 找出所有还残留冲突标记的文件
```

> `--ours` / `--theirs` 的方向以「当前 HEAD 所在分支」为 ours。在 `git rebase` 期间两者的含义会**互换**（rebase 把目标分支当作 ours），容易搞反，先 `git status` 确认当前处于 merge 还是 rebase 状态。

### 回退整个提交

```bash
git revert --no-commit <commit>   # 生成反向改动但不提交，可继续手工调整
git revert --abort                # 放弃本次 revert
git revert -m 1 <merge-commit>    # 回退 merge 提交，-m 1 表示保留第一父提交那一侧
```

> `git revert` 对**后续提交又动过同一处**的情况会产生冲突（`modify/delete` 等）。此时更实际的做法是「先正常合并，再用一个独立提交移除不想要的部分」—— 移除动作单独成一个提交，review 和将来复原都更清晰。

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

## Resolving `git checkout` / `git switch` Conflicts

本地有未提交修改时切换分支，若目标分支上同一文件与工作区改动区域重叠，Git 会拒绝以避免覆盖：

```text
error: Your local changes to the following files would be overwritten by checkout:
    .gitignore
Please commit your changes or stash them before you switch branches.
Aborting
```

与 `git pull` 不同的是，`git checkout` / `git switch` **不做 merge，只做覆盖**——哪怕两侧改的是同一文件里完全不相干的行，也会被直接拦下。三种处理方案与 `pull` 场景一致：

```mermaid
flowchart TD
    A[切分支被本地修改拦下] --> B{如何处理本地修改}
    B -->|想保留并提交| C[git commit 后再切分支]
    B -->|想暂存不提交| D[git stash → git switch → git stash pop]
    B -->|放弃本地修改| E[git restore -- file → git switch]
```

### 方案一：提交后再切换

```bash
git add .gitignore
git commit -m "chore: local ignore rules"
git switch -c feature origin/feature      # 或旧写法 git checkout -b feature origin/feature
```

### 方案二：暂存（推荐，可保留改动）

`git stash pop` 会用**三方合并**把暂存的改动 replay 到新分支——只要两侧改的不是同一区域，就能自动合并成功，无需手工处理：

```bash
# 只暂存被拦下的目标文件，减少影响面（-u 一并暂存未跟踪文件）
git stash push -u -m "wip: local ignore rules" -- .gitignore
git switch -c feature origin/feature
git stash pop                             # Auto-merging .gitignore，无冲突则 stash 自动 drop
```

若 pop 时命中同一区域，会以标准冲突标记落到工作区，此时 stash **不会**自动 drop，解冲突后 `git add` + `git stash drop` 收尾。

### 方案三：放弃本地修改

```bash
git restore .gitignore          # Git 2.23+：撤销单个文件的未暂存改动
git checkout -- .gitignore      # 旧写法，等价
git switch target-branch
```

> `git checkout -b <new> origin/<remote>` 与 `git switch -c <new> origin/<remote>` 语义相同，都会自动把上游设为该远程分支，注意上文「上游关联的隐式陷阱」中的裸 `git push` 误推风险。

---

> 本文命令的行为（含 `merge-tree --write-tree` 的输出格式与退出码、`switch -c --no-track` 的上游表现）在 **Git 2.45.1** 上实测验证。文中标注的最低版本要求（`2.23+` / `2.28+` / `2.38+`）取自各特性的引入版本，低于该版本的 Git 不支持对应写法。
