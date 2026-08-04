# Vim Cheatsheet

Vim 常用命令速查：光标移动、编辑、查找替换、可视模式、文本对象、多行操作与配置。

---

## 一、光标移动

| 命令 | 作用 |
|------|------|
| `^` / `0` | 行首第一个非空字符 / 行首第一个字符 |
| `$` | 行尾 |
| `gg` / `G` | 首行 / 末行 |
| `<n>G` | 跳到第 n 行 |
| `w` / `b` | 下一个词首 / 上一个词首（`W`/`B` 以空白分词） |
| `e` / `ge` | 下一个词尾 / 上一个词尾 |
| `%` | 在配对的 `()`、`[]`、`{}` 之间跳转 |
| `` `` `` | 跳回上次跳转位置（`''` 回到该行行首） |
| `Ctrl-o` / `Ctrl-i` | 跳到更旧 / 更新的位置 |

## 二、滚屏与视口

| 命令 | 作用 |
|------|------|
| `Ctrl-u` / `Ctrl-d` | 向上 / 向下滚动半屏 |
| `Ctrl-e` / `Ctrl-y` | 向上 / 向下滚动一行 |
| `zt` / `zz` / `zb` | 当前行移到屏幕顶 / 中 / 底 |

## 三、查找

| 命令 | 作用 |
|------|------|
| `/word` / `?word` | 向前 / 向后查找 |
| `n` / `N` | 重复上次查找 / 反向重复 |
| `*` / `#` | 查找光标下单词的下一处 / 上一处 |
| `fx` / `Fx` | 行内向右 / 向左跳到字符 x |
| `tx` / `Tx` | 行内跳到 x 的前一个字符 |
| `;` / `,` | 重复 / 反向重复 `f`/`t` 查找 |
| `/\<the\>` | 精确匹配整词 `the`（`\<` `\>` 为词边界） |
| `:set ignorecase` / `:set noignorecase` | 忽略 / 区分大小写 |
| `:nohls` | 取消查找高亮 |

## 四、文本对象（配对标点内操作）

以 `i`（inner）或 `a`（around）配合动作：

| 命令 | 作用 |
|------|------|
| `ci"` `ci'` `ci(` `ci[` `ci{` `ci<` | 更改配对符号内文本 |
| `di"` `di(` `di{` … | 删除配对符号内文本 |
| `yi"` `yi(` `yi{` … | 复制配对符号内文本 |
| `vi"` `vi(` `vi{` … | 选中配对符号内文本 |

## 五、编辑

| 命令 | 作用 |
|------|------|
| `x` / `d` | 删除字符 / 删除（配合动作） |
| `dw` / `d4w` | 删除一个 / 四个单词 |
| `d$` | 删除到行尾 |
| `o` / `O` | 在下方 / 上方新建一行并进入插入模式 |
| `J` | 合并当前行与下一行（删除换行符） |
| `gu` / `gU` / `~` | 转小写 / 转大写 / 反转大小写 |
| `u` / `Ctrl-r` | 撤销 / 重做 |
| `<n>命令` | 命令前加次数，如 `3x`、`9k`、`3a!<Esc>` |

## 六、可视模式与复制粘贴

| 命令 | 作用 |
|------|------|
| `v` / `V` / `Ctrl-v` | 字符 / 行 / 块可视模式 |
| `o` / `O` | 在选区两端切换（块模式换到同行另一角） |
| `gg` 然后 `yG` / `dG` / `vG` | 全部复制 / 删除 / 选择 |
| `<n>yy` | 复制 n 行，`p` 粘贴 |

## 七、标记（marks）

```text
ma        " mark current position as 'a' (a–z available)
`a        " jump to mark a (exact column)
'a        " jump to the line of mark a (first non-blank)
:marks    " list all marks
```

## 八、多行注释（列块模式）

```text
" Add comment:
Ctrl-v  -> select lines at column 0 -> I -> type '#' or '//' -> Esc Esc
" Remove comment:
Ctrl-v  -> select the comment chars -> x (or d)
```

也可用替换命令批量注释：

```text
:开始行,结束行s/^/#/g     " comment a range
:%s/^/#/g                 " comment the whole file
```

## 九、多行删除 / 复制（按行号）

```text
:set nu        " show line numbers
:20,30d        " delete lines 20–30
:20,30y        " yank lines 20–30 (then p to paste)
```

## 十、文件操作

```text
:w /path/file            " save to another file
:开始行,结束行w /path      " save a range to a file
:e!                      " reload the original file, discard changes
vim file1 file2          " open multiple; :n next, :N previous
```

## 十一、常用配置（`~/.vimrc` 或 `/etc/vimrc`）

```vim
set number          " show line numbers (set nonumber to hide)
set paste           " avoid auto-indent/auto-comment when pasting
set encoding=utf-8  " file encoding
set backup          " keep backups
set backupext=.bak  " backup extension
highlight Comment ctermfg=green guifg=green   " comment color
```

## 十二、替换

```text
:%s/old/new/g       " replace all occurrences in every line
:s/old/new/g        " replace all in the current line
:s#old/#new/#       " use '#' as delimiter so '/' is literal
```
