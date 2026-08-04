# Java Frameworks and Middleware

Dubbo RPC 框架、消息队列对比（RabbitMQ / RocketMQ / Kafka）、Spring 核心机制（IoC / AOP / 事务 / 循环依赖）、HikariCP 连接池。

---

## 一、Dubbo

### 1.1 概述

Apache Dubbo 是高性能 RPC 框架，支持多种传输和序列化方案。核心能力：

- 远程过程调用（RPC）
- 服务注册与发现
- 负载均衡与容错
- 流量治理

### 1.2 注册中心

| 类型 | 特点 | 适用场景 |
|------|------|----------|
| ZooKeeper（推荐） | 基于临时节点，支持变更推送，工业强度高 | 生产环境 |
| Nacos | 原生支持 Dubbo，配置+注册一体化 | 云原生微服务 |
| Redis | 基于 pub/sub 同步，心跳维护有效期（30s） | 轻量级场景 |
| Multicast | 组网广播，仅局域网 | 开发测试 |

### 1.3 支持的协议

| 协议 | 传输 | 序列化 | 连接方式 | 适用场景 |
|------|------|--------|----------|----------|
| dubbo（默认） | Netty | Hessian2 | 单长连接 + NIO 异步 | 常规 RPC，小数据量 |
| tri (Triple) | gRPC | Protobuf | HTTP/2 多路复用 | 云原生，跨语言（**Dubbo 3 推荐**） |
| rmi | Java RMI | Java 原生 | 多短连接 + BIO | 与旧 RMI 系统集成 |
| hessian | Servlet | Hessian | HTTP | 大数据传输，跨语言 |
| http | Servlet | JSON/XML | HTTP | 通用 REST 集成 |

> **Dubbo 3 推荐**：使用 Triple 协议（基于 HTTP/2 + Protobuf），替代旧的 dubbo 协议，具备更好的跨语言和云原生兼容性。

### 1.4 架构

```mermaid
graph TD
    Provider["Provider<br>（服务提供者）"] -->|注册| Registry["Registry<br>（注册中心）"]
    Consumer["Consumer<br>（服务消费者）"] -->|订阅| Registry
    Registry -->|通知| Consumer
    Consumer -->|调用| Provider
    Provider -->|监控| Monitor["Monitor"]
    Consumer -->|监控| Monitor
```

---

## 二、消息队列对比

### 2.1 主流 MQ 特性对比

| 特性 | RabbitMQ | RocketMQ | Kafka |
|------|----------|----------|-------|
| 开发语言 | Erlang | Java | Scala + Java |
| 协议 | AMQP | 自定义 | 自定义 |
| 单机吞吐 | 万级 | 十万级 | 十万级 |
| 消息延迟 | 微秒级 | 毫秒级 | 毫秒以内 |
| 消息可靠性 | 高（ACK + 持久化） | 高（同步刷盘 + 主从） | 高（ISR + ACK=all） |
| 顺序消息 | 单队列有序 | 支持分区有序 | 分区内有序 |
| 事务消息 | 支持 | 支持（Half Message） | 支持（0.11+） |
| 社区生态 | 活跃，管理界面丰富 | 阿里维护，功能完备 | Apache 顶级项目，大数据生态强 |
| 推荐场景 | 低延迟业务消息 | 电商/金融业务 | 日志采集、流处理、大数据 |

> **ActiveMQ**：已进入维护模式，新项目不再推荐使用。

### 2.2 RocketMQ 核心概念

```mermaid
graph TD
    Producer --> |"发送"| Broker["Broker<br>（消息存储）"]
    Broker --> |"拉取"| Consumer
    NameServer["NameServer<br>（路由发现）"] --> |"提供 Broker 列表"| Producer
    NameServer --> |"提供 Broker 列表"| Consumer
    Broker --> |"注册"| NameServer
```

**消息零丢失方案**：
1. 生产端：使用事务消息机制
2. Broker：同步刷盘 + Dledger 主从同步（两阶段提交）
3. 消费端：同步消费 + 手动 ACK，避免异步消费
4. 降级：MQ 不可用时暂存本地（DB/文件），恢复后重发

**顺序消息**：
- 局部有序：通过 `MessageQueueSelector` 将同一组消息发送到同一 MessageQueue
- 全局有序：Topic 配置为单 MessageQueue（牺牲吞吐量，极少使用）

### 2.3 Kafka 核心概念

| 概念 | 说明 |
|------|------|
| Broker | 消息服务节点 |
| Topic | 消息的逻辑分类 |
| Partition | 物理分片，单 Partition 内有序 |
| Consumer Group | 组内只有一个 Consumer 消费某 Partition |
| Offset | 消费者记录消费位置 |

**Kafka 高性能原因**：
- 磁盘顺序读写（append-only）
- 零拷贝（`sendfile` 系统调用）
- 批量处理 + 压缩传输
- Page Cache 利用

**ACK 级别**：
- `acks=0`：不等确认（最快，可能丢消息）
- `acks=1`：Leader 持久化成功
- `acks=all`：所有 ISR 同步成功（最安全）

