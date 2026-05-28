# AI News Tracker

面向研究/产品/技术团队的内容追踪工具：按你维护的平台与作者清单自动扫描更新、提炼高质量观点、同步到 Obsidian，并支持微信群内容总结（WxAuto）。

## 功能亮点

- 多来源追踪：支持按平台 + 用户名维护关注清单
- 自动增量扫描：只处理新增内容，避免重复
- 质量过滤：自动剔除低价值聊天、广告、噪声内容
- AI 总结：提炼核心观点、结论与可执行要点
- Obsidian 同步：自动写入日报与数据库文件
- 定时任务：支持每日自动扫描
- 微信群总结：支持目录导入模式与实时模式（WxAuto）

## 适用场景

- AI 资讯/论文/观点跟踪
- 团队信息雷达与日报自动化
- 微信群高价值内容沉淀到知识库

## 快速开始（Windows）

```powershell
cd "<your-project-dir>"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py init
python web_app.py
```

启动后访问：`http://127.0.0.1:5050`

也可双击项目根目录：`start_web.bat`

## 首次配置（必须）

在网页 `设置` 中填写：

- `obsidian.vault_path`：你的 Obsidian Vault 根目录
- `obsidian.daily_folder`：日报目录（如 `AI-News/Daily`）
- `obsidian.database_file`：数据库文件（如 `AI-News/AI-News-DB.md`）

说明：

- 保存后会自动创建日报目录与数据库文件（如不存在）
- 路径请使用你自己的目录，不要使用他人示例路径

## 作者清单维护与导入

你可以在网页中：

- 手动增删改作者
- 批量导入（JSON/YAML/逐行文本）
- 自动补全 `member_token`（平台支持时）

逐行导入示例：

```text
zhihu,示例作者A,https://www.zhihu.com/people/<your-member-token>
github,openai,https://github.com/openai
```

## 常用命令

立即扫描一次：

```powershell
python app.py run-once --config config/config.yaml
```

补全 token：

```powershell
python app.py resolve-tokens --config config/config.yaml
```

按配置定时运行：

```powershell
python app.py schedule --config config/config.yaml
```

## 微信群总结（WxAuto）

支持两种模式：

- 目录导入模式：导入历史聊天文件后总结（稳定）
- 实时模式（WxAuto）：连接已登录微信，读取会话并总结（需本机微信环境）

详细说明见：

- `使用说明-含WxAuto.md`
- `miniapp/README.md`
- `USAGE_zh-CN.md`（中文对外说明）
- `USAGE_en.md`（English usage guide）

## 目录结构

- `app.py`：CLI 入口
- `web_app.py`：网页入口
- `tracker/`：抓取、总结、过滤、入库核心逻辑
- `config/config.example.yaml`：公开配置模板
- `miniapp/`：小程序相关代码与部署文档
- `windows_dist/`：Windows 打包脚本与安装器配置
- `GITHUB_RELEASE_CHECKLIST.md`：对外发布脱敏检查清单

## 配置与安全

- 真实配置文件 `config/config.yaml` 不应提交到仓库
- 不要在代码或文档中写入真实 token、cookie、wxid、个人路径
- 建议通过环境变量设置 `OPENAI_API_KEY`

示例：

```powershell
$env:OPENAI_API_KEY="<your_key>"
```

## 对外发布前检查

请先执行并通过：

- `GITHUB_RELEASE_CHECKLIST.md`

建议确保：

- 无个人路径、无个人群名、无私有账号信息
- 无构建产物、日志、数据库文件
- 文档示例均为通用占位符

## 社区与安全

- 贡献指南：`CONTRIBUTING.md`
- 安全策略：`SECURITY.md`
- 版本变更：`CHANGELOG.md`
- 开源许可证：`LICENSE`

## 免责声明

本项目仅用于学习与效率工具场景。使用微信群/平台自动化能力时，请遵守当地法律法规、平台服务协议与组织数据合规要求。
