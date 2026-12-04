# LicheePi Zero Dock：32 MiB MX25L25635E NOR 启动

本文保存构建、操作和实测记录。设计原因与源码讲解见 [NOR_MIGRATION_GUIDE.md](NOR_MIGRATION_GUIDE.md)。源码路径和命令默认以仓库根目录为起点。

本地新增板型：`LicheePi Zero with Dock (V3s, MX25L25635E NOR)`，配置符号为
`CONFIG_TARGET_sunxi_cortexa7_DEVICE_licheepi_licheepi-zero-dock-nor`。
它与原来的 TF 卡板型分开。用户旧实验记录已阅读；本文以本次源码实现为准。

2026-11-27 验证：修正实板 USB 初始化后，完整 `make` 返回 0。压缩 factory 镜像为 7,471,607 字节，解压恰好 32 MiB；SHA-256 为 `eb264afdd6f3cc68e951041a5b76b37bb9d83267b69730f11f202e0a66d2d01e`。存储与 USB 策略测试（ASan/UBSan）、镜像检查脚本、两卷 `fsck.fat -n`、输出目录全部 SHA-256 检查均通过。已通过 FEL/U-Boot 刷写实板，Windows 双卷读写、安全弹出及 NOR 启动 Linux 均已实际验证，细节见文末。

> 2026-12-04：默认启动行为已修改为直接进入 Linux USB 网卡；下文的双卷流程改为手动执行 `norboot ums`。本次网络功能的构建和实板状态见 [USB_NETWORK.md](USB_NETWORK.md)，此前存储实测记录保留供恢复使用。

## 启动和退出 USB 模式

板子只有 USB 供电，**不要靠拔线切换启动**。

默认上电直接从 NOR 启动 OpenWrt 并提供 USB 管理网卡，地址 `192.168.7.1`。以下为手动存储维护流程：

1. 上电进入 SPL/U-Boot，串口为 UART0、115200 8N1；自动启动前中断进入命令行，执行 `norboot ums`。
2. `norboot ums` 尝试 USB 枚举，等待窗口为 5 秒。普通充电器没有主机枚举，超时后读取 NOR 内核并启动 OpenWrt。
3. 主机完成 USB 配置后，保持 USB 存储模式，暴露 `BOOT` 和 `USERDATA` 两个 FAT16 存储单元。
4. 在 PC 上保存修改，安全弹出**两个盘**（或者弹出整个设备，要求操作系统向两个 LUN 发出 eject）。收到两个 LUN 的 SCSI LoEj=1、Start=0 后退出 USB 并启动 OpenWrt。单独 STOP、START 或只弹出一个盘都不会触发启动。
5. 串口 Ctrl+C 也可退出存储模式并继续启动；使用前先停止 PC 文件操作并弹出卷。实体 GPIO/ADC 按键尚未接入，需确认实际接线后实现。

这是根据 USB 配置完成状态判断 PC，不是把 USB VBUS 电压当作 PC 连接信号。USB 控制器或连接报错时留在 U-Boot；没有主机枚举超时、正常弹出和串口退出才尝试启动 Linux。
若等待窗口内 PC 尚未完成枚举，板子会直接启动 Linux；可在串口中断自动启动后手动执行 `norboot ums` 重试。

## Flash 布局

全部边界按 64 KiB 对齐，总长度 `0x02000000`，共 32 MiB。

| 区域 | 偏移 | 长度 | PC 可见 | 用途 |
| --- | --- | --- | --- | --- |
| bootloader | `0x00000000` | 1 MiB | 否 | SPL + U-Boot，Linux 只读 |
| reserved | `0x00100000` | 128 KiB | 否 | 预留，当前 U-Boot 不保存环境变量 |
| boot | `0x00120000` | 6 MiB | BOOT | FAT16，包含 FIT 文件 `uImage` |
| rootfs | `0x00720000` | 8 MiB | 否 | SquashFS + 自动拆分的 JFFS2 overlay |
| userdata | `0x00f20000` | 16.875 MiB | USERDATA | 独立 FAT16 数据卷 |

