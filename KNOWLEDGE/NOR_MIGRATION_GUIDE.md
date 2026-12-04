# LicheePi Zero 从 TF 启动迁移到 NOR 的原理与修改详解

记录日期：2026-11-27。

这次修改让加装 32 MiB MX25L25635E SPI NOR 的 LicheePi Zero with Dock 具备两种启动行为：连接 PC 时，先在 U-Boot 中提供 BOOT 和 USERDATA 两个 FAT 卷；PC 安全弹出两个卷后，继续从 NOR 启动 OpenWrt。没有主机完成 USB 配置时，等待窗口结束后尝试直接启动系统。

实现基于本仓库的 OpenWrt `v25.12.6`、U-Boot `2025.01` 和 Linux `6.12.112`。本文解释本次实际代码的职责和设计原因，不把旧实验记录中的补丁直接视作当前版本所必需的改动。操作命令、最终固件校验值和完整实测记录集中在 [NOR_BOOT.md](NOR_BOOT.md)，构建环境见 [BUILD_MEMORY.md](BUILD_MEMORY.md)。

源码链接均相对于本文件；命令和代码中的路径以仓库根目录为起点。

## 1 从目标效果拆解出四个问题

“让 OpenWrt 在 NOR 上运行”和“把 NOR 分区变成 USB 盘”涉及不同层次，不能只改一个启动参数。

| 问题 | 需要解决的内容 | 本次实现所在层 |
| --- | --- | --- |
| 芯片上电后如何执行代码 | Boot ROM 找到 SPL，SPL 初始化 DRAM 并加载 U-Boot | NOR 镜像布局、U-Boot SPL 配置 |
| U-Boot 如何取得内核 | 从 NOR 的 BOOT FAT 卷提取 `uImage`，传入正确的设备树和启动参数 | 新增 `norboot` 命令 |
| Linux 如何找到系统与数据 | 识别 SPI NOR、建立 MTD 分区、挂载 SquashFS/JFFS2 和 FAT | Linux DTS、OpenWrt 启动脚本 |
| PC 如何操作两个卷 | 提供 USB 设备模式，把扇区读写转换成 NOR 读擦写，并决定退出时机 | U-Boot USB gadget 和 NOR 存储适配 |

TF 卡本来就是一个带控制器的块设备。PC 和 U-Boot 按扇区读写时，卡内控制器替它们处理了 Flash 的许多细节。裸 SPI NOR 没有这个控制器，所以从 TF 迁移到 NOR 时，必须补上这部分适配。

这里“在 NOR 上运行”指启动代码、内核和根文件系统保存在 NOR，CPU 执行的内核仍被加载、解压到 DRAM；这次没有实现内核直接在 NOR 上执行的 XIP。

## 2 最终启动链与阶段分工

```mermaid
flowchart TD
    A[上电或复位] --> B[V3s Boot ROM]
    B --> C[NOR 中的 SPL]
    C --> D[初始化 64 MiB DRAM]
    D --> E[加载完整 U-Boot]
    E --> F[执行 norboot 并初始化 SPI NOR 和 USB]
    F --> G{5 秒窗口内主机完成 USB 配置}
    G -->|否| K[从 BOOT FAT 读取 uImage]
    G -->|是| H[向 PC 提供 BOOT 和 USERDATA 两个 LUN]
    H --> I{两个 LUN 都收到安全弹出}
    I -->|否| H
    I -->|是| J[完成最后状态应答并关闭 USB]
    J --> K
    K --> L[验证并启动 FIT 内核和 NOR 设备树]
    L --> M[挂载 SquashFS 和 JFFS2 overlay]
    M --> N[挂载 BOOT 和 USERDATA]
```

图中是正常流程。串口 Ctrl+C 也可结束 USB 等待；USB 初始化失败、Flash 不匹配或内核读取失败会留在 U-Boot，不会被统一当成“没有 PC”而直接启动。实体按键退出尚未实现。

这几个阶段不需要使用同一套驱动：SPL 只需要用最少的代码把 U-Boot 搬进 DRAM；完整 U-Boot 才需要 SPI Flash 驱动、FAT 和 USB gadget；Linux 再接管自己的 SPI NOR、MTD 和文件系统。因此，Linux DTS 写对了，并不能补救 SPL 无法加载 U-Boot 的问题。

## 3 为什么这样安排 32 MiB Flash

### 3.1 固定布局与三个不同的分区概念

| 区域 | 起始地址 | 长度 | 保存的内容 | PC 是否可见 |
| --- | --- | --- | --- | --- |
| bootloader | `0x00000000` | `0x00100000`，1 MiB | SPL 和完整 U-Boot | 否 |
| reserved | `0x00100000` | `0x00020000`，128 KiB | 预留，保持擦除态 | 否 |
| boot | `0x00120000` | `0x00600000`，6 MiB | FAT16，含 FIT 文件 `uImage` | BOOT 卷 |
| rootfs | `0x00720000` | `0x00800000`，8 MiB | SquashFS 和自动拆分的 JFFS2 overlay | 否 |
| userdata | `0x00f20000` | `0x010e0000`，16.875 MiB | FAT16，用户交换数据 | USERDATA 卷 |

所有边界按 `0x10000`，即 64 KiB 对齐。这与本次驱动实际采用的擦除粒度一致，擦除一个区域的边界块时不会顺带覆盖另一个区域。

这里存在三种容易混淆的“分区”：

1. **NOR 固定分区**：在 Linux 设备树中按物理地址划分整片 Flash。
2. **USB LUN**：PC 看到的逻辑存储单元。本次一个 LUN 对应一个 FAT 区域，USB LBA 0 映射到该区域的起点。
3. **OpenWrt overlay**：在 rootfs 区域内由 OpenWrt 根据 SquashFS 结束位置拆出的可写空间，不是 USERDATA。

