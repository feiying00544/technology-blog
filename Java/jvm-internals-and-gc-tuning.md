# JVM Internals and GC Tuning

JVM 内存模型、类加载机制、多态实现、垃圾收集器与调优、监控诊断工具汇总（以 JDK 25 为准）。

> **版本说明**：本文以 OpenJDK 25（GA 2025-09）为基准。JDK 25 默认 GC 为 G1，ZGC 已生产就绪（自 JDK 15 起可用，JDK 21 起为 Generational ZGC）。CMS 已在 JDK 14 中移除，本文仅作历史参考。

---

## 一、JVM 内存结构

```mermaid
graph TD
    JVM["JVM Runtime Data Areas"]
    JVM --> Heap["Heap（堆）"]
    JVM --> MetaSpace["Metaspace（元空间）"]
    JVM --> Stack["Thread Stacks（线程栈）"]
    JVM --> CodeCache["Code Cache（JIT 编译缓存）"]
    JVM --> DirectMem["Direct Memory（堆外内存）"]
    
    Heap --> Young["Young Generation"]
    Heap --> Old["Old Generation"]
    Young --> Eden["Eden"]
    Young --> S0["Survivor 0"]
    Young --> S1["Survivor 1"]
```

### 堆内存

- **Young Generation**：Eden + 2 个 Survivor，默认比例 8:1:1（`-XX:SurvivorRatio=8`）
- **Old Generation**：新生代与老年代默认比例 1:2
- 对象晋升老年代的年龄阈值默认 15（`-XX:MaxTenuringThreshold`）
- 动态年龄判定：Survivor 中同龄对象总大小 > Survivor 容量 × `TargetSurvivorRatio`（默认 50%）时，≥ 该年龄的对象直接晋升

### Metaspace（元空间）

JDK 8 起取代永久代（PermGen），使用本地内存而非 JVM 堆：

| 参数 | 含义 |
|------|------|
| `-XX:MetaspaceSize=256m` | 触发 Full GC 的初始阈值（建议与 Max 设为相同值） |
| `-XX:MaxMetaspaceSize=256m` | 元空间上限 |

> 字符串常量池和类的静态变量自 JDK 7 起已移入 Java Heap。

### 常用堆内存参数

| 参数 | 含义 |
|------|------|
| `-Xms` / `-Xmx` | 堆初始/最大大小（建议设为相同值避免动态调整） |
| `-Xmn` | 新生代大小 |
| `-XX:NewRatio=2` | 老年代/新生代比例 |
| `-XX:PretenureSizeThreshold` | 超过此值的对象直接分配到老年代（仅 Serial/ParNew） |
| `-XX:SurvivorRatio=8` | Eden/单个 Survivor 比例 |

---

## 二、类加载机制

### 类的生命周期

```mermaid
graph LR
    A["加载<br>Loading"] --> B["验证<br>Verification"]
    B --> C["准备<br>Preparation"]
    C --> D["解析<br>Resolution"]
    D --> E["初始化<br>Initialization"]
    E --> F["使用<br>Using"]
    F --> G["卸载<br>Unloading"]
```

| 阶段 | 说明 |
|------|------|
| 加载 | 通过全限定类名获取字节流，在内存中生成 `java.lang.Class` 对象 |
| 验证 | 校验字节码文件格式和语义正确性 |
| 准备 | 为类的静态变量分配内存并赋零值（`final static` 编译时常量除外） |
| 解析 | 将符号引用替换为直接引用（静态链接） |
| 初始化 | 执行 `<clinit>` 方法：静态变量赋值 + 静态代码块 |

### 类加载器与双亲委派

```mermaid
graph BT
    App["Application ClassLoader<br>（应用类加载器）"] --> Plat["Platform ClassLoader<br>（平台类加载器，JDK 9+）"]
    Plat --> Boot["Bootstrap ClassLoader<br>（引导类加载器）"]
    Custom["Custom ClassLoader"] --> App
```