---

## 三、Spring 核心机制

### 3.1 IoC（控制反转）

核心思想：资源不由使用双方管理，而由第三方容器统一管理。

| 概念 | 说明 |
|------|------|
| BeanFactory | Spring 顶层容器接口，按需创建 Bean |
| ApplicationContext | BeanFactory 的增强版，启动时初始化所有单例 |
| BeanDefinition | Bean 的元数据描述（类名、scope、依赖等） |
| FactoryBean | 特殊 Bean，用于自定义创建逻辑 |

### 3.2 Bean 生命周期

```mermaid
graph TD
    A["BeanDefinition 注册"] --> B["实例化（反射/CGLIB）"]
    B --> C["属性注入"]
    C --> D["Aware 接口回调"]
    D --> E["BeanPostProcessor.before"]
    E --> F["InitializingBean.afterPropertiesSet"]
    F --> G["自定义 init-method"]
    G --> H["BeanPostProcessor.after<br>（AOP 代理在此创建）"]
    H --> I["就绪使用"]
    I --> J["DisposableBean.destroy"]
    J --> K["自定义 destroy-method"]
```

### 3.3 循环依赖（三级缓存）

| 缓存 | 内容 | 作用 |
|------|------|------|
| 一级缓存 `singletonObjects` | 完整 Bean（成熟态） | 正常获取 Bean |
| 二级缓存 `earlySingletonObjects` | 半成品 Bean（已实例化，未注入属性） | 解决多线程读取脏数据 |
| 三级缓存 `singletonFactories` | ObjectFactory（Bean 工厂） | 解决 AOP 代理需要提前创建的问题 |

> **限制**：构造器注入的循环依赖无法解决；Prototype scope 的 Bean 不支持循环依赖。

### 3.4 Spring MVC 请求流程

```mermaid
graph TD
    Req["HTTP Request"] --> DS["DispatcherServlet"]
    DS --> HM["HandlerMapping<br>（查找 Handler）"]
    HM --> HA["HandlerAdapter<br>（适配执行）"]
    HA --> Controller["Controller"]
    Controller --> MV["ModelAndView"]
    MV --> VR["ViewResolver<br>（视图解析）"]
    VR --> View["渲染响应"]
```

### 3.5 事务隔离级别

| 级别 | 脏读 | 不可重复读 | 幻读 |
|------|------|-----------|------|
| READ_UNCOMMITTED | ✓ | ✓ | ✓ |
| READ_COMMITTED | ✗ | ✓ | ✓ |
| REPEATABLE_READ | ✗ | ✗ | ✓ |
| SERIALIZABLE | ✗ | ✗ | ✗ |

- **脏读**：读取到其他事务未提交的数据
- **不可重复读**：同一事务内两次读取同一行数据结果不同（其他事务修改并提交）
- **幻读**：同一事务内两次查询结果集不同（其他事务插入新行并提交）

---

## 四、HikariCP 连接池

### 4.1 核心特点

- 高性能（字节码级优化，无锁 ConcurrentBag）
- 轻量级（< 200KB）
- 延迟初始化（按需创建连接）
- 自动连接健康检测和回收
- Spring Boot 2+ 默认连接池

### 4.2 核心配置

```yaml
# Spring Boot application.yml
spring:
  datasource:
    hikari:
      maximum-pool-size: 20       # max connections
      minimum-idle: 5             # min idle connections
      idle-timeout: 300000        # idle connection timeout (ms)
      connection-timeout: 30000   # wait for connection timeout (ms)
      max-lifetime: 1800000       # connection max lifetime (ms)
      pool-name: MyHikariPool
      connection-test-query: SELECT 1
```

### 4.3 关键参数说明

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `maximumPoolSize` | 10 | 连接池最大连接数 |
| `minimumIdle` | 同 maximumPoolSize | 最小空闲连接数 |
| `connectionTimeout` | 30000ms | 获取连接的最大等待时间 |
| `idleTimeout` | 600000ms | 空闲连接超时回收时间 |
| `maxLifetime` | 1800000ms | 连接最大存活时间（应小于 DB `wait_timeout`） |
| `leakDetectionThreshold` | 0（禁用） | 连接泄漏检测阈值（ms） |

### 4.4 连接池大小计算

经验公式：`poolSize = CPU cores * 2 + effective_spindle_count`

对于 SSD 和大多数 Web 应用，通常 10–20 已足够。过大的连接池反而因上下文切换降低性能。

### 4.5 HikariCP vs 其他连接池

| 特性 | HikariCP | Druid | DBCP2 |
|------|----------|-------|-------|
| 性能 | 最优 | 优秀 | 一般 |
| 监控 | 基础 Metrics | 内置丰富监控 | 基础 |
| SQL 防火墙 | 无 | 内置 | 无 |
| 代码体积 | 小（< 200KB） | 较大 | 中等 |
| Spring Boot 默认 | ✓ | ✗ | ✗ |