PC 看到两个 FAT 卷，并不意味着整片 NOR 上存在一张包含所有区域的 MBR 分区表。本次每个 LUN 都直接从 FAT 引导扇区开始，也就是 FAT superfloppy。Linux 的固定分区来自设备树，不需要读取 MBR。

### 3.2 BOOT、rootfs 和 USERDATA 为什么分开

BOOT 使用 FAT，是为了让 Windows 能直接读取和替换内核文件。USERDATA 也使用 FAT，便于交换普通文件。

系统根目录使用 SquashFS 加 JFFS2 overlay，保留 OpenWrt 的常规运行方式。SquashFS 提供压缩只读系统，JFFS2 保存配置和运行期间的改动。把它们和 PC 可见数据卷分开，PC 对 USERDATA 的操作就不会直接改到 `/etc/config` 或系统程序。

这也解决了文件系统互操作问题：PC 不需要理解 JFFS2，Linux 也不必把 FAT 当作系统根目录来保存完整的 Unix 权限、链接和设备节点。

预留区暂时不承担环境变量保存。当前 `CONFIG_ENV_IS_NOWHERE=y`，U-Boot 环境来自编译默认值；串口临时 `setenv` 的修改不会自动跨重启保存。不能因为预留了 128 KiB，就认为 `saveenv` 已经可用。

## 4 在 OpenWrt 构建系统里新增独立 NOR 板型

### 4.1 保留 TF 板型，增加 NOR 板型

修改文件：[target/linux/sunxi/image/cortexa7.mk](../target/linux/sunxi/image/cortexa7.mk)。

新增设备名 `licheepi_licheepi-zero-dock-nor`，而原有 `licheepi_licheepi-zero-dock` 保持独立。两者硬件相近，但启动镜像、设备树和根文件系统定位方式不同。用两个板型表达差别，选择 NOR 时就能同时选中对应的 U-Boot 和整片镜像生成流程。

关键配置是：

```make
DEVICE_DTS := sun8i-v3s-licheepi-zero-dock-nor
DEVICE_DTS_DIR := $$(DTS_DIR)/allwinner
FILESYSTEMS := squashfs
IMAGES := nor-flash.bin.gz
IMAGE/nor-flash.bin.gz := lichee-nor | gzip
```

内核流水线还显式将新的 NOR DTB 嵌入 FIT：

```make
KERNEL := kernel-bin | gzip | fit gzip $$(KDIR)/image-sun8i-v3s-licheepi-zero-dock-nor.dtb
```

这里容易踩坑的是：**只创建 `.dts` 并填写 `SUNXI_DTS`，不等于新的 DTB 一定会被编译。** 当前实现通过 `DEVICE_DTS` 把新设备树纳入 OpenWrt 的设备树编译，再让 FIT 使用这一份产物。否则可能出现 U-Boot 能运行，但内核收到的仍是 TF 板型设备树的问题。

### 4.2 把板型关联到对应 U-Boot

修改文件：[package/boot/uboot-sunxi/Makefile](../package/boot/uboot-sunxi/Makefile)。

新增 `U-Boot/LicheePi_Zero_NOR`，设置：

```make
BUILD_SUBTARGET:=cortexa7
BUILD_DEVICES:=licheepi_licheepi-zero-dock-nor
```

并把 `LicheePi_Zero_NOR` 加到 `UBOOT_TARGETS`。这样构建系统会使用新增的 `LicheePi_Zero_NOR_defconfig`，将结果安装为该设备专用的 `u-boot-with-spl.bin`，供镜像生成器使用。

源码保存在包的 `src/` 和 `patches/` 中。`build_dir/` 是展开、打补丁和编译后的工作目录；只在里面改源码，后续重新 prepare 时修改就会消失。

### 4.3 将独立组件拼成整片 NOR 镜像

修改文件：[target/linux/sunxi/image/Makefile](../target/linux/sunxi/image/Makefile)。新增脚本：[gen_lichee_nor.py](../target/linux/sunxi/image/gen_lichee_nor.py)。

原 TF 流程会生成带磁盘分区的 SD 镜像。本次新增 `Build/lichee-nor`，将 U-Boot、内核 FIT、SquashFS 和主机侧 `mkfs.fat`、`mcopy` 路径传给 Python 脚本。

脚本按以下顺序生成镜像：

1. 分配恰好 32 MiB 的缓冲区，初值全部是 `0xff`，与 NOR 擦除态一致。
2. 检查 SPL 的 `eGON.BT0` 标识及 U-Boot 总长度，将 SPL/U-Boot 组合文件放到偏移 0。
3. 检查 SquashFS 标识 `hsqs` 和长度，将 rootfs 放到 `0x720000`。至少保留 1 MiB 给 overlay。
4. 创建指定大小的 FAT16 卷：`mkfs.fat -F 16 -s 1 -n BOOT`，将 FIT 用 `mcopy` 复制为 `uImage`。
5. 创建空的 USERDATA FAT16 卷，将两卷分别放入预定区域。
6. 输出原始镜像，再由 OpenWrt 流水线 gzip 压缩。

因此，`.bin.gz` 解压后是整片 NOR 的内容，并不是“可以拖进 BOOT 的文件”。BOOT 中的 `uImage` 只是整片镜像的一部分。脚本的容量检查也让 rootfs 或内核变大时在构建期失败，避免静默覆盖下一分区。

## 5 SPL 与完整 U-Boot 分别需要什么

### 5.1 启动镜像的两个偏移

本次实板使用的 NOR 镜像结构为：

```text
NOR 0x00000000   SPL，含 eGON.BT0 头
NOR 0x00008000   完整 U-Boot 的 legacy image 头及载荷
```

完整组合文件由 U-Boot 构建系统生成，镜像脚本将其原样放到 NOR 起点。校验脚本会检查 SPL 校验和，以及 `0x8000` 处 U-Boot 头和载荷的 CRC。