> **JDK 9+ 变化**：Extension ClassLoader 已更名为 Platform ClassLoader；模块化（JPMS）引入后，类加载边界由模块定义。

双亲委派流程：子加载器收到请求 → 委托父加载器 → 父加载器找不到 → 子加载器自行加载。目的是防止核心类被篡改，保证类的唯一性。

### Class 文件结构

| 组成 | 说明 |
|------|------|
| Magic Number | 前 4 字节 `CAFEBABE`，标识 Class 文件 |
| 版本号 | Minor + Major Version，对应 JDK 版本 |
| 常量池 | 字面量（字符串、final 常量）+ 符号引用（类名、方法名、描述符） |
| 访问标志 | public / abstract / final / interface 等 |
| 类/父类/接口索引 | 确定继承关系 |
| 字段表 + 方法表 | 描述变量和方法 |
| 属性表 | Code 属性存放方法字节码 |

### `<clinit>` vs `<init>`

- **`<clinit>`**：类初始化方法，JVM 调用，负责静态变量赋值和静态代码块，只执行一次
- **`<init>`**：实例初始化方法（构造器），包含实例变量赋值和构造函数逻辑

---

## 三、多态的 JVM 实现

### 方法调用的静态解析

编译期即可确定唯一调用版本的方法：`final`、`static`、`private`、构造器、`super` 调用。

### vtable（虚方法表）

每个类在方法区中维护一个虚方法表，包含所有实例方法的直接引用（含继承自父类的方法）：

1. 首先包含从 `Object` 继承的方法引用
2. 然后是父类的方法引用
3. 最后是本类的方法引用——子类重写的方法会**覆盖**表中对应父类方法的引用

> 父类和子类的方法表中，同名方法的偏移量相同。这是多态方法分派的基础。

### 多态调用流程

1. 通过引用类型（声明类型）确定可访问的方法表范围
2. 通过对象的实际类型找到其方法表
3. 按偏移量在方法表中定位并调用实际实现

---

## 四、垃圾收集器

### JDK 各版本默认 GC

| JDK 版本 | 默认 GC |
|----------|---------|
| JDK 8 | Parallel Scavenge + Parallel Old |
| JDK 9–24 | G1 |
| JDK 25 | G1（ZGC / Shenandoah 可选） |

> **已移除**：CMS（JDK 14 移除）、Serial Old 作为 CMS 后备（JDK 14 移除）

### GC 算法

| 算法 | 特点 | 适用区域 |
|------|------|----------|
| 标记-复制 | 无碎片，浪费一半空间 | Young Gen |
| 标记-清除 | 产生碎片 | Old Gen (CMS, 已废弃) |
| 标记-整理 | 无碎片，需移动对象 | Old Gen (Serial Old, Parallel Old) |
| 分区收集 | Region 粒度回收 | G1 / ZGC / Shenandoah |

### G1 收集器

G1（Garbage-First）将堆划分为多个等大的 Region，兼顾吞吐量和低停顿：

```mermaid
graph TD
    G1["G1 GC Phases"]
    G1 --> YGC["Young GC<br>（仅回收 Young Region）"]
    G1 --> Mixed["Mixed GC<br>（Young + 部分 Old Region）"]
    G1 --> FGC["Full GC<br>（单线程回退，应尽量避免）"]
    
    Mixed --> IM["Initial Mark (STW)"]
    IM --> CM["Concurrent Mark"]
    CM --> RM["Remark (STW)"]
    RM --> Cleanup["Cleanup / Evacuation (STW)"]
```

**G1 核心参数（JDK 25）**：

```bash
-XX:+UseG1GC
-XX:MaxGCPauseMillis=200          # 目标停顿时间（ms）
-XX:G1HeapRegionSize=4m           # Region 大小（1~32MB，须为 2 的幂）
-XX:ParallelGCThreads=8           # STW 阶段并行线程数
-XX:ConcGCThreads=2               # 并发标记线程数
-XX:InitiatingHeapOccupancyPercent=45  # 触发并发标记的堆占用阈值
-XX:G1MixedGCCountTarget=8        # Mixed GC 分几次完成
-XX:G1ReservePercent=10           # 预留空间百分比
```

