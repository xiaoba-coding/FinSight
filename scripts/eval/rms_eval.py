# -*- coding: utf-8 -*-
"""FinAR-Bench 官方口径 RMS Precision/Recall 实现（rms_eval.py）

对齐论文 "Towards Competent AI for Fundamental Analysis in Finance"
（arXiv:2506.07315）§4.1 的修改版 RMS 指标：

1. 数据点提取：表格 → {(行头+列头 拼接 key): 数值}；
2. 文本距离：key 对间 Normalized Levenshtein（τ=1 时全部 key 对参与匹配）；
3. 最优分配：Hungarian 算法（scipy.optimize.linear_sum_assignment）；
4. 数值判定：相对误差 |pred-gold|/|gold| ≤ θ 记为命中
   （θ=0 精确匹配：按 4 位小数 round 对齐，容忍浮点噪声——GT 值本身为 4 位小数）；
5. 修改点：最终得分去掉文本距离项，只算数值精度 →
   P = 命中数 / 预测点数，R = 命中数 / GT 点数。

供 eval_finar_bench.py（indicator/reasoning item 级）与
eval_finar_extract.py（Task1 抽取）共用，保证口径一致。

用法（模块内自测）：
    python rms_eval.py
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    from scipy.optimize import linear_sum_assignment
    HAVE_SCIPY = True
except ImportError:  # pragma: no cover
    HAVE_SCIPY = False

# ---------------------------------------------------------------------------
# key / 数值归一化
# ---------------------------------------------------------------------------


def norm_key(s: Any) -> str:
    """数据点 key 归一化：去空白/全角空格/单位括号/编号前缀/大小写。"""
    if s is None:
        return ""
    t = re.sub(r"\s+", "", str(s)).lower()
    t = re.sub(r"[（(](?:元|万元|亿元|千元|百万元|人民币元|元人民币|%|％)[）)]$", "", t)
    t = re.sub(r"^(?:\d+[.、．)）]|[（(]\d+[）)])", "", t)
    return t


def clean_value(raw: Any) -> Optional[float]:
    """数据点数值清洗：千分位/%（÷100）/括号负值 → float；缺失 → None。"""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace(",", "").replace("，", "")
    if s in ("", "-", "—", "－", "--", "n/a", "na", "null", "none", "不适用", "暂无", "无", "未披露"):
        return None
    neg = False
    if (s.startswith("(") and s.endswith(")")) or (s.startswith("（") and s.endswith("）")):
        neg = True
        s = s[1:-1].strip()
    pct = s.endswith("%") or s.endswith("％")
    if pct:
        s = s[:-1].strip()
    s = s.replace("$", "").replace("¥", "").replace("￥", "")
    try:
        v = float(s)
    except ValueError:
        return None
    if neg:
        v = -v
    if pct:
        v = v / 100.0
    return v


def num_hit(pred: float, gold: float, theta: float = 0.0, round_digits: int = 4) -> bool:
    """官方数值命中判定：相对误差 ≤ θ；θ=0 时按 round_digits 位小数精确对齐。

    θ=0 时官方是相对误差 ≤ 0（精确相等）；由于 calc 浮点噪声，这里按 GT
    的 4 位小数精度 round 后比较，与官方"精确匹配 4 位小数 GT"口径一致。
    """
    if pred is None or gold is None:
        return False
    if theta <= 0.0:
        return round(pred, round_digits) == round(gold, round_digits)
    denom = max(abs(gold), 1e-9)
    return abs(pred - gold) / denom <= theta


# ---------------------------------------------------------------------------
# 归一化 Levenshtein 距离（用于 key 匹配成本；中文指标名同样适用）
# ---------------------------------------------------------------------------


def normalized_levenshtein(a: str, b: str) -> float:
    """Normalized Levenshtein = edit_dist / max(len(a), len(b)) ∈ [0,1]。"""
    if a == b:
        return 0.0
    if not a:
        return 1.0
    if not b:
        return 1.0
    na, nb = len(a), len(b)
    prev = list(range(nb + 1))
    for i in range(1, na + 1):
        cur = [i] + [0] * nb
        for j in range(1, nb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[nb] / max(na, nb)


# ---------------------------------------------------------------------------
# 官方 RMS P/R
# ---------------------------------------------------------------------------


def rms_pr(
    pred_points: Sequence[Tuple[str, Any]],
    gt_points: Sequence[Tuple[str, Any]],
    theta: float = 0.0,
    tau: float = 1.0,
    round_digits: int = 4,
) -> Dict[str, Any]:
    """官方修改版 RMS Precision/Recall。

    Args:
        pred_points: 预测数据点 [(key, value), ...]（value 可含 %/千分位/括号负值）
        gt_points:   GT 数据点，同上
        theta:       数值相对误差阈值（默认 0 = 精确匹配）
        tau:         文本匹配阈值（默认 1 = 全部 key 对参与匹配，与官方一致）
        round_digits: θ=0 时数值 round 精度（GT 为 4 位小数）

    Returns:
        {"p","r","f1","n_pred","n_gt","n_hit","assignments":[(pred_i,gt_i),...]}
    """
    preds = [(norm_key(k), clean_value(v)) for k, v in pred_points]
    gts = [(norm_key(k), clean_value(v)) for k, v in gt_points]
    n_pred, n_gt = len(preds), len(gts)
    if n_pred == 0 or n_gt == 0:
        return {"p": 0.0, "r": 0.0, "f1": 0.0, "n_pred": n_pred, "n_gt": n_gt,
                "n_hit": 0, "assignments": []}

    # 成本矩阵（文本距离；τ=1 时全参与，不裁剪）
    cost = np.zeros((n_pred, n_gt), dtype=np.float64)
    for i, (pk, _) in enumerate(preds):
        for j, (gk, _) in enumerate(gts):
            d = normalized_levenshtein(pk, gk)
            cost[i, j] = d if d <= tau else 1e9

    if HAVE_SCIPY:
        row_idx, col_idx = linear_sum_assignment(cost)
    else:  # pragma: no cover —— 贪心兜底（无 scipy 时按最小成本逐对匹配）
        row_idx, col_idx = [], []
        used = set()
        order = sorted(((cost[i, j], i, j) for i in range(n_pred) for j in range(n_gt)))
        for _, i, j in order:
            if i not in used and j not in used:
                used.add(i)
                used.add(j)
                row_idx.append(i)
                col_idx.append(j)

    n_hit = 0
    assignments = []
    for i, j in zip(row_idx, col_idx):
        pk, pv = preds[i]
        gk, gv = gts[j]
        ok = num_hit(pv, gv, theta, round_digits)
        if ok:
            n_hit += 1
        assignments.append({"pred_key": pred_points[i][0], "gt_key": gt_points[j][0],
                            "pred_val": pv, "gt_val": gv, "hit": ok})
    p = n_hit / n_pred
    r = n_hit / n_gt
    f1 = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
    return {"p": round(p, 6), "r": round(r, 6), "f1": round(f1, 6),
            "n_pred": n_pred, "n_gt": n_gt, "n_hit": n_hit, "assignments": assignments}


def aggregate_pr(items: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """多任务 P/R 汇总：P=Σhit/Σpred，R=Σhit/Σgt，F1 由汇总 P/R 计算。"""
    sp = sum(it["n_pred"] for it in items)
    sg = sum(it["n_gt"] for it in items)
    sh = sum(it["n_hit"] for it in items)
    p = sh / sp if sp else 0.0
    r = sh / sg if sg else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
    return {"p": round(p, 6), "r": round(r, 6), "f1": round(f1, 6),
            "n_pred": sp, "n_gt": sg, "n_hit": sh}


# ---------------------------------------------------------------------------
# 表格 → 数据点（markdown / CSV 两种 GT 形态）
# ---------------------------------------------------------------------------


def table_points_markdown(md: str, first_col_header: str = "item") -> List[Tuple[str, Any]]:
    """markdown 表 → 数据点 [(key, value)]。

    适用于 GT/输出形如 | 项目 | 2022 | 2023 |：key = 行名+列头 拼接，
    数值列取第一个非表头数值列之后的所有数值列（每个数值列一个点）。
    仅当存在 ≥2 个数值列时 key 才带列头，否则 key=行名（单值表）。
    """
    from common import md_table_to_rows
    rows = md_table_to_rows(md)
    if not rows:
        return []
    header = [c.strip() for c in rows[0]]
    points: List[Tuple[str, Any]] = []
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        name = r[0].strip()
        vals = [c for c in r[1:]]
        numeric = [clean_value(v) for v in vals]
        has_num = [v is not None for v in numeric]
        if not any(has_num):
            continue
        n_cols = sum(1 for h in header[1:] if h)
        for k, (h, v) in enumerate(zip(header[1:], vals)):
            if clean_value(v) is None:
                continue
            key = f"{name}{h}" if n_cols > 1 else name
            points.append((key, v))
    return points


def table_points_csv(csv_text: str) -> List[Tuple[str, Any]]:
    """CSV 文本（官方 README 示例 ground_truth 形态）→ 数据点。"""
    lines = [ln.strip() for ln in str(csv_text).splitlines() if ln.strip()]
    if not lines:
        return []
    header = [c.strip() for c in lines[0].split(",")]
    points: List[Tuple[str, Any]] = []
    for ln in lines[1:]:
        cells = [c.strip() for c in ln.split(",")]
        if not cells or not cells[0]:
            continue
        name = cells[0]
        for h, v in zip(header[1:], cells[1:]):
            if clean_value(v) is None:
                continue
            key = f"{name}{h}" if len(header) > 2 else name
            points.append((key, v))
    return points


if __name__ == "__main__":
    # 自测：构造官方 Table 7 中两个指标，验证 P/R/θ 逻辑
    gt = [("应收账款周转率", "2.1136"), ("速动比率", "1.4033"), ("总资产周转率", "0.6272")]
    pred_exact = [("应收账款周转率", "2.1136"), ("速动比率", "1.4033"), ("总资产周转率", "0.6272")]
    pred_one_wrong = [("应收账款周转率", "2.1136"), ("速动比率", "1.40"), ("总资产周转率", "0.6272")]
    pred_missing = [("应收账款周转率", "2.1136")]
    pred_extra = [("应收账款周转率", "2.1136"), ("速动比率", "1.4033"), ("总资产周转率", "0.6272"),
                  ("流动资产合计", "999.0")]
    print("exact      :", rms_pr(pred_exact, gt))
    print("one wrong  :", rms_pr(pred_one_wrong, gt))
    print("missing    :", rms_pr(pred_missing, gt))
    print("extra      :", rms_pr(pred_extra, gt))
    print("theta=0.01 :", rms_pr(pred_one_wrong, gt, theta=0.01))