这与此前 TF 镜像中 SPL 位于整卡 8 KiB 偏移的安排不同。启动介质变化后，不能直接把 TF 整卡镜像从 NOR 地址 0 写入，并期待里面的所有偏移仍然正确。

### 5.2 NOR 专用 defconfig 的职责

新增文件：[LicheePi_Zero_NOR_defconfig](../package/boot/uboot-sunxi/src/configs/LicheePi_Zero_NOR_defconfig)。

| 配置组 | 本次关键选项 | 作用与原因 |
| --- | --- | --- |
| SoC 和 DRAM | `MACH_SUN8I_V3S`、`DRAM_CLK=360` | 沿用 V3s 板级基础，SPL 初始化 DRAM |
| SPL 从 SPI 加载 | `SPL_SPI_SUNXI=y` | 让 SPL 从 NOR 加载完整 U-Boot |
| 完整阶段访问 NOR | `SPI`、`DM_SPI`、`SPI_SUNXI`、`MTD`、`SPI_FLASH`、`DM_SPI_FLASH`、`SPI_FLASH_MACRONIX` | 让完整 U-Boot 可以探测和读擦写这颗 Macronix NOR |
| 启动入口 | `USE_BOOTCOMMAND=y`、`BOOTCOMMAND="norboot"`、`BOOTDELAY=2` | 自动进入新增启动流程，保留串口中断窗口 |
| 内核文件访问 | `BLKMAP`、`CMD_FAT` | 把 RAM 中的 BOOT 镜像作为块设备供 FAT 驱动读取 |
| 串口维护 | `CMD_SF`、`CMD_NORBOOT` | 提供 Flash 命令及本次自定义命令 |
| USB 设备模式 | `USB_MUSB_GADGET`、`PHY_SUN4I_USB`、`USB_GADGET_DOWNLOAD`、`CMD_USB_MASS_STORAGE` | 初始化 USB PHY、控制器和大容量存储功能 |
| USB 驱动接口选择 | 关闭 `DM_USB_GADGET` | 适配本版本 sunxi MUSB 仍采用的 legacy gadget API |
| 环境保存 | `ENV_IS_NOWHERE=y` | 使用编译默认环境，暂不增加 NOR 环境区擦写逻辑 |

SPL 的精简 SPI 加载器和完整阶段的 SPI Flash 驱动是两套职责不同的路径。只打开 `SPL_SPI_SUNXI`，不能保证进入 U-Boot 后 `sf probe` 和 USB NOR 读写也能工作。

本次还明确启用了 `MTD`。如果缺少依赖，Kconfig 可能把手工写入的 `DM_SPI_FLASH` 或依赖命令裁掉；要查看编译目录生成的 `.config`，不能只看输入的 defconfig。

旧实验可能需要补 SPL SPI 或 BLKMAP 的代码，但本次 U-Boot 2025.01 已有相关基础支持，不需要重复加入旧版本补丁。版本不同，应该重新确认缺的是功能、配置，还是调用方式。

## 6 两份设备树为什么都要改

U-Boot 和 Linux 分别读取自己构建使用的设备树。它们源文件名称可以相同，但文件位置和实际使用者不同。

### 6.1 U-Boot 设备树

新增文件：[U-Boot NOR DTS](../package/boot/uboot-sunxi/src/arch/arm/dts/sun8i-v3s-licheepi-zero-dock-nor.dts)。

它包含原来的 Dock DTS，再覆盖或补充：

- 新的 `model` 和首个 `compatible`：`licheepi,licheepi-zero-dock-nor`。
- `spi0` alias，明确 SPI 总线编号。
- 启用 `spi0`，在片选 0 定义 `jedec,spi-nor`，SPI 最高频率设为 25 MHz。
- 将 `usb_otg` 设为 `peripheral`，因为此时 PC 是主机，板子是 USB 设备。

U-Boot 中具体的区域限制来自 `nor_storage.h` 和 `norboot.c`，没有依赖解析 Linux 的固定分区表来构造 LUN。

### 6.2 Linux 设备树

新增文件：[Linux NOR DTS](../target/linux/sunxi/files/arch/arm/boot/dts/allwinner/sun8i-v3s-licheepi-zero-dock-nor.dts)。

除了启用 SPI NOR 和 peripheral 模式，它还通过 `fixed-partitions` 定义五个区域，供 Linux MTD 子系统建立分区。`bootloader` 和 `reserved` 标为 `read-only`。

`jedec,spi-nor` 让驱动按芯片标识识别 NOR。本次并没有为 MX25L25635E 新写一套 Linux Flash 驱动；现有驱动已经可以处理这颗器件，工作重点是启用硬件节点、提供正确布局和处理启动协议。

新 `compatible` 还是 OpenWrt 脚本识别 NOR 板型的依据：挂载脚本和升级保护都只匹配这个名称，避免影响原来的 TF 板型。

## 7 32 MiB 寻址与重启为什么有关

### 7.1 三字节地址只能覆盖 16 MiB

三字节地址共 24 位，可表示的字节地址范围是：

```text
0x000000 ～ 0xffffff，共 2^24 字节 = 16 MiB
```

本板 NOR 为 32 MiB，USERDATA 从 `0xf20000` 开始并延伸到 `0x2000000`。只在 Flash 前部测试内核读写，不能证明 USERDATA 上半部分能正确访问。

本次针对这颗芯片采用地址模式切换：`B7` 进入四字节地址模式，`E9` 退出。`norboot` 同时检查 Flash 名称、32 MiB 容量和驱动的 `addr_width == 4`，不把这套策略自动套到其他型号。

### 7.2 CPU 复位不等于 Flash 断电复位

