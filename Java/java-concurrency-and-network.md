# Java Concurrency and Network Programming

Java 并发编程核心机制、I/O 模型（BIO/NIO）、TCP/UDP 协议、HTTPS 原理、Netty 框架与 HttpClient 配置。

> **版本基准**：以 JDK 25 为准。Virtual Threads（JDK 21+ 正式特性）已纳入并发模型说明。

---

## 一、Synchronized

通过对象内部的 Monitor（监视器锁）实现，底层依赖操作系统 Mutex Lock。JDK 6+ 引入锁优化：

### 锁升级（单向，不可降级）

```mermaid
graph LR
    A["无锁"] --> B["偏向锁"]
    B --> C["轻量级锁"]
    C --> D["重量级锁"]
```

| 锁状态 | 适用场景 | 实现方式 |
|--------|----------|----------|
| 偏向锁 | 单线程反复获取同一锁 | 在 Mark Word 中记录线程 ID |
| 轻量级锁 | 多线程交替执行，无实际竞争 | CAS 操作 Mark Word |
| 重量级锁 | 多线程真实竞争 | OS Mutex，线程阻塞挂起 |

> **JDK 15+ 注意**：偏向锁已被标记为 deprecated（`-XX:-UseBiasedLocking`），JDK 25 中默认关闭。轻量级锁仍然有效。

### 锁优化

- **锁粗化**：连续对同一对象加解锁时，合并为一次大范围加锁
- **锁消除**：JIT 编译时检测到不存在共享数据竞争的锁，直接消除

### 锁对象判定

- `synchronized(obj)` → 锁对象为 `obj`
- 非静态方法 → 锁对象为 `this`
- 静态方法 → 锁对象为 `Class` 对象

---

## 二、ReentrantLock 与 AQS

### ReentrantLock 加锁流程

```mermaid
graph TD
    Start["lock()"] --> CheckState{"state == 0?"}
    CheckState -->|Yes| Fair{"公平锁?"}
    Fair -->|Yes| Queue{"队列有等待线程?"}
    Queue -->|No| CAS["CAS 抢锁"]
    Queue -->|Yes| Enqueue["入队等待"]
    Fair -->|No| CAS
    CAS -->|Success| Acquired["获得锁<br>state=1, owner=current"]
    CAS -->|Fail| Enqueue
    CheckState -->|No| Reentrant{"owner == current?"}
    Reentrant -->|Yes| Increment["state++（重入）"]
    Reentrant -->|No| Enqueue
    Enqueue --> Park["LockSupport.park()<br>释放 CPU 等待唤醒"]
```

### AQS（AbstractQueuedSynchronizer）

AQS 是构建锁和同步器的框架核心：
- **state**（`volatile int`）：同步状态，由子类定义含义
- **CLH 队列**：双向链表的等待队列，FIFO
- 基于 AQS 的实现：`ReentrantLock`、`Semaphore`、`CountDownLatch`、`ReadWriteLock`

---

## 三、volatile 与 Atomic

### volatile

- **可见性**：写操作立即刷新到主存，其他线程读取前必须从主存加载
- **有序性**：禁止指令重排（内存屏障）
- **无原子性**：`i++` 等复合操作不安全

### Atomic 类

基于 `Unsafe.compareAndSwap`（CAS）实现无锁原子操作：
- `AtomicInteger` / `AtomicLong` / `AtomicReference`
- JDK 9+ 推荐使用 `VarHandle` 替代 `Unsafe` 直接调用

> 高竞争场景下 `LongAdder`（分段 CAS）性能优于 `AtomicLong`。

---

## 四、线程池（ThreadPoolExecutor）

### 核心参数

| 参数 | 含义 |
|------|------|
| `corePoolSize` | 核心线程数（常驻） |
| `maximumPoolSize` | 最大线程数 |
| `keepAliveTime` | 非核心线程空闲存活时间 |
| `workQueue` | 任务等待队列 |
| `threadFactory` | 线程创建工厂 |
| `handler` | 拒绝策略 |

### 任务执行流程

