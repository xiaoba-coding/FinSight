# 云服务器部署 TEI + Qwen3-Embedding-4B（FP16）操作指南

> 适用：FinSight RAG 生产上线 / 全量重建。将 embedding 推理服务部署到云 GPU 服务器，
> 兼顾检索质量（Qwen3-Embedding 与 DashScope v4 同源）与吞吐（本地推理，无 10 条/批限制）。

## 0. 重要事实（实测确认）

- **TEI 1.6（cuda-1.6 镜像）不支持 Qwen3 架构**：启动报 `unknown variant 'qwen3'`。
- **TEI 最新版已支持 Qwen3-Embedding 全系（0.6B/4B/8B）**（官方 supported_models 文档确认，
  架构列表含 "Qwen3"）。必须使用新版本镜像：`ghcr.io/huggingface/text-embeddings-inference:cuda-latest`
  （或 ≥1.7 的版本 tag）。
- 本机（RTX 3060 6GB）跑不动 4B FP16（权重 8GB+），所以上云。

## 1. 服务器选型（GPU 显存计算）

Qwen3-Embedding-4B FP16 需求：
- 权重：4.02B × 2 bytes ≈ **8.0GB**
- 推理激活 + KV cache（max-batch-tokens 控制）：约 2~4GB
- 合计 **≈ 12GB**（batch 较小时）

| 云 GPU | 显存 | 适配度 | 参考价（按量） | 说明 |
|---|---|---|---|---|
| T4 | 16GB | ✅ 可跑（batch 调小） | 2~4 元/h（竞价更低） | 便宜，吞吐一般 |
| L4 / A10 | 24GB | ✅ 舒适 | 4~8 元/h | 推荐：FP16 全量 batch |
| RTX 4090 | 24GB | ✅ 最快 | 6~10 元/h | 吞吐最高 |
| A100 / 4090D | 40/48GB | ✅ 富余 | 贵 | 预算充裕才选 |

**推荐**：学生/学习场景用 **AutoDL / 恒源云 / 阿里云竞价** 的 T4 或 4090 按量实例；
正式上线用包月 A10 24GB（约 2000~3000 元/月）或 4090。

## 2. 服务器初始化（Ubuntu 22.04）

云 GPU 实例一般预装 NVIDIA 驱动（`nvidia-smi` 验证）。

```bash
# 2.1 Docker
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER && newgrp docker

# 2.2 NVIDIA Container Toolkit（容器内用 GPU 必需）
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

## 3. 下载模型

```bash
pip install -U huggingface_hub
export HF_ENDPOINT=https://hf-mirror.com   # 国内加速（证书问题可加 export HF_HUB_DISABLE_SSL=1 或 python -c "import ssl; ssl._create_default_https_context=ssl._create_unverified_context"）
huggingface-cli download Qwen/Qwen3-Embedding-4B --local-dir /opt/models/Qwen3-Embedding-4B
# 注意：TEI 需要 1_Pooling/config.json（Qwen3 的 pooling 配置），下载时自动包含
ls /opt/models/Qwen3-Embedding-4B   # 应有 config.json / model-*.safetensors / 1_Pooling/config.json
```

> 国内网络拉不动 HF 时：用 hf-mirror.com；或在本机下好（工作区已有下载脚本模式），
> `scp -r` 传到服务器 /opt/models。

## 4. 启动 TEI（关键：新版本镜像）

```bash
docker run -d --name tei-qwen3 --gpus all -p 8802:80 \
  -v /opt/models/Qwen3-Embedding-4B:/data \
  ghcr.io/huggingface/text-embeddings-inference:cuda-latest \
  --model-id /data \
  --dtype float16 \
  --max-batch-tokens 16384 \
  --max-client-batch-size 256
# 查看启动日志，出现 "Ready" 即成功
docker logs -f tei-qwen3
```

> - `--dtype float16` = FP16（用户要求）。显存吃紧可改 `--dtype int8`（损失 <1%，显存减半）。
> - `--max-batch-tokens 16384`：单批 token 预算，控制显存与吞吐（3060 实测 16384 稳定）。
> - T4 16GB 若 OOM：降到 `--max-batch-tokens 8192` 并重启。

## 5. 冒烟与吞吐测试

```bash
# 健康检查
curl http://127.0.0.1:8802/health          # 期望 OK

