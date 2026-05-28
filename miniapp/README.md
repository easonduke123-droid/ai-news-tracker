# AI News 微信小程序版

本目录包含两部分：

- `miniapp/backend`：Python Flask API（复用现有抓取、总结、Obsidian 同步、定时任务）
- `miniapp/weapp`：微信小程序前端（作者管理、导入、补全token、扫描、回补）

## 1. 启动后端

```powershell
cd "<your-project-dir>"
python -m pip install -r miniapp\backend\requirements.txt
$env:MINIAPP_HOST="0.0.0.0"
$env:MINIAPP_PORT="7070"
# 可选：设置 API Key
# $env:MINIAPP_API_KEY="your_key"
python miniapp\backend\server.py
```

## 2. 打开小程序工程

在微信开发者工具中导入目录：

`<your-project-dir>/miniapp/weapp`

首次进入首页可设置：

- 后端地址（开发机）如：`http://127.0.0.1:7070`
- API Key（若后端设置了 `MINIAPP_API_KEY`）

## 3. 小程序功能对应

- 首页：服务状态、立即扫描
- 作者清单页：
  - 编辑 Obsidian 路径
  - 作者增删改
  - 批量导入清单
  - 自动补全 member_token
- 区间回补页：
  - 指定起止日期
  - 回补并写入数据库

## 4. 线上部署建议

小程序真机访问必须使用 HTTPS 域名，并在小程序后台配置 request 合法域名。
建议把 `miniapp/backend/server.py` 部署到云服务器（Nginx + HTTPS）。

## 5. API 列表

- `GET /api/health`
- `GET /api/status`
- `GET /api/config`
- `POST /api/config`
- `POST /api/sources/import`
- `POST /api/sources/resolve`
- `POST /api/run-once`
- `POST /api/backfill`

鉴权：可选 `X-API-Key` 请求头。
