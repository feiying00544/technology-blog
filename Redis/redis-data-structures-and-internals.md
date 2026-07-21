# Redis Data Structures and Internals

Redis 常用数据类型的底层编码（listpack / quicklist / skiplist / intset / hashtable）与单/多线程模型演进梳理，以 Redis 8（Redis Open Source）为准。

> 官方数据类型文档：<https://redis.io/docs/latest/develop/data-types/>
> 编码相关配置见 `redis.conf`（`*-max-listpack-*` 系列）。

---

## 底层编码总览

Redis 的每种数据类型（对外的"数据结构"）在内部会根据数据规模自动选择不同的**底层编码（encoding）**，用 `OBJECT ENCODING <key>` 可查看。核心目标是：数据量小时用**紧凑连续内存**（省内存、对 CPU 缓存友好），数据量大时切换为**便于随机访问的结构**（省时间）。

| 数据类型 | 小数据编码 | 大数据编码 | 切换阈值配置 |
|----------|------------|------------|--------------|
| String | `int` / `embstr` | `raw` | embstr 上限 44 字节 |
| List | `listpack` | `quicklist` | `list-max-listpack-size` |
| Hash | `listpack` | `hashtable` | `hash-max-listpack-entries` / `hash-max-listpack-value` |
| Set | `intset` / `listpack` | `hashtable` | `set-max-intset-entries` / `set-max-listpack-entries` / `set-max-listpack-value` |
| ZSet | `listpack` | `skiplist` + `dict` | `zset-max-listpack-entries` / `zset-max-listpack-value` |

> **重要更新（Redis 7.0）**：历史上小对象使用 `ziplist` 编码，Redis 7.0 起 `ziplist` 已被 **`listpack`** 全面取代，配置项也由 `*-max-ziplist-*` 更名为 `*-max-listpack-*`（旧名保留为兼容别名）。因此在 Redis 7/8 上，`OBJECT ENCODING` 看到的是 `listpack` 而非 `ziplist`。

### listpack 为什么取代 ziplist

`ziplist` 为了支持"从尾部反向遍历"，每个 entry 都记录了前一个 entry 的长度（`prevlen`）。当某个 entry 长度跨越 254 字节边界时，其后继 entry 的 `prevlen` 字段会从 1 字节膨胀为 5 字节，可能引发**连锁更新（cascade update）**，最坏情况是 O(N²) 的内存移动。`listpack` 取消了 `prevlen` 设计，每个 entry 自身记录长度信息，从根本上消除了连锁更新问题，结构更简单、更安全。

---

## String

- 底层是 Redis 自实现的 **SDS（Simple Dynamic String）**，二进制安全，可存文本、序列化对象、数字。
- 三种编码：
  - `int`：值为长整型时直接以整数存储。
  - `embstr`：短字符串（≤ 44 字节），SDS 与 redisObject 分配在一块连续内存，只需一次内存分配。
  - `raw`：长字符串，redisObject 与 SDS 分开分配。
- `embstr` 为只读优化，一旦被修改（如 `APPEND`）会转为 `raw`。

---

## List

List 是**按插入时序排序**的双端列表，支持两端 O(1) 的 push/pop。

- **小 List**：直接用 `listpack`（单块紧凑内存）。
- **大 List**：用 **`quicklist`** —— 一个双向链表，每个链表节点内部是一个 `listpack`。这样既保留了链表两端操作的高效，又通过 listpack 减少了指针开销与内存碎片。

> 历史上 quicklist 的节点使用 ziplist，Redis 7.0 起改为 listpack 节点。

```mermaid
flowchart LR
  subgraph QL["quicklist（双向链表）"]
    direction LR
    N1["node<br/>listpack: e1,e2,e3"]
    N2["node<br/>listpack: e4,e5,e6"]
    N3["node<br/>listpack: e7,e8"]
  end
  N1 <--> N2 <--> N3
```

相关配置：

```conf
# 单个 quicklist 节点大小。负数表示按大小限制：
#  -1: 4KB   -2: 8KB(默认)   -3: 16KB   -4: 32KB   -5: 64KB
# 正数表示按元素个数限制。
list-max-listpack-size -2

# 对链表中间节点做 LZF 压缩，两端各保留 depth 个节点不压缩（0 表示不压缩）
list-compress-depth 0
```

---

## Hash

Hash 是字段-值（field-value）映射，底层实现即 Redis 数据库存 K-V 用的字典（`dict`）。

- **小 Hash**：`listpack`，field 与 value 交替顺序存放。
- **大 Hash**：`hashtable`。

同时满足以下条件时用 listpack，任一超限即转为 hashtable：

```conf
hash-max-listpack-entries 512   # field 数量上限
hash-max-listpack-value   64    # 单个 field 或 value 的字节上限
```

---

## Set

Set 是**无序、自动去重**的集合。Redis 8 中有三种编码：

- `intset`：所有元素都能用整型表示时，使用紧凑的整数数组（有序，便于二分查找）。
- `listpack`：元素含非整型但集合较小时使用（**Redis 7.2 新增**，此前小 Set 若含非整型直接用 hashtable）。
- `hashtable`：元素多或单元素过大时使用，value 为 `NULL` 的字典。

切换阈值：

```conf
set-max-intset-entries  512   # intset 元素个数上限，超过转 listpack/hashtable
set-max-listpack-entries 128  # listpack 元素个数上限
set-max-listpack-value   64   # listpack 单元素字节上限
```

判定逻辑：全为整数且个数 ≤ `set-max-intset-entries` → `intset`；否则若个数 ≤ `set-max-listpack-entries` 且元素长度 ≤ `set-max-listpack-value` → `listpack`；再否则 → `hashtable`。

