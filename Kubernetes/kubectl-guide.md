# kubectl Guide

kubectl 安装、多集群管理与常用运维命令（部署、镜像更新、滚动发布、Service/Ingress、ConfigMap）。

> 版本兼容：kubectl 与集群的版本差建议不超过 **1 个次要版本**（如 v1.31 客户端可对接 v1.30/1.31/1.32 控制面）。命令示例中的镜像仓库、集群地址、token 均为占位符，请替换为你的实际值。

---

## 一、安装 kubectl

以官方现行地址 `dl.k8s.io` 下载（旧的 `storage.googleapis.com/kubernetes-release` 地址已废弃）：

```bash
# Download the latest stable release (amd64; use arm64 for ARM)
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"

# (Optional) verify the checksum
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl.sha256"
echo "$(cat kubectl.sha256)  kubectl" | sha256sum --check

# Install
sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl

# Verify
kubectl version --client
```

## 二、多集群管理

远程集群的 kubeconfig 通常可从集群管理控制台下载。结构示例：

```yaml
apiVersion: v1
kind: Config
clusters:
- name: "cluster-a"
  cluster:
    server: "https://cluster-a.example.com/k8s"
users:
- name: "user-a"
  user:
    token: "<your-token>"
contexts:
- name: "cluster-a"
  context:
    cluster: "cluster-a"
    user: "user-a"
current-context: "cluster-a"
```

推荐用 `KUBECONFIG` 环境变量或上下文切换，避免每条命令都写 `--kubeconfig`：

```bash
export KUBECONFIG=/opt/kube/cluster-a.config    # point to a config file
kubectl config get-contexts                      # list contexts
kubectl config use-context cluster-a             # switch current context
kubectl config view                              # show merged config
```

> 下文命令统一省略 `--kubeconfig`，默认已通过 `KUBECONFIG` 或 `use-context` 选定集群。`-n` 指定命名空间。

## 三、查看资源

```bash
kubectl -n default get pods                       # list pods
kubectl -n default get deploy -o wide             # deployments
kubectl -n default get svc -A                     # services across all namespaces
kubectl -n default get ingress                    # ingresses
kubectl -n default describe deploy/app            # detailed status/events
kubectl -n default get deploy app -o yaml         # full manifest
kubectl -n default logs -f pod-name               # follow logs
kubectl -n default exec -it pod-name -- /bin/bash # shell into a pod
```

## 四、部署与更新

### 应用 manifest

```bash
kubectl -n default apply -f web-deployment.yaml
kubectl -n default diff  -f web-deployment.yaml   # preview changes before apply
```

Deployment 示例：

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: app
  namespace: default
spec:
  replicas: 2
  selector:
    matchLabels:
      app: app
  template:
    metadata:
      labels:
        app: app
    spec:
      containers:
      - name: app
        image: registry.example.com/team/app:20240101-1200
        imagePullPolicy: IfNotPresent
        ports:
        - containerPort: 8010
```

### 更新镜像

```bash
# Update one container's image (container name = manifest spec.containers[].name)
kubectl -n default set image deployment/app app=registry.example.com/team/app:20240102-0930
```

### 滚动发布状态

```bash
kubectl -n default rollout status deployment/app     # watch until rolled out
kubectl -n default rollout history deployment/app    # revision history
kubectl -n default rollout undo deployment/app       # roll back to previous revision
```

### 伸缩副本数

```bash
kubectl -n default scale deployment/app --replicas=3
# Only scale if current replicas match (optimistic concurrency):
kubectl -n default scale deployment/app --current-replicas=2 --replicas=3
```

## 五、Service 与 LoadBalancer

ClusterIP Service（集群内访问）：

```yaml
apiVersion: v1
kind: Service
metadata:
  name: app
  namespace: default
spec:
  type: ClusterIP
  selector:
    app: app
  ports:
  - port: 8010
    targetPort: 8010
    protocol: TCP
```

对外暴露 L4 负载均衡时使用 `type: LoadBalancer`（具体注解由云厂商定义）：

```yaml
apiVersion: v1
kind: Service
metadata:
  name: app-lb
  namespace: default
  annotations:
    # cloud-provider-specific annotations go here
    example.com/loadbalancer-internal-subnet: "<subnet-id>"
spec:
  type: LoadBalancer
  selector:
    app: app
  ports:
  - name: http
    port: 8010
    targetPort: 8010
    protocol: TCP
```

## 六、ConfigMap

```bash
# Create from a file (key = file name)
kubectl -n default create configmap app-config --from-file=./config.yaml

# View
kubectl -n default get configmap app-config -o yaml
kubectl -n default describe configmap app-config

# Update idempotently (recreate from file and replace in place)
kubectl -n default create configmap app-config --from-file=./config.yaml \
  --dry-run=client -o yaml | kubectl -n default replace -f -
```
