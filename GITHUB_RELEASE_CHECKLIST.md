# GitHub 对外发布检查清单

发布前请逐项确认：

1. 配置与密钥
- `config/config.yaml` 不提交（已在 `.gitignore`）
- 仅保留 `config/config.example.yaml` 模板
- 代码和文档中不包含真实 `API Key`、token、cookie、wxid

2. 路径与个人信息
- 不包含个人路径（例如 `D:/xxx`、`C:/Users/<name>`）
- 不包含个人群名、个人昵称、个人账号标识
- 示例统一使用占位符（如 `<your-project-dir>`、`示例作者`）

3. 仓库内容
- 不提交构建产物：`dist/`、`build/`、`release/`
- 不提交运行日志：`logs/`、`*.log`
- 不提交本地数据库：`*.db`、`tracker_state.db`
- 不提交本地虚拟环境：`.venv/`、`.venv-build/`

4. 文档一致性
- `README.md` 可从零启动
- `miniapp/README.md` 与 `miniapp/DEPLOY.md` 不含本机绝对路径
- 安装与运行命令均使用通用占位符

5. 最后自检（建议命令）

```powershell
Get-ChildItem -Recurse -File | Select-String -Pattern "D:\\\\|C:\\\\Users\\\\|10-Raw Sources|dachenwiki|wxid_|OPENAI_API_KEY\\s*=\\s*['\\\"]" -CaseSensitive:$false
```

如果输出非空，请先处理再发布。
