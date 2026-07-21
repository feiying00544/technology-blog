# MongoDB Architecture and Deployment

MongoDB 文档模型、索引、复制集（Replica Set）与分片集群（Sharded Cluster）的架构原理，以及在 RHEL 系（Rocky Linux / AlmaLinux / RHEL 9+）上的部署实践，以 MongoDB 8.0 为准。

> 官方文档：<https://www.mongodb.com/docs/manual/>
> 8.0 发布说明：<https://www.mongodb.com/docs/manual/release-notes/8.0/>

---

## 文档模型

MongoDB 是**文档型数据库**：一条记录是一个**文档（document）**，由字段与值构成，物理存储为 **BSON**（Binary JSON）。字段的值可以是其他文档、数组，或文档数组，因此数据模型与对象在内存中的表现形式高度一致，无需 ORM 做复杂映射。

与关系型数据库的概念对照：

| 关系型数据库 | MongoDB（文档型） |
|--------------|-------------------|
| 库（database） | 库（database） |
| 表（table） | 集合（collection） |
| 行 / 记录（row） | 文档（document） |
| 列（column） | 字段（field） |
| 表关联（JOIN） | 内嵌文档 / 数组，或引用字段关联（`$lookup`） |
| 主键（primary key） | `_id` 字段（默认 ObjectId） |

> 每个文档必须有唯一的 `_id` 字段；未显式提供时，MongoDB 自动生成一个 12 字节的 `ObjectId`。

### 索引

MongoDB 索引基于 **B-tree**，索引项有序，支持等值匹配与范围查询。常见类型：单字段索引、复合索引、多键索引（数组字段）、文本索引、地理空间索引、哈希索引、TTL 索引等。

> 复合索引遵循**最左前缀**原则。TTL 索引可让文档在指定秒数后自动过期删除，适合会话、日志类数据。

---

## 复制集（Replica Set）

复制集是 MongoDB 高可用的基础：一组维护相同数据副本的 `mongod` 节点。

- **主节点（Primary）**：唯一接收写入的节点，同时可服务读、参与选举投票。
- **从节点（Secondary）**：通过复制主节点的 **oplog** 保持数据同步，可参与投票、按配置服务读。
- 主节点故障时，存活的多数派节点自动选举出新的主节点，实现故障自愈。

一个典型复制集由 **3 个或以上具备投票权的节点**组成（如 1 主 2 从）。

> **容量上限**：复制集最多 **50 个成员**，其中最多 **7 个**具有投票权（其余为非投票成员）。

```mermaid
flowchart TD
  App["应用 / 驱动"] -->|"写入"| P["Primary"]
  P -->|"oplog 复制"| S1["Secondary 1"]
  P -->|"oplog 复制"| S2["Secondary 2"]
  App -.->|"可选：从节点读<br/>readPreference"| S1
```

### 选举与故障恢复

具有投票权的节点之间两两发送心跳。当在选举超时时间内（默认 `electionTimeoutMillis` 为 10 秒）无法收到主节点心跳时，节点判定主节点失联并触发选举。选举基于 **Raft 一致性算法**实现，**必须获得多数投票节点存活并赞成**才能成功。

被选为新主节点的候选者需满足：

1. 能与集群多数节点建立连接。
2. 拥有较新的 **oplog**（数据尽量最新）。
3. 具有较高的 **priority**（若有配置）。

```mermaid
flowchart TD
  A["Primary 失联<br/>(心跳超时)"] --> B["Secondary 发起选举"]
  B --> C["候选者向其他节点<br/>请求投票"]
  C --> D{"获得多数派<br/>(majority) 赞成票?"}
  D -->|"是"| E["晋升为新 Primary<br/>对外提供写入"]
  D -->|"否"| F["选举失败<br/>等待下一轮"]
```

### 复制集节点选配项

| 配置项 | 说明 |
|--------|------|
| `votes` | 是否具有投票权（0 或 1）。非投票成员必须 `priority: 0`。 |
| `priority` | 优先级，值越高越优先成为主节点。范围 0~1000，默认 1；`0` 表示永不成为主节点。 |
| `hidden` | 隐藏节点：复制数据但对客户端不可见（不接收读）。隐藏节点必须 `priority: 0`，可保留投票权。 |
| `secondaryDelaySecs` | 延迟节点：保存主节点 N 秒之前的数据，用于误操作回滚兜底。 |
| `buildIndexes` | 是否构建索引，`false` 时从节点不建索引（仅用于备份类节点）。 |

> **术语更新**：延迟节点参数旧名为 `slaveDelay`，MongoDB 5.0 起更名为 **`secondaryDelaySecs`**。官方建议延迟节点同时设为 **hidden 且非投票**，避免拖慢 `majority` 写关注的提交点（commit point）。

---

## 分片集群（Sharded Cluster）

当单个复制集无法承载数据量或吞吐时，用分片集群做**横向扩展**。数据按**分片键（shard key）**分布到多个分片，各分片存储互不重复的数据子集，所有分片合在一起才是完整数据。

分片集群由三类角色组成：

