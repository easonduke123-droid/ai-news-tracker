# AI News Tracker 使用说明（中文）

版本：v1.0.15+

## 1. 工具简介

AI News Tracker 用于按“平台 + 作者/群组清单”持续跟踪内容，自动过滤低价值信息并生成高质量总结，最终同步到 Obsidian。

## 2. 安装与启动

1. 下载并安装 Windows 安装包，或使用源码运行。
2. 源码运行示例：

```powershell
cd "<your-project-dir>"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py init
python web_app.py
```

3. 浏览器访问：`http://127.0.0.1:5050`

## 3. 首次配置（必须）

在设置页填写：

1. `Vault 路径`：你的 Obsidian Vault 根目录
2. `日报目录`：如 `AI-News/Daily`
3. `数据库文件`：如 `AI-News/AI-News-DB.md`

保存后程序会自动创建缺失目录/文件。

## 4. 平台/作者清单维护

支持两种方式：

1. 手动增删改
2. 批量导入（JSON / YAML / 逐行文本）

逐行导入示例：

```text
zhihu,示例作者A,https://www.zhihu.com/people/<your-member-token>
github,openai,https://github.com/openai
wechat_group,示例研讨群,
```

## 5. 扫描与总结

点击“启动扫描任务”后可看到：

1. 进度条
2. 步骤状态（抓取 -> 过滤 -> 总结 -> 入库 -> 同步）
3. 本次扫描总结（新增数量、核心要点、过滤统计）

支持“暂停”中断当前任务并重新选择配置。

## 6. Obsidian 同步

推荐结构：

```text
<your-vault>/AI-News/
  ├─ Daily/
  ├─ Summaries/
  └─ AI-News-DB.md
```

扫描完成后会自动写入 Markdown 文档，并可在 Obsidian 中直接检索。

## 7. 微信群总结（WxAuto）

### 7.1 目录导入模式（稳定）

适合已有聊天导出文件（txt/md/json）：

1. 选择导入目录
2. 选择群文件
3. 设置时间范围
4. 执行总结并同步

### 7.2 实时模式（在线）

适合实时追踪：

1. 保持 Windows 微信已登录
2. 在 WxAuto 页刷新会话
3. 读取消息或开启监听
4. 执行群总结并写入 Obsidian

## 8. 质量过滤规则

会优先过滤：

1. 水聊、寒暄、纯表情
2. 广告、引流、重复转发
3. 低信息密度内容

会优先保留：

1. 有观点/结论/方法论的内容
2. 与 AI/产品/研发决策相关的信息

## 9. 常见问题

1. 保存配置失败：`unable to open database file`
- 检查路径存在且可写
- 先使用本地简单目录测试（如 `D:/AI-News-Data`）

2. 扫描后 Obsidian 无更新
- 检查 Vault 路径和目标目录
- 检查 Obsidian 是否忽略该目录

3. WxAuto 读不到群
- 确认 PC 微信已登录
- 先在微信中打开目标群，再刷新会话

## 10. 合规与免责声明

请遵守：

1. 当地法律法规
2. 平台服务条款
3. 组织内部数据与隐私规范
