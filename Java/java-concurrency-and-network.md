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

#### 适用判据：收益来自「阻塞等待」而非「并行计算」

虚拟线程把阻塞的成本从「占用一个平台线程」降到接近零，因此收益只出现在**阻塞等待**场景。判断某段代码是否值得改造，看它慢在哪里：

| 任务特征 | 是否受益 | 说明 |
|---|---|---|
| 串行的下游 HTTP / RPC 调用 | ✅ 收益最大 | 耗时是各目标之和，改并行后约等于最慢的单个目标 |
| 数据库查询、文件读写、锁等待 | ✅ 受益 | 阻塞期间不再占用平台线程 |
| 纯 CPU 计算（加解密、压缩、序列化） | ❌ 无收益 | 受核数限制，应用 `ForkJoinPool` / 并行流 |
| 已经是异步/响应式（Netty、CompletableFuture 链） | ❌ 无必要 | 本就不阻塞线程，改造只增复杂度 |

典型的改造对象是「串行 for 循环 + 阻塞调用」：

```java
// Before: wall-clock time is the SUM of all targets
for (String url : urls) {
    results.put(url, httpGet(url));   // each blocks for up to socketTimeout
}
```

#### 有界并发：虚拟线程廉价，下游服务不廉价

「不要池化虚拟线程」指的是**不要复用线程对象**，但**并发度仍必须有界**。创建十万个虚拟线程对 JVM 无压力，可十万个并发请求会打垮下游服务。正确做法是用 `Semaphore` 限制**同时在途的任务数**，而不是限制线程数：

```java
// Bound the DOWNSTREAM pressure, not the thread count.
// Acquire INSIDE the task so submission never blocks the caller;
// the virtual thread parks on the semaphore for free.
Semaphore limiter = new Semaphore(maxConcurrency);
List<Future<T>> futures = new ArrayList<>();
try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
    for (Callable<T> task : tasks) {
        futures.add(executor.submit(() -> {
            limiter.acquire();
            try {
                return task.call();
            } finally {
                limiter.release();
            }
        }));
    }
    // try-with-resources close() waits for every task, so none outlives this scope
    for (Future<T> f : futures) {
        results.add(f.get());
    }
}
```

> 嵌套扇出要单独设更小的上限：实际并发是**外层 × 内层**的乘积，容易意外放大。

改造时还有三条容易忽略的等价性要求：

1. **结果顺序**：`invokeAll` / 按序遍历 `Future` 返回的结果与输入同序；若下游依赖原有顺序（如按配置 key 的发现顺序渲染），必须保持。
2. **失败隔离**：原串行代码通常每个目标各自 try/catch，单点失败不影响其余；并行版应让失败的槽位返回 `null` 或错误对象，而不是让整批抛异常。
3. **「返回 null」不等于「调用失败」**：很多 HTTP 工具在连接错误时返回 `null`，因此不能用 `null` 判定失败，需要用一个 holder 区分「已获取（值可能为 null）」与「失败（附原因）」。

#### ThreadLocal：缓存型 vs 请求状态型

虚拟线程**不废弃 `ThreadLocal`** —— 它本身就是 `Thread`，完整支持 thread-locals。改造后变的只是**载体生命周期**：线程不再被池化复用，而是每任务新建、用完消亡。这让 `ThreadLocal` 的两种用途出现分化：

| 类型 | 依赖什么 | 虚拟线程下 |
|---|---|---|
| **请求状态型**：每请求新建、用完清理 | 只依赖「线程内可见」 | ✅ 无影响 |
| **缓存型**：靠线程复用摊销昂贵构造 | 依赖**线程被池化复用** | ⚠️ 命中率归零 |

缓存型是虚拟线程的经典反模式。实测同一段「懒加载 + 从不 remove」的代码，1000 次任务下的初始化次数：