当 CPU 被 RST 拉低时，NOR 可能仍保持供电，也可能保持此前的四字节地址模式。随后 Boot ROM/SPL 如果按三字节读协议访问它，双方对命令后面的地址长度理解不一致，启动就可能失败。

所以寻址问题不只表现为“16 MiB 以上数据不对”，也可能表现为“冷上电能启动，软件重启或按复位后不能启动”。这是一种需要排查的机制，不能据此直接认定旧固件当年的失败原因。

### 7.3 本次如何管理地址模式

在 [norboot.c](../package/boot/uboot-sunxi/src/cmd/norboot.c) 中，每次自定义 NOR 读写都遵守：

```text
进入四字节模式 → 使用 addr_width=4 的驱动完成操作 → 尝试退出四字节模式
```

操作结束回到三字节模式，降低 U-Boot 空闲时外部复位导致启动协议不匹配的机会。代码既检查实际操作结果，也检查退出模式的结果；退出失败不会向 USB 返回成功。

`flash->write_reg()` 已经过 SPI MEM API 管理总线访问，不需要在外面重复 claim/release。这是阅读底层接口契约后确定的调用方式。

Linux DTS 中的 `broken-flash-reset` 配合当前 SPI NOR 驱动，让正常重启路径恢复地址模式。它不能保证写入中强制复位也会执行清理，因为那时软件没有机会运行重启处理。本次已经验证正常 `reboot` 后能从 NOR 再启动，尚未验证写入中强制复位的恢复行为。

另外，手工执行的普通 `sf` 命令不经过 `nor_read()`、`nor_write()` 包装，不能把这些命令与自定义路径的地址模式管理混为一谈。

## 8 把裸 NOR 适配成 USB 扇区设备

### 8.1 为什么不能只执行一个普通 ums 命令

USB Mass Storage 向 PC 提供的是逻辑块读写。PC 会发出类似“从 LBA 100 读 8 个扇区”的请求，并不知道后面是 SD 卡、RAM 还是 SPI NOR。

U-Boot 普通 UMS 的常见后端是 MMC 等块设备；NOR 的 `sf` 接口则按字节地址读、按擦除粒度擦、再编程。打开 USB Mass Storage 选项只提供了 USB/SCSI 前端，还需要为 NOR 提供后端回调。

本次复用了 U-Boot 的 `struct ums` 和已有 Mass Storage 实现，定义两个 LUN，每个都有 `read_sector` 和 `write_sector`，逻辑扇区为 512 字节。USB 描述符、Bulk 传输和大部分 SCSI 命令继续交给原有实现。

### 8.2 从 LBA 换算到物理地址

对每个 LUN：

```text
物理地址 = 该 LUN 的 NOR 起点 + LBA × 512
读写长度 = 扇区数 × 512
```

例如 USERDATA 的 LBA 0 对应物理地址 `0xf20000`，不是 NOR 的地址 0。PC 无法通过这个 LUN 的合法 LBA 访问 bootloader 或 rootfs。

边界检查分两层：回调先检查起始扇区和数量；底层再验证区域必须精确等于 BOOT 或 USERDATA 的允许范围，并检查字节偏移和长度。偏移换算使用 64 位中间值，范围检查使用 `len <= size - offset` 的形式，避免简单相加溢出导致越界放行。

回调成功返回完成的扇区数，失败返回负的 `-EIO`。错误返回值属于前后端之间的接口契约，不能随意把内部的失败标志当作成功完成量传回去。

### 8.3 为什么改 512 字节要处理 64 KiB

NOR 编程可以将位从 1 写成 0；要把已有的 0 恢复成 1，需要擦除。擦除又会影响整个擦除块，而不是一个 USB 扇区。

新增 [nor_storage.h](../package/boot/uboot-sunxi/src/include/nor_storage.h) 实现了读取、合并、擦除、重写和校验：

```text
假设 PC 要覆盖某个 64 KiB 擦除块内的 512 字节：

1. 读出整个 64 KiB 到 scratch。
2. 比较要替换的 512 字节。
3. 内容相同：直接跳过擦写。
4. 内容不同：只修改 scratch 中对应位置。
5. 擦除原来的整个 64 KiB 块。
6. 把完整 scratch 写回。
7. 再读取整个块到 verify，与 scratch 比较。
8. 全部一致才返回成功。
```

如果直接擦块再只写 PC 提交的 512 字节，该块里其余文件和 FAT 元数据就会被清空。先读出并保留未修改部分，是让扇区接口适配大擦除块的关键。

跨擦除块的请求会拆成多次循环。例如从一个块的倒数 512 字节开始写入 1024 字节，需要分别处理两个块，并分别保留两边未修改的数据。

本次分配两个 64 KiB 缓冲区，合计 128 KiB，用于合并和校验；没有为两个 LUN 常驻分配接近 23 MiB 的完整快照。

### 8.4 同步写入带来的收益和代价

本实现对修改块完成读回校验后才返回成功。USB MODE SENSE 中也在 NOR 启动模式下取消声明写缓存，使设备呈现的缓存属性与后端同步策略一致。

这样退出时不必再把整卷从 RAM 写回 NOR，但不代表一次文件复制具有掉电原子性。一次文件操作可能更新多个 FAT 扇区和多个擦除块；中途断电仍可能留下不完整的文件系统。

小写入还会产生明显的写放大：理想化地看，只改 512 字节却重写 64 KiB，数据量就是 128 倍。跳过相同内容减少了无效擦写，但没有实现 FTL、磨损均衡或事务日志，因此适合维护和少量文件交换，不适合作为高频写入的普通 U 盘。

Linux 侧则通过内核已有的 `mtdblock` 路径挂载 FAT，不调用这份 U-Boot C 代码。两个阶段的底层实现不同，但都要承担裸 Flash 缺少普通磁盘控制器的限制。

## 9 USB 主机检测与安全退出策略

### 9.1 用 USB 配置完成状态判断主机

