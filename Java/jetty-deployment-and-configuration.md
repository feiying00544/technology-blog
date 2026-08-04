# Jetty Deployment and Configuration

Jetty 架构原理、线程模型与部署配置指南（以 Jetty 12 / JDK 17+ 为基准，含历史版本参考）。

> **版本对照**：Jetty 12（2023+）支持 Servlet 6.0 / Jakarta EE 10，最低要求 JDK 17。Jetty 11 支持 Jakarta EE 9（`jakarta.*` 命名空间），Jetty 10 支持 Jakarta EE 8（`javax.*`）。Jetty 9 已 EOL（2022），Jetty 8 已停止维护多年。

---

## 一、Jetty 特点

- 轻量级 HTTP 服务器和 Servlet 引擎
- 异步架构，支持高并发和长连接
- 默认使用 NIO 模型
- 基于 Handler 组件化设计，功能扩展通过 Handler 实现
- 嵌入式友好，适合微服务和容器化部署

---

## 二、核心架构

```mermaid
graph TD
    Server["Server"]
    Server --> Connector["Connector<br>（接收连接）"]
    Server --> Handler["Handler<br>（处理请求）"]
    
    Connector --> SFC["ServerConnector<br>HTTP/HTTPS"]
    
    Handler --> HW["HandlerWrapper<br>（链式委托）"]
    Handler --> HC["HandlerCollection<br>（并行分发）"]
    
    HW --> Ctx["ContextHandler"]
    Ctx --> Servlet["ServletHandler"]
    
    HC --> App1["App1 Context"]
    HC --> App2["App2 Context"]
```

### 组件说明

| 组件 | 职责 |
|------|------|
| **Server** | 顶层容器，关联 Connector 和 Handler |
| **Connector** | 监听端口，接受 TCP 连接，管理 I/O |
| **Handler** | 处理请求的核心接口 |
| **HandlerWrapper** | 单链委托（如 SecurityHandler → ServletHandler） |
| **HandlerCollection** | 并行容器（多个 Web App 共存） |

---

## 三、线程模型

Jetty 使用线程池（`QueuedThreadPool`）处理连接和请求：

```mermaid
graph TD
    Acceptor["Acceptor 线程<br>（接受新连接）"] --> Selector["Selector 线程<br>（多路复用 I/O 事件）"]
    Selector --> ThreadPool["QueuedThreadPool<br>（执行 Handler 处理）"]
```

| 线程角色 | 说明 |
|----------|------|
| Acceptor | 接受新连接，通常 1 个（可配） |
| Selector | NIO Selector 事件循环，检测就绪 I/O |
| Worker | 从线程池分配，执行 HTTP 解析和 Handler 业务逻辑 |

### 线程池配置（Jetty 12）

```ini
# start.ini or start.d/threadpool.ini
jetty.threadPool.minThreads=10
jetty.threadPool.maxThreads=200
jetty.threadPool.idleTimeout=60000
```

---

## 四、Jetty 12 部署（推荐）

### 4.1 目录结构

Jetty 12 推荐使用 `JETTY_HOME` + `JETTY_BASE` 分离模式：

```
/opt/jetty-home-12.x/      # JETTY_HOME: Jetty 发行包（只读）
/opt/myapp-base/            # JETTY_BASE: 应用配置（可写）
  ├── start.ini             # 启动配置
  ├── webapps/              # WAR / XML 部署
  ├── lib/ext/              # 额外 JAR
  ├── logs/                 # 日志
  └── work/                 # 临时文件
```

### 4.2 初始化 JETTY_BASE

```bash
export JETTY_HOME=/opt/jetty-home-12.0.x
export JETTY_BASE=/opt/myapp-base

mkdir -p $JETTY_BASE && cd $JETTY_BASE

# Enable required modules
java -jar $JETTY_HOME/start.jar --add-modules=server,http,deploy,ext,resources
```

### 4.3 start.ini 示例

```ini
# Modules
--module=server
--module=http
--module=deploy
--module=ext
--module=resources
--module=requestlog

# HTTP Connector
jetty.http.host=0.0.0.0
jetty.http.port=8080

# Thread Pool
jetty.threadPool.minThreads=10
jetty.threadPool.maxThreads=200

# JVM args (via --exec or JVM_ARGS env)
--exec
-Xms1g
-Xmx2g
-XX:+UseG1GC
-XX:MaxGCPauseMillis=200
-XX:MetaspaceSize=256m
-XX:MaxMetaspaceSize=256m
-Xlog:gc*:file=logs/gc-%t.log:time,uptime,level,tags:filecount=5,filesize=20m
```

### 4.4 启动与管理

```bash
cd $JETTY_BASE

# Start
java -jar $JETTY_HOME/start.jar

# Or use daemon mode with start.ini --exec
java -jar $JETTY_HOME/start.jar --daemon

# Stop (requires stop module enabled)
java -jar $JETTY_HOME/start.jar --stop
```

