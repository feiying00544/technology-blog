# Service Registry and Coordination

分布式注册中心与协调服务：Nacos（Distro / Raft 协议）、ZooKeeper（ZAB 协议、数据模型、集群选举）。

> **CentOS EOL 提示**：CentOS 7（2024-06-30 EOL）、CentOS 8（2021-12-31 EOL）均已停止维护。下文安装示例以 **Rocky Linux 9 / AlmaLinux 9** 为准，命令使用 `dnf` 而非 `yum`。

---

## 一、Nacos

### 1.1 简介

Nacos（Dynamic Naming and Configuration Service）是阿里开源的服务发现和配置管理平台，支持：
- 服务注册与发现（AP / CP 可选）
- 动态配置管理
- 服务健康检查

### 1.2 Distro 协议（AP 模式，默认）

Nacos 注册中心临时实例默认使用自研的 Distro 协议（不持久化，缓存全量数据）：

```mermaid
graph TD
    Client["Client 注册"] --> Node1["Nacos Node 1<br>（负责该服务的写）"]
    Node1 --> Sync["异步广播同步"]
    Sync --> Node2["Nacos Node 2"]
    Sync --> Node3["Nacos Node 3"]
    
    Client2["Client 查询"] --> Node2
    Client2 --> Node3
```

**协议特点**：

| 特性 | 说明 |
|------|------|
| 数据存储 | 内存缓存，每个节点存全量数据 |
| 写入分片 | 每个节点只负责部分服务的写入，非本节点负责的写转发到对应节点 |
| 一致性 | 最终一致性（AP） |
| 健康检查 | 客户端心跳（默认 5s 间隔，15s 不健康，30s 剔除） |
| 网络分区 | 分区恢复后合并各分片数据 |

**工作流程**：
1. 客户端随机选择节点注册，节点判断是否为自己负责的服务
2. 若是自己负责 → 处理写入并异步同步到其他节点
3. 若非自己负责 → 转发到负责的节点
4. 节点间主动发送健康检查，响应的节点视为健康
5. 长时间未收到客户端心跳 → 下线该服务

### 1.3 Raft 协议（CP 模式）

持久化实例使用 Nacos 封装的 JRaft 协议：

```mermaid
graph TD
    Leader["Leader 节点"]
    Leader --> |"写请求"| Log["写入本地文件"]
    Log --> Replicate["异步复制到 Follower"]
    Replicate --> Ack["半数以上 ACK"]
    Ack --> Commit["提交并更新内存"]
    
    Follower["Follower 节点"] --> |"收到写请求"| Forward["转发到 Leader"]
    Follower --> |"心跳"| Compare["对比 key 列表"]
    Compare --> Pull["拉取缺失数据"]
```

**JRaft 协议特点**：

| 特性 | 说明 |
|------|------|
| 写入 | 仅 Leader 可写，Follower 转发 |
| 确认 | 半数以上节点写入成功即返回成功 |
| 心跳 | Leader → Follower，携带全量 key（不含 value） |
| 数据同步 | Follower 对比 key 版本，缺失/落后则从 Leader 拉取 |
| 选举 | 半数以上选票当选 Leader |

### 1.4 Nacos 安装（Rocky Linux 9）

**前置要求**：JDK 17+（Nacos 2.x）

```bash
# Download Nacos 2.x
wget https://github.com/alibaba/nacos/releases/download/2.4.3/nacos-server-2.4.3.tar.gz
tar -xzf nacos-server-2.4.3.tar.gz -C /opt/
cd /opt/nacos
```

**配置**（`conf/application.properties`）：

```properties
# Server port
server.port=8848
server.servlet.contextPath=/nacos

# Datasource (MySQL 8+)
spring.datasource.platform=mysql
db.num=1
db.url.0=jdbc:mysql://127.0.0.1:3306/nacos_config?characterEncoding=utf8&connectTimeout=1000&socketTimeout=3000&autoReconnect=true&serverTimezone=UTC
db.user.0=nacos
db.password.0=nacos_password
```

**初始化数据库**：

```bash
mysql -u root -p < conf/mysql-schema.sql
```

**启动**：

```bash
# Standalone mode
bash bin/startup.sh -m standalone

# Cluster mode (configure conf/cluster.conf first)
bash bin/startup.sh
```

**systemd 服务**：

```ini
# /etc/systemd/system/nacos.service
[Unit]
Description=Nacos Server
After=network.target mysql.service

[Service]
Type=forking
User=nacos
Environment="JAVA_HOME=/opt/jdk-25"
ExecStart=/opt/nacos/bin/startup.sh -m standalone
ExecStop=/opt/nacos/bin/shutdown.sh
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

---

## 二、ZooKeeper

### 2.1 数据模型

ZooKeeper 维护类似文件系统的树形结构，每个节点称为 **ZNode**：

```mermaid
graph TD
    Root["/"] --> App["/app"]
    Root --> Config["/config"]
    App --> Service1["/app/service1"]
    App --> Service2["/app/service2"]
    Service1 --> Instance["instance_0000000001<br>(临时顺序节点)"]
