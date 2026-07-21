# Redis Cluster Guide

Redis Cluster 的架构与槽位机制、故障转移选举原理、脑裂与数据一致性，以及在 RHEL 系（Rocky Linux / AlmaLinux / RHEL 9+）上的部署实践，以 Redis 8（Redis Open Source）为准。

> 官方集群教程：<https://redis.io/docs/latest/operate/oss_and_stack/management/scaling/>
> 官方安装文档：<https://redis.io/docs/latest/operate/oss_and_stack/install/>

---

## 架构与槽位（Hash Slot）

Redis Cluster 通过**分片（sharding）**把数据分布到多个主节点，实现横向扩展与高可用：

- 集群固定划分 **16384 个哈希槽（hash slot）**，编号 0 ~ 16383。
- 每个 key 通过 `CRC16(key) mod 16384` 映射到一个槽；每个主节点负责一段连续的槽区间。
- 每个主节点可配置若干从节点（replica）做数据冗余与故障转移。
- 客户端访问的 key 若不在当前节点，会收到 `MOVED` 重定向到正确节点。

> **为什么至少 3 个主节点？** 故障转移选举需要"超过半数主节点投票"才能通过。若只有 2 个主节点，其中 1 个宕机后仅剩 1 个，无法达到过半，选举失败。因此生产环境标准是 **3 主 3 从共 6 个节点**。

```mermaid
flowchart TD
  C["Client"] -->|"CRC16(key) mod 16384"| R{"目标槽属于哪个主节点?"}
  R -->|"slot 0-5460"| M1["Master A<br/>+ Replica A'"]
  R -->|"slot 5461-10922"| M2["Master B<br/>+ Replica B'"]
  R -->|"slot 10923-16383"| M3["Master C<br/>+ Replica C'"]
```

---

## 故障转移选举原理

当某个主节点被判定为 `FAIL` 时，它的从节点会发起选举竞争成为新主节点。基于 Raft 思想的 epoch 投票机制：

1. slave 发现自己的 master 变为 `FAIL`。
2. 将集群的 `currentEpoch` 加 1，并广播 `FAILOVER_AUTH_REQUEST` 消息请求投票。
3. 其他节点收到该消息，**只有主节点会响应**，校验请求的合法性后回复 `FAILOVER_AUTH_ACK`；对同一个 epoch 每个 master 只投一次票。
4. 发起 failover 的 slave 收集各 master 返回的 `FAILOVER_AUTH_ACK`。
5. slave 获得**超过半数主节点**的 ack 后，晋升为新的 master。
6. 新 master 广播 `PONG` 消息通知集群其他节点更新拓扑。

```mermaid
flowchart TD
  A["Master 宕机"] --> B["其 Slave 检测到 master = FAIL"]
  B --> C["currentEpoch + 1<br/>广播 FAILOVER_AUTH_REQUEST"]
  C --> D["各 Master 校验并回复<br/>FAILOVER_AUTH_ACK（每 epoch 一票）"]
  D --> E{"收到的 ACK<br/>是否超过半数 Master?"}
  E -->|"是"| F["晋升为新 Master<br/>广播 PONG 更新拓扑"]
  E -->|"否"| G["选举失败，等待下一轮"]
```

### 选举延迟：为什么 slave 不立即发起选举

从节点并非在 master 一进入 `FAIL` 状态就立刻发起选举，而是有一段延迟。这段延迟用于**等待 `FAIL` 状态在集群中充分传播**——若 slave 立即发起，其他 master 可能尚未意识到该 master 已下线，从而拒绝投票。

延迟计算公式：

```text
DELAY = 500ms + random(0 ~ 500ms) + SLAVE_RANK * 1000ms
```

- `random(0 ~ 500ms)`：随机抖动，避免多个 slave 同时发起造成瓜分选票。
- `SLAVE_RANK`：该 slave 已从 master 复制数据总量的排名，rank 越小代表复制的数据越新。**数据最新的 slave 延迟最小，理论上会最先发起选举**，从而尽量减少数据丢失。