| 线程模型 | 初始化次数 | 缓存命中率 |
|---|---|---|
| 池化 8 个平台线程 | 8 | 99.6% |
| 每任务一个虚拟线程 | 1000 | 0% |

**三条判据**（需合看，单条不足以定论）：

1. **有没有 `remove()`？** 有 → 值的生命周期等于一次请求 → 状态型。无 → 作者刻意让值跨请求存活 → 缓存型嫌疑（缓存型一旦 `remove` 就失去意义）。
2. **值是否「昂贵且可复用」？** `Cipher`、`MessageDigest`、`SimpleDateFormat`、`DocumentBuilder` 等构造昂贵 → 缓存型；请求上下文、许可句柄、计时器、traceId → 状态型。注释里出现「耗时 / expensive / 复用」是强信号。
3. **把值换成每次新建，功能会坏吗？** 功能不变、只是变慢 → 缓存型；功能出错（丢上下文、记错状态） → 状态型。

> 反直觉点：**「未 `remove()`」不等于缓存型**。若值是请求数据却漏了 `remove()`，那在池化模型下本就是缺陷（跨请求残留），换成虚拟线程反而随线程消亡而自动修复。

拿不准时直接实测：把同一逻辑分别跑在「池化 N 线程」与「每任务新虚拟线程」下，统计初始化次数 —— 池化次数 ≈ 线程数则为缓存型，池化次数 ≈ 任务数则为状态型。

**改造规则**：状态型保持 `ThreadLocal` + `finally { remove() }` 不变；缓存型改为进程级共享（如 `ConcurrentMap`）、换用线程安全实现，或直接每次新建（若其实并不昂贵）。

#### ThreadLocal 不跨线程传播

这是扇出改造最容易踩的坑：普通 `ThreadLocal` **不会**传播到 fork 出的子任务，且与父线程是不是虚拟线程无关。

| 父线程类型 | 子任务读 `ThreadLocal` | 子任务读 `InheritableThreadLocal` |
|---|---|---|
| 平台线程 | `null` | 拿到父线程的值 |
| 虚拟线程 | `null` | 拿到父线程的值 |

隐蔽之处在于：若上下文类用「取不到就懒创建一个空对象」的写法，子任务读到的是**空上下文而非异常**，于是静默拿到空值，故障现场往往远离真正的错误点。

两种解法：

```java
// Option A (simple): resolve context into locals BEFORE forking, then capture them.
String project = RequestContext.current().getProject();
String env = RequestContext.current().getEnv();
fanOut(targets, t -> fetch(project, env, t));   // task body never touches the ThreadLocal
```

```java
// Option B (JDK 25, ScopedValue is a final API): rebind an immutable snapshot per task.
record Ctx(String project, String env) {}
static final ScopedValue<Ctx> CTX = ScopedValue.newInstance();

Ctx snapshot = CTX.isBound() ? CTX.get() : null;   // capture on the caller thread
executor.submit(() -> snapshot == null
        ? task.call()
        : ScopedValue.where(CTX, snapshot).call(task::call));
```

`ScopedValue` 的注意点：读未绑定的值抛 `NoSuchElementException`，需先 `isBound()`；`orElse(null)` 会抛 NPE（不接受 null 默认值），要用哨兵对象；作用域结束自动解绑，**无需** `remove()`，因此比 `ThreadLocal` 更难泄漏；快照建议用不可变 record —— 并行任务本就不该回写共享上下文，不可变性从类型上禁止了这种误用。

> 若方案 A 已够用（只需少量字段），不必急于引入 `ScopedValue`：它要改动请求入口的主链路。折中做法是在扇出工具里加**检测** —— 任务执行前后各探一次上下文是否存在，若任务执行后凭空出现，说明任务内部访问过，打 WARN 告警。这能把静默错误变成显式信号，成本远低于重构。

#### Pinning：JDK 21 与 JDK 24+ 的关键差异

