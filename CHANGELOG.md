# Changelog

All notable changes to this project will be documented in this file.

## [1.0.15] - 2026-04-29

### Added

- 独立 `WxAuto` 功能页（会话读取、发消息、发文件、监听控制）
- 扫描后“本次总结”板块（新增数量、核心要点、过滤统计）
- 对外发布脱敏说明文档

### Changed

- 改进任务进度展示（进度条 + 步骤状态）
- 优化配置保存后的 Obsidian 路径自动创建逻辑
- 安装包支持新版 logo 与安装期免责声明

### Fixed

- 修复配置保存时 `unable to open database file` 相关路径问题
- 修复若干 Windows 打包与依赖收集问题（含 wxauto 打包）

## [Unreleased]

### Added

- 补充开源仓库标准文件：`LICENSE`、`CONTRIBUTING.md`、`SECURITY.md`
- 增加 `GITHUB_RELEASE_CHECKLIST.md`

### Changed

- README 升级为对外发布版
- 清理硬编码个人路径与敏感示例
- 统一文档中的占位符与配置模板