板子只有 USB 供电，充电器和 PC 都能提供 VBUS；看到 5 V 不能区分两者。因此本次在 gadget 完成配置的路径设置 `configured=true`。

策略定义在 [ums_boot_policy.h](../package/boot/uboot-sunxi/src/include/ums_boot_policy.h)：

```text
没有配置完成且达到 5000 ms：结束等待，尝试启动 Linux。
已经配置完成：不再因这个 5 秒计时退出，保持存储模式。
```

这表示检测条件是“主机成功配置了本设备”。如果 PC 枚举太慢、驱动异常或线路有问题，未在窗口内完成配置，也可能走超时启动。5 秒是可调整的策略值，不是物理上精确识别所有 PC 和充电器的保证。

USB 超时检查放进底层等待循环，而不是只放在最外层 `while`。否则底层长期等待一个 USB 请求，外层就没有机会检查超时。

### 9.2 为什么必须两个 LUN 都弹出

一个 USB 设备有两个卷，PC 可能先弹出其中一个。若收到任意一次 STOP 就结束 USB，另一个卷可能仍有未完成的文件操作。

本次只把 SCSI START STOP UNIT 中 `LoEj=1`、`Start=0` 视为弹出，即低两位等于二进制 `10`。单纯 `Start=0` 并不等于安全弹出。

用位图记录结果：

```text
初始：                  ejected = 00
BOOT 弹出：             ejected = 01，继续等待
USERDATA 随后弹出：     ejected = 11，准备退出
```

顺序可以相反。代码还尊重 `prevent_medium_removal`：主机禁止移除时不接受弹出；已经弹出的 LUN 对需要介质的命令报告“介质不存在”，避免它在等待另一卷期间又被正常读写。

这些改动保存在 [300-licheepi-zero-nor-usb-boot.patch](../package/boot/uboot-sunxi/patches/300-licheepi-zero-nor-usb-boot.patch)。通过 `fsg_set_boot_mode()` 显式开启本次策略，普通 UMS 路径保留原有退出行为。

### 9.3 收到弹出后也不能立即拔掉 gadget

USB Mass Storage 的一次 Bulk-Only 命令有命令阶段、可选数据阶段和状态阶段。设备收到弹出命令后，还必须把最后的 CSW 状态回复交给 PC。

所以本次退出还检查 Mass Storage 状态已空闲，并且各 IN 请求不再忙。否则可能出现“板子已经启动 Linux，Windows 却报告弹出失败”的现象。

Windows 的 Shell `InvokeVerb("Eject")` 又是另一层异步动作：调用返回不等于主机已经向设备成功完成弹出。本次第二轮测试中，USERDATA 第一次调用后仍存在，再试一次才真正退出。判断成功要看卷状态和板端后续日志。

### 9.4 USB 唯一供电对交互方式的影响

拔线会直接断电，不能作为“退出 U 盘后继续启动”的正常操作。因此当前出口是两个卷安全弹出，或者维护时使用串口 Ctrl+C。Ctrl+C 不会替 Windows 刷新尚未提交的文件缓存，使用前应结束 PC 文件操作并完成安全处理。

USB 描述符也随之调整：NOR 方案移除原来的 SELFPOWER 声明，并配置 `USB_GADGET_VBUS_DRAW=500`，让设备声明符合总线供电的使用方式。这是描述符配置，不是通过软件把硬件电流固定到 500 mA。

S2 的 RST 控制是复位工具，不是上述“按键继续启动”的实现。真正的实体按键出口仍需要选择目标 GPIO 或 ADC 按键，并在 U-Boot USB 等待循环中加入检测。

## 10 实板 USB 初始化为什么连续踩了两个坑

这部分是本次最有代表性的版本适配问题，相关修正在 `norboot.c` 的 `usb_window()`。

### 10.1 现象一 控制器没有初始化

最初代码沿用通用入口 `udc_device_get_by_index()`，编译通过，但实板出现：

```text
Controller uninitialized
g_dnl_register 返回 -6
```

追踪本版本代码发现，关闭 `DM_USB_GADGET` 时，这个入口只经过弱实现 `board_usb_init()`，没有真正 probe sunxi MUSB 设备。注册 Mass Storage 功能时，底层控制器仍没有准备好。

### 10.2 现象二 打开 DM gadget 仍然没有设备

随后尝试启用 `CONFIG_DM_USB_GADGET=y`，得到：

```text
No USB device found
返回 -19
```

原因是 U-Boot 2025.01 的 sunxi MUSB 虽然有 Driver Model 设备节点，但 gadget 部分仍走 legacy MUSB 注册接口，没有与这个选项匹配的完整 DM gadget ops。驱动“使用了 DM”不等于驱动的所有子功能都已经迁移到同一套 DM API。

### 10.3 最终修正 保留 legacy gadget 并显式 probe

最终保持 `DM_USB_GADGET` 关闭，并使用：

```c
ret = uclass_get_device(UCLASS_USB_GADGET_GENERIC, 0, &udc);
```

这个调用找到并 probe 对应的 DM 设备，sunxi MUSB 在 probe 中完成 legacy gadget 注册，随后 `fsg_init()` 和 `g_dnl_register("usb_dnl_ums")` 才有可用的控制器。

USB 结束后用 `device_remove(udc, DM_REMOVE_NORMAL)` 关闭控制器。Kconfig 还为新增命令加上 `!DM_USB_GADGET` 依赖，避免后续无意开启不兼容组合。

另一处配置坑是 V3s 默认没有打开 `PHY_SUN4I_USB`。显式启用后才会带出合适的 sunxi MUSB 和 PIO 路径；仅选 USB gadget 而缺少平台依赖，曾编译到不适用的 DMA 分支并报相关函数缺失。