每个 USB 存储单元直接呈现 FAT 卷，没有 MBR。不要在 PC 上修改分区表或把整个固件文件拖进 BOOT 当成刷机。`uImage` 必须是此 NOR 板型生成、包含 NOR 分区设备树的 FIT。
通过 USB 替换 `uImage` 只更新内核和设备树，不会更新 rootfs；避免混用不同版本的内核、模块和根文件系统。

OpenWrt 启动后按 MTD **名称**寻找分区，将 BOOT 只读挂载到 `/boot`，USERDATA 同步读写挂载到 `/mnt/userdata`，避免 rootfs_data 自动拆分造成 MTD 序号变化。Linux 与 U-Boot 不会同时向 PC 导出卷。
当前明确拒绝此板型的 `sysupgrade`，防止误走 sunxi 的 TF 卡升级流程；完整更新使用 NOR factory 镜像。

## 写入方式和边界

NOR 不具备 SD 卡式的块设备接口。本地 `norboot` 将 USB 512 字节扇区请求限制在两个 FAT 区域内，对修改过的 64 KiB 块执行读取、合并、擦除、编程、读回校验；完全相同的内容跳过擦写。
成功应答前数据已写入 NOR，退出时无需把整个 RAM 快照回写。USB 模式不暴露 bootloader、reserved、rootfs 或 overlay。

MX25L25635E 超过 16 MiB 的区域需要四字节地址模式。U-Boot 在每次 NOR 操作前进入该模式、操作后退出，空闲时保持三字节模式；Linux DTS 使用 `broken-flash-reset`，正常重启时恢复地址模式。已实测 Linux 正常 reboot 后可以重新从 NOR 加载 SPL/U-Boot；旧固件热重启失败的具体原因未作复现。

FAT 和擦除块更新没有掉电事务保护，也没有磨损均衡。写入中断电可能损坏 FAT 或正在更新的擦除块；此方案面向维护和少量数据交换。正常重启已经实测，写入中强制复位仍需板上验证，不能仅凭编译保证 Boot ROM 在所有状态下都能重新启动。

## 构建和恢复

构建环境及干净 PATH、Ninja 限制见 [BUILD_MEMORY.md](BUILD_MEMORY.md)。保留已有配置，选择上述独立 NOR 板型，再执行 `make defconfig` 和完整 `make`。

产物：

`bin/targets/sunxi/cortexa7/openwrt-sunxi-cortexa7-licheepi_licheepi-zero-dock-nor-squashfs-nor-flash.bin.gz`

它解压后应为**恰好 32 MiB 的整片 NOR 镜像**，SPL 头位于偏移 0；它不是 TF 卡镜像。烧写整片镜像会覆盖 USERDATA 和 overlay。用户已明确这是测试板，授权直接刷写、不备份旧固件；以下 S2/FEL 路径已用于实际刷写。

此前已通过编译的 TF 产物保存在 `bin/licheepi-tf-baseline-v25.12.6/`。

## S2 自动复位、串口和 FEL 恢复

调试板说明：`<S2_USBKEY_ROOT>\GUIDE.md`。S2 固件 0.2.0；COM29 是控制口，COM30 是 UART 桥。接线以 `scripts/lichee-s2-wiring.json` 为准：37 接 SPI MISO，38 接 RST，39 接目标 UART0 RX，40 接目标 UART0 TX。先配置 `U 39 40 115200`；37/38 只用 `P` 拉低脉冲和 `Z` 高阻释放，不能驱动高电平。

进入 FEL：先 `P 38 1000`，紧接 `P 37 4000`，等待脉冲结束再访问 SPI。正常复位只脉冲 38，不碰 MISO。复位前开启 UART 采集，避免错过 SPL。FEL USB 是 `1f3a:efe8`，正常 U-Boot 存储模式为 `1f3a:1010`。