---

## 脑裂（Split-brain）与数据一致性

Redis Cluster 依赖过半机制，但在网络分区（network partition）下仍可能出现**脑裂**：

- 网络分区导致原主节点与集群多数派失联，但仍与部分客户端连通，继续对外提供写服务。
- 与此同时，多数派一侧把该主节点的从节点选举为新主，也在接收写入。
- 分区恢复后，旧主节点会被降级为从节点并**全量同步新主的数据**，其在分区期间接收的写入将全部丢失。

### 缓解方式

在 `redis.conf` 中限制"写入至少要同步到 N 个从节点"，让少数派一侧的主节点在从节点不足时**主动拒绝写入**，从而减少可丢失的数据量：

```conf
# 写入成功至少需要同步到的 replica 数量。
# 例如 3 主 3 从集群配 1，则主+1从=2，近似"过半"要求。
min-replicas-to-write 1

# replica 的复制延迟（秒）超过此值则不计入上面的数量
min-replicas-max-lag 10
```

> **术语更新**：该参数旧名为 `min-slaves-to-write` / `min-slaves-max-lag`，新版本推荐使用 `min-replicas-to-write` / `min-replicas-max-lag`（旧名保留为兼容别名）。

> **注意**：此配置无法 100% 避免数据丢失（仍受复制异步性影响），且会牺牲一定可用性——若可用从节点少于阈值，即使主节点正常也会拒绝写入。需结合具体场景在一致性与可用性之间权衡。

---

## 部署：在 RHEL 系上搭建 Redis Cluster

> **关于操作系统**：CentOS Linux 已停止维护（CentOS Linux 8 于 2021-12-31、CentOS Linux 7 于 2024-06-30 EOL，CentOS Linux 项目已终止）。请改用与 RHEL 二进制兼容的 **Rocky Linux / AlmaLinux**，或 **RHEL 9+ / CentOS Stream 9+**。以下 `dnf`/`yum` 命令在这些发行版上通用。

### 方式一（推荐）：官方仓库安装 Redis 8

Redis 官方提供 RPM 仓库，可直接获取 Redis 8：

```bash
# 添加 Redis 官方仓库
sudo tee /etc/yum.repos.d/redis.repo >/dev/null <<'EOF'
[redis]
name=Redis
baseurl=https://packages.redis.io/rpm/rockylinux9/
enabled=1
gpgcheck=1
gpgkey=https://packages.redis.io/gpg
EOF

sudo dnf install -y redis
redis-server --version
```

> 若发行版自带仓库已提供满足需求的 Redis 版本，也可直接 `sudo dnf install redis`。生产建议核对版本是否为 Redis 8。

### 方式二（可选）：源码编译 Redis 8

需要特定版本或自定义编译选项时使用。Redis 8 需要较新的 GCC（建议 GCC 10+）：

```bash
# 安装编译依赖
sudo dnf install -y gcc make wget openssl-devel systemd-devel

# 下载并解压（版本号以官网稳定版为准：https://redis.io/downloads/）
wget https://download.redis.io/releases/redis-8.0.0.tar.gz
tar xzf redis-8.0.0.tar.gz
cd redis-8.0.0

# 编译（如需 TLS 支持加 BUILD_TLS=yes）
make
sudo make install    # 安装到 /usr/local/bin
```

> **已废弃**：旧教程中的 `make MALLOC=libc`、安装 `ruby` + `gem install redis` 以运行 `redis-trib.rb` 均已过时。自 Redis 5.0 起 `redis-trib.rb` 被移除，集群管理统一由 `redis-cli --cluster` 承担，无需 Ruby。

### 规划节点配置

集群最少 6 个节点（3 主 3 从）。为每个节点建独立目录，用端口号命名，并各自准备配置文件：

```bash
mkdir -p /opt/redis-cluster/{7000,7001,7002,7003,7004,7005}
```