# 向量化（OpenAI 兼容；TEI 忽略 model 名，取维度实测）
curl -X POST http://127.0.0.1:8802/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"input": ["2023年公司实现营业总收入4,110.5万元", "The company reported revenue of 5.2 billion"], "model": "Qwen3-Embedding-4B"}'
# 记录返回向量维度（Qwen3-Embedding-4B MRL 默认输出，实测确认——决定 ES 索引 dims）
```

吞吐测试（本机工作区脚本 `scripts/tei_semantic_check.py` / `bench` 可改 URL 复用）：
```python
import httpx, time
texts = ["公司报告期内实现营业收入增长，主营业务稳步发展。" * 30] * 64
t0 = time.time()
r = httpx.post("http://<服务器IP>:8802/v1/embeddings", json={"input": texts, "model": "Qwen3-Embedding-4B"}, timeout=180)
print(f"{64/(time.time()-t0):.1f} 条/秒")
```

## 6. 接入 FinSight 后端

`src/main/resources/application.yml` 改为指向云服务器：

```yaml
embedding:
  api:
    url: http://<云服务器公网IP>:8802/v1   # 或内网 IP
    key: ""                                # TEI 无需鉴权（建议上云后加 --api-key 参数开鉴权）
    model: Qwen3-Embedding-4B
    batch-size: 16          # 4B 模型：16 条 × ~800token ≈ 13k tokens，贴近 max-batch-tokens
    dimension: <实测维度>    # 1024 或 2048，必须与 ES 索引 dims 一致
finsight:
  embedding:
    concurrency: 4          # 云 GPU 吞吐高，4 并发充分
    retry: 3
    max-failure-ratio: 0.1
```

> 安全：云服务器安全组只对您的 IP/内网开放 8802；TEI 加 `--api-key <key>`，
> 后端 `embedding.api.key` 填同值（WebClient 会自动带 Bearer 头）。

## 7. 全量重向量化（蓝绿切换）

在**本地开发机**执行（后端指向云 TEI，MySQL/ES 都在本地）：

```bash
# 1. 建新索引（dims=实测维度，如 1024）——参照 scripts/es_create_v2_index.py
python scripts/es_create_v2_index.py   # 改 INDEX 名与 dims

# 2. 全量重向量化（64 文件 → 新索引；TEI 吞吐高，预计 20~40 分钟）
python scripts/revectorize_all.py --index knowledge_base_v2 --concurrency 4

# 3. 归属迁移（重向量化写入的是 test-eval 命名空间）
python scripts/es_ownership_migrate.py knowledge_base_v2 18

# 4. 蓝绿切换（删旧物理索引 → 建别名 knowledge_base → v2）
python scripts/es_switch_alias.py --force

# 5. 检索评测（验证质量达标再切生产）
python scripts/eval/eval_retrieval.py --index knowledge_base_v2 --out docs/eval/retrieval/report-qwen3.json
# 对比 v4 基线（R@5≈0.450）：Qwen3-Embedding 与 v4 同源，预期持平或更优
```

## 8. 成本估算

| 场景 | 用量 | 成本 |
|---|---|---|
| 全量重建（一次性） | 28.3 万 chunks @ 4090（~10 分钟）或 T4（~40 分钟） | 2~8 元（按量） |
| 日常增量（新上传 PDF） | 单份年报 ~5k chunks @ T4 | 0.5~2 元/份（或本地 CPU 0.6B 兜底） |
| 持续服务（上线） | 4090 包月 ~24h 运行 | 2500~4000 元/月 |
| 对照：DashScope API | 28.3 万条 × ~0.0005 元/千 token | 数百元 + 不可控排队 |

## 9. 常见问题

| 问题 | 原因 | 解决 |
|---|---|---|
| `unknown variant 'qwen3'` | TEI 版本太旧（1.6） | 用 `cuda-latest` 或 ≥1.7 镜像 |
| `Free memory ... less than desired GPU memory utilization` | 显存不足 | 降 `--max-batch-tokens`；或 `--gpu-memory-utilization 0.8`（TEI 支持）；或换 24GB 卡 |
| WSL2 上 `UVA is not available` | vLLM 在 WSL2 的 GPU 虚拟化限制 | 云服务器是 Linux 原生，无此问题；本地改用 TEI（Candle 后端） |
| 返回向量维度与预期不符 | MRL 模型默认维度 | 实测确认后设 ES 索引 dims；ES dims 不可改，须建新索引 |
| 端口不通 | 安全组未放行 | 云控制台安全组放行 8802（建议仅限内网/白名单 IP） |

## 10. 学习要点（面试可讲）

1. **推理层与模型层解耦**：TEI 提供统一 OpenAI 兼容接口，换模型只改 --model-id，系统零改动
2. **显存预算工程**：FP16 权重 + KV cache + batch tokens 三者平衡（max-batch-tokens 是核心旋钮）
3. **评测门禁先行**：先 A/B（Recall/MRR/NDCG 对比 v4 基线）再全量重建，劣化可回退
4. **蓝绿切换**：ES 别名原子切换，旧索引保留一周回退窗口
5. **成本意识**：按量 vs 包月、竞价实例、一次性重活 vs 持续服务
