# LicheePi Zero V3s 编译记忆

本文中的源码路径和命令默认以仓库根目录为起点；知识库入口见 [README.md](README.md)。

记录日期：2026-11-27。以下是本仓库实际完成编译后的经验；改变版本、目标或宿主环境后，应重新核对适用条件。

## 已验证的构建基线

- 源码目录：当前工作副本的仓库根目录，独立 OpenWrt Git 仓库。
- 版本：`v25.12.6`，提交 `64900e756e`，当时以 detached HEAD 检出。
- 目标：Allwinner ARM SoCs → Allwinner A20/A3x/H3/R40 → LicheePi Zero with Dock (V3s)。
- 内核：Linux `6.12.112`；交叉 GCC：`14.3.0`；板级 U-Boot：`2025.01`。
- 宿主：WSL 中的 Ubuntu 22.04，约 3.8 GiB 内存、24 GiB swap；本次由 root 执行构建。
- 完整 `make` 最终返回 0。已验证镜像结构，尚未在真实板卡上启动验证。

本次也检查了 `v24.10.8`，其中有 V3s 镜像和 U-Boot 定义；检查的 `v23.05.6` 没有该板型定义。这不是对所有历史版本的完整支持列表。

构建时的默认配置仅含以下三项选择，其余由该版本默认值生成：

```config
CONFIG_TARGET_sunxi=y
CONFIG_TARGET_sunxi_cortexa7=y
CONFIG_TARGET_sunxi_cortexa7_DEVICE_licheepi_licheepi-zero-dock=y
```

配置文件在根目录 `.config`，命令在根目录执行。若需要重新生成默认配置，先备份现有 `.config`，并确认用户确实要求重置。已生成的 `bin/targets/sunxi/cortexa7/config.buildinfo` 可用于核对构建配置。

## 环境和依赖踩坑

### ncurses 缺失与 Ubuntu 软件源版本错配

`make menuconfig` 首次失败于 `Checking 'ncurses.h'... failed`。需要安装 `libncurses-dev`。

本机虽然是 Ubuntu 22.04（jammy），但 `/etc/apt/sources.list` 配成了 Ubuntu 20.04（focal）。直接安装时，候选开发包为 ncurses 6.2，而已安装运行库为 6.3，产生严格版本依赖冲突。

本次先备份软件源，再将 Ubuntu 源改为与系统匹配的 jammy，随后安装成功：

```sh
apt-get update
apt-get install -y libncurses-dev swig
```

原源配置保存在 `/etc/apt/sources.list.before-openwrt-menuconfig-20261127`。以后先核对 `/etc/os-release`、源配置和 `apt-cache policy`，不要把本机的发行版代号替换操作直接套用到其他系统。

### U-Boot 需要 swig

真正启动编译后，包依赖检查报 `u-boot: Please install the swig package`。安装 `swig` 后通过。`make menuconfig` 能运行，不代表所有包的编译依赖已经满足。

### WSL 的 Windows PATH 会破坏 U-Boot 命令

本次 U-Boot 报错为 `bash: -c: line 1: syntax error near unexpected token '('`。详细日志显示，构建命令中的 PATH 混入了含空格、括号的 Windows 目录，例如 `Program Files (x86)`，触发 shell 解析错误。

使用只含 Linux 工具目录的 PATH 后，板级 U-Boot 编译成功。此修复是构建进程的环境设置，没有全局修改 WSL 配置或用户登录环境；后续重编时仍需设置干净 PATH。

```sh
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
```

### 顶层 make 并行度不一定约束 Ninja

本次在 GNU Make 4.3 环境中观察到：顶层 `make -j4` 时，CMake 的 Ninja 子构建仍启动约 10 个 C++ 编译任务，增加了 swap 和内存压力。显式限制 Ninja 为 3 个任务后，内存压力下降。

