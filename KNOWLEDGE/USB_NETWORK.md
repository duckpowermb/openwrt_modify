# NOR 板默认 USB 管理网络

2026-12-04 修改记录。适用独立板型 `licheepi_licheepi-zero-dock-nor`。

## 使用方式

USB 线兼作电源和管理网络。默认 U-Boot `norboot` 直接从 NOR 加载 Linux，不再等待 PC 弹出存储卷；Linux 的 `usb-network` 服务自动创建网卡。PC 使用 DHCP 自动获取 `192.168.7.100`～`192.168.7.199`，浏览器访问 `http://192.168.7.1/`，进入 LuCI。SSH 同样使用 `192.168.7.1`，首次登录后设置 root 密码。

DHCP 不向 PC 宣告默认网关和 DNS，避免 USB 调试链路影响 PC 原有上网连接。管理 LAN 桥接 `usb0`、`usb1`，不桥接 Dock 的 `eth0`，避免默认将 DHCP 扩散到外部以太网。

需要原来的 BOOT/USERDATA 双卷功能时，在串口中断自动启动，执行 `norboot ums`。双卷安全弹出后继续启动 Linux，随后 USB 切换为网卡。USB 是唯一电源，切换功能无需拔线。

## 实现

- NOR 设备默认包增加 `kmod-usb-gadget-configfs-net`、`luci-light`，保留原有配置及缓存。
- 新内核包复用 `kmod-usb-gadget-eth` 的 ECM/RNDIS 模块，开启 configfs 网络函数，通过 libcomposite 配置，避免加载 legacy `g_ether` 抢占 UDC。
- `target/linux/sunxi/base-files/etc/init.d/usb-network` 在网络启动前运行，仅匹配 NOR 板。USB VID/PID 为 `1d6b:0104`，RNDIS 为首配置，ECM 为第二配置；Microsoft OS descriptors 提示 Windows 绑定内置 RNDIS 驱动。描述符声明总线供电、最大 500 mA。
- MAC 根据 CPU Serial 派生并设置本地管理位；缺少 Serial 时使用固定板型字符串。多板同时调试应确认各板 Serial 唯一。
- `etc/board.d/02_network` 为 NOR 设备生成管理 LAN，地址 `192.168.7.1/24`。
- `etc/uci-defaults/40-lichee-usb-network` 首次启动启用 DHCP，抑制默认网关和 DNS 选项。
- U-Boot `norboot` 直接启动；`norboot ums` 保留原先的双卷枚举、无主机超时、双卷弹出及串口退出策略。

## 验证状态

完整 `make -j4` 返回 0，最终日志 `/tmp/lichee-usb-network-final-build.log`。输出目录所有 SHA-256 校验通过，`check-lichee-nor.py` 检查通过，SquashFS 中 USB 服务脚本与源码逐字节一致，并已生成 `S19usb-network` 启动链接。

factory gzip 大小 7,930,931 字节，SHA-256 `e40c2af853e40d79108d5ee7e87c122a7269721a76079b0ac70d826f79de68ca`，解压为 32 MiB。RAM 传输后三项 CRC32 与主机一致：整片 `4cdd8897`，低 16 MiB `daac636e`，高 16 MiB `a47ca14a`。Flash 使用 `sf update` 写入，耗时 84.433 秒，随后 `sf read` 全片读回，三项 CRC32 均与 RAM/主机一致。

本次实板验证通过：

- Windows 自动绑定 `Remote NDIS Compatible Device`，不需要手动安装驱动；接口名由 Windows 分配。MAC 根据 CPU Serial 派生，在重启后保持一致；不公开实测板的唯一序列号和 MAC。
- PC DHCP 地址 `192.168.7.155/24`；板端日志有 DISCOVER/OFFER/REQUEST/ACK，租约记录一致。Windows 确认 USB 接口没有默认路由，IPv4 DNS 列表为空。
- `http://192.168.7.1/` 返回 HTTP 200；未认证的 LuCI 返回 HTTP 403 并显示正常登录表单。使用 `root`、空密码登录返回 302 和会话 cookie，带会话访问 LuCI 返回 HTTP 200；Bootstrap CSS 返回 HTTP 200。测试 cookie 已删除。
- `/etc/init.d/usb-network restart` 返回 0，PC 重新枚举后网页仍返回 HTTP 200。
- Linux `reboot` 后，串口明确出现 `Trying to boot from sunxi SPI`，自动通过 NOR 加载 FIT 并进入 Linux，没有进入 UMS；Windows 网卡再次自动连接、DHCP 地址仍为 `192.168.7.155`，网页返回 HTTP 200。
- 重启后 LAN、DHCP 配置保持不变，JFFS2 overlay 正常挂载；overlay 总量约 4.8 MiB，首次初始化后可用约 4.5 MiB。

本次未实测 Linux/macOS 主机的 ECM、物理断电冷启动和手动 `norboot ums` 回归；ECM 已包含在固件中，双卷存储先前的验证见 NOR_BOOT.md。

校验记录、实板串口和完整构建日志保存在本机忽略目录 `bin/lichee-debug/usb-network-20261204/`。

用户已启动 Windows 常驻服务，S2 0.2.0、COM29/COM30 和 FEL 已重新连通；本次 FEL busid 为 `6-1`。WSL 首次使用 USBIP 需先 `modprobe vhci_hcd`，attach 后等待 USB 枚举完成再运行 FEL 命令。

本次 WSL 调用 Windows 程序出现 `UtilAcceptVsock ... accept4 failed 110`，旧 S2 服务也已退出。需要恢复 Windows 常驻 `lichee-s2-service.py`，再通过请求文件操作 COM29/COM30；GPIO 37/38 仍只允许拉低和高阻释放。
