#!/usr/bin/env bash
# =============================================================================
# FinSight RAG M4 三级评测一键复跑（run_eval.sh）
#
# 用法：
#   run_eval.sh [parse|retrieval|qa|all] [--limit N] [--dry-run]
#      parse      解析评测（默认 10 家；--limit N 只跑前 N 家）
#      retrieval  检索评测（默认 120 条；--limit N 冒烟）
#      qa         问答/计算评测（默认 883 条；--limit N 冒烟）
#      all        准备 + 三级全部（步骤级容错，失败续跑并标注）
#      --dry-run  只做前置检查并打印将执行的命令，不实际运行
#
# 特性：
#   - 不用全局 set -e：步骤级容错，失败写 logs/step-<名>.fail 并继续后续步骤；
#   - 前置检查：8801 /parse 可用（/openapi.json 200）、后端登录成功；
#   - 分步计时；最终汇总写 docs/eval/report-YYYYMMDD.md（数据版本/参数快照/指标表/
#     失败清单/复跑命令，模板见 docs/08-评测方案.md §六）；
#   - 环境变量：PY_SERVICE_URL（8801 地址，默认 http://127.0.0.1:8801）、
#     ES_URL / MYSQL_URL（保留位，当前脚本集未直连，供后续扩展）。
#
# 注意：Windows 下请用 Git Bash 或 WSL 运行；路径以项目根为基准。
# =============================================================================

set -u  # 仅拒绝未定义变量；不使用全局 set -e（步骤级容错）

# ---- 路径 ----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
EVAL_DIR="$SCRIPT_DIR"
LOGS_DIR="$EVAL_DIR/logs"
SUMMARY_DIR="$PROJECT_ROOT/docs/eval"
PYTHON="python"
TODAY="$(date +%Y%m%d)"

mkdir -p "$LOGS_DIR" "$SUMMARY_DIR"

# ---- 服务地址（可用环境变量覆盖） ----
PY_SERVICE_URL="${PY_SERVICE_URL:-http://127.0.0.1:8801}"
BACKEND_URL="http://localhost:8081"
LOGIN_USER="finsight_test"
LOGIN_PASS="Test123456"

DRY_RUN=0
LIMIT_ARGS=()

# =============================================================================
# 小工具
# =============================================================================
log() { echo "[run_eval] $*"; }

step_fail() {  # 步骤失败：写 .fail 标记文件并记录原因
  local name="$1" reason="$2"
  echo "$reason" > "$LOGS_DIR/step-$name.fail"
  log "步骤 $name 失败 → $LOGS_DIR/step-$name.fail"
}

step_ok() { rm -f "$LOGS_DIR/step-$1.fail"; }

run_step() {  # 步骤级容错执行：run_step <名> <命令...>
  local name="$1"; shift
  log "── 步骤 [$name] 开始 ──"
  local start_s end_s rc
  start_s="$(date +%s)"
  # 注意：无全局 set -e / pipefail，必须用 PIPESTATUS 捕获命令真实退出码（tee 会掩盖）
  "$@" 2>&1 | tee "$LOGS_DIR/step-$name.log"
  rc="${PIPESTATUS[0]}"
  end_s="$(date +%s)"
  if [ "$rc" = "0" ]; then
    step_ok "$name"
    log "步骤 [$name] 完成，耗时 $((end_s - start_s))s"
    return 0
  else
    step_fail "$name" "exit=$rc 耗时 $((end_s - start_s))s（见 step-$name.log）"
    log "步骤 [$name] 失败，耗时 $((end_s - start_s))s，继续后续步骤"
    return 1
  fi
}

# =============================================================================
# 前置检查
# =============================================================================
precheck() {
  local ok=1
  log "前置检查 1/2：8801 解析服务 /openapi.json"
  local code
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$PY_SERVICE_URL/openapi.json" 2>/dev/null)"
  if [ "$code" = "200" ]; then
    log "  ✓ $PY_SERVICE_URL/openapi.json → 200"
  else
    log "  ✗ 8801 不可用（HTTP $code）。请先启动 Python 解析服务（python/parse-service）。"
    ok=0
  fi

  log "前置检查 2/2：后端登录（$BACKEND_URL/api/v1/users/login，用户 $LOGIN_USER）"
  local login_body login_resp
  login_body="{\"username\":\"$LOGIN_USER\",\"password\":\"$LOGIN_PASS\"}"
  login_resp="$(curl -s --max-time 15 -X POST "$BACKEND_URL/api/v1/users/login" \
    -H 'Content-Type: application/json' -d "$login_body" 2>/dev/null)"
  if echo "$login_resp" | grep -q '"token"'; then
    log "  ✓ 后端登录成功（已获取 token）"
  else
    log "  ✗ 后端登录失败：$(echo "$login_resp" | head -c 200)"
    ok=0
  fi

  if [ "$ok" != "0" ]; then
    log "前置检查不通过，终止（可先修复环境后重跑）"
    exit 1
  fi
}

