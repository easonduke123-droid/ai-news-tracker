# Security Policy

## Supported Versions

当前建议维护最新主分支版本。

## Reporting a Vulnerability

如果你发现安全问题，请不要在公开 Issue 中直接披露细节。

请使用以下方式之一联系维护者：

1. 通过私有渠道（邮件/私信）提交漏洞信息
2. 在仓库中先提交不含细节的安全告警（仅说明存在风险）

建议包含内容：

1. 漏洞类型与影响范围
2. 复现步骤
3. 影响版本
4. 可能的修复建议

## Sensitive Data Rules

提交代码前请确认：

1. 不包含 API Key、token、cookie、wxid
2. 不包含真实个人路径、群名、用户标识
3. 不包含聊天原始敏感数据（未脱敏）

可使用仓库内检查清单：

- `GITHUB_RELEASE_CHECKLIST.md`

## Third-party Components

本项目可能依赖第三方工具（如 wxauto 等）。使用前请自行评估：

1. 许可证兼容性
2. 安全风险与供应链风险
3. 与目标平台条款一致性
