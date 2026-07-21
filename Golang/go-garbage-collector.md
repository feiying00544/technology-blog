# Go Garbage Collector

Go 垃圾回收器（GC）的工作原理、成本模型与调优参数（GOGC / GOMEMLIMIT）梳理。本文为基于官方资料的原创中文技术总结，非原文翻译。

> 官方 GC 指南：<https://go.dev/doc/gc-guide>
> 运行时环境变量：<https://pkg.go.dev/runtime#hdr-Environment_Variables>

---

## 概述

Go 由语言运行时（runtime）自动管理内存的分配与回收，开发者通常无需关心值存放在哪里。自动回收不再使用的内存这一过程即**垃圾回收（GC）**。Go 标准工具链（gc 编译器）随每个程序附带一个运行时库，其中就包含垃圾回收器。

> 注意：Go 语言规范只保证"值的底层存储由语言管理"，并不强制规定 GC 的具体实现。本文描述的是**标准工具链**的 GC 行为，且 GC 是持续演进的（下述参数以 Go 1.19 引入 `GOMEMLIMIT` 之后、直到 Go 1.26 的稳定行为为准）。

---

## 值存放在哪里：栈分配 vs 逃逸到堆

不是所有 Go 值都需要 GC 管理。理解 GC 前，先看哪些内存**不归 GC 管**：

- **栈分配（stack allocation）**：编译器能确定生命周期的值（如局部的非指针变量）分配在 goroutine 栈上，随函数作用域结束自动释放，无需 GC 介入，效率最高。
- **逃逸到堆（escape to heap）**：编译器无法确定生命周期的值会"逃逸"到堆上，由 GC 负责回收。

一个值是否逃逸，取决于它的使用上下文与编译器的**逃逸分析（escape analysis）**算法。常见逃逸原因：大小在运行时才确定（如变量长度的 slice 底层数组）、被写入另一个已逃逸的值中（逃逸具有传递性）等。

```bash
# 查看逃逸分析结果（-m 打印优化决策）
go build -gcflags="-m" ./...
```

```mermaid
flowchart TD
  V["创建一个 Go 值"] --> E{"编译器逃逸分析<br/>能否确定生命周期?"}
  E -->|"能"| S["栈分配<br/>作用域结束即回收<br/>不经过 GC"]
  E -->|"不能（逃逸）"| H["堆分配<br/>由 GC 追踪回收"]
```

> 减少堆分配（让值尽量留在栈上）是 Go 性能优化的重要手段，但逃逸分析算法在不同版本间会变化，不应硬编码"何时逃逸"的假设，应以实际 `-gcflags=-m` 输出为准。

---

## 追踪式 mark-sweep GC

Go 的 GC 属于**追踪式垃圾回收（tracing GC）**：通过指针可达性来判定哪些对象仍在使用（live）。几个核心概念：

- **对象（object）**：一块动态分配的内存，包含一个或多个 Go 值。
- **指针（pointer）**：引用对象中某个值的内存地址。除 `*T` 外，string、slice、channel、map、interface 内部也都含有 GC 必须追踪的指针。
- **根（roots）**：程序确定正在使用的起始指针，如局部变量、全局变量。
- **对象图（object graph）**：对象与其相互指针构成的图。

GC 从 roots 出发遍历对象图（称为**扫描 scanning**），把可达对象**标记（mark）**为存活；标记完成后，遍历整个堆，把未被标记的内存回收供后续分配，这一步称为**清扫（sweep）**。

> Go 采用**非移动式（non-moving）GC**：回收时不搬移存活对象，因此不需要在移动后回填转发指针来更新应用的所有引用。这简化了与 cgo、unsafe 指针的交互。

---

## GC 周期（GC cycle）

因为是 mark-sweep，GC 大致分**标记阶段**与**清扫阶段**。关键点在于：只有当所有内存都被追踪完（标记完成），才能安全回收——否则可能存在尚未扫描到的指针仍在保活某对象。因此清扫必须与标记严格分离。当没有 GC 工作时，GC 处于关闭状态。GC 在**关闭（off）→ 标记（marking）→ 清扫（sweeping）**三个状态间循环，即 GC 周期。

