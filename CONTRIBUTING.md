# Contributing Guide

感谢你对 AI News Tracker 的关注与贡献。

## 开发环境

1. 克隆仓库并进入目录。
2. 创建虚拟环境并安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

3. 初始化配置：

```powershell
python app.py init
```

## 代码规范

1. 保持改动最小且聚焦。
2. 不提交真实密钥、token、cookie、wxid、个人路径。
3. 新增配置项时，必须同步更新 `config/config.example.yaml`。
4. 文档示例使用占位符，不使用真实个人数据。

## 提交流程建议

1. 新建分支：`feature/<name>` 或 `fix/<name>`。
2. 完成改动后自测：
- 网页入口可启动：`python web_app.py`
- CLI 可运行：`python app.py run-once --config config/config.yaml`
3. 更新必要文档（README / 使用说明 / CHANGELOG）。
4. 提交 PR，说明变更内容、影响范围、验证方式。

## 安全与合规

涉及平台抓取、微信群总结、自动化操作时，请遵守：

1. 目标平台服务条款
2. 当地法律法规
3. 团队数据合规策略

## Issue 建议模板

请尽量提供：

1. 复现步骤
2. 期望行为与实际行为
3. 运行环境（OS、Python 版本）
4. 脱敏后的日志片段
