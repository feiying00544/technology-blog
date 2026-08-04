# Linux Command Reference

Linux 日常运维常用命令速查：用户与权限、文件与查找、磁盘与进程、网络与打包等。

> 适用发行版：RHEL 系继任发行版 **Rocky Linux / AlmaLinux / RHEL 9+**。CentOS Linux 8 已于 2021-12-31 EOL、CentOS Linux 7 已于 2024-06-30 EOL，不建议再用于生产。示例以 `dnf`、`systemctl`、`ss`、`nmcli` 等现代工具为准。
>
> 数据库与容器类命令请见专门文档：[MySQL 常用命令](../MySQL/mysql-common-commands.md)、[MongoDB Shell 操作](../MongoDB/mongodb-shell-operations.md)、[Docker 安装与常用命令](../Docker/docker-installation-and-commands.md)、[Git 常用命令](../Git/git-common-commands.md)。

---

## 一、用户与权限

```bash
# Create a user (a home directory is created automatically)
useradd newuser
# Set/relogin password
passwd newuser

# Grant sudo privileges: edit the sudoers file with visudo (safe syntax check)
visudo
# Add a line below the root entry:
#   newuser  ALL=(ALL)   ALL

# Switch user; use "su -" to also load the target user's login environment
su - newuser

# Delete a user; -r also removes the home directory and mail spool
userdel -r olduser
```

> 生产环境应禁用 root 直接登录、使用普通用户 + sudo。SSH 加固（`PermitRootLogin`、`DenyUsers` 等）见 [Linux 服务器安全与 SSH](linux-server-security-and-ssh.md)。

## 二、文件权限与属主

`chmod` 支持符号法与数字法，权限位 `r=4 w=2 x=1`：

```bash
# Symbolic mode
chmod u+x script.sh          # add execute for owner
chmod ug+w,o-w file.txt      # owner/group writable, others not
chmod -R a+r ./dir           # recursively readable by everyone

# Numeric mode (User Group Other)
chmod 755 script.sh          # rwxr-xr-x
chmod 644 file.txt           # rw-r--r--
```

`chown` / `chgrp` 变更属主与属组：

```bash
chown user:group file                 # change owner and group
chown -R user:group /opt/app          # recursive
chgrp -R devs /opt/app                # change group only
```

## 三、链接与重命名

```bash
ln -s source_file link_name     # symbolic (soft) link
ln source_file link_name        # hard link
ln -snf /new/target /path/link  # atomically re-point an existing symlink
mv old.txt new.txt              # rename / move
```

## 四、环境变量

```bash
# System-wide: /etc/profile or a file under /etc/profile.d/
# Per-user:    ~/.bashrc or ~/.bash_profile
export JAVA_HOME=/usr/local/jdk
export PATH=$PATH:$JAVA_HOME/bin

# Reload without re-login
source /etc/profile
```

## 五、查找

```bash
find /path -name 'keyword' -type d   # find directories
find /path -name '*.log' -type f     # find files
grep -rn "text" ./                   # recursive search, show line numbers
grep -rln "text" ./                  # list only matching file names

whereis nginx    # binary / man / source locations
which kubectl    # first executable found in PATH
locate file.conf # query the prebuilt file database (run updatedb first)
```

## 六、磁盘与目录大小

```bash
df -h                       # filesystem usage (human-readable)
du -sh ./dir                # total size of a directory
du -sh * | sort -h          # per-entry size, sorted
du -h --max-depth=1 ./      # one level deep

# A deleted-but-still-open file keeps space until the holder exits.
# Find the process holding a path:
fuser -v /var/log/app.log
lsof +D /var/log            # list open files under a directory
```

## 七、端口、进程与线程

```bash
# ss replaces the deprecated netstat (net-tools)
ss -tulnp                   # listening TCP/UDP ports with PIDs
ss -tanp | grep :3306       # who is using port 3306
lsof -i :8080               # process using a port
lsof -p 12345               # files opened by a PID

ps -ef | grep java          # find a process and its start command
kill -9 <PID>               # force kill

# Thread count of a process
ps -o nlwp <PID>            # number of light-weight processes (threads)
ps huH p <PID> | wc -l      # alternative count

# Connection states summary
ss -ant | awk '/^ESTAB|^tcp/{++s[$1]} END{for (k in s) print k, s[k]}'
```

## 八、系统信息

```bash
uname -a                    # kernel and arch
cat /etc/os-release         # distro name and version (replaces /etc/centos-release)
rpm -qa | grep glibc        # installed glibc version

nproc                       # number of available CPU cores
lscpu                       # detailed CPU topology
cat /proc/cpuinfo | grep -c ^processor   # logical CPU count

hostnamectl                       # view host name and machine info
hostnamectl set-hostname web-01   # set persistent host name
```

## 九、网络与传输

```bash
wget https://example.com/file.tar.gz          # download a file
wget -c -P /downloads https://example.com/f    # continue + target dir
wget -i urls.txt                               # batch download from a list

scp -r ./data user@host:/remote/path           # copy a directory to a remote host

tcpdump host 10.0.0.1 and 10.0.0.2             # capture traffic between two hosts
nc -vz host 30004                              # TCP port reachability
nc -vzu host 30004                             # UDP port reachability
```

> `nmcli`/`nmtui` 用于网卡与静态 IP 配置，详见 [Linux 系统安装与网络配置](linux-install-and-network-config.md)。

## 十、打包与压缩

```bash
tar -xzf file.tar.gz                  # extract .tar.gz (-J for .tar.xz)
tar -xzf file.tar.gz -C /dest         # extract into a target directory
tar -czf out.tar.gz ./dir             # create a .tar.gz archive

zcat data.gz > data.txt               # read a .gz without deleting the source
gzip -dk data.gz                      # decompress, keep the original (-k)
```

## 十一、后台运行

```bash
# Redirect stdout+stderr to a log and run in the background
nohup java -jar app.jar > /tmp/app.log 2>&1 &
```

> I/O 重定向语法（`>`、`>>`、`2>&1`、`/dev/null`）见 [Shell 脚本与重定向](shell-scripting-and-redirection.md)。

## 十二、资源占用排查

```bash
# Top processes by memory
ps aux --sort=-%mem | head -n 11
# Top processes by CPU
ps aux --sort=-%cpu | head -n 11

history | grep ssh          # search command history
```

## 十三、清理内存缓存（buff/cache）

Linux 会用空闲内存缓存文件页（page cache）和 inode/dentry，属正常现象；一般**无需手动清理**。仅在排障或基准测试前需要还原干净状态时执行：

```bash
sync                            # flush dirty pages to disk first
echo 1 > /proc/sys/vm/drop_caches   # free page cache
echo 2 > /proc/sys/vm/drop_caches   # free dentries and inodes
echo 3 > /proc/sys/vm/drop_caches   # free page cache + dentries + inodes
```

> `drop_caches` 只释放**可回收**的干净缓存，不会导致数据丢失，但清空缓存后短期内磁盘 I/O 会上升。生产环境慎用。

## 十四、批量删除文件过多

当 `rm -f ./*` 报 `Argument list too long` 时，用 `find` 或 `xargs` 分批处理：

```bash
find . -maxdepth 1 -type f -delete
# or
ls | xargs -n 100 rm -f
```
