# Java Build Tools and Environment Setup

Linux / macOS 下 JDK 环境配置、Maven 安装、Gradle 项目构建指南。

> **CentOS EOL 提示**：CentOS 7/8 已 EOL，本文以 Rocky Linux 9 / AlmaLinux 9 / Ubuntu 22.04+ 为准。
>
> **Windows**：多版本 JDK 切换方案请参考 [JDK Multi-Version Switch on Windows](jdk-multi-version-switch.md)。

---

## 一、Linux JDK 安装与环境配置

### 1.1 下载 JDK

推荐使用 Eclipse Temurin（Adoptium）或 Azul Zulu 发行版：

```bash
# Eclipse Temurin JDK 25 (example)
wget https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25+36/OpenJDK25U-jdk_x64_linux_hotspot_25_36.tar.gz
tar -xzf OpenJDK25U-jdk_x64_linux_hotspot_25_36.tar.gz -C /opt/
mv /opt/jdk-25+36 /opt/jdk-25
```

### 1.2 配置环境变量

编辑 `/etc/profile.d/jdk.sh`（全局）或 `~/.bashrc`（当前用户）：

```bash
# /etc/profile.d/jdk.sh
export JAVA_HOME=/opt/jdk-25
export PATH=$JAVA_HOME/bin:$PATH
```

```bash
source /etc/profile.d/jdk.sh
java -version
```

> **注意**：JDK 9+ 不再有独立的 JRE 目录，也不再需要设置 `CLASSPATH`（`dt.jar`、`tools.jar` 已合并为模块）。传统的 `CLASSPATH=.:$JAVA_HOME/lib/dt.jar:$JAVA_HOME/lib/tools.jar` 仅适用于 JDK 8 及以前。

### 1.3 多版本 JDK 共存（Linux）

使用 `alternatives` 系统管理（RHEL 系）：

```bash
# Register JDK versions
sudo alternatives --install /usr/local/bin/java java /opt/jdk-17/bin/java 1
sudo alternatives --install /usr/local/bin/java java /opt/jdk-25/bin/java 2

# Switch
sudo alternatives --config java
```

或使用符号链接：

```bash
ln -sfn /opt/jdk-25 /opt/java-current
# In profile:
export JAVA_HOME=/opt/java-current
```

### 1.4 多版本 JDK 共存（macOS）

macOS JDK 安装在 `/Library/Java/JavaVirtualMachines/`，使用 `java_home` 工具：

```bash
# ~/.zshrc or ~/.bash_profile
export JAVA_17_HOME=$(/usr/libexec/java_home -v 17)
export JAVA_25_HOME=$(/usr/libexec/java_home -v 25)

alias jdk17='export JAVA_HOME=$JAVA_17_HOME'
alias jdk25='export JAVA_HOME=$JAVA_25_HOME'

# Default
export JAVA_HOME=$JAVA_25_HOME
export PATH=$JAVA_HOME/bin:$PATH
```

使用方式：

```bash
jdk17    # switch to JDK 17
jdk25    # switch to JDK 25
java -version
```

---

## 二、Maven

### 2.1 安装

```bash
# Download
wget https://dlcdn.apache.org/maven/maven-3/3.9.9/binaries/apache-maven-3.9.9-bin.tar.gz
tar -xzf apache-maven-3.9.9-bin.tar.gz -C /opt/
```

配置环境变量：

```bash
# /etc/profile.d/maven.sh
export MAVEN_HOME=/opt/apache-maven-3.9.9
export PATH=$MAVEN_HOME/bin:$PATH
```

验证：

```bash
source /etc/profile.d/maven.sh
mvn -version
```

### 2.2 配置镜像（settings.xml）

编辑 `$MAVEN_HOME/conf/settings.xml` 或 `~/.m2/settings.xml`：

```xml
<mirrors>
  <mirror>
    <id>aliyun</id>
    <mirrorOf>central</mirrorOf>
    <name>Aliyun Maven Mirror</name>
    <url>https://maven.aliyun.com/repository/central</url>
  </mirror>
</mirrors>
```

