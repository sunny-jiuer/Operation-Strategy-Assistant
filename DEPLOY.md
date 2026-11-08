# ODB 云端部署指南

本文档介绍如何将运营决策大脑（ODB）部署到云端，让用户通过链接即可访问。

## 部署方案对比

| 方案 | 难度 | 费用 | 持久化 | 适合场景 |
|------|------|------|--------|----------|
| Railway | 简单 | 免费额度起步 | 支持 | 推荐，快速上线 |
| Render | 简单 | 免费额度起步 | 支持 | 备选方案 |
| VPS + Docker | 中等 | 服务器费用 | 完全控制 | 需要完全控制权 |

---

## 方案一：Railway 部署（推荐）

Railway 支持 Docker 部署，自带持久化存储，操作最简单。

### 步骤

1. **准备 GitHub 仓库**
   ```bash
   git init
   git add .
   git commit -m "Initial commit for cloud deployment"
   git remote add origin <your-github-repo-url>
   git push -u origin main
   ```

   > 注意：确保 `.env` 已在 `.gitignore` 中，不要上传 API 密钥

2. **注册 Railway**
   - 访问 https://railway.app
   - 使用 GitHub 账号登录

3. **创建项目**
   - 点击 "New Project"
   - 选择 "Deploy from GitHub repo"
   - 选择你的仓库

4. **配置服务**
   - Railway 会自动检测 `Dockerfile`
   - 进入 Settings → Networking
   - 设置端口为 `8501`
   - 生成公开域名（如 `odb-app.up.railway.app`）

5. **添加持久化存储（重要）**
   - 进入 Settings → Volumes
   - 添加 Volume，挂载路径设为 `/app/data`
   - 这将持久化 SQLite 数据库和上传的文件

6. **访问应用**
   - Railway 会提供一个公开 URL
   - 用户通过该 URL 即可访问应用

---

## 方案二：Render 部署

### 步骤

1. **准备 GitHub 仓库**（同上）

2. **注册 Render**
   - 访问 https://render.com
   - 使用 GitHub 账号登录

3. **创建 Web Service**
   - 选择 "New +" → "Web Service"
   - 连接 GitHub 仓库
   - 选择 "Docker" 作为运行环境

4. **配置服务**
   - 名称：`odb-app`
   - 区域：选择离用户最近的区域
   - Dockerfile 路径：`./Dockerfile`

5. **添加持久化磁盘**
   - 进入服务设置
   - 添加磁盘，挂载路径 `/app/data`
   - 大小：至少 1GB

6. **访问应用**
   - Render 提供 `xxx.onrender.com` 域名

---

## 方案三：VPS + Docker Compose

适合有自己的服务器（阿里云、腾讯云等）的情况。

### 步骤

1. **服务器准备**
   ```bash
   # 安装 Docker
   curl -fsSL https://get.docker.com | sh
   sudo systemctl enable docker
   sudo systemctl start docker

   # 安装 Docker Compose
   sudo curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
   sudo chmod +x /usr/local/bin/docker-compose
   ```

2. **上传项目**
   ```bash
   # 在服务器上克隆项目
   git clone <your-repo-url> /opt/odb-app
   cd /opt/odb-app
   ```

3. **启动服务**
   ```bash
   docker-compose up -d --build
   ```

4. **配置反向代理（Nginx + HTTPS）**
   ```nginx
   server {
       listen 80;
       server_name your-domain.com;

       location / {
           proxy_pass http://127.0.0.1:8501;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;

           # WebSocket support for Streamlit
           proxy_http_version 1.1;
           proxy_set_header Upgrade $http_upgrade;
           proxy_set_header Connection "upgrade";
       }
   }
   ```

5. **配置 SSL 证书**
   ```bash
   sudo apt install certbot python3-certbot-nginx
   sudo certbot --nginx -d your-domain.com
   ```

6. **管理服务**
   ```bash
   # 查看日志
   docker-compose logs -f

   # 重启服务
   docker-compose restart

   # 更新代码后重新部署
   git pull
   docker-compose up -d --build

   # 备份数据
   docker-compose exec odb-app cp data/odb_main.db data/backups/odb_backup_$(date +%Y%m%d).db
   ```

---

## 首次使用配置

部署完成后，首次访问应用时需要配置 AI API 密钥：

1. 打开应用链接
2. 进入 **系统设置** 页面
3. 填写 API 配置：
   - API Provider：openai / deepseek / zhipu / custom
   - API Key：你的 API 密钥
   - API Base URL：API 地址
   - Model Name：模型名称
4. 保存配置

> 配置保存在 SQLite 数据库中，重启不会丢失（前提是已配置持久化存储）

---

## 数据持久化说明

| 数据类型 | 存储路径 | 说明 |
|----------|----------|------|
| SQLite 数据库 | `/app/data/odb_main.db` | 所有业务数据和配置 |
| 上传的文档 | `/app/data/uploads/` | 用户上传的文件 |
| 数据库备份 | `/app/data/backups/` | 自动生成的备份 |
| 日志文件 | `/app/data/streamlit.log` | 运行日志 |

> **必须配置持久化存储（Volume）**，否则容器重启后数据会丢失

---

## 注意事项

1. **API 密钥安全**：密钥存储在数据库中，不要将 `.env` 文件上传到 Git
2. **并发限制**：SQLite 单写入者，适合小团队使用（建议 < 50 人同时在线）
3. **文件大小**：上传文件限制为 50MB（可在 `.streamlit/config.toml` 中修改 `maxUploadSize`）
4. **备份**：建议定期备份 `/app/data/` 目录
5. **端口**：默认 8501，如需修改请同步更新 `Dockerfile`、`docker-compose.yml` 和 `.streamlit/config.toml`

---

## 快速验证部署

部署完成后，检查以下接口确认服务正常：

```bash
# 健康检查
curl https://your-domain.com/_stcore/health
# 预期返回: ok

# 访问应用
# 浏览器打开 https://your-domain.com
```