这一轮排错的顺序是：确认设备树有节点，再确认驱动绑定，再确认 probe 是否执行，最后确认前端注册。Windows 没有出现盘符时，不应立刻把原因归到 FAT 格式或 Flash 数据。

## 11 退出 USB 后怎样从 FAT 启动内核

实现入口仍在 [norboot.c](../package/boot/uboot-sunxi/src/cmd/norboot.c) 的 `load_kernel()`。

### 11.1 读取 BOOT 到 RAM 再复用 FAT 驱动

本次没有再实现一套直接从 SPI NOR 解析 FAT 的代码，而是：

```text
从 NOR 读取整个 BOOT 6 MiB 到 0x41000000
    ↓
blkmap_create_ramdisk 创建临时 RAM 块设备
    ↓
fs_set_blk_dev 选择该设备的 FAT 文件系统
    ↓
取得 uImage 大小并检查不超过 BOOT 容量
    ↓
fs_read 将 uImage 读到 0x42000000
    ↓
销毁临时 blkmap，再执行 bootm 0x42000000
```

这里读取 BOOT 快照的目的是给现成 FAT 代码提供块设备。它只在启动内核前使用；USB 存储阶段的写入仍是前面介绍的同步 NOR 回调，没有改成延迟写回整卷。

`struct blkmap` 保存在设备的 platform data，所以必须 `dev_get_plat(map)`。最初若按 private data 的习惯使用 `dev_get_priv()`，拿到的就不是这个结构。不能仅从结构名称猜它放在哪个 DM 数据区，要核对驱动定义。

### 11.2 RAM 地址按用途规划

| 用途 | 本次地址或范围 | 说明 |
| --- | --- | --- |
| 实板 DRAM | `0x40000000` 到 `0x44000000`，末端不包含 | 64 MiB |
| 解压后的 Linux 起始位置 | `0x40008000` | FIT 中的内核加载与入口地址 |
| 启动时的 BOOT 快照 | `0x41000000` 到 `0x41600000` | 6 MiB |
| 启动时的 FIT 文件 | 从 `0x42000000` 开始，限制在 6 MiB 内 | 供 bootm 读取 |
| FEL 刷写时的整片数据 | `0x40800000` 到 `0x42800000` | 32 MiB；这是刷写阶段，不与 Linux 启动缓冲同时使用 |

U-Boot 自身重定位在 DRAM 高地址。刷写时先检查 `bdinfo` 和 RAM 区间，再选择载荷地址；上表针对本板和这次构建，不能无条件用于换了 DRAM 容量或 U-Boot 布局的板子。

### 11.3 uImage 的文件名与文件格式是两件事

BOOT 中的文件虽然叫 `uImage`，本次内容是 FIT：包含 gzip 压缩内核、NOR DTB、配置节点和完整性哈希。`bootm` 根据 FIT 取得加载地址和设备树，校验后启动。

FIT 中的 CRC/SHA 哈希在本次用于发现传输或存储损坏，没有配置签名认证；不能把它理解为阻止他人替换内核的安全启动。

设置的启动参数为：

```text
console=ttyS0,115200 root=/dev/mtdblock3 rootfstype=squashfs rootwait
```

原来 TF 的 PARTUUID 或 MMC 根分区在这里不再合适。当前固定布局中 `mtd3` 是 rootfs，因此指定 `/dev/mtdblock3`；若将来在它前面插入新 MTD 分区，需要同步修改此参数。数据卷的挂载脚本则按名称查找，不依赖固定的 `mtd5`。

## 12 Linux 根文件系统与数据卷的接管

### 12.1 SquashFS 加 JFFS2 overlay

当前 DTS 定义五个固定区域，Linux 识别 rootfs 中的 SquashFS 后，又自动拆出 `rootfs_data`。本次实板为：

```text
mtd0  bootloader
mtd1  reserved
mtd2  boot
mtd3  rootfs
mtd4  rootfs_data
mtd5  userdata
```

因此，不能按“五个固定分区”推断 USERDATA 一定是 `mtd4`。`rootfs_data` 的出现会影响后续编号。

SquashFS 实际长度约 2.8 MiB，8 MiB rootfs 区域剩余部分经对齐后形成约 5.3 MiB 的 overlay；本次初始可用约 4.9 MiB。这个值来自板上挂载结果，随着软件包数量变化会改变。

首次启动时，OpenWrt 先使用 tmpfs overlay，再初始化 JFFS2 并迁移内容。本次约 36 秒才完成切换。刚看到 shell 时没有 `/dev/mtdblock4 on /overlay`，不一定说明 DTS 或 Flash 驱动失败；应结合 `mount_root`、JFFS2 日志及后台初始化进程判断。

### 12.2 自动挂载 BOOT 和 USERDATA

新增文件：[target/linux/sunxi/base-files/etc/init.d/nor-data](../target/linux/sunxi/base-files/etc/init.d/nor-data)。

脚本只匹配 NOR 板型，启动序号为 95，停止序号为 10。它从 `/proc/mtd` 按 `"boot"`、`"userdata"` 名称找到对应编号，再挂载：

```text
BOOT       → /boot          vfat，ro,noatime
USERDATA   → /mnt/userdata  vfat，rw,noatime,sync
```

BOOT 在 Linux 中默认只读，减少运行期间误修改内核的机会；USERDATA 可供应用读写。`sync` 减少 Linux 文件系统延迟写回，但不能提供 FAT 事务或磨损均衡。停止时脚本尝试卸载两个卷。

U-Boot USB 模式结束后才启动 Linux，因此本次没有让 PC 与运行中的 Linux 同时挂载同一份 FAT。若未来要在 Linux 运行期间重新导出 USB 存储，必须另行处理卸载、同步和所有权交接，不能直接复用本次的阶段假设。

### 12.3 阻止沿用 TF 的 sysupgrade 路径

