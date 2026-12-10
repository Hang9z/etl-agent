# 云服务器选型与部署手册（ETL-Agent 2.8）

## 1. 服务器选型建议

因为 Apache Doris（FE + BE）与 Apache SeaTunnel Zeta 属于 Linux 原生引擎，推荐按以下规格租用云服务器（**按量付费随用随开最省钱**）：

| 方案 | 推荐规格 | 适用说明 |
| --- | --- | --- |
| **标准推荐** | **Ubuntu 22.04 / 24.04 LTS · 4 核 16 GB · 60~80 GB 云盘** | 稳定运行 `PostgreSQL + Redis + MySQL + Doris(FE+BE) + SeaTunnel Zeta`，不爆内存 |
| 极限省钱降配 | 4 核 8 GB · 50 GB 云盘 | 需限制 Java 堆内存，或测试阶段暂不启动 Doris/SeaTunnel（仅跑 PG + Redis + MySQL） |
| 老服务器复用 | 如果已有之前上课的 2核16G CentOS 服务器 | 停掉本项目不用的 Elasticsearch 容器即可省出 2~4G 内存，直接补上 MySQL 与 SeaTunnel 容器 |

---

## 2. 安全组放行端口（务必只放行你本地电脑公网 IP！）

> 登录云厂商控制台 → 安全组 → 入方向规则：建议源地址填 `<你的本机公网IP>/32`，不要对 `0.0.0.0/0` 暴露数据库端口。

| 端口 | 服务 | 用途 |
| --- | --- | --- |
| `22` | SSH | 远程登录维护 |
| `5432` | PostgreSQL | 控制面 `etl_agent` 库 + LangGraph Checkpoint |
| `6379` | Redis | Celery Broker + Capability 防重放 Guard |
| `3306` | MySQL 8.0 | `shop_oltp` 源端业务库 |
| `8030` / `9030` | Apache Doris FE | HTTP 管理台 / MySQL 协议查询端口 |
| `8040` | Apache Doris BE | Stream Load / 数据写入端口 |
| `5801` | Apache SeaTunnel Zeta | Zeta 集群 REST 提交与监控端口 |
| `8200`（可选） | HashiCorp Vault | 仅当启用 `--profile vault` 时需要 |

---

## 3. 服务器初始化命令（Ubuntu 22.04/24.04）

```bash
# 1. 更新软件源并安装 Docker & Compose 插件
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 curl mysql-client
sudo systemctl enable --now docker

# 2. Doris BE 必需系统参数（关闭 swap + 放开内存映射）
sudo swapoff -a
sudo sed -i '/ swap / s/^/#/' /etc/fstab
echo "vm.max_map_count=2000000" | sudo tee -a /etc/sysctl.conf
sudo sysctl -p
```

---

## 4. 启动全部中间件并初始化 Doris 表

将本仓库 `infra/` 目录上传到服务器（例如 `/opt/etl-agent/infra`），执行：

```bash
cd /opt/etl-agent/infra

# 注意：若从本地电脑直连服务器 Doris，请把 DORIS_BE_HOST 设为服务器公网或内网可达 IP
export DORIS_BE_HOST=127.0.0.1

docker compose up -d
docker compose ps
```

等待所有容器进入 `healthy` 状态后，导入 Doris 目标表结构：

```bash
# 查看 Doris BE 是否已自动注册且 Alive=true
sudo docker exec etl-doris-fe mysql -h127.0.0.1 -P9030 -uroot -e "SHOW BACKENDS\G"

# 导入目标宽表与错误分流表
sudo docker exec -i etl-doris-fe mysql -h127.0.0.1 -P9030 -uroot < ./init/doris/01_init_dw.sql
```

---

## 5. 本地开发电脑连接配置

在本地电脑 `d:\code\etl-agent\conf\.env` 中把 `127.0.0.1` 替换为云服务器 IP：

```dotenv
ETL_DATABASE_URL=postgresql+psycopg://etl_agent:etl_agent_123@<服务器IP>:5432/etl_agent
ETL_REDIS_URL=redis://<服务器IP>:6379/0
SEATUNNEL_REST_URL=http://<服务器IP>:5801
```
