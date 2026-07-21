# Go Modules and Tooling

Go Modules 依赖管理、`go work` 多模块工作区、第三方包与工具安装，以及 Protocol Buffers 代码生成的实践梳理，以 Go 1.26 为准。

> 官方 Modules 参考：<https://go.dev/ref/mod>
> 官方工作区教程：<https://go.dev/doc/tutorial/workspaces>

---

## Go Modules 概述

Go 从 **1.11** 引入 Modules，从 **1.16** 起默认启用（`GO111MODULE=on`），GOPATH 模式已不再是默认。一个 module 是一组共同发布、版本化的包，根目录由 `go.mod` 文件标识。

> **过时提醒**：早期把第三方包 `git clone` 到 `$GOPATH/src/golang.org/...` 的做法属于 GOPATH 时代，现代 Go 一律用 Modules 管理依赖，无需手动摆放源码目录。

### GO111MODULE 与环境变量

`GO111MODULE` 控制是否启用 module 模式，可取 `on` / `off` / `auto`（现代版本默认等效于 `on`）：

```bash
go env -w GO111MODULE=on     # 强制启用 module 模式（推荐）
go env -w GO111MODULE=auto   # 由当前目录是否含 go.mod 决定
```

> module 模式启用后，GOPATH 不再参与 import 解析，但仍用于缓存下载的依赖，缓存位置为 `$GOPATH/pkg/mod`。

配置代理与私有仓库，加速拉取并跳过私有模块的校验/代理：

```bash
# 模块代理（direct 表示代理不可用时回源直连）
go env -w GOPROXY=https://goproxy.io,direct

# 私有仓库/组：跳过代理与校验和数据库（GONOSUMCHECK/GONOSUMDB 已废弃）
go env -w GOPRIVATE=git.example.com,github.com/your-org/private
```

---

## 初始化与 go.mod

在项目目录初始化 module：

```bash
go mod init github.com/your-org/your-project
```

一份现代 `go.mod` 示例：

```go
module github.com/your-org/your-project

go 1.26

require (
	github.com/gin-gonic/gin v1.10.0
	google.golang.org/protobuf v1.36.5
)

require (
	github.com/bytedance/sonic v1.12.0 // indirect
	golang.org/x/sys v0.28.0 // indirect
)
```

> `// indirect` 标记的是**间接依赖**（当前 module 未直接 import，但被依赖树引入）。直接依赖不应带该标记——由 `go mod tidy` 自动维护，无需手工判断。编译时 Go 会按 `go.mod` 中锁定的版本自动拉取依赖。

---

## 常用 module 命令

```bash
go mod download     # 预先下载 go.mod 中的依赖到本地缓存
go mod tidy         # 补齐缺失依赖、移除未使用依赖，同步 go.mod 与 go.sum
go mod graph        # 打印依赖关系图
go mod verify       # 校验已下载依赖未被篡改
go list -m all      # 列出当前 module 的所有依赖
go list -u -m all   # 列出所有依赖可升级的版本
```

### 用 go get 管理依赖版本

> **重要变化**：从 **Go 1.16** 起推荐用 `go install` 安装可执行工具；从 **Go 1.18** 起 `go get` **不再安装二进制**，仅用于增删/升降依赖版本。旧笔记里的 `go get -u <tool>`、`go get -a` 等安装工具的用法已废弃。

```bash
go get github.com/gin-gonic/gin           # 添加/更新某依赖
go get -u ./...                           # 升级当前 module 全部依赖到最新次要/修订版本
go get -u=patch ./...                     # 仅升级到最新修订版本（patch）
go get github.com/gin-gonic/gin@v1.10.0   # 升/降到指定版本
go get github.com/gin-gonic/gin@none      # 移除该依赖
```

> 版本号遵循语义化版本 `vX.Y.Z`：X 主版本、Y 次要版本、Z 修订版本。

---

## 安装可执行工具

安装 Go 编写的命令行工具（如代码生成器、linter）统一用 `go install pkg@version`，二进制会被放到 `$(go env GOBIN)`（默认 `$GOPATH/bin`，需加入 `PATH`）：

```bash
# 安装最新版
go install github.com/golangci/golangci-lint/cmd/golangci-lint@latest

# 安装指定版本
go install golang.org/x/tools/cmd/goimports@v0.28.0
```

---

## go work 多模块工作区

`go work`（**Go 1.18+** 引入）用于在一个工作区里同时开发**多个本地 module**，常见于 monorepo、微服务或"改依赖库的同时改主项目"的场景。工作区根目录的 `go.work` 文件中的 `use` / `replace` 指令会覆盖各 module 自身的 `go.mod`。