修改文件：[target/linux/sunxi/base-files/lib/upgrade/platform.sh](../target/linux/sunxi/base-files/lib/upgrade/platform.sh)。

在镜像检查与实际升级入口识别 NOR 板型并拒绝继续。原 sunxi 升级流程按磁盘和分区操作，不能直接用于这份固定布局的裸 NOR factory。

当前完整更新使用 FEL/U-Boot 写入 factory。PC 替换 BOOT 的 `uImage` 只会更新内核和设备树，不会更新 rootfs 中的模块和用户空间，不能当成通用整机升级方式。

## 13 FEL 烧录与 S2 自动化调试的思路

### 13.1 先建立不依赖旧固件的恢复路径

S2 接线为 37 到 MISO、38 到 RST、39 到目标 UART0 RX、40 到目标 UART0 TX。GPIO 只拉低或高阻释放，串口使用 115200。

本板已验证：RST 拉低期间将 MISO 拉低，再释放复位并保持 MISO 一段时间，可让板子进入 FEL。它不依赖 NOR 上已有 U-Boot 正常工作，因此可以恢复烧坏启动区的测试板。

FEL 是芯片 Boot ROM 的 USB 通信方式；UMS 是本次 U-Boot 提供的大容量存储方式。两者不是同一功能。本次 FEL 标识是 `1f3a:efe8`，U-Boot UMS 为 `1f3a:1010`，操作系统也按不同设备状态处理它们。

### 13.2 为何借助 RAM U-Boot 写 NOR

核对所用 sunxi-tools 源码后发现，其 SPI 读写路径使用三字节地址。32 MiB 全片操作不能只看容量参数够大，就假定它能正确寻址。

本次真正刷写采用：

```text
进入 FEL
    ↓
向 RAM 装入本次 SPL/U-Boot 和整片 factory 数据
    ↓
从 RAM 启动 U-Boot，中断自动启动
    ↓
核对数据 CRC、识别 Flash
    ↓
使用 U-Boot sf update 写入 NOR
    ↓
sf read 读回并核对全片及上下半片 CRC
```

这样烧录路径复用已经能识别该芯片和四字节寻址的 U-Boot SPI Flash 驱动。初次全片刷写约 202 秒；后续只修 USB 初始化时，仅重写首 1 MiB 启动区，避免反复写整片。

另保存了 [lichee-sunxi-tools-read4.patch](../scripts/lichee-sunxi-tools-read4.patch)，用于特定 JEDEC `c2 20 19` 芯片的四字节读取，并禁用该本地工具的 `spiflash-write`。它是调试工具补丁，不参与 OpenWrt 固件构建，也不是通用 sunxi-tools 上游修改。

### 13.3 串口自动化为什么使用常驻服务

Windows 保留 S2 的 COM29 控制口和 COM30 串口桥，FEL 设备通过 USBIPD 转发给 WSL。本机直接 `usbipd attach --wsl` 的辅助挂载失败，因此使用安装包自带的 Linux usbip 客户端连接，细节见操作记录。

WSL 启动 Windows 程序又遇到间歇性超时，反复开关串口也容易错过 SPL 日志。因此新增常驻 Windows S2 服务，保持两个串口打开，持续采集 UART；WSL 通过本地 JSON 请求文件发送复位、串口命令等动作。

相关文件为 [lichee-s2-service.py](../scripts/lichee-s2-service.py)、[lichee-s2-request.py](../scripts/lichee-s2-request.py)、[lichee-s2.py](../scripts/lichee-s2.py) 和 [lichee-s2-wiring.json](../scripts/lichee-s2-wiring.json)。这些脚本是本机调试配套，COM 号、Windows 路径和 USB busid 换机器后要重新核对，不是板端固件的一部分。

## 14 怎样证明每一层确实工作

“make 成功”“有盘符”“能进 Linux”各自只能证明部分问题。本次采用分层验证，让失败位置更容易判断。

| 层次 | 验证方式 | 这项结果可以说明什么 |
| --- | --- | --- |
| 构建集成 | 完整 make 返回 0，检查最终配置和产物 SHA-256 | 包依赖与镜像生成流程完成 |
| 镜像布局 | 检查 SPL、U-Boot CRC、FAT16、FIT 哈希及内嵌 NOR DTB、SquashFS | 镜像内部结构与预定布局相符 |
| NOR 写适配 | 主机模拟 NOR，检查跨块保留、边界、上半片、重复写跳过及失败传播，运行 ASan/UBSan | 存储算法在这些输入和错误条件下符合契约 |
| USB 策略 | 检查超时、两个 LUN 弹出和计时器回绕 | 退出策略的逻辑符合预期 |
| 物理写入 | 从板上 Flash 读回全片和上下 16 MiB 的 CRC | 本次传入数据确实被写到正确位置 |
| USB 实机 | Windows 两卷枚举，BOOT 文件写读，USERDATA 跨 16 MiB 的 2 MiB 文件哈希 | USB 前端、NOR 后端和四字节寻址能协同工作 |
| 退出与启动 | 只弹出一个卷继续等待，两个卷弹出后看到 FIT 启动与 OpenWrt shell | PC 操作能够驱动预期启动切换 |
| 持久化与重启 | Linux reboot 后出现 SPI 启动，overlay 标记和用户文件哈希仍正确 | 正常重启链路与对应存储持久化通过 |

镜像检查实现见 [check-lichee-nor.py](../scripts/check-lichee-nor.py)，算法测试见 [nor_storage_test.c](../package/boot/uboot-sunxi/tests/nor_storage_test.c) 和 [ums_boot_policy_test.c](../package/boot/uboot-sunxi/tests/ums_boot_policy_test.c)。

最终 factory 中的 U-Boot、rootfs 区域和 FIT 已与实际刷入的对应内容核对。板上后续有测试文件和初始化后的 overlay，所以当前全片内容不会再等于空白 factory，这不代表烧写错误。

