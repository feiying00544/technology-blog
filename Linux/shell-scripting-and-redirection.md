# Shell Scripting and I/O Redirection

Bash 脚本常用语法（变量、数组、循环、条件、sed/awk）与 I/O 重定向速查。

---

## 一、I/O 重定向

Linux 有三个标准文件描述符：

| 描述符 | 名称 | 覆盖 | 追加 |
|--------|------|------|------|
| 0 | stdin  | `<`  | `<<` |
| 1 | stdout | `>`（等价 `1>`） | `>>` |
| 2 | stderr | `2>` | `2>>` |

```bash
ls > /tmp/out.log            # stdout overwrite (1> can be omitted)
ls >> /tmp/out.log           # stdout append

ls 2> /tmp/err.log           # stderr must be written in full (2> / 2>>)

# Merge stderr into stdout, then into a file (order matters)
ls > /tmp/all.log 2>&1
# Bash shortcut for the same:
ls &> /tmp/all.log

# Discard all output
ls > /dev/null 2>&1
```

> `2>&1` 必须放在 `> file` **之后**：它的含义是"把 stderr 指向 stdout 当前所指的位置"。若写成 `2>&1 > file`，stderr 仍指向终端。

## 二、变量与字符串

```bash
name="world"
echo "hello, ${name}"

# Split a string into an array by delimiter
string="a,b,c,d"
array=(${string//,/ })       # replace ',' with space, then build the array
echo "${array[1]}"           # -> b
```

## 三、数组

Bash 仅支持一维数组，下标从 0 开始：

```bash
nums=(29 100 13 8 91 44)     # define (no spaces around '=')
nums[6]=88                   # append / assign by index
echo "${nums[2]}"            # single element
echo "${nums[@]}"            # all elements
echo "${#nums[@]}"           # length
```

## 四、条件判断

```bash
if [ "$env" != "" ]; then
  echo "env is set"
elif [ "$configApp" == "0" ]; then
  echo "config disabled"
else
  echo "default"
fi
```

## 五、循环

```bash
# C-style for
for (( i = 0; i < 10; i++ )); do
  echo "start ${i}"
done

# while with compound conditions
count=0
while [[ "$count" != "10" ]] && [[ "$ip" == "<pending>" ]]; do
  echo "waiting 10s..."
  sleep 10
  count=$(( count + 1 ))
done
```

## 六、参数解析（getopts）

```bash
while getopts ":h:e:" opt; do
  case $opt in
    e) env=$OPTARG ;;
    h) echo "-e environment  -h help"; exit 0 ;;
    ?) echo "unknown option"; exit 1 ;;
  esac
done
```

## 七、sed 常用

```bash
sed -i "s#param-app#${kubeapp}#g" "$file"   # in-place replace (# as delimiter)
sed -n "${n}p" file                          # print line n
sed -n '$=' file                             # count lines (like wc -l)
sed -n '/CMS/p' gc.log                        # print lines matching a pattern
```

> 用 `#` 或其它字符作分隔符，可避免路径中的 `/` 与分隔符冲突。

## 八、awk 常用

```bash
awk '/param-deployment/ {print $2}' "$file"    # print field 2 of matching lines
awk -F':' '{print $2}' file                     # custom field separator

# Extract image tags from docker ps output
docker ps --format "table {{.Names}}\t{{.Image}}" | awk '/app-name/{print $2}'
```

## 九、常用工具片段

```bash
# Timestamp string
time=$(date "+%Y%m%d%H%M%S")

# Directory of the current script
workDir=$(dirname "$0")

# Check a keyword exists in a log
if [ "$(grep -c successfully "$LOG")" != 0 ]; then
  echo 'deploy successfully'
else
  echo 'deploy failed'
fi
```

## 十、Windows 换行导致的执行错误

在 Windows 下编辑的脚本拿到 Linux 运行，可能报 `/bin/bash^M: bad interpreter`（CRLF 换行）。修复：

```bash
sed -i 's/\r$//' script.sh     # strip CR
# or in vim:
# :set ff=unix
# or:
dos2unix script.sh
```