| 命令 | 作用 |
|------|------|
| `go work init [dirs...]` | 创建 `go.work`（无参数则建空工作区） |
| `go work use <dir>` | 把某个本地 module 目录加入工作区 |
| `go work use -r <dir>` | 递归加入目录下的所有 module |
| `go work use -drop <dir>` | 从工作区移除某 module |
| `go work sync` | 将工作区的依赖版本同步回各 `go.mod` |

### 示例

目录结构：

```text
/workspace
├── go.work
├── module1/
│   ├── go.mod        # module github.com/your-org/module1
│   └── main.go
└── module2/
    ├── go.mod        # module github.com/your-org/module2
    └── main.go
```

创建工作区并加入两个 module：

```bash
cd /workspace
go work init
go work use ./module1 ./module2
```

生成的 `go.work`：

```go
go 1.26

use (
	./module1
	./module2
)
```

之后即可像单模块一样在工作区内构建/运行，且 module1 对 module2 的引用会直接使用本地代码，无需发布：

```bash
go run ./module1
go build ./module2
```

### go mod 与 go work 的分工

```mermaid
flowchart TD
  W["go.work（工作区）"] --> M1["module1/go.mod<br/>单模块依赖"]
  W --> M2["module2/go.mod<br/>单模块依赖"]
  M1 --> D1["外部依赖<br/>(pkg/mod 缓存)"]
  M2 --> D1
  W -. "use/replace 覆盖各 go.mod<br/>指向本地模块" .-> M1
  W -. .-> M2
```

> `go mod` 管理**单个模块**的依赖；`go work` 在其之上编排**多个本地模块**。`go.work` 一般**不提交**到版本库（属于个人开发环境配置），团队共享的依赖锁定仍以各模块的 `go.mod` / `go.sum` 为准。

---

## Protocol Buffers 代码生成

用 `protoc` + `protoc-gen-go` 从 `.proto` 生成 Go 代码。

### 安装 protoc 编译器

从 <https://github.com/protocolbuffers/protobuf/releases> 下载对应平台的 `protoc-<version>-<os>.zip`，解压到无中文的目录，并把其 `bin` 加入 `PATH`（Windows 示例：`C:\tools\protoc\bin`）。

### 安装 Go 插件

> **重要变化**：旧插件 `github.com/golang/protobuf/protoc-gen-go` 已废弃，改用 `google.golang.org/protobuf` 下的新插件。gRPC 服务代码另需 `protoc-gen-go-grpc`。

```bash
go install google.golang.org/protobuf/cmd/protoc-gen-go@latest
go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@latest   # 需要 gRPC 时
```

### 生成代码

```bash
# 仅消息类型
protoc --go_out=. --go_opt=paths=source_relative example.proto

# 消息 + gRPC 服务
protoc --go_out=. --go_opt=paths=source_relative \
       --go-grpc_out=. --go-grpc_opt=paths=source_relative \
       example.proto
```

> `paths=source_relative` 让生成文件与 `.proto` 同目录，避免旧版按 `go_package` 全路径生成到深层目录。`.proto` 文件中应通过 `option go_package = "github.com/your-org/your-project/pb;pb";` 指定生成包路径。

---

## 附：Linux 安装 Go 与 CentOS EOL 说明

Go 官方在 Linux 上的安装方式是**下载官方 tarball 解压到 `/usr/local/go`**，与具体发行版无关：

```bash
wget https://go.dev/dl/go1.26.0.linux-amd64.tar.gz
sudo rm -rf /usr/local/go && sudo tar -C /usr/local -xzf go1.26.0.linux-amd64.tar.gz
export PATH=$PATH:/usr/local/go/bin    # 写入 ~/.bashrc 持久化
go version
```

> **关于 CentOS EOL**：Go 的安装不依赖发行版包管理器，因此**不受 CentOS EOL 影响**。若运行环境仍是 RHEL 系，建议迁移到仍在维护的 **Rocky Linux / AlmaLinux** 或 **RHEL 9+ / CentOS Stream 9+**，Go 的安装步骤完全一致。

---

## 参考资料

- Go 官网：<https://go.dev>
- Go Tour（互动式入门教学）：<https://go.dev/tour>
- Getting Started（安装与入门）：<https://go.dev/doc/tutorial/getting-started>
- Effective Go（官方惯用法指南）：<https://go.dev/doc/effective_go>
- How to Write Go Code：<https://go.dev/doc/code>
- Go Modules 参考：<https://go.dev/ref/mod>
- 编辑器与 IDE 支持：<https://go.dev/doc/editors>
- Uber Go Style Guide（社区代码规范）：<https://github.com/uber-go/guide>
- 标准库文档：<https://pkg.go.dev/std>

---

> 知识截止 2026-07-21。命令与默认行为以 Go 1.26 官方文档为准；`go get` 安装二进制、`github.com/golang/protobuf` 插件、GOPATH 摆包等旧做法在新版本中已废弃。