```mermaid
flowchart TD
  App["应用 / 驱动"] --> R["mongos<br/>路由节点（无状态）"]
  R --> CS["Config Servers<br/>配置节点（复制集）<br/>存储集群元数据"]
  R --> SH1["Shard 1<br/>（复制集）"]
  R --> SH2["Shard 2<br/>（复制集）"]
  R --> SH3["Shard N<br/>（复制集）"]
```

### 各角色职责

- **路由节点 `mongos`**：集群统一入口，无状态。转发应用请求：查询**包含分片键**时定向发送到目标分片；否则广播到所有分片（scatter-gather）再汇总结果。应用应连接 `mongos` 而非直接连分片。生产建议部署多个 `mongos` 以实现高可用与负载均衡。
- **配置节点 Config Servers**：本质是普通 `mongod`，以**复制集**形式部署，存储集群元数据（分片与数据块的分布信息）。
- **数据节点 Shard**：每个分片本身是一个**复制集**（保证分片内高可用）。分片之间数据不重复。

> **版本更新（MongoDB 8.0）**：新增 **config shard** 能力——配置节点在存储集群元数据的同时，也可以存放业务数据，简化小规模集群的部署拓扑。旧版本中"config 主节点故障即进入只读、无法做数据块分裂与均衡"的严格限制，在现代版本（config server 以复制集部署）下已由复制集自身的高可用机制缓解。

> **关于分片数量**：MongoDB 官方并未规定"最大 1024 分片"这类硬性上限（该说法为早期不准确描述）。实际分片规模受元数据、均衡器与运维复杂度等因素约束，应按业务容量规划，而非依据一个固定魔法数字。

---

## 部署：在 RHEL 系上安装 MongoDB 8.0

> **关于操作系统**：CentOS Linux 已停止维护（CentOS Linux 8 于 2021-12-31、CentOS Linux 7 于 2024-06-30 EOL，CentOS Linux 项目已终止）。请改用与 RHEL 二进制兼容的 **Rocky Linux / AlmaLinux**，或 **RHEL 9+ / CentOS Stream 9+**。以下 `dnf`/`yum` 命令在这些发行版上通用。

### 方式一（推荐）：官方 yum 仓库安装

```bash
# 添加 MongoDB 8.0 官方仓库（以 EL9 为例，EL8 将 rhel9 改为 rhel8）
sudo tee /etc/yum.repos.d/mongodb-org-8.0.repo >/dev/null <<'EOF'
[mongodb-org-8.0]
name=MongoDB Repository
baseurl=https://repo.mongodb.org/yum/redhat/9/mongodb-org/8.0/x86_64/
gpgcheck=1
enabled=1
gpgkey=https://pgp.mongodb.com/server-8.0.asc
EOF

sudo dnf install -y mongodb-org
mongod --version
```

安装 `mongodb-org` 元包会一并安装 `mongod` 服务、`mongos`、以及数据库工具。**注意 `mongosh`（新版 Shell）作为独立包**，如未随包安装可单独安装：`sudo dnf install -y mongodb-mongosh`。

### 方式二（可选）：手动解压 tgz

需要免安装或特定构建时使用。从 <https://www.mongodb.com/try/download/community> 下载对应 RHEL 版本的 tgz：

```bash
tar zxf mongodb-linux-x86_64-rhel90-8.0.x.tgz -C /opt/local/
# 建立数据与日志目录
mkdir -p /opt/local/mongodb/{data,logs}
```

### 配置文件 mongod.conf（YAML）

```yaml
systemLog:
  # 安静模式，减少控制台输出
  quiet: true
  destination: file
  path: "/opt/local/mongodb/logs/mongod.log"
  # 追加写入，不覆盖历史日志
  logAppend: true

processManagement:
  # 以后台守护进程方式运行
  fork: true

net:
  # 默认端口 27017
  port: 27017
  # 仅监听指定网卡；生产按需绑定，勿直接暴露公网
  bindIp: 127.0.0.1

storage:
  dbPath: "/opt/local/mongodb/data/"

security:
  # 生产环境务必开启访问控制（RBAC）
  authorization: enabled
```

> **配置要点**：YAML 子项冒号 `:` 后必须有空格。`storage.journal.enabled` 在旧版可显式配置；现代 WiredTiger 引擎默认启用日志（journaling），一般无需手动设置。`bindIp` 请按实际网络绑定，避免使用真实公网地址直连；开启 `security.authorization` 后需先创建管理员用户。

### 启动方式

**用官方仓库安装**时，随包提供 systemd 服务，推荐用 `systemctl` 管理：

```bash
sudo systemctl enable mongod    # 开机自启
sudo systemctl start mongod     # 启动
sudo systemctl status mongod    # 查看状态
```

**手动解压**时，用二进制加配置文件启动：

```bash
/opt/local/mongodb/bin/mongod --config /opt/local/mongodb/bin/mongod.conf
```

> 旧教程使用的 `mongo` 客户端已废弃（5.0 起废弃、6.0 起移除），请改用 **`mongosh`** 连接，详见配套文档《MongoDB Shell Operations》。

---

> 知识截止 2026-07-21。版本相关内容以 MongoDB 8.0 官方文档为准；`slaveDelay`、`mongo` shell、"1024 分片上限"等旧术语/旧描述在新版本中已更名、移除或属不准确表述。
