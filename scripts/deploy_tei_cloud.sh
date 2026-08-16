#!/usr/bin/env bash
# FinSight RAG 云服务器一键部署：TEI + Qwen3-Embedding-4B (FP16)
# 用法: bash deploy_tei_cloud.sh [model_id] [port]
#   model_id 默认 Qwen/Qwen3-Embedding-4B；也可传 0.6B/8B 或本地路径
set -euo pipefail

MODEL_ID="${1:-Qwen/Qwen3-Embedding-4B}"
PORT="${2:-8802}"
MODEL_DIR="/opt/models/$(basename "$MODEL_ID")"
LOG="deploy_tei_cloud.log"

echo "==> [1/5] 检查 NVIDIA 驱动"
nvidia-smi >/dev/null 2>&1 || { echo "ERROR: nvidia-smi 不可用，请确认 GPU 驱动已装"; exit 1; }
nvidia-smi | head -4

echo "==> [2/5] 检查 Docker + NVIDIA Container Toolkit"
if ! command -v docker >/dev/null; then
  echo "安装 Docker..."
  curl -fsSL https://get.docker.com | sh
fi
if ! docker info 2>/dev/null | grep -q "Runtimes:.*nvidia"; then
  echo "安装 NVIDIA Container Toolkit..."
  distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
  curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
    | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
  curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.list \
    | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
    | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null
  sudo apt-get update -qq && sudo apt-get install -y -qq nvidia-container-toolkit
  sudo nvidia-ctk runtime configure --runtime=docker
  sudo systemctl restart docker
fi

echo "==> [3/5] 下载模型（hf-mirror 加速）"
if [ -f "$MODEL_DIR/config.json" ]; then
  echo "模型已存在: $MODEL_DIR"
else
  pip install -q -U huggingface_hub || sudo pip install -q -U huggingface_hub
  export HF_ENDPOINT=https://hf-mirror.com
  huggingface-cli download "$MODEL_ID" --local-dir "$MODEL_DIR"
fi
# 校验关键文件
for f in config.json model.safetensors 1_Pooling/config.json; do
  [ -e "$MODEL_DIR/$f" ] || [ -n "$(ls "$MODEL_DIR"/model-*.safetensors 2>/dev/null | head -1)" ] \
    || { echo "ERROR: 缺少 $f"; exit 1; }
done
echo "模型文件 OK: $(du -sh "$MODEL_DIR" | cut -f1)"

echo "==> [4/5] 启动 TEI（cuda-latest，支持 Qwen3 架构）"
docker rm -f tei-qwen3 2>/dev/null || true
docker run -d --name tei-qwen3 --gpus all -p "$PORT":80 \
  -v "$MODEL_DIR":/data \
  ghcr.io/huggingface/text-embeddings-inference:cuda-latest \
  --model-id /data --dtype float16 \
  --max-batch-tokens 16384 --max-client-batch-size 256

echo "==> [5/5] 等待 Ready（最多 180s）"
for i in $(seq 1 36); do
  if curl -sf "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
    echo "TEI Ready! http://127.0.0.1:$PORT/health"
    break
  fi
  sleep 5
  [ "$i" = "36" ] && { echo "ERROR: 启动超时，查看日志 docker logs tei-qwen3"; exit 1; }
done

echo "==> 冒烟测试"
curl -sf -X POST "http://127.0.0.1:$PORT/v1/embeddings" \
  -H 'Content-Type: application/json' \
  -d '{"input": ["2023年公司实现营业总收入4,110.5万元", "The company reported revenue of 5.2 billion"], "model": "'$MODEL_ID'"}'
echo
echo "部署完成！服务器端口 $PORT；公网访问请放行安全组"
