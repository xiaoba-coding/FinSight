# FinSight RAG —— 面向上市公司年报财务核验的智能 RAG 系统

> 基于开源 RAG 系统改造的金融领域垂直应用：面向上市公司年报/半年报/季报的 PDF 结构化解析、层级分块、向量化、混合检索与生成式问答，内置财务计算引擎，为投研分析与财务核验提供指标查询、报表解读与跨表推理能力。

## 核心能力

- **PDF 结构化解析**：pdfplumber + Camelot 双模式表格还原 + 版面阅读顺序 + 扫描件 OCR 兜底；支持中英文年报（含 SEC 10-K HTML）
- **财务计算引擎**：NL2Program 链路——LLM 仅生成结构化计算程序，Python（pandas/Decimal）沙箱精确执行，跨表取值与多步数值推理，结果附计算过程，杜绝大模型直接算数
- **层级分块**：标题栈递归分块、表格整块入库、重叠滑窗，chunk 携带 pageNo/headingPath/blockType 元数据
- **混合检索**：ES KNN + BM25 双路融合，财务规则粗排（表格完整性/指标对齐/跨期），Qwen3-Reranker 交叉编码器精排
- **RAG 问答**：审计领域 Prompt、片段级引用溯源（页码/报表位置）、置信度过滤、WebSocket 流式
- **评测体系**：解析（表格还原 F1/单元格正确率）、检索（Recall@k/MRR/NDCG）、问答（FinQA + RAGAS）三级管线

## 技术栈

Spring Boot 3 · Spring Security + JWT · MySQL · Redis · Kafka · Elasticsearch 8 · MinIO · Python 微服务（FastAPI / pdfplumber / Camelot / PaddleOCR / pandas / sympy）· DeepSeek · DashScope Embedding / Qwen3-Reranker · Vue 3

## 快速开始（约 10 分钟跑起来）

### 0. 前置要求

| 依赖 | 版本 |
|---|---|
| JDK | 17 |
| Maven | 3.8.6+ |
| Node.js / pnpm | 18.20+ / 8.7+ |
| Python | 3.12（解析微服务） |
| Docker + Docker Compose | 用于启动 MySQL/Redis/Kafka/ES/MinIO |