Windows 已安装 USBIPD 5.3.0，管理员脚本 `<本机 USBIPD 安装脚本>` 已成功共享 FEL（当前 busid `5-1`）。S2 保持 Windows 原生串口，不转发到 WSL。`usbipd attach --wsl` 在本机挂载辅助目录失败，可在 WSL 用 MSI 自带客户端连接：

```sh
'/mnt/c/Program Files/usbipd-win/WSL/usbip' attach -r "$WINDOWS_HOST" -b 5-1
```

`WINDOWS_HOST` 应设置为当前 Windows 主机地址（可从 WSL 默认路由查询）；busid 从 `usbipd list` 获取，示例中的值需按现场调整。每次目标复位断开 USB 后需重新 attach FEL。UMS 两卷由 Windows 原生驱动访问，不需要转发到 WSL。

`scripts/lichee-s2-service.py` 在 Windows Python 下运行，持续打开 COM29/30，将 UART 记入 `<LICHEE_DEBUG_ROOT>/session-uart.log`，通过请求/响应文件供 WSL 的 `scripts/lichee-s2-request.py` 控制。它避免了本机 WSL Interop 间歇性超时及反复打开串口。退出用 request 的 `stop` 动作，会释放 37/38。服务和请求客户端通过 `--root` 或 `LICHEE_DEBUG_ROOT` 指定同一个共享目录；服务另通过 `--usbkey-root` 或 `S2_USBKEY_ROOT` 指定 S2 工具根目录。使用前确认 COM 号和连线。

共享目录在 Windows 和 WSL 中的路径写法不同，但必须指向同一位置。例如，先在各自终端设置以下环境变量（只在本机保存，不提交实际路径）：

```powershell
$env:LICHEE_DEBUG_ROOT = 'C:\path\to\licheepi-debug'
$env:S2_USBKEY_ROOT = 'C:\path\to\s2-usbkey'
python scripts/lichee-s2-service.py
```

```sh
export LICHEE_DEBUG_ROOT=/mnt/c/path/to/licheepi-debug
python3 scripts/lichee-s2-request.py status
```

FEL 工具使用 linux-sunxi/sunxi-tools 的 `0237931` 提交。本机可执行文件为忽略目录内 `bin/lichee-debug/tools/sunxi-fel-mx25-read4`。原工具 SPI 读写使用三字节地址，不能直接对 32 MiB 全片使用 `spiflash-write`！保存的 `scripts/lichee-sunxi-tools-read4.patch` 只增加特定芯片的四字节读取并禁用该工具的 SPI 写入；实际写入通过 FEL 将 U-Boot 和数据装入 RAM，再使用 U-Boot `sf update`。

64 MiB DRAM 内，全片 32 MiB 数据可放在 `0x40800000`，不会覆盖 U-Boot。FEL `uboot <u-boot-with-spl.bin> write 0x40800000 <factory.bin>` 在全部 RAM 传输完成后启动 U-Boot；中断自动启动，检查 RAM CRC，再执行 `sf probe 0`、`sf update 40800000 0 2000000`。烧写约 202 秒；之后 `sf read` 读回并检查全片和上下两个 16 MiB CRC。U-Boot 已运行时不要继续发送 FEL 命令。

硬件排错：U-Boot 2025.01 的 sunxi MUSB 仍使用 legacy gadget API。保持 `DM_USB_GADGET` 关闭，并在 `norboot` 用 `uclass_get_device(UCLASS_USB_GADGET_GENERIC, ...)` 显式 probe；legacy `udc_device_get_by_index()` 只调用空的 `board_usb_init()`，会报 `Controller uninitialized`。盲目打开 `DM_USB_GADGET` 则因该驱动没有 DM gadget ops 而报 `No USB device found`。USB 完成后 `device_remove()` 关闭控制器。

## 软件测试

主机侧测试复用固件的 NOR 存储及 USB 退出策略实现：