### 4.5 部署 WAR

将 WAR 文件放入 `$JETTY_BASE/webapps/`：

```bash
cp myapp.war $JETTY_BASE/webapps/
# 自动以 /myapp 为 context path 部署
# 若需部署为 root，命名为 root.war
```

---

## 五、多实例部署

Jetty 天然支持多实例——每个实例使用独立的 `JETTY_BASE`：

```bash
# Instance 1
export JETTY_BASE=/opt/app1-base
java -jar $JETTY_HOME/start.jar  # port 8081

# Instance 2
export JETTY_BASE=/opt/app2-base
java -jar $JETTY_HOME/start.jar  # port 8082
```

配合 Nginx 负载均衡：

```nginx
upstream myapp {
    server 127.0.0.1:8081 weight=1;
    server 127.0.0.1:8082 weight=1;
    keepalive 64;
}

server {
    listen 80;
    server_name app.example.com;
    
    location / {
        proxy_pass http://myapp;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

## 六、systemd 服务管理

```ini
# /etc/systemd/system/jetty-myapp.service
[Unit]
Description=Jetty myapp
After=network.target

[Service]
Type=simple
User=jetty
Group=jetty
Environment="JETTY_HOME=/opt/jetty-home-12.0.x"
Environment="JETTY_BASE=/opt/myapp-base"
WorkingDirectory=/opt/myapp-base
ExecStart=/usr/bin/java -jar /opt/jetty-home-12.0.x/start.jar
ExecStop=/usr/bin/java -jar /opt/jetty-home-12.0.x/start.jar --stop
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload
systemctl enable --now jetty-myapp
```

---

## 七、HTTPS / TLS 配置

```bash
# Enable SSL module
java -jar $JETTY_HOME/start.jar --add-modules=ssl,https

# Generate keystore
keytool -genkeypair -alias jetty -keyalg RSA -keysize 2048 \
  -validity 365 -keystore $JETTY_BASE/etc/keystore.p12 \
  -storetype PKCS12 -storepass changeit
```

在 `start.ini` 中配置：

```ini
--module=ssl
--module=https
jetty.ssl.host=0.0.0.0
jetty.ssl.port=8443
jetty.sslContext.keyStorePath=etc/keystore.p12
jetty.sslContext.keyStorePassword=changeit
jetty.sslContext.keyStoreType=PKCS12
```

---

## 八、指定 JDK 版本运行

当系统安装了多个 JDK 版本时，Jetty 可通过以下方式指定：

```bash
# Method 1: Set JAVA_HOME before launch
export JAVA_HOME=/opt/jdk-25
export PATH=$JAVA_HOME/bin:$PATH
java -jar $JETTY_HOME/start.jar

# Method 2: Use absolute path
/opt/jdk-25/bin/java -jar $JETTY_HOME/start.jar
```

systemd 服务中指定：

```ini
Environment="JAVA_HOME=/opt/jdk-25"
ExecStart=/opt/jdk-25/bin/java -jar /opt/jetty-home-12.0.x/start.jar
```

---

## 九、版本兼容性参考

| Jetty 版本 | Servlet | JDK 最低要求 | 状态 |
|------------|---------|-------------|------|
| 12.0.x | 6.0 (Jakarta EE 10) | JDK 17 | **当前推荐** |
| 11.0.x | 5.0 (Jakarta EE 9) | JDK 11 | 维护中 |
| 10.0.x | 4.0 (Jakarta EE 8) | JDK 11 | EOL |
| 9.4.x | 3.1 | JDK 8 | EOL (2022) |
| 8.x | 3.0 | JDK 7 | EOL (多年前) |

> **迁移建议**：Jetty 9/10/11 用户升级到 Jetty 12 时，需注意 `javax.*` → `jakarta.*` 命名空间迁移。可使用 Eclipse Transformer 工具自动转换。

---

## 附录：历史版本部署参考（仅维护旧系统参考）

### Jetty 9 Standalone（JDK 8，已 EOL）

```bash
# 旧版 Jetty 9 使用 bin/jetty.sh
cd /opt/jetty9
bin/jetty.sh start
bin/jetty.sh stop
bin/jetty.sh restart
```

### Jetty 8 多实例问题

Jetty 8 的 `jetty.sh` 会检测 `JETTY_PID` 和 `JETTY_STATE` 文件是否存在。若要在同一服务器运行多实例，需修改 `JETTY_RUN` 路径：

```bash
# In bin/jetty.sh, change:
JETTY_RUN=$(findDirectory -w /var/run /usr/var/run $JETTY_HOME /tmp)
# to:
JETTY_RUN=$(findDirectory -w $JETTY_HOME)
```

> 此问题在 Jetty 9+ 通过 standalone base 模式彻底解决。
