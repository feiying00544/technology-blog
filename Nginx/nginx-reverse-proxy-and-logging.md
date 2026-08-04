# Nginx Reverse Proxy and Logging

Nginx 反向代理配置、access_log 日志格式详解，以及 HTTP 499 排查实战。

---

## 一、反向代理与负载均衡

用 `upstream` 定义后端服务组，`proxy_pass` 转发请求：

```nginx
upstream app_backend {
    server 127.0.0.1:8021 weight=1;
    server 127.0.0.1:8022 weight=1;
}

server {
    listen 80;
    server_name app.example.com;

    location / {
        proxy_pass http://app_backend;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

修改配置后重载（不中断连接）：

```bash
nginx -t          # test config first
nginx -s reload   # graceful reload
```

## 二、非 80 端口转发丢失端口号

当 Nginx 监听非 80 端口做反代时，后端拿到的 `Host` 默认只带主机名、丢失端口，导致后端生成的重定向/链接端口错误。解决办法是在 `Host` 头里带上 `$server_port`：

```nginx
server {
    listen 9000;
    server_name app.example.com;

    location ^~ /api/ {
        proxy_pass http://app_backend;
        proxy_set_header Host             $host:$server_port;   # keep the port
        proxy_set_header X-Real-IP        $remote_addr;
        proxy_set_header X-Forwarded-For  $proxy_add_x_forwarded_for;
    }
}
```

## 三、access_log 日志格式详解

Nginx 日志分为 `access_log`（访问记录）与 `error_log`（错误记录）。访问日志格式由 `log_format` 定义，默认 `combined` 格式如下：

```nginx
log_format combined '$remote_addr - $remote_user [$time_local] '
                    '"$request" $status $body_bytes_sent '
                    '"$http_referer" "$http_user_agent"';

access_log /var/log/nginx/access.log combined;
```

一条日志各字段含义：

| 变量 | 含义 |
|------|------|
| `$remote_addr` | 客户端 IP |
| `$remote_user` | HTTP 认证用户名（无则为 `-`） |
| `$time_local` | 服务器本地时间 |
| `$request` | 请求行（方法 + URI + 协议），如 `GET /index.html HTTP/1.1` |
| `$status` | 响应状态码（200/404/301…） |
| `$body_bytes_sent` | 响应体字节数 |
| `$http_referer` | 来源页面 referer |
| `$http_user_agent` | 客户端浏览器/UA 信息 |

排查后端性能时，常自定义格式加入上游与耗时字段：

```nginx
log_format upstream_log '$remote_addr - $remote_user [$time_local] '
                        '"$request" $status $body_bytes_sent '
                        '$upstream_addr $upstream_response_time $request_time '
                        '"$http_x_forwarded_for" "$http_user_agent"';
```

| 变量 | 含义 |
|------|------|
| `$upstream_addr` | 实际处理请求的后端地址 |
| `$upstream_response_time` | 后端处理耗时（秒） |
| `$request_time` | Nginx 处理整个请求的总耗时（秒） |

> 日志可按天切割便于查看，通常配合 `logrotate` 完成。

## 四、实战：HTTP 499 与"无返回值"排查

现象：某请求在 access_log 中状态码为 **499**、响应体为空。`499` 是 Nginx 自定义状态码，表示**客户端在服务端返回前主动断开了连接**。

```mermaid
flowchart TD
    A[前端同一帧并发多个请求] --> B[客户端主动断开部分连接]
    B --> C[Nginx 记录 499, 响应体为空]
    C --> D{如何定位}
    D --> E[自定义 log_format 打印响应体<br>借助 OpenResty/Lua 确认后端是否有返回]
    E --> F[确认后端其实有返回, 是客户端提前断开]
    F --> G[根因: 前端并发发送导致连接中断]
    G --> H[修复: 前端串行化请求<br>前一个完成再发下一个]
```

### 打印响应体辅助定位（OpenResty）

原生 Nginx 无法打印响应体，可用 [OpenResty](https://openresty.org/) 的 Lua 能力临时抓取（仅用于排查，勿在生产长期开启）：

```nginx
http {
    log_format main '$remote_addr - $remote_user [$time_local] "$request" '
                    '$status $body_bytes_sent "$http_referer" '
                    '"$http_user_agent" "$resp_body"';
    access_log logs/access.log main;

    server {
        listen 80;
        server_name app.example.com;
        set $resp_body "";

        location ^~ /api/ {
            proxy_pass http://app_backend;
            lua_need_request_body on;
            body_filter_by_lua_block {
                local chunk = string.sub(ngx.arg[1], 1, 1000)
                ngx.ctx.buffered = (ngx.ctx.buffered or "") .. chunk
                if ngx.arg[2] then
                    ngx.var.resp_body = ngx.ctx.buffered
                end
            }
        }
    }
}
```

### 关于 `proxy_ignore_client_abort`

有人建议用 `proxy_ignore_client_abort on;` 让 Nginx 在客户端断开后仍等待后端处理完并记录返回。**不推荐**：客户端已断开、拿不到响应，问题没根治；而大量瞬时断开会让后端"默默"全部处理完，浪费资源、在高并发下可能压垮机器。

**根因与正确修复**：本例中前端在同一帧发送了多个请求，导致 Nginx 与客户端连接中断。将前端改为**串行发送**（前一个请求完成后再发下一个）后问题消失。