不要设置 `NINJA='/path/to/ninja -j3'`：本次 Meson 把整个字符串当作可执行文件名，报 `Could not detect Ninja v1.8.2 or newer`。应使用独立脚本，并让 `NINJA` 只指向脚本路径。可复用命令见下一节。

### 中断 Meson 配置后可能留下不完整缓存

调整并行度中断构建后，`tools/util-linux` 的 `openwrt-build` 目录存在，但缺少 `meson-private/build.dat`。Meson 先提示 `Directory already configured`，随后报缺少构建数据。

确认没有该目标的活动构建后，仅移走受影响的 `build_dir/host/util-linux-2.41.5/openwrt-build`，再重试 `tools/util-linux/compile`，即可重新配置并完成。不要为这类局部缓存损坏清空整个工具链。

### root 构建时的 configure 检查

本次 root 构建使用了 `FORCE_UNSAFE_CONFIGURE=1`，供 GNU 工具的 configure 接受 root 执行。普通用户构建无需添加。它不同于 OpenWrt 的 `FORCE=1`；不要用后者绕过依赖失败。

## 版本切换后的 feeds 和下载

- 切换主仓库版本后，同步该版本 `feeds.conf.default` 指定的固定提交，不要让 feeds 随意跟随 main。
- 本次官方 Git 源下载较慢，在本地 `feeds.conf` 中把 packages、luci、routing、telephony 的 URL 换成 `https://github.com/openwrt/<名称>.git`，保留原有 `^<提交哈希>`；video 原本就是 GitHub 源。
- 执行 `./scripts/feeds update -a` 和 `./scripts/feeds install -a`。`feeds.conf` 被仓库忽略；重建环境时可以从当前版本的 `feeds.conf.default` 重新生成。
- `scripts/localmirrors` 已加入 `https://sources.cdn.openwrt.org`，优先使用 OpenWrt 源码缓存，下载仍校验包哈希。该文件目前是本地未跟踪文件。
- 本次版本切换后的缓存把 `libffi` 误判成仍在核心目录的包，安装提示 `Not overriding core package 'libffi'`，实际版本中它已位于 `feeds/packages/libs/libffi`。确认核心目录没有该包后，执行 `./scripts/feeds install -f libffi` 补齐链接。以后遇到同类问题先核对实际目录和索引，不要无条件覆盖核心包。

## 可复用的增量编译命令

以下命令保留现有配置和构建缓存；先确认当前 `.config` 确实选择 V3s。临时 Ninja 脚本放在仓库的 `tmp` 中，每次按需重建，不依赖上次会话的 `/tmp/openwrt-v3s-ninja`。

```sh
cd /path/to/openwrt
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

mkdir -p tmp
cat > tmp/ninja-v3s <<'EOF'
#!/bin/sh
openwrt_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd) || exit 1
exec "$openwrt_root/staging_dir/host/bin/ninja" -j3 "$@"
EOF
chmod +x tmp/ninja-v3s

if [ "$(id -u)" -eq 0 ]; then
    export FORCE_UNSAFE_CONFIGURE=1
fi
make -j4 NINJA="$PWD/tmp/ninja-v3s" > /tmp/openwrt-v3s-build.log 2>&1
```

失败时先看日志末尾，针对失败目标重跑详细日志。例如：

```sh
make -j1 V=s NINJA="$PWD/tmp/ninja-v3s" package/boot/uboot-sunxi/compile \
    > /tmp/openwrt-v3s-uboot.log 2>&1
```

前面的 PATH 和 root 环境设置也适用于排错命令。首次构建包含主机工具、交叉工具链和内核，耗时较长；默认日志会长时间停留在同一目标名，需结合活动编译进程、产物变化和 I/O 判断进度。

## 固件产物和验证

目录：`bin/targets/sunxi/cortexa7/`。本次默认构建的文件名不带版本前缀：