```mermaid
flowchart LR
  Off["off<br/>无 GC 工作"] -->|"堆增长触发阈值"| Mark["marking<br/>从 roots 扫描对象图<br/>标记存活对象"]
  Mark -->|"标记完成"| Sweep["sweeping<br/>回收未标记内存"]
  Sweep -->|"清扫完成"| Off
```

> Go 的标记与清扫大部分**与应用并发执行**，通过写屏障（write barrier）保证并发标记的正确性，每个 GC 周期只有极短的 STW（stop-the-world）停顿。GC 工作默认会占用约 25% 的 `GOMAXPROCS` CPU 资源用于标记辅助（mark assist）。

---

## GC 成本模型

可用四条简化公理理解 GC 成本：

1. GC 只消耗两种资源：**CPU 时间**与**物理内存**。
2. GC 的内存成本 = 存活堆内存 + 标记前新分配的堆内存 + 少量元数据。
3. GC 的 CPU 成本 = 每周期固定成本 + 与存活堆大小成正比的边际成本。
4. 在稳态（steady-state）下，应用分配新内存的速率恒定。

核心权衡：**GC 跑得越频繁，峰值内存越低但 CPU 开销越高；跑得越少，CPU 开销越低但峰值内存越高。** 调优就是在这条曲线上选点。

---

## 调优参数

### GOGC

`GOGC` 决定 GC 的触发时机，从而在 **GC CPU 开销**与**内存占用**之间权衡。目标堆大小的计算（自 Go 1.18 起把 root set 也计入）：

```text
目标堆大小 = 存活堆 + (存活堆 + GC roots) * GOGC / 100
```

- 默认 `GOGC=100`：每轮 GC 后，允许新分配的堆约等于存活堆大小时触发下一轮。
- `GOGC=200`：允许分配更多（约 2 倍），GC 更少、内存更高、CPU 更低。
- `GOGC=50`：更早触发，内存更低、CPU 更高。
- `GOGC=off`（或 `debug.SetGCPercent(-1)`）：**关闭 GC**。

```bash
GOGC=200 ./your-app          # 环境变量方式
```

```go
import "runtime/debug"
debug.SetGCPercent(200)      // 代码方式
```

> Go GC 有 **4 MiB 的最小堆**：若按 GOGC 算出的目标小于 4 MiB，则以 4 MiB 为准。

### GOMEMLIMIT（软内存上限）

**Go 1.19** 引入 `GOMEMLIMIT`，为运行时设定一个**软内存上限**。当内存接近该上限时，GC 会更激进地回收，以尽量把总内存维持在限制之下。这解决了仅靠 GOGC 无法应对"内存有硬上限"场景（如容器 `memory limit`）的问题。

```bash
GOMEMLIMIT=512MiB ./your-app      # 支持 B/KiB/MiB/GiB 等单位
```

```go
import "runtime/debug"
debug.SetMemoryLimit(512 << 20)   // 512 MiB，单位为字节
```

典型用法组合：

| 配置 | 效果 | 适用场景 |
|------|------|----------|
| 仅 `GOGC=100`（默认） | 按堆增长比例触发 | 通用 |
| `GOGC=off` + `GOMEMLIMIT=<上限>` | 尽量少 GC，仅在逼近上限时回收 | 内存额度固定、追求吞吐 |
| `GOGC=100` + `GOMEMLIMIT=<上限>` | 常规触发，同时防止 OOM | 容器化部署（推荐） |

> **警告**：`GOMEMLIMIT` 是**软**限制，不保证绝不超过；若存活堆本身就逼近上限，GC 会频繁触发导致 CPU 飙升甚至"GC 抖动（thrashing）"。应将其设为略低于容器硬限制的值（预留栈、运行时等非堆内存），而不要设得过紧。

---

## 观测 GC 行为

```bash
# 打印每次 GC 的耗时、堆大小等信息
GODEBUG=gctrace=1 ./your-app

# 运行时指标：runtime.ReadMemStats / runtime/metrics 包
```

关键指标：`NextGC`（下次 GC 的目标堆）、`HeapAlloc`（当前堆分配）、GC 停顿时间、GC CPU 占比。生产中可结合 `pprof`（`runtime/pprof`、`net/http/pprof`）做堆剖析定位分配热点。

---

> 知识截止 2026-07-21。本文为基于 go.dev 官方 GC 指南的原创技术总结；GC 为持续演进实现，具体数值与行为以对应 Go 版本官方文档为准。
