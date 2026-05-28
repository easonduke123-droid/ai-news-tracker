# Windows 下载版（桌面工具）

## 功能（内嵌抓取能力）

- 维护平台/作者清单
- 批量导入并自动新增
- 自动补全 member_token
- 立即扫描并同步 Obsidian 数据库
- 区间回补（按日期抓取并入库）
- 每日定时任务（本地后台）
- 微信群总结（目录导入模式，稳定）
- 微信群总结（实时 WeChat 模式，实验）

所有抓取/scraping 能力都在程序内置，不依赖外部网页服务。

说明：
- 实时 WeChat 模式依赖本机已登录微信客户端。
- 实时模式优先使用 `wcferry` 引擎（已纳入构建依赖）；在开发态也可兼容 `wxauto`。

## 开发机打包

```powershell
cd "<你的项目目录>"
powershell -ExecutionPolicy Bypass -File windows_dist\build_windows.ps1
```

完成后产物：

- `release\AI-News-Tracker-win64.zip`
- 可执行文件主程序：`dist\AI-News-Tracker\AI-News-Tracker.exe`

## 安装包（可选）

如果你安装了 Inno Setup：

1. 打开 `windows_dist\installer\AI-News-Tracker.iss`
2. 点击 Compile
3. 安装包输出到 `release\AI-News-Tracker-Setup.exe`

## 配置文件位置

安装后默认配置保存在：

- `%LOCALAPPDATA%\AI-News-Tracker\config\config.yaml`

可通过环境变量覆盖：

- `AI_NEWS_CONFIG=C:\path\to\config.yaml`

## 说明

- 首次运行会自动生成默认配置模板。
- Obsidian 路径可在桌面工具里直接修改并保存。
