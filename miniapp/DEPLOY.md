# 微信小程序部署说明（真机可访问）

## 一、后端部署方式

### 方式 A：本机开发联调（Windows）

```powershell
cd "<your-project-dir>"
powershell -ExecutionPolicy Bypass -File miniapp\deploy\scripts\start_backend_local.ps1
```

或双击：

- `miniapp\deploy\scripts\start_backend_local.bat`

后端默认监听：`http://127.0.0.1:7070`

### 方式 B：服务器常驻（推荐）

1. 安装依赖并启动

```bash
cd /opt/ai-news
python3 -m pip install -r miniapp/backend/requirements.txt
python3 miniapp/backend/server.py
```

2. 配置 systemd（见文件）

- `miniapp/deploy/systemd/ai-news-miniapp.service`

3. 配置 Nginx HTTPS 反向代理（见文件）

- `miniapp/deploy/nginx/ai-news-miniapp.conf`

### 方式 C：Docker

```bash
cd miniapp/deploy/docker
docker compose up -d --build
```

## 二、小程序后台配置（必须）

在微信公众平台 -> 小程序 -> 开发管理 -> 开发设置：

1. 将你的后端 HTTPS 域名加入 **request 合法域名**。
2. 域名必须是 `https://`，证书有效，端口通常 443。
3. 小程序代码里 `baseUrl` 使用该域名，例如：
   - `https://api.your-domain.com`

## 三、小程序工程导入

微信开发者工具导入：

- `<your-project-dir>/miniapp/weapp`

页面：

1. 首页：状态查看、立即扫描
2. 作者清单：导入、增删改、自动补 token、保存
3. 区间回补：按日期回补并写入 Obsidian

## 四、Obsidian 同步目录

后端读取主配置：

- `<your-project-dir>/config/config.yaml`

当前同步目标可在小程序“作者清单”页里改：

- `obsidian.vault_path`
- `obsidian.daily_folder`
- `obsidian.database_file`

## 五、安全建议

1. 生产环境务必设置 `MINIAPP_API_KEY`。
2. 小程序调用时统一在请求头传 `X-API-Key`。
3. 不要把 `OPENAI_API_KEY` 写在前端代码里，只放后端环境变量。