```sh
cc -std=c11 -Wall -Wextra -Wno-unused-parameter -Werror \
  -fsanitize=address,undefined -g \
  -I package/boot/uboot-sunxi/src/include \
  package/boot/uboot-sunxi/tests/nor_storage_test.c -o /tmp/nor-storage-test
/tmp/nor-storage-test
cc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined -g \
  -I package/boot/uboot-sunxi/src/include \
  package/boot/uboot-sunxi/tests/ums_boot_policy_test.c -o /tmp/ums-policy-test
/tmp/ums-policy-test
python3 scripts/check-lichee-nor.py \
  bin/targets/sunxi/cortexa7/openwrt-sunxi-cortexa7-licheepi_licheepi-zero-dock-nor-squashfs-nor-flash.bin.gz
```

## 实板验证记录（2026-11-27）

- FEL 识别 V3s（soc `00001681`），SPI JEDEC 为 `c2 20 19`，U-Boot 检测 MX25L25635E、32 MiB、64 KiB 擦除块。
- 首次全片写入后读回，CRC32 全片 `420696a1`，低 16 MiB `1e9a576a`，高 16 MiB `a47ca14a`，均与传入 RAM 的原始 factory 一致。之后仅重写 USB 修复后的首 1 MiB，读回 CRC32 `e7870eed`。这些是当次写入的校验，不是现在包含测试文件的全片校验。
- 最终 factory 内的首 1 MiB U-Boot、完整 rootfs 区域及 BOOT 中的 FIT 均与实际刷入的对应构建内容一致。实板 FAT 已被 Windows 写入测试文件，overlay 也已初始化，因此不再与空白 factory 全片逐字节相同。
- Windows 原生识别 `1f3a:1010` 的两个 FAT16 卷；本机盘符 BOOT 为 D:、USERDATA 为 F:，盘符不可硬编码用于其他连接。
- BOOT 写入并读回 `usb-test.txt`；`uImage` 的 SHA-256 为 `39d218c92f986a74a9c53e4d1798a7f0105e7d5fd80df59095734702bc018cf3`，与构建 FIT 一致。
- USERDATA 写入 2 MiB 的 `nor-usb-test.bin`，实际跨越 Flash 的 16 MiB 地址边界。Windows 读回及 Linux 读取 SHA-256 均为 `a095cb3ec83a81ee83e4f38668eb366aefef7e5f70160a044994cec435295f4c`；正常重启后 Windows 再读仍一致。
- Windows Shell 的安全弹出操作让 U-Boot 继续加载 FIT，内核 6.12.112 挂载 NOR SquashFS 并进入 OpenWrt 25.12.6。只弹出 BOOT 并等待不会启动；再弹出 USERDATA 才继续。Shell `InvokeVerb("Eject")` 返回不代表弹出完成：第二轮 USERDATA 第一次请求后卷仍在，再试一次才完成，需检查盘符消失和串口启动日志。
- 首次启动先使用 tmpfs overlay，约 36 秒完成 JFFS2 初始化并切换到 `/dev/mtdblock4`；不要刚见到 shell 就认定挂载失败或立即重启。实际 overlay 5.3 MiB、初始可用约 4.9 MiB。BOOT 自动只读挂载 `/boot`，USERDATA 同步读写挂载 `/mnt/userdata`。
- Linux 执行 `reboot` 后，串口明确出现 `Trying to boot from sunxi SPI`，再次枚举两个卷，并在安全弹出后再次启动 Linux。
- 重启前写入 `/root/nor-persist-test` 的 `NOR_OVERLAY_20261127` 在第二次 Linux 启动后保持不变，JFFS2 overlay 正常挂载，USERDATA 的测试文件 SHA-256 仍一致。

日志在本机忽略目录 `bin/lichee-debug/`；持续串口原件在 `<LICHEE_DEBUG_ROOT>/session-uart.log`。完整构建日志 `/tmp/lichee-final-hardware-build.log`。

仍待实测：物理断电后的冷启动、仅充电器供电的超时启动、写入中断电/强制复位恢复、实体按键退出。不能把 RST 脉冲当作断电测试。这仍是实验性固件。