### ZGC（推荐用于低延迟场景）

JDK 21+ 默认为 Generational ZGC（`-XX:+UseZGC`），停顿时间亚毫秒级（< 1ms），与堆大小无关：

```bash
-XX:+UseZGC
-XX:+ZGenerational                # JDK 21–22 需显式启用分代；JDK 23+ 默认分代
-Xmx16g
-XX:SoftMaxHeapSize=12g           # 软上限，GC 尽量保持在此范围
```

### Shenandoah GC

Red Hat 贡献的低延迟 GC，与 ZGC 类似目标：

```bash
-XX:+UseShenandoahGC
```

### 空间分配担保（JDK 8 及以前的 Parallel/CMS）

Minor GC 前检查老年代可用空间：
- 若 ≥ 新生代所有对象大小 → 安全进行 Minor GC
- 若 < 历次晋升平均值 → 触发 Full GC

> JDK 9+ 使用 G1 时，此机制由 G1 自身的 Region 管理替代。

---

## 五、GC 日志

### JDK 9+ 统一日志框架（Unified Logging）

JDK 9 起废弃了旧的 GC 日志参数（`-XX:+PrintGCDetails` 等），改用 `-Xlog`：

```bash
# JDK 9+ (Unified Logging)
-Xlog:gc*:file=logs/gc-%t.log:time,uptime,level,tags:filecount=5,filesize=20m
```

等价于旧参数（JDK 8，仅作参考）：

```bash
# JDK 8 (legacy, removed in JDK 17+)
-verbose:gc
-Xloggc:logs/gc.log
-XX:+PrintGCDetails
-XX:+PrintGCDateStamps
-XX:+UseGCLogFileRotation
-XX:NumberOfGCLogFiles=5
-XX:GCLogFileSize=20M
```

### G1 日志示例（JDK 25）

```
[2025-08-01T10:30:15.123+0800][info][gc] GC(42) Pause Young (Normal) (G1 Evacuation Pause) 512M->128M(2048M) 8.234ms
[2025-08-01T10:30:45.456+0800][info][gc] GC(43) Pause Young (Concurrent Start) (G1 Humongous Allocation) 640M->256M(2048M) 12.567ms
[2025-08-01T10:30:45.789+0800][info][gc] GC(43) Concurrent Mark Cycle
```

---

## 六、NMT（Native Memory Tracking）

NMT 用于追踪 JVM 本身的原生内存使用情况：

```bash
# 启动参数（会产生 5%-10% 性能开销）
-XX:NativeMemoryTracking=detail
-XX:+UnlockDiagnosticVMOptions
-XX:+PrintNMTStatistics
```

### 常用命令

```bash
# 查看内存详情
jcmd <pid> VM.native_memory detail scale=MB

# 设置基线
jcmd <pid> VM.native_memory baseline

# 对比基线查看增量
jcmd <pid> VM.native_memory summary.diff scale=MB
```

### NMT 内存分类

| 分类 | 含义 |
|------|------|
| Java Heap | 堆内存 |
| Class | 元空间（类元数据） |
| Thread | 线程栈 |
| Code | JIT 编译代码缓存 |
| GC | GC 数据结构 |
| Internal | 命令行解析、JVMTI 等 |
| Symbol | 字符串表和常量池 |

---

## 七、Java 线程诊断

### 问题排查流程

```mermaid
graph TD
    A["发现 CPU 过高或服务无响应"] --> B["jps -l 定位进程 PID"]
    B --> C["top -Hp PID 查找高 CPU 线程"]
    C --> D["printf '%x' TID 转为十六进制"]
    D --> E["jstack PID > thread.log"]
    E --> F["在 dump 中查找 nid=0xTID"]
    F --> G["分析线程状态：BLOCKED / RUNNABLE / WAITING"]
```

