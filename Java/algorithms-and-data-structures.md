# Algorithms and Data Structures

常见排序算法、树结构（红黑树 / AVL 树）、位运算技巧的原理与 Java 实现。

---

## 一、排序算法

### 复杂度总览

| 算法 | 平均时间 | 最好 | 最差 | 空间 | 稳定性 |
|------|----------|------|------|------|--------|
| 冒泡排序 | O(n²) | O(n) | O(n²) | O(1) | ✓ |
| 直接插入排序 | O(n²) | O(n) | O(n²) | O(1) | ✓ |
| 希尔排序 | O(n^1.3) | O(n) | O(n²) | O(1) | ✗ |
| 选择排序 | O(n²) | O(n²) | O(n²) | O(1) | ✗ |
| 快速排序 | O(n log n) | O(n log n) | O(n²) | O(log n) | ✗ |
| 归并排序 | O(n log n) | O(n log n) | O(n log n) | O(n) | ✓ |
| 堆排序 | O(n log n) | O(n log n) | O(n log n) | O(1) | ✗ |

> **稳定性**：排序后，值相等的元素保持原始相对顺序不变。

### 1.1 冒泡排序

从尾部开始，相邻元素两两比较，每轮将最大（或最小）元素"冒泡"到已排序区域。

![Bubble Sort](../uploads/sorting-bubble.gif)

```java
public static <T> void bubbleSort(T[] arr, Comparator<? super T> c) {
    for (int i = 0; i < arr.length - 1; i++) {
        boolean swapped = false;
        for (int j = arr.length - 1; j > i; j--) {
            if (c.compare(arr[j], arr[j - 1]) < 0) {
                T tmp = arr[j];
                arr[j] = arr[j - 1];
                arr[j - 1] = tmp;
                swapped = true;
            }
        }
        if (!swapped) break; // early termination if already sorted
    }
}
```

### 1.2 直接插入排序

将当前元素插入到前面已排序序列的正确位置。

![Insertion Sort](../uploads/sorting-insertion.gif)

```java
public static <T> void insertionSort(T[] arr, Comparator<? super T> c) {
    for (int i = 1; i < arr.length; i++) {
        T key = arr[i];
        int j = i - 1;
        while (j >= 0 && c.compare(arr[j], key) > 0) {
            arr[j + 1] = arr[j];
            j--;
        }
        arr[j + 1] = key;
    }
}
```

### 1.3 快速排序

选定 pivot，将数组分为小于和大于 pivot 的两部分，递归排序。

![Quick Sort](../uploads/sorting-quick.gif)

```java
public static <T> void quickSort(T[] arr, int low, int high, Comparator<? super T> c) {
    if (low >= high) return;
    int pivotIdx = partition(arr, low, high, c);
    quickSort(arr, low, pivotIdx - 1, c);
    quickSort(arr, pivotIdx + 1, high, c);
}

private static <T> int partition(T[] arr, int low, int high, Comparator<? super T> c) {
    T pivot = arr[high];
    int i = low - 1;
    for (int j = low; j < high; j++) {
        if (c.compare(arr[j], pivot) <= 0) {
            i++;
            T tmp = arr[i]; arr[i] = arr[j]; arr[j] = tmp;
        }
    }
    T tmp = arr[i + 1]; arr[i + 1] = arr[high]; arr[high] = tmp;
    return i + 1;
}
```

### 1.4 归并排序

分治：递归拆分为子数组，合并时按序排列。

![Merge Sort](../uploads/sorting-merge.gif)

```java
public static void mergeSort(int[] arr, int left, int right) {
    if (left >= right) return;
    int mid = left + (right - left) / 2;
    mergeSort(arr, left, mid);
    mergeSort(arr, mid + 1, right);
    merge(arr, left, mid, right);
}

private static void merge(int[] arr, int left, int mid, int right) {
    int[] tmp = new int[right - left + 1];
    int i = left, j = mid + 1, k = 0;
    while (i <= mid && j <= right) {
        tmp[k++] = arr[i] <= arr[j] ? arr[i++] : arr[j++];
    }
    while (i <= mid) tmp[k++] = arr[i++];
    while (j <= right) tmp[k++] = arr[j++];
    System.arraycopy(tmp, 0, arr, left, tmp.length);
}
```

### 1.5 堆排序

利用最大堆性质：建堆后反复取堆顶元素。

![Heap Sort](../uploads/sorting-heap.gif)