# =============================================================================
# 三个评测步骤
# =============================================================================
step_prepare() {
  run_step "prepare" "$PYTHON" "$EVAL_DIR/prepare_datasets.py" --refresh
}

step_parse() {
  run_step "parse" "$PYTHON" "$EVAL_DIR/eval_parse.py" "${LIMIT_ARGS[@]}"
}

step_retrieval() {
  run_step "retrieval" "$PYTHON" "$EVAL_DIR/eval_retrieval.py" "${LIMIT_ARGS[@]}"
}

step_qa() {
  run_step "qa" "$PYTHON" "$EVAL_DIR/eval_e2e.py" "${LIMIT_ARGS[@]}"
}

# =============================================================================
# 汇总报告 docs/eval/report-YYYYMMDD.md（读最新三份 JSON 报告）
# =============================================================================
write_summary() {
  log "汇总报告 → $SUMMARY_DIR/report-$TODAY.md"
  "$PYTHON" - "$SUMMARY_DIR" "$TODAY" "$EVAL_DIR" <<'PY'
# -*- coding: utf-8 -*-
"""run_eval.sh 内嵌：汇总最近一次三级评测 JSON 报告 → markdown"""
import glob, json, os, sys

summary_dir, today, eval_dir = sys.argv[1], sys.argv[2], sys.argv[3]
def latest(sub):
    """取该子目录下最近一次运行（按 mtime）的报告 JSON。"""
    fs = glob.glob(os.path.join(summary_dir, sub, "report-*.json"))
    return max(fs, key=os.path.getmtime) if fs else None

def fmt(v, digits=4):
    """float → 百分比/小数展示；None → '-'。"""
    if v is None:
        return "-"
    return f"{v:.{digits}f}"

lines = []
lines.append(f"# 评测报告 {today[:4]}-{today[4:6]}-{today[6:]}")
lines.append("")
lines.append("## 参数快照（数据版本）")
lines.append("- 数据集：FinAR-Bench dev（10 家三大表）+ FinQA dev（883 条）")
lines.append("- 指标口径见 docs/08-评测方案.md §4；命中判定/清洗口径见各脚本 docstring")
lines.append("")

# 解析
p = latest("parse")
if p:
    r = json.load(open(p, encoding="utf-8"))
    s = r["summary"]
    lines.append("## 解析评测（docs/eval/parse）")
    lines.append(f"- 表格还原 F1 = {fmt(s.get('f1'))}（P={fmt(s.get('precision'))} "
                 f"R={fmt(s.get('recall'))}，{s.get('companies')} 家 / 豁免 {s.get('exemption_count')}）")
    lines.append(f"- 单元格正确率 = {fmt(s.get('cell_accuracy'))}；覆盖率 = {fmt(s.get('cell_coverage'))}")
    if s.get("page_recall") is not None:
        lines.append(f"- 页文本召回 = {fmt(s.get('page_recall'))}（{s.get('page_recall_n')} 家）")
    lines.append("")
else:
    lines.append("## 解析评测\n- 未运行（或报告缺失）\n")

# 检索
p = latest("retrieval")
if p:
    r = json.load(open(p, encoding="utf-8"))
    pre = r["summary"].get("gt_index_precheck", {})
    lines.append("## 检索评测（新旧对比，docs/eval/retrieval）")
    lines.append(f"- GT 入库前置检查：{pre.get('indexed_companies', '?')}/{pre.get('total', '?')}"
                 + (" ⚠️ GT 未入库 → 结果标注'部分链路未就绪'" if pre.get("indexed_companies") == 0 else ""))
    for k, a in r["summary"]["paths"].items():
        tag = "新路（rerank）" if k == "rerank_True" else "旧路（无 rerank）"
        lines.append(f"- {tag}：Recall@5={fmt(a.get('recall5'))} Recall@10={fmt(a.get('recall10'))} "
                     f"MRR={fmt(a.get('mrr'))} NDCG@10={fmt(a.get('ndcg10'))}（n={a.get('n')}，"
                     f"空结果 {fmt(a.get('empty_ratio'))}）")
    lines.append("")
else:
    lines.append("## 检索评测\n- 未运行（或报告缺失）\n")

# 问答
p = latest("qa")
if p:
    r = json.load(open(p, encoding="utf-8"))
    s = r["summary"]
    lines.append("## 问答/计算评测（docs/eval/qa）")
    lines.append(f"- FinQA 数值 EM = {fmt(s.get('em_rate'))}（{s.get('em_count')}/{s.get('total')}，分母=全体样本）")
    lines.append(f"- 执行成功率 = {fmt(s.get('exec_rate'))}（{s.get('exec_ok')}/{s.get('attempted')}，可执行样本）")
    lines.append(f"- 失败分类：{json.dumps(s.get('failure_breakdown', {}), ensure_ascii=False)}")
    lines.append("")
else:
    lines.append("## 问答/计算评测\n- 未运行（或报告缺失）\n")

# 失败步骤
fails = sorted(glob.glob(os.path.join(eval_dir, "logs", "step-*.fail")))
if fails:
    lines.append("## 失败步骤（续跑标记）")
    for f in fails:
        reason = open(f, encoding="utf-8").read().strip()
        lines.append(f"- {os.path.basename(f)}：{reason}")
    lines.append("")
else:
    lines.append("## 失败步骤\n- 无\n")

lines.append("## 复跑命令")
lines.append("```bash")
lines.append("cd scripts/eval && bash run_eval.sh all        # 全量")
lines.append("cd scripts/eval && bash run_eval.sh parse      # 仅解析")
lines.append("cd scripts/eval && bash run_eval.sh retrieval  # 仅检索")
lines.append("cd scripts/eval && bash run_eval.sh qa         # 仅问答")
lines.append("```")
out = os.path.join(summary_dir, f"report-{today}.md")
open(out, "w", encoding="utf-8").write("\n".join(lines))
print(f"已写 {out}")
PY
}