### 2.3 常用命令

```bash
mvn clean package              # clean + compile + test + package
mvn clean package -DskipTests  # skip tests
mvn dependency:tree            # show dependency tree
mvn versions:display-dependency-updates  # check updates
```

---

## 三、Gradle

### 3.1 安装

推荐使用 Gradle Wrapper（`gradlew`），无需全局安装：

```bash
# Initialize wrapper in project
gradle wrapper --gradle-version 8.10
```

若需全局安装：

```bash
wget https://services.gradle.org/distributions/gradle-8.10-bin.zip
unzip gradle-8.10-bin.zip -d /opt/
```

```bash
# /etc/profile.d/gradle.sh
export GRADLE_HOME=/opt/gradle-8.10
export PATH=$GRADLE_HOME/bin:$PATH
```

### 3.2 build.gradle 结构（Kotlin DSL，推荐）

**根项目** `build.gradle.kts`：

```kotlin
plugins {
    java
}

allprojects {
    group = "com.example"
    version = "1.0.0"

    repositories {
        maven { url = uri("https://maven.aliyun.com/repository/central") }
        mavenCentral()
    }
}

subprojects {
    apply(plugin = "java-library")

    java {
        sourceCompatibility = JavaVersion.VERSION_25
        targetCompatibility = JavaVersion.VERSION_25
    }
}
```

**子项目** `build.gradle.kts`：

```kotlin
plugins {
    id("java-library")
    id("war")
}

dependencies {
    api(project(":framework-common"))
    
    implementation("org.springframework.boot:spring-boot-starter-web:3.4.0") {
        exclude(group = "commons-logging", module = "commons-logging")
    }
    
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.0")
}

tasks.test {
    useJUnitPlatform()
}
```

### 3.3 Groovy DSL（兼容写法）

```groovy
plugins {
    id 'java-library'
    id 'war'
}

// Pack resources from src/main/java
processResources {
    from('src/main/java') {
        include '**/*.*'
        exclude '**/*.java'
    }
}

dependencies {
    api project(':framework-common')
    implementation 'org.springframework.boot:spring-boot-starter-web:3.4.0'
    testImplementation 'org.junit.jupiter:junit-jupiter:5.11.0'
}
```

### 3.4 指定 Gradle 使用的 JDK

在项目根目录创建 `gradle.properties`：

```properties
org.gradle.java.home=/opt/jdk-25
```

或通过环境变量：

```bash
JAVA_HOME=/opt/jdk-25 ./gradlew build
```

### 3.5 settings.gradle.kts（多模块项目）

```kotlin
rootProject.name = "my-project"
include("module-api", "module-service", "module-web")
```

### 3.6 常用命令

```bash
./gradlew build                # full build
./gradlew build -x test        # skip tests
./gradlew dependencies         # dependency tree
./gradlew tasks                # list available tasks
./gradlew clean bootJar        # Spring Boot fat jar
```

---

## 四、JNI（Java 调用本地代码）

Java 通过 JNI（Java Native Interface）调用 C/C++ 动态库：

```java
public class NativeLib {
    static {
        System.loadLibrary("mylib"); // loads libmylib.so (Linux) or mylib.dll (Windows)
    }
    public native int compute(int x, int y);
}
```

> **注意**：
> - C# DLL 不能直接通过 JNI 调用，需要先用 C/C++ 包装
> - JDK 22+ 推荐使用 **Foreign Function & Memory API**（`java.lang.foreign`）替代 JNI，无需编写本地代码
> - 动态库需放在 `java.library.path` 路径下

### Foreign Function API（JDK 22+，替代 JNI）

```java
// No native code needed - directly call C functions
import java.lang.foreign.*;
import java.lang.invoke.*;

Linker linker = Linker.nativeLinker();
SymbolLookup stdlib = linker.defaultLookup();
MethodHandle strlen = linker.downcallHandle(
    stdlib.find("strlen").orElseThrow(),
    FunctionDescriptor.of(ValueLayout.JAVA_LONG, ValueLayout.ADDRESS)
);
```