```mermaid
graph TD
    Submit["提交任务"] --> Core{"当前线程 < core?"}
    Core -->|Yes| NewThread["创建核心线程执行"]
    Core -->|No| QueueFull{"队列已满?"}
    QueueFull -->|No| Enqueue["放入队列等待"]
    QueueFull -->|Yes| Max{"当前线程 < max?"}
    Max -->|Yes| NewExtra["创建非核心线程执行"]
    Max -->|No| Reject["执行拒绝策略"]
```

### 拒绝策略

| 策略 | 行为 |
|------|------|
| `AbortPolicy`（默认） | 抛出 `RejectedExecutionException` |
| `CallerRunsPolicy` | 由提交任务的线程执行 |
| `DiscardOldestPolicy` | 丢弃队列头部最旧的任务 |
| `DiscardPolicy` | 静默丢弃 |

### Virtual Threads（JDK 21+）

JDK 21 引入虚拟线程，适用于高并发 I/O 密集型场景：

```java
// Create virtual thread
Thread.startVirtualThread(() -> {
    // blocking I/O is cheap with virtual threads
});

// Or use executor
try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
    executor.submit(() -> handleRequest());
}
```

> Virtual Thread 不适合 CPU 密集型任务；不要池化虚拟线程（每个任务直接创建新的虚拟线程）。

---

## 五、关键并发数据结构

### HashMap（非线程安全）

- 数组 + 链表 + 红黑树（JDK 8+：链表长度 > 8 且数组容量 ≥ 64 时转红黑树）
- 默认容量 16，加载因子 0.75
- 容量始终为 2 的幂（利于位运算取模：`hash & (capacity - 1)`）
- JDK 8 扩容时按高低位拆分链表，避免 rehash，使用尾插法（解决 JDK 7 头插法的死循环问题）

### ConcurrentHashMap

| 版本 | 实现方式 |
|------|----------|
| JDK 7 | Segment 数组（分段锁 ReentrantLock） |
| JDK 8+ | CAS + synchronized（锁单个桶），Node 数组 + 链表/红黑树 |

JDK 8+ 并发扩容：多线程可以分段协助迁移数据。

### BlockingQueue 对比

| 类型 | 锁模型 | 特点 |
|------|--------|------|
| `ArrayBlockingQueue` | 单锁（putLock == takeLock） | 有界，数组实现 |
| `LinkedBlockingQueue` | 双锁（put/take 分离） | 默认无界（Integer.MAX_VALUE），链表实现 |

---

## 六、I/O 模型：BIO vs NIO

```mermaid
graph TD
    subgraph BIO["BIO（阻塞 I/O）"]
        B1["数据未就绪"] --> B2["用户线程阻塞等待"]
        B2 --> B3["内核拷贝数据到用户空间"]
        B3 --> B4["线程恢复"]
    end
    
    subgraph NIO["NIO（非阻塞 I/O / 多路复用）"]
        N1["Selector 监听多个 Channel"]
        N1 --> N2["就绪事件通知"]
        N2 --> N3["处理就绪 Channel"]
    end
```

| 特性 | BIO | NIO |
|------|-----|-----|
| 阻塞 | 阻塞到数据就绪 | Selector 多路复用，非阻塞轮询 |
| 线程模型 | 1 连接 = 1 线程 | 1 线程管理多连接 |
| 适用场景 | 连接数少、稳定 | 高并发、长连接 |

### 原生 NIO 空轮询 Bug

Linux `epoll` 在特定条件下会错误返回就绪事件（实际无事件），导致 `Selector.select()` 空转、CPU 100%。

**Netty 的解决方案**：记录空轮询次数，达到阈值（默认 512）后重建 `Selector`，将注册事件迁移到新实例。

---

## 七、TCP / UDP

### TCP 三次握手

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: SYN, seq=J
    Note right of S: SYN_RCVD
    S->>C: SYN+ACK, seq=K, ack=J+1
    Note left of C: ESTABLISHED
    C->>S: ACK, ack=K+1
    Note right of S: ESTABLISHED