物理断电冷启动、仅充电器供电的超时启动、写入中断电或强制复位恢复尚未实测。正常 `reboot` 成功和 RST 脉冲成功都不能替代这些测试。实体按键退出也尚未接入。

## 15 按源码职责回看全部改动

| 文件或目录 | 本次改动 | 阅读时关注的问题 |
| --- | --- | --- |
| [cortexa7.mk](../target/linux/sunxi/image/cortexa7.mk) | 新增独立 NOR 设备及 NOR FIT、factory 流水线 | menuconfig 的目标怎样对应产物 |
| [sunxi image Makefile](../target/linux/sunxi/image/Makefile) | 新增 `Build/lichee-nor` | 内核、rootfs 和 U-Boot 怎样送进镜像生成器 |
| [gen_lichee_nor.py](../target/linux/sunxi/image/gen_lichee_nor.py) | 拼装 32 MiB 镜像、生成两卷、检查尺寸 | 磁盘镜像与原始 Flash 镜像的差别 |
| [uboot-sunxi Makefile](../package/boot/uboot-sunxi/Makefile) | 增加 NOR U-Boot 构建变体 | OpenWrt 板型怎样选择对应 defconfig |
| [NOR defconfig](../package/boot/uboot-sunxi/src/configs/LicheePi_Zero_NOR_defconfig) | SPI SPL、SPI Flash、FAT、BLKMAP、USB、norboot 配置 | 两阶段驱动需求及 Kconfig 依赖 |
| [U-Boot NOR DTS](../package/boot/uboot-sunxi/src/arch/arm/dts/sun8i-v3s-licheepi-zero-dock-nor.dts) | 启用 NOR 与 USB 设备模式 | 控制器如何被驱动找到 |
| [norboot.c](../package/boot/uboot-sunxi/src/cmd/norboot.c) | NOR 回调、双 LUN、USB 窗口、加载 FAT 内核 | 把各个已有子系统串成启动流程 |
| [nor_storage.h](../package/boot/uboot-sunxi/src/include/nor_storage.h) | 区域限制、读改擦写和校验 | NOR 与扇区语义如何衔接 |
| [ums_boot_policy.h](../package/boot/uboot-sunxi/src/include/ums_boot_policy.h) | 无主机超时及全部 LUN 弹出判定 | 把可独立测试的策略与硬件分开 |
| [U-Boot 300 补丁](../package/boot/uboot-sunxi/patches/300-licheepi-zero-nor-usb-boot.patch) | 命令接入、FSG 状态与缓存属性、USB 供电描述符 | 原有 USB 栈需要哪些小范围扩展 |
| [Linux NOR DTS](../target/linux/sunxi/files/arch/arm/boot/dts/allwinner/sun8i-v3s-licheepi-zero-dock-nor.dts) | NOR 节点、固定分区、重启属性 | Linux 如何知道 Flash 布局 |
| [nor-data](../target/linux/sunxi/base-files/etc/init.d/nor-data) | 按 MTD 名称挂载两个 FAT 卷 | 避免动态分区编号造成挂载错误 |
| [platform.sh](../target/linux/sunxi/base-files/lib/upgrade/platform.sh) | 拒绝使用原 TF 升级流程处理 NOR | 启动支持与升级支持是不同工作 |
| [存储测试](../package/boot/uboot-sunxi/tests/nor_storage_test.c) 和 [策略测试](../package/boot/uboot-sunxi/tests/ums_boot_policy_test.c) | 在主机模拟边界和错误 | 怎样在刷板前定位算法问题 |
| [镜像检查脚本](../scripts/check-lichee-nor.py) | 静态校验整片结构和 FIT | 怎样检查“编译完成但镜像不对” |
| `scripts/lichee-s2*` 与 `scripts/lichee-sunxi-tools-read4.patch` | 本机硬件控制、串口和 FEL 辅助 | 固件代码之外如何建立稳定调试环境 |

建议先读镜像生成器和两份 DTS，建立地址地图；再读 `nor_storage.h` 理解读写契约；随后读 `norboot.c` 的主入口、USB 和内核加载；最后读 USB 补丁和策略测试，理解异步事件怎样转变为启动条件。

## 16 继续修改时需要一起维护的约定

### 16.1 如果调整分区大小

分区地址目前在几个职责不同的位置表达，需要同步维护：

1. `gen_lichee_nor.py` 中的镜像拼装常量。
2. Linux NOR DTS 的 `reg`。
3. `nor_storage.h` 的区域常量与允许范围。
4. `check-lichee-nor.py` 对预期布局的检查，以及相关测试。
5. 若改变 rootfs 之前的分区数量，还需核对 `norboot.c` 的 `root=/dev/mtdblock3`。

所有边界继续按实际擦除粒度对齐。随后重新生成并校验镜像、完整构建，再做实板验证；仅调整设备树，不会自动搬迁已经写入 NOR 的内容。

### 16.2 如果改成其他 Flash 或更大内核

换芯片要重新确认 JEDEC、容量、擦除粒度、四字节寻址方式和复位行为；当前代码刻意限制 MX25L25635E，不能只删除型号检查就认为完成移植。

增加软件包会压缩 overlay 空间，扩大内核会消耗 BOOT 空间。继续加功能时应同时检查镜像生成器的容量限制、`load_kernel()` 的文件大小限制和 RAM 地址区间，避免只看 Flash 剩余容量。

### 16.3 如果希望成为长期使用的产品功能

目前最需要补的是掉电恢复、FAT 擦写寿命评估、可靠的整机升级流程，以及真实按键交互。双卷 USB 功能已经通过本板测试，但它仍建立在同步擦写裸 NOR 的简单存储模型上。后续设计应从使用频率和可接受的数据丢失范围出发，再决定是否增加事务、冗余镜像或其他存储方案。
