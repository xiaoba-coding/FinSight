#!/usr/bin/env bash
# =============================================================================
# FinSight RAG —— 语料/数据集准备脚本
# -----------------------------------------------------------------------------
# 说明：data/ 目录体积大（>300MB 年报 PDF + 评测集），不随仓库上传。
#      本脚本用于在克隆后重建 data/ 目录结构与可公开获取的部分语料。
#
# 普通使用（网页上传 PDF 跑 RAG）**不需要** data/，跳过本脚本即可；
# 仅当你要跑 批量入库（scripts/ingest_all.py）或 三级评测（scripts/eval/）时才需要。
#
# 用法：
#   bash scripts/download_data.sh              # 创建目录 + 下载公开语料
#   bash scripts/download_data.sh --no-finqa   # 仅创建目录结构
# =============================================================================
set -euo pipefail

cd "$(dirname "$0")/.."   # 项目根目录
ROOT="$(pwd)"
DATA_DIR="$ROOT/data"

mkdir -p "$DATA_DIR"/{pdf,pdf_en,parse-tmp,FinAR-Bench,FinQA-main}
echo "[1/3] 已创建 data/ 目录结构：$DATA_DIR"

# ---------------------------------------------------------------------------
# FinQA 数据集（公开 GitHub 仓库，https://github.com/CZWin32768/FinQA）
# 评测脚本引用路径：data/FinQA-main/FinQA-main/dataset/{dev,train,test}.json
# ---------------------------------------------------------------------------
if [[ "${1:-}" != "--no-finqa" ]]; then
  echo "[2/3] 下载 FinQA 数据集（约 150MB，含 train/dev/test）..."
  if command -v git >/dev/null 2>&1; then
    git clone --depth 1 https://github.com/CZWin32768/FinQA.git "$DATA_DIR/FinQA-main/FinQA-main" \
      || echo "⚠️  FinQA 克隆失败，可手动下载：https://github.com/CZWin32768/FinQA/archive/refs/heads/main.zip"
  else
    echo "⚠️  未安装 git，请手动下载：https://github.com/CZWin32768/FinQA/archive/refs/heads/main.zip"
  fi
else
  echo "[2/3] 跳过 FinQA 下载（--no-finqa）"
fi

echo "[3/3] 剩余数据请按需手动准备："
echo "  - FinAR-Bench（评测集 dev/test + pdf_extractor_result）：目前为本地构建，未随仓库分发；"
echo "    可从原始论文仓库或自行基于年报构建后放入 data/FinAR-Bench/"
echo "  - 中文年报 PDF（data/pdf）：巨潮资讯网 https://www.cninfo.com.cn 下载上市公司年报/半年报"
echo "  - 英文 10-K（data/pdf_en）：可用脚本从 SEC EDGAR 拉取："
echo "      python scripts/fetch_10k.py --output-dir data/pdf_en"
echo ""
echo "完成。数据就绪后，批量入库：python scripts/ingest_all.py（详见 scripts/ 下各脚本用法）。"