```

### TCP 四次挥手

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: FIN, seq=M
    Note right of S: CLOSE_WAIT
    S->>C: ACK, ack=M+1
    Note left of C: FIN_WAIT_2
    S->>C: FIN, seq=N
    Note left of C: TIME_WAIT
    C->>S: ACK, ack=N+1
    Note right of S: CLOSED
    Note left of C: 等待 2MSL 后 CLOSED
```

### TCP vs UDP

| 特性 | TCP | UDP |
|------|-----|-----|
| 连接 | 面向连接 | 无连接 |
| 可靠性 | 可靠（确认重传、流控） | 不可靠 |
| 速度 | 较慢 | 快 |
| 数据大小 | 无限制（流式） | 单包限制（通常 ≤ MTU） |
| 适用场景 | HTTP、文件传输 | DNS、实时音视频、游戏 |

---

## 八、HTTPS

HTTPS = HTTP + TLS/SSL，核心流程：

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: ClientHello（支持的密码套件、随机数 R1）
    S->>C: ServerHello（选定密码套件、随机数 R2、证书）
    C->>C: 验证证书合法性
    C->>S: 用证书公钥加密 Pre-Master Secret（R3）
    Note over C,S: 双方用 R1+R2+R3 派生对称密钥
    C->>S: ChangeCipherSpec + Finished
    S->>C: ChangeCipherSpec + Finished
    Note over C,S: 后续通信使用对称加密
```

### 密钥交换算法

| 算法 | 特点 |
|------|------|
| RSA | 传统方式，不支持前向保密（Forward Secrecy） |
| ECDHE | 现代推荐，支持前向保密，每次会话独立密钥 |

> 安全核心：即使前两个随机数明文传输，第三个随机数（Pre-Master Secret）由服务器公钥加密，只有服务器私钥能解密。

---

## 九、Netty

### ChannelHandler 生命周期

```
handlerAdded → channelRegistered → channelActive → channelRead → channelReadComplete → channelInactive → channelUnRegistered → handlerRemoved
```

### Netty 零拷贝

| 技术 | 说明 |
|------|------|
| 堆外 DirectByteBuffer | 绕过 JVM 堆，直接操作本地内存进行 Socket I/O |
| FileChannel.transferTo | 利用 OS `sendfile()` 系统调用，跳过用户空间拷贝 |
| CompositeByteBuf | 逻辑组合多个 Buffer，避免内存合并拷贝 |

### Netty 线程模型（Reactor）

```mermaid
graph TD
    Boss["BossGroup<br>（Acceptor 线程）"] --> Accept["接收连接"]
    Accept --> Worker["WorkerGroup<br>（I/O 线程，默认 CPU*2）"]
    Worker --> Pipeline["ChannelPipeline<br>Handler 链"]
    Pipeline --> Biz["业务线程池<br>（可选）"]
```

- **Boss Group**：负责接受连接（对应 `ServerSocketChannel`）
- **Worker Group**：负责 I/O 读写和编解码，默认线程数为 CPU 核心数 × 2
- **ByteBuf**：`readerIndex` / `writerIndex` / `capacity`，池化减少 GC

---

## 十、HttpClient 连接池配置

使用 Apache HttpClient 时的连接池要点：

```java
PoolingHttpClientConnectionManager cm = new PoolingHttpClientConnectionManager();
cm.setMaxTotal(200);       // total connections across all routes
cm.setDefaultMaxPerRoute(20);  // max connections per route (per host)
```

| 参数 | 含义 | 默认值 |
|------|------|--------|
| `maxTotal` | 连接池总连接数 | 200 |
| `defaultMaxPerRoute` | 单个目标主机最大连接数 | 20 |

> 当并发请求同一主机超过 `maxPerRoute` 时，多余请求会阻塞等待连接释放。需根据实际业务调整。

### JDK 内置 HttpClient（JDK 11+，推荐）

JDK 11 引入的 `java.net.http.HttpClient` 支持 HTTP/2、异步、WebSocket：

```java
HttpClient client = HttpClient.newBuilder()
    .version(HttpClient.Version.HTTP_2)
    .connectTimeout(Duration.ofSeconds(10))
    .build();

HttpRequest request = HttpRequest.newBuilder()
    .uri(URI.create("https://example.com/api"))
    .GET()
    .build();

HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
```