### 常用命令

```bash
# 查看 Java 进程
jps -l

# 导出线程栈（-l 打印锁信息，-F 强制）
jstack -l <pid> > /tmp/jstack.log

# 查看线程数
jstack <pid> | grep -c 'tid'

# 内存对象统计
jmap -histo <pid> | head -30
jmap -histo:live <pid>    # 仅存活对象（会触发 GC）

# 堆概要
jmap -heap <pid>

# 导出堆 dump
jmap -dump:format=b,file=/tmp/heap.hprof <pid>
# 或 JDK 25 推荐
jcmd <pid> GC.heap_dump /tmp/heap.hprof
```

### 关注的线程状态

| 状态 | 含义 | 排查重点 |
|------|------|----------|
| `BLOCKED` | 等待获取 monitor 锁 | 死锁、锁竞争 |
| `WAITING` / `TIMED_WAITING` | 等待通知或超时 | 线程池饱和、等待 I/O |
| `RUNNABLE` + 高 CPU | 正在执行 | 死循环、密集计算 |

---

## 八、VisualVM / JMX 远程监控

### VisualVM 获取

JDK 9+ 不再捆绑 VisualVM，需独立下载：[https://visualvm.github.io/](https://visualvm.github.io/)

```bash
# 启动（指定堆大小）
visualvm -J-Xms512m -J-Xmx1024m
```

### JMX 远程监控配置

在被监控的 Java 应用启动参数中添加：

```bash
-Djava.rmi.server.hostname=10.0.0.24
-Dcom.sun.management.jmxremote=true
-Dcom.sun.management.jmxremote.port=8888
-Dcom.sun.management.jmxremote.ssl=false
-Dcom.sun.management.jmxremote.authenticate=false
```

> **安全提示**：生产环境务必启用 `authenticate=true` 和 `ssl=true`，或通过 SSH 隧道访问。

### 加载 heap dump

在 VisualVM 中：File → Load → 文件格式选择 Heap Dump (*.hprof)

---

## 九、JDK 25 GC 调优实战参数示例

### Web 应用（关注响应延迟）

```bash
java -Xms2g -Xmx2g \
  -XX:+UseG1GC \
  -XX:MaxGCPauseMillis=100 \
  -XX:ParallelGCThreads=8 \
  -XX:ConcGCThreads=2 \
  -XX:MetaspaceSize=256m \
  -XX:MaxMetaspaceSize=256m \
  -Xlog:gc*:file=logs/gc-%t.log:time,uptime,level,tags:filecount=5,filesize=20m \
  -jar app.jar
```

### 大堆低延迟服务（ZGC）

```bash
java -Xms8g -Xmx8g \
  -XX:+UseZGC \
  -XX:SoftMaxHeapSize=6g \
  -XX:MetaspaceSize=256m \
  -XX:MaxMetaspaceSize=256m \
  -Xlog:gc*:file=logs/gc-%t.log:time,uptime,level,tags:filecount=5,filesize=20m \
  -jar app.jar
```

---

## 附录：CMS 历史参考（JDK 14 已移除）

CMS（Concurrent Mark Sweep）在 JDK 9 被标记为 deprecated，JDK 14 正式移除。如果维护 JDK 8 旧系统，CMS 核心阶段为：

1. **Initial Mark (STW)**：标记 GC Roots 直接关联对象
2. **Concurrent Mark**：遍历对象图（与用户线程并发）
3. **Remark (STW)**：修正并发标记期间变动（增量更新算法）
4. **Concurrent Sweep**：清除未标记对象

主要缺陷：碎片化、浮动垃圾、concurrent mode failure 退化为 Serial Old。

> **迁移建议**：JDK 8 CMS 用户升级到 JDK 17+/25 时，直接使用 G1 或 ZGC 替代。