另外需要两个 API Key（[DeepSeek 开放平台](https://platform.deepseek.com) 与 [阿里云百炼](https://bailian.console.aliyun.com)）：
`DEEPSEEK_API_KEY`（LLM 对话/财务计算程序生成）与 `FINSIGHT_RERANK_API_KEY`（检索精排，百炼的 qwen3-rerank）。

### 1. 配置环境变量

```bash
# Linux / macOS
export DEEPSEEK_API_KEY=sk-xxxxxxxx
export FINSIGHT_RERANK_API_KEY=sk-xxxxxxxx

# Windows PowerShell
# $env:DEEPSEEK_API_KEY="sk-xxxxxxxx"
# $env:FINSIGHT_RERANK_API_KEY="sk-xxxxxxxx"
```

> 所有配置项都支持环境变量覆盖（默认值见 [配置参考](#配置参考)），**API Key 不要写进任何配置文件**。

### 2. 启动依赖服务（MySQL / Redis / Kafka / Elasticsearch / MinIO）

```bash
cd docs
docker-compose up -d
```

- 首次启动 ES 会自动安装 IK 中文分词插件并生成 https 自签证书，约需 1~2 分钟；应用侧已忽略证书校验，无需额外配置。
- Kafka 容器会顺带创建应用所需的 4 个 topic。
- 服务默认口令与 `application.yml` 默认值一致：MySQL/Redis/ES 密码 `123456`、MinIO `minioadmin/minioadmin`。

### 3. 创建 MinIO 桶（仅首次）

应用默认使用 `uploads` 桶（代码未做自动创建），用 mc 或控制台创建一次：

```bash
docker run --rm --network host minio/mc alias set local http://localhost:9000 minioadmin minioadmin
docker run --rm --network host minio/mc mb local/uploads
```

或在浏览器打开 MinIO 控制台 `http://localhost:9001`（minioadmin/minioadmin）手动创建 `uploads` 桶。

### 4. 启动 Embedding 服务（端口 8802，默认 profile 使用本地 TEI）

```bash
docker run -d --name tei-qwen3 -p 8802:80 \
  ghcr.io/huggingface/text-embeddings-inference:cpu-latest \
  --model-id Qwen/Qwen3-Embedding-0.6B
```

> 想用云端 embedding（DashScope text-embedding-v4）？改用 dev profile 启动后端并设置 `EMBEDDING_API_KEY` 即可，详见 [常见问题](#常见问题) 第 4 条。
> 详细 TEI 部署（含 GPU 服务器方案）见 `docs/10-云服务器部署-TEI-Qwen3.md`。

### 5. 启动 Python 解析微服务（端口 8801）

```bash
cd python/parse-service
cp .env.example .env     # 按注释把 FINSIGHT_ALLOWED_BASE_DIRS 改成 <项目根目录>/data 的绝对路径
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8801 --workers 1
```

> Windows 上安装 `camelot` 需要 Ghostscript，见 [常见问题](#常见问题) 第 5 条。

### 6. 启动后端（端口 8081）

```bash
# 项目根目录下执行
mvn spring-boot:run -Dspring-boot.run.jvmArguments="-Dreactor.netty.preferIPv4Stack=true"
```

- MySQL 表结构（JPA `ddl-auto: update`）与 ES 索引（`EsIndexInitializer`）都会在启动时自动创建。
- 默认 profile 已与 `docs/docker-compose.yaml` 对齐；管理员账号自动初始化 `admin / admin123`。

### 7. 启动前端

```bash
cd frontend
pnpm install
pnpm dev
```

浏览器访问 `http://localhost:5173`（dev 代理将 `/api` 转发到后端 8081），使用 `admin / admin123` 登录。

---

## 配置参考

### 环境变量（`src/main/resources/application.yml` 支持的全部覆盖项）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | （空） | **必填**。LLM 对话 / 财务计算程序生成 |
| `FINSIGHT_RERANK_API_KEY` | （空） | **必填**。Qwen3-Reranker 检索精排（百炼） |
| `EMBEDDING_API_KEY` | （空） | 使用云端 embedding（dev profile）时必填 |
| `MYSQL_HOST/PORT/USER/PASSWORD` | `localhost/3306/root/123456` | MySQL |
| `REDIS_HOST/PORT/PASSWORD` | `localhost/6379/123456` | Redis |
| `ES_HOST/PORT/SCHEME/USERNAME/PASSWORD` | `localhost/9200/https/elastic/123456` | Elasticsearch |
| `MINIO_ENDPOINT/ACCESS_KEY/SECRET_KEY` | `http://localhost:9000/minioadmin/minioadmin` | MinIO |
| `JWT_SECRET_KEY` | dev 默认值 | **生产环境必须覆盖**（勿用默认值） |
| `ADMIN_USERNAME/ADMIN_PASSWORD` | `admin/admin123` | 首次启动初始化的管理员 |
| `FINSIGHT_ALLOWED_BASE_DIR` | `${user.dir}/data` | Java 侧文件白名单根目录，需与 Python 侧 `FINSIGHT_ALLOWED_BASE_DIRS` 指向同一目录 |
| `FINSIGHT_PARSE_BASE_URL` | `http://localhost:8801` | Python 解析微服务地址 |
| `EMBEDDING_API_URL` | `http://127.0.0.1:8802/v1`（默认） | TEI 本地地址；dev profile 为 DashScope 云端地址 |

### 数据目录（`data/`，不随仓库上传）

`data/` 仅用于**批量入库**（`scripts/ingest_all.py`）与**三级评测**（`scripts/eval/`），普通使用直接网页上传 PDF 即可。需要时运行：

```bash
bash scripts/download_data.sh
```

英文 10-K 也可用 `python scripts/fetch_10k.py --output-dir data/pdf_en` 从 SEC EDGAR 拉取。

## 目录结构

```
src/                    Spring Boot 后端（Java 17）
frontend/               Vue 3 前端（pnpm）
homepage/               项目落地页（Vite + Tailwind）
python/parse-service/   Python 解析/计算/重排微服务（FastAPI，端口 8801）
scripts/                批量入库 / 建索引 / 评测 / 数据准备脚本
docs/                   开发/设计/评测文档 + docker-compose.yaml + ddl.sql
data/                   年报语料与评测数据集（gitignore，需自行准备）
```

## 常用命令

```bash
# 后端：构建 / 测试 / 运行
mvn clean package
mvn test
mvn spring-boot:run -Dspring-boot.run.profiles=dev

# 前端
cd frontend && pnpm dev          # 开发
cd frontend && pnpm build        # 构建
cd frontend && pnpm typecheck    # 类型检查

# 依赖服务
cd docs && docker-compose up -d
cd docs && docker-compose down
```

## 常见问题

1. **上传后一直"解析中"**：依次检查 Kafka 容器是否健康（`docker-compose ps`）、Python 服务 8801 是否在监听（`curl http://localhost:8801/docs` 或 `netstat -ano | findstr 8801`）、后端日志 `logs/`。
2. **上传合并报 BucketNotFound**：没有创建 MinIO `uploads` 桶，见步骤 3。
3. **ES 连接失败**：确认 `ES_SCHEME` 与你的 ES 一致（本仓库 docker-compose 为 https；自建 http 则设 `ES_SCHEME=http`）。
4. **切换 embedding 模型后检索异常**：向量维度必须与 ES 索引一致（默认 qwen3-embedding=1024；DashScope v4=2048）。切换后删除旧索引让 `EsIndexInitializer` 重建，或参考 `scripts/es_create_v4eval_index.py`。
5. **camelot 安装失败（Windows）**：`camelot-py[base]` 依赖 Ghostscript，安装后需保证 `gswin64c` 在 PATH 中。
6. **登录提示失败**：确认 MySQL 已就绪且后端日志无初始化异常；默认管理员 `admin/admin123`，可通过 `ADMIN_PASSWORD` 覆盖。
7. **端口冲突**：修改 `docs/docker-compose.yaml` 的映射端口，并用对应环境变量调整 `application.yml`。

## 文档

- 需求与架构：`docs/01-需求与范围.md`、`docs/02-总体架构.md`
- 设计与 API：`docs/03-后端设计.md`、`docs/06-API设计.md`
- 开发计划：`docs/07-开发计划与里程碑.md`
- 评测方案：`docs/08-评测方案.md`

## License

MIT