---

## ZSet（Sorted Set）

ZSet 是**有序、自动去重**的集合，每个成员关联一个 `score` 用于排序。

- **小 ZSet**：`listpack`，member 与 score 交替存放。
- **大 ZSet**：`skiplist`（跳表）+ `dict`（字典）组合：
  - 跳表按 score 有序，支持 O(log N) 的范围查询（`ZRANGE`、`ZRANGEBYSCORE`）。
  - 字典维护 member → score 映射，支持 O(1) 的单点查询（`ZSCORE`）。

```conf
zset-max-listpack-entries 128
zset-max-listpack-value   64
```

### Skiplist 原理

跳表是一种通过"多层索引"加速有序链表查询的概率型数据结构，平均查询/插入/删除均为 O(log N)，且实现比平衡树简单，无需复杂的旋转平衡。

节点层高由随机函数决定，高层出现概率呈幂律递减。Redis 的实现中 `ZSKIPLIST_P = 0.25`、`ZSKIPLIST_MAXLEVEL = 32`：

```c
/* 返回新建跳表节点的随机层高，取值范围 [1, ZSKIPLIST_MAXLEVEL]。
 * 层高越高出现概率越低（幂律分布）。
 *   ZSKIPLIST_P = 0.25
 *   层高为 1 的概率:            (1 - P)
 *   层高为 2 的概率:          P * (1 - P)
 *   层高为 n 的概率:     P^(n-1) * (1 - P)
 *   平均层高 E = 1 / (1 - P) ≈ 1.33
 */
int zslRandomLevel(void) {
    int level = 1;
    while ((random() & 0xFFFF) < (ZSKIPLIST_P * 0xFFFF))
        level += 1;
    return (level < ZSKIPLIST_MAXLEVEL) ? level : ZSKIPLIST_MAXLEVEL;
}
```

```mermaid
flowchart LR
  subgraph L3["Level 3"]
    A3["head"] --> D3["27"]
  end
  subgraph L2["Level 2"]
    A2["head"] --> C2["11"] --> D2["27"]
  end
  subgraph L1["Level 1"]
    A1["head"] --> B1["3"] --> C1["11"] --> E1["19"] --> D1["27"]
  end
```

> 查询时从最高层开始向右"跳"，遇到比目标大的节点就下沉一层，逐层逼近目标，从而跳过大量无关节点。

---

## Bitmap

Bitmap 不是独立数据类型，而是构建在 String 之上的**位操作视图**：

- 底层就是一个 String（字节数组），每个 bit 只能是 0 或 1。
- 通过 `SETBIT` / `GETBIT` / `BITCOUNT` / `BITOP` / `BITPOS` 等命令按位操作。
- String 最大 512MB，即最多可表示 2³² 个 bit（约 42.9 亿位）。
- 典型场景：签到、用户在线状态、布尔型特征标记，用极小内存表示海量布尔值。

> 相关的还有 `BITFIELD`（在一个 String 里编码多个定长计数器）与 `HyperLogLog`（基数估算）。

---

## 线程模型演进

Redis 的"单线程"通常指**命令执行是单线程**的——所有读写命令由单一主线程串行执行，因此天然无需为数据操作加锁，也不会有竞态。但"单线程"不代表整个进程只有一个线程，其演进如下：

| 版本 | 变化 |
|------|------|
| Redis 4.0 | 引入后台线程处理耗时操作：惰性删除大 key（`UNLINK`、`FLUSHALL ASYNC`）、异步释放内存、关闭文件等，避免主线程被大 key 删除阻塞。 |
| Redis 6.0 | 引入 **I/O 多线程**（`io-threads`）：网络数据的读取/解析与回写可由多个 I/O 线程并行完成，但**命令的实际执行仍在主线程**串行进行。 |
| Redis 7.x / 8.0 | 延续上述模型；Redis 8 带来 30+ 项性能改进（部分命令更快、吞吐更高），核心的"命令执行单线程"设计未变。 |

### Redis 6+ I/O 多线程处理流程

```mermaid
flowchart TD
  A["主线程 accept 新连接<br/>socket 放入全局待读队列"] --> B["主线程按 Round-Robin<br/>把连接分配给各 I/O 线程"]
  B --> C["I/O 线程并行读取 socket<br/>并解析请求数据"]
  C --> D["主线程阻塞等待<br/>所有 I/O 线程读取完成"]
  D --> E["主线程单线程串行<br/>执行命令（真正的读写）"]
  E --> F["I/O 线程并行把响应<br/>回写到各 socket"]
  F --> G["主线程等待回写完成<br/>解绑并清空队列"]
```

启用方式（默认 `io-threads 1` 即仅用主线程）：

```conf
# I/O 线程数量，一般设为 CPU 核心数附近，建议 2~4；不宜超过 8
io-threads 4
```

> 为什么命令执行不做多线程？因为 Redis 的瓶颈通常在网络 I/O 和内存带宽而非 CPU；保持命令单线程执行避免了加锁开销与并发 bug，同时用 I/O 多线程分担网络处理，是收益与复杂度的平衡。

---

## 附：常用 encoding 排查命令

```bash
OBJECT ENCODING mykey     # 查看某 key 当前底层编码
OBJECT REFCOUNT mykey     # 引用计数（共享对象排查）
DEBUG OBJECT mykey        # 更详细的内部信息（quicklist 节点数等）
MEMORY USAGE mykey        # 估算某 key 占用内存字节数
```

---

> 知识截止 2026-07-21。版本相关内容以 Redis 8（Redis Open Source）官方文档与 `redis.conf` 为准；`ziplist`、`min-slaves-*` 等旧术语在新版本中已被 `listpack`、`min-replicas-*` 取代。