# =============================================================================
# 主流程
# =============================================================================
MODE="${1:-all}"
shift 1 2>/dev/null || true
while [ "$#" -gt 0 ]; do
  case "$1" in
    --limit) shift; LIMIT_ARGS=("--limit" "$1") ;;
    --dry-run) DRY_RUN=1 ;;
    *) log "忽略未知参数: $1" ;;
  esac
  shift
done

case "$MODE" in
  parse|retrieval|qa|all|prepare) ;;
  *) echo "用法: run_eval.sh [parse|retrieval|qa|all] [--limit N] [--dry-run]"; exit 2 ;;
esac

log "=== FinSight RAG M4 评测启动（mode=$MODE, dry_run=$DRY_RUN, limit=${LIMIT_ARGS[*]:-无}）==="
precheck

if [ "$DRY_RUN" = "1" ]; then
  log "dry-run：以下步骤将执行（未实际运行）"
  [ "$MODE" = "all" ] || [ "$MODE" = "prepare" ] && log "  prepare_datasets.py --refresh"
  [ "$MODE" = "all" ] || [ "$MODE" = "parse" ] && log "  eval_parse.py ${LIMIT_ARGS[*]}"
  [ "$MODE" = "all" ] || [ "$MODE" = "retrieval" ] && log "  eval_retrieval.py ${LIMIT_ARGS[*]}"
  [ "$MODE" = "all" ] || [ "$MODE" = "qa" ] && log "  eval_e2e.py ${LIMIT_ARGS[*]}"
  exit 0
fi

case "$MODE" in
  prepare) step_prepare ;;
  parse)   step_prepare; step_parse ;;
  retrieval) step_prepare; step_retrieval ;;
  qa)      step_prepare; step_qa ;;
  all)     step_prepare; step_parse; step_retrieval; step_qa ;;
esac

write_summary
log "=== 评测结束，汇总：$SUMMARY_DIR/report-$TODAY.md ==="
if ls "$LOGS_DIR"/step-*.fail >/dev/null 2>&1; then
  log "⚠️ 存在失败步骤（见 logs/step-*.fail），已续跑其余步骤"
fi