- `openwrt-sunxi-cortexa7-licheepi_licheepi-zero-dock-ext4-sdcard.img.gz`：约 8.0 MiB。
- `openwrt-sunxi-cortexa7-licheepi_licheepi-zero-dock-squashfs-sdcard.img.gz`：约 7.1 MiB。
- `openwrt-sunxi-cortexa7-licheepi_licheepi-zero-dock-initramfs-kernel.bin`：独立 initramfs 内核，不是整卡磁盘镜像。
- 同目录还有 `sha256sums`、`profiles.json`、配置及版本信息和软件包 manifest。

TF 卡使用 `sdcard.img.gz`：解压后将 `.img` 写入整张卡。镜像包含以下启动结构：

- MBR 签名 `55 aa`；Allwinner SPL 位于 8 KiB 偏移，头中有 `eGON.BT0`。
- 第一个分区从扇区 2048 开始，类型 `0x0c`，大小 20 MiB，包含 `boot.scr` 和 `uImage`。
- 第二个分区从扇区 45056 开始，类型 `0x83`，大小 104 MiB，保存 ext4 或 SquashFS 根文件系统。
- `uImage` 是 FIT 镜像，包含 gzip 压缩的 ARM Linux 内核和 LicheePi Zero Dock 设备树；启动脚本按第二分区的 PARTUUID 挂载根文件系统。

本次已完成：完整 make 返回 0、所有 `sha256sums` 校验通过、两份磁盘镜像的 gzip CRC/MBR/SPL/根文件系统标识检查通过，并从 FAT 分区提取内核确认 FIT 内的板型和设备树。没有进行真实板卡启动测试。

后续重新构建至少检查：

```sh
cd bin/targets/sunxi/cortexa7
sha256sum -c sha256sums
gzip -t *-sdcard.img.gz
```

本次完整构建日志在 `/tmp/openwrt-v3s-build.log`；U-Boot 和主机工具排错日志也在 `/tmp/openwrt-v3s-*.log`。这些临时日志与旧配置备份可能被系统清理，不能作为长期记忆的唯一来源。

## MX25L25635E NOR 原型（2026-11-27）

后续按用户确认的方案新增独立板型 `licheepi_licheepi-zero-dock-nor`，详细布局、USB 退出方式、限制和测试命令见 [NOR_BOOT.md](NOR_BOOT.md)。USB 是唯一电源，保持供电，通过 PC 弹出两个 FAT 卷或串口 Ctrl+C 继续启动；实体按键尚未接入。

