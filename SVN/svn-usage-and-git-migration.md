# SVN Usage and Migration to Git

Subversion(SVN) 的常用命令、仓库创建与权限配置、服务器备份迁移，以及将 SVN 仓库迁移到 Git 的完整流程。

> SVN 当前稳定版为 Apache Subversion（项目已从早期的 tigris.org 迁至 apache.org）。下文命令适用于现代 Subversion，历史版本相关注意事项单独标注。

---

## Common Commands

### 创建仓库

```bash
svnadmin create test        # 在当前目录创建名为 test 的仓库
```

### 检出与提交

```bash
svn checkout svn://svn.example.com/test     # 检出仓库（可简写 svn co）
svn commit -m "[Add]添加测试文件" ./         # 提交改动（可简写 svn ci）
```

### 常用查询

```bash
svn status                   # 查看工作副本改动
svn update                   # 更新到最新版本（可简写 svn up）
svn log                      # 查看提交历史
svn info                     # 显示工作副本/仓库信息
svnserve --version           # 查看 svnserve 版本
```

## Create a New Project with Access Control

在 SVN 根目录下新建项目仓库：

```bash
svnadmin create your-project
```

若使用仓库级权限，编辑该项目下的 `conf/svnserve.conf`：

```ini
anon-access = read
auth-access = write
password-db = /path/to/svnrepository/conf/passwd
authz-db = /path/to/svnrepository/conf/authz
realm = your-project
```

| 配置项 | 作用 |
|--------|------|
| `anon-access` | 匿名用户权限（`read`/`write`/`none`） |
| `auth-access` | 认证用户权限 |
| `password-db` | 用户名/密码文件路径 |
| `authz-db` | 细粒度路径权限文件路径 |
| `realm` | 认证域标识 |

> 生产环境不建议给匿名用户 `read` 以上权限；`passwd` 文件为明文存储，注意文件权限与备份安全。

## Backup and Migration (Server to Server)

将 SVN 服务从服务器 A 迁移到服务器 B。

```mermaid
flowchart TD
    A[查看原 svnserve 版本] --> B[拷贝仓库数据目录到新服务器]
    B --> C[新服务器安装 Subversion]
    C --> D[启动 svnserve]
    D --> E[确认防火墙放行 3690 端口]
```

### 1. 查看原版本

```bash
svnserve --version
```

> 迁移时新服务器建议安装**相同或更高**版本以保证数据兼容。SVN 的仓库格式在跨大版本时可能升级，高版本可读低版本仓库，反之不一定。

### 2. 拷贝数据

将仓库数据目录整体拷贝到新服务器（数据量大时耗时较长，提前规划）：

```bash
scp -r user@old-server:/path/to/svnrepository /path/to/svnrepository
```

> 更稳妥的方式是用 `svnadmin dump` 导出、`svnadmin load` 导入，可跨版本迁移且避免直接拷贝文件系统级数据的兼容问题：
> `svnadmin dump /path/to/repo > repo.dump` → 新服务器 `svnadmin load /path/to/newrepo < repo.dump`

### 3. 安装并启动

现代受支持系统上直接用包管理器安装：

```bash
# RHEL 系（Rocky/AlmaLinux 9+）
dnf install -y subversion
# Debian/Ubuntu
apt install -y subversion
```

启动 svnserve（`-d` 守护进程，`-r` 指定仓库根）：

```bash
svnserve -d -r /path/to/svnrepository/
```

> 若服务已启动但无法访问，先确认服务器防火墙已放行 svnserve 默认端口 **3690**。

> **历史注记：** 早期迁移曾为兼容性沿用 SVN 1.6.11（2010 年发布），并在 CentOS 6 上编译安装。该版本与 CentOS 6 均已 EOL，现已无需也不应使用如此老的版本——直接用受支持系统的官方包即可。

## Migrate SVN Repository to Git

`git svn` 可将 SVN 仓库连同提交历史迁移为 Git 仓库。分两种情况：标准目录结构（含 `trunk`/`branches`/`tags`）与非标准结构。

### 前置：安装 git-svn

```bash
# RHEL 系（Rocky/AlmaLinux 9+）
dnf install -y git-svn
# Debian/Ubuntu
apt install -y git-svn
```

### 情况一：标准目录结构（trunk/branches/tags）

```bash
# 变量定义
USERS_FILE=/path/to/authors.txt
AUTHORS_FILE=/path/to/authors-map.txt
MY_PROJECT=/path/to/your-project

# 1. 从 SVN 日志提取作者列表
svn log --xml https://svn.example.com/svn/your-project | \
  grep author | sort -u | \
  perl -pe 's/.*>(.*?)<.*/$1 /' > "$USERS_FILE"

# 2. 生成 作者 → Git 身份 的映射文件
while read -r line; do
  echo "$line = $line <$line@example.com>" >> "$AUTHORS_FILE"
done < "$USERS_FILE"

# 3. 克隆 SVN 为 Git（-T/-b/-t 指定 trunk/branches/tags 目录）
git svn clone https://svn.example.com/svn/your-project \
  --no-metadata \
  --authors-file="$AUTHORS_FILE" \
  --username=your-username \
  -T trunk -b branches -t tags \
  "$MY_PROJECT"

cd "$MY_PROJECT"
```

将 `git svn` 产生的“远程分支形式的 tags”转换为真正的 Git tag：

```bash
git for-each-ref refs/remotes/tags | cut -d / -f 4- | grep -v @ | \
while read -r tagname; do
  git tag "$tagname" "tags/$tagname"
  git branch -r -d "tags/$tagname"
done
```

将 `refs/remotes` 下剩余的引用转为本地分支：

```bash
git for-each-ref refs/remotes | cut -d / -f 3- | grep -v @ | \
while read -r branchname; do
  git branch "$branchname" "refs/remotes/$branchname"
  git branch -r -d "$branchname"
done
```

推送全部分支与标签到新的 Git 远端：

```bash
git remote add origin git@gitlab.example.com:your-group/your-project.git
git push origin --all
git push origin --tags
```

### 情况二：非标准目录结构（无 trunk 等）

不带 `-T/-b/-t`，整个仓库按单一分支迁移：

```bash
git svn clone https://svn.example.com/svn/your-project/module \
  --no-metadata \
  --authors-file="$AUTHORS_FILE" \
  --username=your-username \
  "$MY_PROJECT"

cd "$MY_PROJECT"
git remote add origin git@gitlab.example.com:your-group/your-project.git
git push origin master
```

> **要点说明：**
> - `--no-metadata`：不在提交信息里嵌入 `git-svn-id`，得到干净的 Git 历史（迁移后不再需要与 SVN 同步时使用）。
> - `--authors-file`：将 SVN 用户名映射为 Git 的 `Name <email>`，否则历史里作者信息不完整。
> - `-b branches`：注意 branches 目录的实际名称，参数值需与 SVN 仓库中的目录名一致。
> - 大仓库 `git svn clone` 可能非常耗时，属正常现象。
