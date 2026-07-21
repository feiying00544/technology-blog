# MongoDB Shell Operations

使用 `mongosh` 连接 MongoDB，进行用户与角色（RBAC）管理、密码维护，以及数据库/集合的常用操作命令，以 MongoDB 8.0 为准。

> mongosh 官方文档：<https://www.mongodb.com/docs/mongodb-shell/>
> 内置角色参考：<https://www.mongodb.com/docs/manual/reference/built-in-roles/>

---

## 连接数据库

> **重要更新**：旧版命令行客户端 `mongo` 已在 MongoDB 5.0 废弃、6.0 移除。现统一使用 **`mongosh`（MongoDB Shell）**，命令语法基本兼容且基于 Node.js，支持现代 JavaScript。

```bash
# 连接指定主机与端口
mongosh --host 127.0.0.1 --port 27017

# 带认证连接（连接字符串形式）
mongosh "mongodb://username:password@127.0.0.1:27017/dbName"

# 或用参数形式指定认证库
mongosh --host 127.0.0.1 --port 27017 -u username -p --authenticationDatabase admin
```

退出 Shell：`exit` 或 `quit()`。

> 建议密码不写在命令行中（会残留在 shell 历史），用 `-p` 不带值可交互式输入。

---

## 用户与角色管理（RBAC）

MongoDB 采用基于角色的访问控制（RBAC）。用户创建在特定数据库下，角色可绑定到具体库或 `admin` 库（对"全库类"角色而言必须建在 `admin`）。

### 创建用户

```javascript
db.createUser({
  user: "userName",
  pwd: passwordPrompt(),        // 交互式输入密码，避免明文出现在日志
  customData: { employeeId: 12345 },  // 可选：账户描述信息
  roles: [
    { role: "readWrite", db: "appDb" },
    { role: "clusterAdmin", db: "admin" }
  ]
}, { w: "majority", wtimeout: 5000 })
```

> `pwd` 建议用 `passwordPrompt()` 交互输入；`customData` 用于存放自定义账户信息；写关注 `{ w: "majority" }` 确保用户信息写入多数派节点。

### 常用内置角色

| 类别 | 角色 | 作用 |
|------|------|------|
| 数据库级 | `read` | 读取指定数据库 |
| 数据库级 | `readWrite` | 读写指定数据库 |
| 数据库管理 | `dbAdmin` | 索引管理、统计、`system.profile` 访问等管理操作 |
| 数据库管理 | `userAdmin` | 在指定库创建/管理用户与角色 |
| 集群管理 | `clusterAdmin` | 分片与复制集相关的最高管理权限（仅 `admin` 库） |
| 全库级 | `readAnyDatabase` | 所有数据库的读权限（仅 `admin` 库） |
| 全库级 | `readWriteAnyDatabase` | 所有数据库的读写权限（仅 `admin` 库） |
| 全库级 | `userAdminAnyDatabase` | 所有数据库的用户管理权限（仅 `admin` 库） |
| 全库级 | `dbAdminAnyDatabase` | 所有数据库的 dbAdmin 权限（仅 `admin` 库） |
| 备份恢复 | `backup` / `restore` | 备份 / 恢复专用角色，roles 中 `db` 需指定为 `admin` |
| 超级用户 | `root` | 超级权限，仅 `admin` 库可用 |

> **实践建议**：在已有 `root` 账号的前提下，可先在 `admin` 库完成认证，再为其他数据库创建/授权账号，无需在每个目标库单独执行 `db.auth()`。遵循**最小权限原则**，避免滥用 `root` / `*AnyDatabase` 角色。

### 删除用户

```javascript
db.dropUser("userName")
```

### 修改用户权限

```javascript
// 追加角色
db.grantRolesToUser("accountUser01",
  [ "readWrite", { role: "read", db: "stock" } ],
  { w: "majority", wtimeout: 4000 })

// 回收角色
db.revokeRolesFromUser("accountUser01",
  [ { role: "read", db: "stock" } ])
```

### 修改用户密码

```javascript
db.changeUserPassword("accountUser", passwordPrompt())
```

### 一个用户访问多个数据库

MongoDB 用户默认归属于创建它的（认证）数据库。若要让一个用户读写多个库，在其 `roles` 中为每个目标库分别授予权限：

```javascript
db.createUser({
  user: "appUser",
  pwd: passwordPrompt(),
  roles: [
    { role: "readWrite", db: "appDb" },
    { role: "readWrite", db: "reportDb" }
  ]
})
```

---

## 数据库与集合常用命令

```javascript
show dbs                 // 列出所有数据库
show collections         // 列出当前库的集合（等价于关系库的表）
show users               // 列出当前库的用户
use <dbName>             // 切换 / 创建当前数据库
db.help()                // 数据库层可用命令帮助
db.<collection>.help()   // 集合层可用命令帮助
```

### 查询

```javascript
// 查询集合全部文档（无条件）
db.foo.find()

// 条件查询：字段 a 等于 1
db.foo.find({ a: 1 })

// 只返回部分字段（投影）：显示 name，隐藏 _id
db.foo.find({ a: 1 }, { name: 1, _id: 0 })

// 格式化输出
db.foo.find({ a: 1 }).pretty()
```

### 随机抽样

用聚合管道的 `$sample` 随机取 N 条文档：

```javascript
db.foo.aggregate([ { $sample: { size: 3 } } ])
```

> 注意：`$sample` 阶段的参数是一个对象，正确写法为 `{ $sample: { size: 3 } }`（早期笔记中 `[$sample:{size:3}]` 的写法语法有误）。

---

## 附：mongosh 与旧 mongo 的差异要点

| 对比项 | 旧 `mongo` | 新 `mongosh` |
|--------|-----------|--------------|
| 状态 | 5.0 废弃，6.0 移除 | 当前推荐 |
| 运行时 | 自带 SpiderMonkey 引擎 | 基于 Node.js，现代 JS 支持 |
| 语法 | 基本命令兼容 | 兼容旧命令，另有语法高亮、自动补全增强 |
| 分发 | 随 server 打包 | 独立安装包 `mongodb-mongosh` |

---

> 知识截止 2026-07-21。命令与角色以 MongoDB 8.0 官方文档为准；`mongo` shell 已被 `mongosh` 取代，示例中密码请用 `passwordPrompt()` 交互输入，避免明文泄露。
