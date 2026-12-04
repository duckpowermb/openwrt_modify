# OpenWrt 仓库工作说明

本文件适用于本仓库及其子目录。

- 项目知识库统一存放在 [KNOWLEDGE/](KNOWLEDGE/README.md)，新增经验、学习文档和实测记录放在该目录，并更新索引。
- 处理构建环境、目标选择、feeds、工具链或固件镜像前，先阅读 [BUILD_MEMORY.md](KNOWLEDGE/BUILD_MEMORY.md)，复用已验证的命令和排错经验。
- 处理 MX25L25635E NOR 启动、USB 存储或分区时，另读 [NOR_BOOT.md](KNOWLEDGE/NOR_BOOT.md)；设计和源码讲解见 [NOR_MIGRATION_GUIDE.md](KNOWLEDGE/NOR_MIGRATION_GUIDE.md)。NOR 与 TF 是独立板型；USB 是唯一电源，退出存储模式不能依赖拔线。
- 操作实板前阅读 KNOWLEDGE/NOR_BOOT.md 中的 S2/FEL 恢复记录；接线保存在 `scripts/lichee-s2-wiring.json`。GPIO 37/38 只能拉低或高阻释放，串口是 COM30、115200。用户已确认这是可直接刷写的测试板，无需备份旧固件。
- 这里是独立的 OpenWrt Git 仓库：配置在根目录 `.config`，在根目录执行 `make`。父目录说明中的 `build/.config`、`framework/network` 和 repo 多仓库布局不适用于这里。
- 当前已验证版本为 `v25.12.6`，目标为 `sunxi/cortexa7`。原 TF 板型为 `licheepi_licheepi-zero-dock`，本次 NOR 板型为 `licheepi_licheepi-zero-dock-nor`，NOR 已完成实板启动。操作前仍须读取实际 `.config`；不要把记忆中的目标当作当前配置，也不要擅自重置用户配置。
- WSL 下编译使用纯 Linux `PATH`，避免 Windows 路径中的空格和括号破坏 U-Boot 构建命令。低内存环境采用有限并行度；Ninja 的独立限制方法见记忆文件。
- 切换版本后，feeds 必须匹配该版本固定的提交。保留已有构建缓存，先定位具体失败，再做必要的局部清理；不要习惯性执行 `make dirclean` 或用 `FORCE=1` 跳过依赖检查。
- 报告完成前确认完整 `make` 成功，并校验固件。区分“编译及镜像检查通过”和“已在真实硬件启动”。
