# Linux Installation and Network Configuration

Linux 安装规划（分区/swap）与网络配置：以现代 `nmcli`（RHEL 系）和 `netplan`（Ubuntu）为准。

> **CentOS EOL 提示**：CentOS Linux 8（2021-12-31）、CentOS Linux 7（2024-06-30）、CentOS Stream 8（2024-05-31）均已 EOL。生产环境请迁移到 **Rocky Linux / AlmaLinux / RHEL 9+** 等 RHEL 系继任发行版。传统的 `/etc/sysconfig/network-scripts/ifcfg-*` + `ifup/ifdown`（network-scripts 包）在 **RHEL 9 已移除**，本文以 `nmcli` 为准。

---

## 一、安装分区规划

### swap 分区

一个经验性的 swap 容量参考（现代大内存服务器可按需缩小，并结合 `zram`/`tuned`）：

| 物理内存 | 建议 swap |
|----------|-----------|
| ≤ 2 GB | 内存的 2 倍 |
| 2–8 GB | 与内存相同 |
| 8–64 GB | 至少 4 GB（约 0.5 倍） |
| > 64 GB | 至少 4 GB（约 0.25 倍），不建议开启休眠 |

### /boot 分区

存放内核与引导相关文件。现代发行版内核体积较大，`/boot` 建议 **1 GiB**（旧文档常写 100–200 MB，已偏小，易在多内核共存时空间不足）。使用 UEFI 时另需一个 `/boot/efi`（ESP，约 512 MiB–1 GiB）。

## 二、最小化安装后的常用补装

```bash
# net-tools is legacy; iproute2 (ss/ip) is preinstalled and preferred.
dnf install -y vim openssh-server chrony tar
# chrony replaces the deprecated ntp for time sync:
systemctl enable --now chronyd
```

## 三、RHEL 系静态 IP（nmcli）

RHEL 9 使用 NetworkManager 的 keyfile（存于 `/etc/NetworkManager/system-connections/`），通过 `nmcli` 管理，不再手写 `ifcfg-*`。

```bash
# List connections and devices
nmcli connection show
nmcli device status

# Configure a static IPv4 on connection "ens192"
nmcli connection modify ens192 \
  ipv4.method manual \
  ipv4.addresses 10.0.0.43/24 \
  ipv4.gateway 10.0.0.1 \
  ipv4.dns "10.0.0.14 1.1.1.1" \
  connection.autoconnect yes

# Apply
nmcli connection up ens192
```

> 也可用文本界面 `nmtui` 完成同样配置。启用/停用网卡用 `nmcli device connect|disconnect <dev>`（取代旧的 `ifup/ifdown`）。

## 四、Ubuntu 静态 IP（netplan）

Ubuntu 18.04+ 使用 netplan，配置文件在 `/etc/netplan/*.yaml`（YAML，注意缩进用空格）：

```yaml
# /etc/netplan/01-netcfg.yaml
network:
  version: 2
  renderer: networkd
  ethernets:
    eno1:
      dhcp4: no
      addresses:
        - 10.0.0.156/22
      routes:
        - to: default
          via: 10.0.0.1
      nameservers:
        addresses: [10.0.0.11, 1.1.1.1]
```

```bash
netplan try      # apply with auto-rollback on failure
netplan apply    # apply permanently
```

> **旧版本 legacy 说明**：Ubuntu 18.04 **之前**用 `/etc/network/interfaces`（`iface eno1 inet static` + `sudo /etc/init.d/networking restart`）。这些版本早已 EOL，仅作历史参考，新系统请用 netplan。

## 五、网卡与网络排查

```bash
ip addr                     # show addresses (replaces ifconfig)
ip route                    # routing table
nmcli device status         # NetworkManager device states
ss -tulnp                   # listening sockets
ping -c 4 10.0.0.1          # connectivity
```