早期虚拟线程最大的顾虑是 **pinning**：虚拟线程在 `synchronized` 块内阻塞时会钉住其载体平台线程，载体无法去调度其他虚拟线程，极端情况下造成饥饿甚至死锁。这曾迫使项目把 `synchronized` 改写为 `ReentrantLock`。

**JEP 491（JDK 24 起）解除了这一限制**：`synchronized` 内阻塞不再固定载体线程。在 JDK 25 上实测（`-Djdk.virtualThreadScheduler.parallelism=1 -Djdk.virtualThreadScheduler.maxPoolSize=1`，即仅一个载体）：

| 场景 | 独立虚拟线程能否继续推进 |
|---|---|
| 持锁 + `Thread.sleep()` 阻塞 | ✅ 能 |
| 持锁 + `Object.wait()` 阻塞 | ✅ 能 |

这意味着 JDK 24+ 上无需为了虚拟线程而把 `synchronized` 重写成 `ReentrantLock`；成熟阻塞库（如 Apache HttpClient）内部的 `synchronized` 也不会导致载体饥饿。

> 仍会固定载体的残留场景：JNI/native 方法内部阻塞、以及 class 初始化期间阻塞。诊断可用 `-Djdk.tracePinnedThreads=full`。

#### StructuredTaskScope 仍是 preview

结构化并发的 `StructuredTaskScope` 在 **JDK 25 上仍是 preview API**，不加 `--enable-preview` 直接编译报错：

```text
error: StructuredTaskScope is a preview API and is disabled by default.
  (use --enable-preview to enable preview APIs)
```

生产环境开启 preview 风险不可控（后续版本可能不兼容），因此扇出场景仍应使用稳定的 `Executors.newVirtualThreadPerTaskExecutor()` + `invokeAll` / `Future`。相较之下，`ScopedValue` 在 JDK 25 已转正，可直接使用。

#### Web 容器层开启虚拟线程

Spring Boot 3.2+ 提供统一开关，容器（Tomcat / Jetty）会把请求处理线程池替换为虚拟线程实现：

```properties
spring.threads.virtual.enabled=true
```

这与「业务代码内部用虚拟线程做扇出」是**两件独立的事**，收益也不同：

| 层次 | 作用 | 何时收益明显 |
|---|---|---|
| 业务代码扇出 | 把串行下游调用改并行，缩短**单个请求**耗时 | 一个请求需访问多个下游服务 |
| 容器请求线程 | 提升**并发请求**承载量，阻塞不再占用平台线程 | 高并发、且请求内有长时间阻塞 |

> 若系统并发量本就远低于线程池容量，容器层开关的收益接近于零 —— 它主要是消除「线程池被阻塞请求耗尽」这类结构性风险。建议先做业务侧扇出（收益直接可测），容器层开关单独评估并验证：容器自身通常另有并发上限（例如 Jetty `VirtualThreadPool` 默认最多 200 个并发任务），需确认它与应用层限流的关系，避免其中一层被架空。

容器层开关的验证要点：

- **确认线程模型真的切换**：线程转储中出现虚拟线程调度器相关线程，且原平台线程池（如 Jetty 的 `qtp*`）不再出现。
- **确认限流仍生效**：并发压测下，被拒绝的请求数与限流日志条数一致，且突发结束后许可全部归还（无泄漏）。
- **确认请求上下文不串台**：高并发下每个请求读到的上下文都是自己的。

> **本节时效说明**：知识截止 **2026-08-05**。本节中「JEP 491 后 `synchronized` 不再固定载体」「`StructuredTaskScope` 仍为 preview」「`ScopedValue` 已转正」「`ScopedValue.orElse(null)` 抛 NPE」「ThreadLocal 不跨线程传播」以及缓存命中率与 pinning 两组数据，均在 **OpenJDK 25.0.3** 上实测验证。JDK 特性状态随版本变化（preview API 尤其可能在后续版本调整签名或转正），落地前请以对应 JDK 版本的官方 JEP / API 文档为准。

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