```

### ZNode 类型

| 类型 | 特点 |
|------|------|
| PERSISTENT | 持久节点，断开连接后仍存在 |
| PERSISTENT_SEQUENTIAL | 持久顺序节点，名称自动编号 |
| EPHEMERAL | 临时节点，会话结束自动删除 |
| EPHEMERAL_SEQUENTIAL | 临时顺序节点 |
| CONTAINER（3.5.3+） | 子节点全部删除后，自动清除（默认 60s 检查） |
| TTL（默认禁用） | 带过期时间的节点 |

### 2.2 ZAB 协议

ZAB（ZooKeeper Atomic Broadcast）是 ZooKeeper 专用的原子广播协议，保证集群数据一致性：

```mermaid
graph TD
    subgraph Normal["消息广播（正常模式）"]
        W["Client 写请求"] --> L["Leader"]
        L --> P1["生成 Proposal（事务提案）"]
        P1 --> F1["发送给所有 Follower"]
        F1 --> ACK["半数以上 Follower ACK"]
        ACK --> COMMIT["广播 Commit"]
    end
    
    subgraph Recovery["崩溃恢复"]
        Crash["Leader 宕机"] --> Election["重新选举"]
        Election --> Sync["新 Leader 数据同步"]
        Sync --> Resume["恢复消息广播"]
    end
```

**两个核心模式**：

| 模式 | 触发条件 | 行为 |
|------|----------|------|
| 消息广播 | Leader 正常运行 | 类 2PC：Proposal → ACK → Commit（仅需半数以上） |
| 崩溃恢复 | Leader 宕机或网络分区 | 选举新 Leader → 数据同步 → 恢复广播 |

**ZAB vs Paxos**：ZAB 是 Paxos 的简化实现，增加了崩溃恢复和数据同步保证。

### 2.3 集群选举

```mermaid
sequenceDiagram
    participant S1 as Server 1 (myid=1)
    participant S2 as Server 2 (myid=2)
    participant S3 as Server 3 (myid=3)
    
    Note over S1,S3: 启动时各节点先投票给自己
    S1->>S2: 投票 (zxid=0, myid=1)
    S2->>S1: 投票 (zxid=0, myid=2)
    S2->>S3: 投票 (zxid=0, myid=2)
    S3->>S2: 投票 (zxid=0, myid=3)
    
    Note over S1,S3: 比较规则：先比 zxid，再比 myid
    Note over S3: myid=3 最大，获得半数以上票
    Note over S3: 当选 Leader
```

**选举规则**：
1. 优先比较事务 ID（zxid），zxid 大的优先（数据更新）
2. zxid 相同时，比较 myid，myid 大的优先
3. 获得半数以上选票即当选 Leader

**多层队列架构**：选举底层分为应用层（统一收发选票队列）和传输层（按目标机器分队列），避免某台机器网络问题阻塞整体选举。

### 2.4 ZooKeeper 特性

| 特性 | 说明 |
|------|------|
| 顺序一致性 | 客户端更新按发送顺序执行 |
| 原子性 | 更新要么成功要么失败，无中间状态 |
| 单一视图 | 集群中所有节点数据一致 |
| 实时性 | 在一定时间范围内保证客户端读到最新数据 |
| Watcher 机制 | 客户端注册监听，节点变化时推送通知（一次性触发） |

### 2.5 ZooKeeper 安装（Rocky Linux 9）

**前置要求**：JDK 17+

```bash
# Download
wget https://downloads.apache.org/zookeeper/zookeeper-3.9.2/apache-zookeeper-3.9.2-bin.tar.gz
tar -xzf apache-zookeeper-3.9.2-bin.tar.gz -C /opt/
cd /opt/apache-zookeeper-3.9.2-bin
```

**单节点配置**（`conf/zoo.cfg`）：

```properties
tickTime=2000
initLimit=10
syncLimit=5
dataDir=/opt/zookeeper-data
dataLogDir=/opt/zookeeper-data/logs
clientPort=2181
# 4-letter-words whitelist (admin commands)
4lw.commands.whitelist=stat,mntr,ruok,conf
```

**集群配置**（3 节点示例）：

```properties
# zoo.cfg (add to single-node config)
server.1=10.0.0.11:2888:3888
server.2=10.0.0.12:2888:3888
server.3=10.0.0.13:2888:3888
```

每个节点创建 myid 文件：

```bash
# On node 1
echo "1" > /opt/zookeeper-data/myid
# On node 2
echo "2" > /opt/zookeeper-data/myid
# On node 3
echo "3" > /opt/zookeeper-data/myid
```

**启动与验证**：

```bash
bin/zkServer.sh start
bin/zkServer.sh status   # should show leader/follower

# CLI
bin/zkCli.sh -server localhost:2181
```

**systemd 服务**：

```ini
# /etc/systemd/system/zookeeper.service
[Unit]
Description=Apache ZooKeeper
After=network.target

[Service]
Type=forking
User=zookeeper
Environment="JAVA_HOME=/opt/jdk-25"
ExecStart=/opt/apache-zookeeper-3.9.2-bin/bin/zkServer.sh start
ExecStop=/opt/apache-zookeeper-3.9.2-bin/bin/zkServer.sh stop
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

---

## 三、Nacos vs ZooKeeper 对比

| 特性 | Nacos | ZooKeeper |
|------|-------|-----------|
| 定位 | 服务发现 + 配置管理 | 分布式协调服务 |
| 一致性协议 | Distro (AP) / Raft (CP) | ZAB (CP) |
| 健康检查 | 客户端心跳 / 服务端主动检测 | 会话心跳（Session Timeout） |
| 配置管理 | 内置（Dashboard + API） | 需自建或借助第三方 |
| Spring Cloud 集成 | 原生支持 | 通过 Spring Cloud Zookeeper |
| 临时节点 | 临时实例（AP 模式） | EPHEMERAL ZNode |
| 管理界面 | 内置 Web Console | 需第三方（ZooNavigator 等） |
| 推荐场景 | 微服务注册/配置中心 | 分布式锁、选举、元数据协调 |