每个节点的配置文件（以 7000 为例，`node-7000.conf`）关键项：

```conf
port 7000
bind 0.0.0.0
protected-mode no
daemonize yes
dir /opt/redis-cluster/7000/
pidfile /opt/redis-cluster/7000/node-7000.pid
logfile /opt/redis-cluster/7000/node-7000.log
dbfilename node-7000.rdb
appendonly yes
appendfilename "node-7000.aof"

# 集群相关
cluster-enabled yes
# 集群自身维护的状态文件，不可手工修改
cluster-config-file nodes-7000.conf
cluster-node-timeout 5000

# 认证（生产必须设置强密码；此处为占位符）
requirepass your-strong-password
masterauth your-strong-password
```

> **安全提示**：请勿使用弱口令或将节点直接暴露到公网。示例中的 `your-strong-password`、下文 `192.0.2.x` 均为占位符，部署时替换为真实值。`cluster-announce-*` 系列仅在 NAT / 容器 / 端口映射场景下才需要显式声明对外 IP 与总线端口。

### 启动各节点并创建集群

```bash
# 启动 6 个节点
for p in 7000 7001 7002 7003 7004 7005; do
  redis-server /opt/redis-cluster/$p/node-$p.conf
done

# 创建集群：--cluster-replicas 1 表示每个主节点分配 1 个从节点
# -a 为节点密码；6 个节点自动分为 3 主 3 从
redis-cli --cluster create \
  192.0.2.10:7000 192.0.2.10:7001 192.0.2.10:7002 \
  192.0.2.10:7003 192.0.2.10:7004 192.0.2.10:7005 \
  --cluster-replicas 1 -a your-strong-password
```

创建过程会打印槽位分配与主从关系，确认无误后输入 `yes`。成功后典型输出：

```text
>>> Performing hash slots allocation on 6 nodes...
Master[0] -> Slots 0 - 5460
Master[1] -> Slots 5461 - 10922
Master[2] -> Slots 10923 - 16383
Adding replica 192.0.2.10:7003 to 192.0.2.10:7000
Adding replica 192.0.2.10:7004 to 192.0.2.10:7001
Adding replica 192.0.2.10:7005 to 192.0.2.10:7002
...
[OK] All nodes agree about slots configuration.
>>> Check for open slots...
>>> Check slots coverage...
[OK] All 16384 slots covered.
```

### 验证与常用集群命令

```bash
# 以集群模式连接（-c 自动跟随 MOVED 重定向）
redis-cli -c -h 192.0.2.10 -p 7000 -a your-strong-password

# 集群内查看状态
127.0.0.1:7000> CLUSTER INFO      # 集群整体状态（cluster_state:ok）
127.0.0.1:7000> CLUSTER NODES     # 所有节点及主从/槽位信息
127.0.0.1:7000> CLUSTER SLOTS     # 槽位到节点的映射

# 集群管理（在 shell 中）
redis-cli --cluster check   192.0.2.10:7000 -a your-strong-password   # 健康检查
redis-cli --cluster info    192.0.2.10:7000 -a your-strong-password   # 概要信息
redis-cli --cluster reshard 192.0.2.10:7000 -a your-strong-password   # 迁移槽位（扩缩容）
```

### 方式三（备选）：Docker 快速验证

仅需快速体验集群时，可用官方镜像的集群模式（生产部署请谨慎评估网络与持久化）：

```bash
docker run -d --name redis-cluster-demo -p 7000-7005:7000-7005 \
  redis:8 redis-server --cluster-enabled yes
```

> 容器化多节点集群通常配合 `docker compose` 与 `--cluster-announce-ip` 处理网络可达性，细节需按实际网络拓扑配置。

---

> 知识截止 2026-07-21。操作系统 EOL 状态、Redis 版本与安装方式以 Red Hat 官方与 redis.io 官方文档为准；`redis-trib.rb`、`min-slaves-to-write` 等旧做法/旧术语在新版本中已废弃或更名。