- 当前 `.config` 已选择 NOR 板型，`config.buildinfo` 仍只含目标三项选择，其余保持默认。完整 `make -j4 NINJA=/tmp/openwrt-v3s-ninja` 已返回 0，仍使用干净 PATH 和 root 的 `FORCE_UNSAFE_CONFIGURE=1`。
- 已验证的 TF 固件单独保存在 `bin/licheepi-tf-baseline-v25.12.6/`，备份的 SHA-256 全部通过。切换到 NOR 前的配置另存 `/tmp/openwrt-config-before-nor`。
- NOR factory 为 `bin/targets/sunxi/cortexa7/openwrt-sunxi-cortexa7-licheepi_licheepi-zero-dock-nor-squashfs-nor-flash.bin.gz`，实板 USB 修复后压缩大小 7,471,607 字节，解压为 33,554,432 字节。它不是 TF 磁盘镜像；最终 SHA-256 见 NOR_BOOT.md。
- U-Boot 2025.01 的 V3s 已支持 `SPL_SPI_SUNXI`，`BLKMAP` 的 Makefile 也已按 SPL 阶段区分，不需要照抄旧记录的补丁。NOR 功能保存在 `package/boot/uboot-sunxi/src/` 和 `300-licheepi-zero-nor-usb-boot.patch`，不要只修改 `build_dir`。
- U-Boot 正式阶段的 SPI 控制器配置是 `SPI_SUNXI`；需要显式启用 `MTD`，否则 `DM_SPI_FLASH`、`SPI_FLASH` 和依赖它们的命令会被 Kconfig 丢弃。
- V3s 默认关闭 `PHY_SUN4I_USB`。新增 NOR 配置显式打开它，才会选中 `USB_MUSB_SUNXI` 和其 PIO 模式；仅开 `USB_MUSB_GADGET` 会编译到不适用的 DMA 路径而报缺少 `dma_sync_single_for_cpu` 等函数。
- `blkmap` 的 `struct blkmap` 位于设备的 platform data，需使用 `dev_get_plat()`，不能使用 `dev_get_priv()`。SPI NOR 的 `write_reg()` 已经通过 SPI MEM API 管理总线，无需重复 claim/release。
- 新 NOR DTS 通过板型的 `DEVICE_DTS` 独立编译，再嵌入 FIT；仅添加 `.dts` 文件并填写 `SUNXI_DTS` 不会自动把新 DTB 加入内核的 `dtbs` 默认列表。
- NOR U-Boot 约 491 KiB，SPL 链接尺寸约 17 KiB，通过尺寸检查。当前根文件系统为 2,829,676 字节，在 8 MiB rootfs 区域内余下约 5.3 MiB，由内核拆分为 overlay；具体可用量以板上初始化后为准。
- 通过 `scripts/check-lichee-nor.py` 验证了 SPL 校验和、偏移 `0x8000` 的 U-Boot CRC、FAT16、FIT 哈希、NOR compatible、五个分区和 SquashFS。另用模拟 NOR 测试边界、跨块、16 MiB 以上寻址及失败返回，测试 USB 等待超时和两个 LUN 的 eject 策略。两卷 `fsck.fat -n` 通过，确认镜像中的 U-Boot/rootfs 与本次构建文件一致、overlay 尾部为擦除态，实际 SquashFS 内包含并启用了挂载脚本。
- 实板 USB 修复后的完整构建日志：`/tmp/lichee-final-hardware-build.log`，返回 0。U-Boot 的 sunxi MUSB 在此版本使用 legacy gadget API：保持 `DM_USB_GADGET` 关闭，在 norboot 中显式 probe `UCLASS_USB_GADGET_GENERIC`；仅走 legacy 的弱 `board_usb_init()` 会报控制器未初始化，开启 DM gadget 则会报没有 USB 设备。
- 已用 S2 自动进入 FEL，经 RAM U-Boot 完成 32 MiB 全片写入和读回 CRC，再写入修复后的启动区。Windows 两卷枚举、文件读写（包括跨 16 MiB）、安全弹出后启动 OpenWrt、Linux 正常重启后从 NOR 再启动均已验证。FEL/USBIPD 环境、接线、校验值和恢复步骤见 NOR_BOOT.md。用户已授权测试板直接刷写，不备份旧固件。
- 首次 NOR 启动的 JFFS2 初始化约需 36 秒，期间先使用 tmpfs overlay；应等待 `/dev/mtdblock4 on /overlay` 和 FAT 自动挂载后再做持久化测试。不能以首次 shell 出现时尚未挂载为失败结论。
- 已实测 overlay 持久化：`/root/nor-persist-test` 重启后内容不变，USERDATA 的 2 MiB 测试文件在第二次 Linux 启动后哈希仍一致。物理断电冷启动、充电器供电超时启动、写入中断电及实体按键仍未验证。

## 默认 USB 管理网卡（2026-12-04）

NOR 板型默认包已增加 configfs RNDIS/ECM 与 `luci-light`。完整 make、镜像校验、全片 NOR 写入/读回、Windows 自动网卡与 DHCP、LuCI 登录及 NOR 重启均已通过。最新镜像校验值、实测边界和使用方式见 [USB_NETWORK.md](USB_NETWORK.md)。默认启动直接进入 Linux；双卷维护改为串口手动执行 `norboot ums`。本次启用 configfs 后需补齐 `target/linux/generic/config-6.12` 的子功能默认关闭项，否则内核 syncconfig 会在新增选项处等待输入并失败。
