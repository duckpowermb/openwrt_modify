# LicheePi Zero OpenWrt 知识库

本目录集中保存本项目的学习文档、构建经验和实板验证记录。当前基线是 OpenWrt `v25.12.6`、Allwinner V3s、LicheePi Zero with Dock，以及板上加装的 32 MiB MX25L25635E SPI NOR。

| 文档 | 内容 | 适合什么时候阅读 |
| --- | --- | --- |
| [NOR 迁移原理与修改详解](NOR_MIGRATION_GUIDE.md) | 从 TF 迁移到 NOR 的设计、逐文件改动、USB 存储适配、启动与退出策略、关键排错思路 | 学习这次修改为什么有效，准备继续开发 |
| [构建环境与编译记忆](BUILD_MEMORY.md) | 版本与 feeds、WSL 依赖、并行度、构建命令和产物检查 | 准备编译、环境出错或切换目标 |
| [USB 管理网络](USB_NETWORK.md) | 默认 USB RNDIS/ECM、DHCP、LuCI、手动存储模式与验证状态 | 修改 USB 网卡、首次接入或排查 PC 连接 |
| [NOR 操作与实板验证记录](NOR_BOOT.md) | 分区、固件校验值、使用方式、S2/FEL 恢复、已通过及待做的测试 | 刷写、恢复、操作实板或查实测结果 |

建议先读迁移原理，再按需查构建和实板记录。文档中的 `package/`、`target/`、`scripts/`、`bin/` 路径以及命令，除非特别说明，都以当前工作副本的仓库根目录为起点。

后续知识文档放在本目录并在此添加入口。根目录 `AGENTS.md` 保留仓库工作规则；上游和各软件包原有的 README 保留在原位置。

公开提交约定：文档使用仓库相对路径或通用占位符，不记录宿主用户名、私人目录、公司网络信息、真实板卡的唯一序列号/MAC 或凭据。调试路径通过 `LICHEE_DEBUG_ROOT`、`S2_USBKEY_ROOT` 或命令行参数配置；本机日志、固件、Python 缓存和 `.env.local` 不提交。