```java
public static void heapSort(int[] arr) {
    int n = arr.length;
    // build max-heap
    for (int i = n / 2 - 1; i >= 0; i--) {
        heapify(arr, n, i);
    }
    // extract max one by one
    for (int i = n - 1; i > 0; i--) {
        int tmp = arr[0]; arr[0] = arr[i]; arr[i] = tmp;
        heapify(arr, i, 0);
    }
}

private static void heapify(int[] arr, int size, int root) {
    int largest = root, left = 2 * root + 1, right = 2 * root + 2;
    if (left < size && arr[left] > arr[largest]) largest = left;
    if (right < size && arr[right] > arr[largest]) largest = right;
    if (largest != root) {
        int tmp = arr[root]; arr[root] = arr[largest]; arr[largest] = tmp;
        heapify(arr, size, largest);
    }
}
```

---

## 二、树结构

### 2.1 红黑树

自平衡二叉搜索树，保证最长路径不超过最短路径的 2 倍。

**五大性质**：

1. 每个节点是红色或黑色
2. 根节点是黑色
3. 每个叶子节点（NIL）是黑色
4. 红色节点的子节点必须是黑色（不能有连续红节点）
5. 从任一节点到叶子的所有路径包含相同数量的黑色节点

**平衡操作规则**：

| 情况 | 操作 |
|------|------|
| 插入节点默认为红色 | — |
| 父节点红色，叔节点红色 | 父和叔变黑，祖父变红，以祖父为当前节点继续 |
| 父红、叔黑、当前节点为右子 | 以父节点左旋 |
| 父红、叔黑、当前节点为左子 | 父变黑、祖父变红、以祖父右旋 |

**应用**：Java `TreeMap`、`TreeSet`、Linux CFS 调度器、`HashMap` 中链表→红黑树转换。

### 2.2 AVL 树

严格平衡的二叉搜索树，任意节点左右子树高度差 ≤ 1。

**特点**：
- 查找效率高：高度严格 O(log n)
- 插入/删除代价大：需要频繁旋转维持平衡

### 2.3 红黑树 vs AVL 树

| 特性 | 红黑树 | AVL 树 |
|------|--------|--------|
| 平衡度 | 近似平衡（高度 ≤ 2 log n） | 严格平衡（高度 = log n） |
| 查找效率 | 略低 | 略高 |
| 插入/删除效率 | 高（旋转次数少） | 低（旋转次数多） |
| 适用场景 | 频繁插入删除 | 查找密集，修改少 |

> 实际工程中红黑树应用更广泛（如 Java 标准库、Linux 内核），因为综合性能更稳定。

### 2.4 B 树 / B+ 树（补充）

数据库索引常用：
- **B 树**：多路搜索树，所有节点存数据
- **B+ 树**：数据只存叶子节点，叶子节点间有链表连接，适合范围查询

---

## 三、位运算技巧

### 3.1 取模（2 的幂次方）

当除数为 2 的幂次方时，取模等价于按位与：

```java
// n % 16 == n & (16 - 1)  (only when divisor is power of 2)
int mod = n & (capacity - 1);  // HashMap uses this
```

原理：2^k - 1 的二进制全为 1，与操作保留低 k 位。

```
5 % 16 → 5 & 15 → 0101 & 1111 → 0101 → 5
```

### 3.2 计算 2 的 n 次方

```java
int powerOf2 = 1 << n;  // 2^n
```

原理：2^n 的二进制为 1 后跟 n 个 0。

### 3.3 不使用临时变量交换两个整数

```java
a = a ^ b;
b = b ^ a;  // b = b ^ (a ^ b) = a
a = a ^ b;  // a = (a ^ b) ^ a = b
```

> **注意**：此技巧仅适用于整数，且 a 和 b 不能是同一个变量引用（否则结果为 0）。

### 3.4 判断是否为 2 的幂

```java
boolean isPowerOf2 = (n > 0) && (n & (n - 1)) == 0;
```

### 3.5 获取最低位的 1

```java
int lowestBit = n & (-n);  // isolate lowest set bit
```

### 3.6 统计 1 的个数（popcount）

```java
int count = Integer.bitCount(n); // JDK built-in, hardware-accelerated
```

### 3.7 常见应用

| 场景 | 位运算 |
|------|--------|
| HashMap 容量对齐为 2 的幂 | `Integer.highestOneBit((n - 1) << 1)` |
| 判断奇偶 | `(n & 1) == 0` 为偶数 |
| 除以 2 | `n >> 1` |
| 乘以 2 | `n << 1` |
| 标志位操作 | `flags \| MASK`（设置）、`flags & ~MASK`（清除） |
