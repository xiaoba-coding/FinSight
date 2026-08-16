# -*- coding: utf-8 -*-
"""FinSight RAG M4 三级评测管线 —— 共享工具模块（common.py）

职责（供 prepare_datasets / eval_parse / eval_retrieval / eval_e2e 共用）：
1. 配置加载：读取 scripts/eval/config.yaml（带中文注释的参数源）；
2. DeepSeek 密钥读取：从 application.yml 的 deepseek.api 块用正则提取
   （不依赖 pyyaml，规避沙箱缺库问题；pyyaml 存在时也统一走正则，保证口径一致）；
3. 文本/数值归一化：去空白/千分位/单位/括号负值、%→÷100、million/thousand 量级；
4. 后端登录与 httpx 客户端工厂；
5. Markdown 表格 → DataFrame（供解析评测 GT 与 FinQA 表格转换复用）；
6. 报告输出辅助：写 JSON 报告（ensure_ascii=False 保持中文可读）。

只读/新建约定：本模块不修改后端、前端与 Python 服务代码，仅做数据准备与评测编排。
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import yaml

# ---------------------------------------------------------------------------
# 路径与配置
# ---------------------------------------------------------------------------
# 脚本目录（scripts/eval/），项目根目录为其上一级
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

# 全局配置缓存（避免每个脚本重复加载）
_CFG: Optional[Dict[str, Any]] = None
_CFG_LOCK = threading.Lock()


def load_config() -> Dict[str, Any]:
    """加载 scripts/eval/config.yaml（带缓存）。"""
    global _CFG
    with _CFG_LOCK:
        if _CFG is None:
            cfg_path = SCRIPT_DIR / "config.yaml"
            with open(cfg_path, "r", encoding="utf-8") as f:
                _CFG = yaml.safe_load(f)
        return _CFG


def project_path(rel: str) -> Path:
    """项目根目录下相对路径 → Path（兼容 config 中 / 分隔与反斜杠）。

    根目录解析优先级：config.data.project_root（若为有效目录）→ PROJECT_ROOT
    （scripts/eval 的上一级）。config.yaml 中 project_root 留空时自动用 PROJECT_ROOT，
    便于克隆到任意目录后直接运行评测，无需改本机绝对路径。
    """
    cfg = load_config()
    configured = str(cfg["data"].get("project_root") or "").strip()
    if configured and Path(configured).is_dir():
        root = Path(configured)
    else:
        root = PROJECT_ROOT
    return root / rel.replace("\\", "/")


def out_path(cfg_key: str, rel: str) -> Path:
    """输出目录（output.<cfg_key>）下相对路径 → Path，并确保父目录存在。"""
    cfg = load_config()
    d = Path(cfg["output"][cfg_key])
    if not d.is_absolute():
        d = project_path(str(d))
    d.mkdir(parents=True, exist_ok=True)
    return d / rel


# ---------------------------------------------------------------------------
# DeepSeek 密钥/地址读取（application.yml 正则提取，不依赖 pyyaml）
# ---------------------------------------------------------------------------
_YML_DEEPSEEK_RE = re.compile(
    r"^deepseek:\s*$.*?^  api:\s*$.*?^    (url|model|key):\s*[\"']?([^\"'\s#]+)",
    re.MULTILINE | re.DOTALL,
)


def read_application_yml() -> str:
    """读取 application.yml 原文（UTF-8）。"""
    p = project_path("src/main/resources/application.yml")
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


def get_deepseek_config() -> Dict[str, str]:
    """从 application.yml 的 deepseek.api 块提取 {url, model, key}。

    实现：先按行切分，截取 "deepseek:" 到下一个顶层键之间的区块，再逐行
    匹配 "url/model/key:"。正则锚定在区块内，避免误取 embedding 等其它 key。
    取不到时返回空 dict（调用方按"缺 key → 记录失败"降级处理，不中断整体）。
    """
    text = read_application_yml()
    lines = text.splitlines()
    block: List[str] = []
    in_block = False
    for ln in lines:
        if re.match(r"^deepseek:\s*$", ln):
            in_block = True
            block.append(ln)
            continue
        if in_block:
            # 下一个非注释、非空、缩进回到 0 的键 → 区块结束
            if ln.strip() and not ln.startswith(("#", " ")):
                break
            block.append(ln)
    out: Dict[str, str] = {}
    for ln in block:
        m = re.match(r"^\s+(url|model|key):\s*[\"']?([^\"'\s#]+)", ln)
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


# ---------------------------------------------------------------------------
# 文本/数值归一化
# ---------------------------------------------------------------------------
def norm_text(s: Any) -> str:
    """去除全部空白（含全角空格），用于表名/指标名/期间等归一化比较。"""
    return re.sub(r"\s+", "", str(s))


def norm_row_name(s: Any) -> str:
    """指标名归一化：去空白、去尾部单位括号（营业总收入(元)）、去编号前缀（1.营业总收入）。"""
    s = norm_text(s)
    s = re.sub(r"[（(](?:元|万元|亿元|千元|百万元|人民币元|元人民币|%|％)[）)]$", "", s)
    s = re.sub(r"^(?:\d+[.、．)）]|[（(]\d+[）)])", "", s)
    return s


def longest_common_substring_ratio(a: str, b: str) -> float:
    """最长公共子串长度 / min(len(a), len(b))（行对齐阈值判据，实测中文指标名效果好）。"""
    if not a or not b:
        return 0.0
    # 动态规划求 LCS（O(n*m)），指标名一般 < 30 字符，开销可忽略
    n, m = len(a), len(b)
    dp = [0] * (m + 1)
    best = 0
    for i in range(1, n + 1):
        prev = 0
        for j in range(1, m + 1):
            tmp = dp[j]
            if a[i - 1] == b[j - 1]:
                dp[j] = prev + 1
                if dp[j] > best:
                    best = dp[j]
            else:
                dp[j] = 0
            prev = tmp
    return best / min(n, m)


def clean_number(raw: Any) -> Optional[float]:
    """单元格/答案数值清洗：去千分位、括号负值、内联单位、$ 前缀 → float。

    支持：",3,632,703,199.78" → 3632703199.78；"(1,234.5)" → -1234.5；
    "25.8%" → 0.258（%→÷100）；"108 million" → 1.08e8；"—"/""/缺失 → None。
    """
    if raw is None:
        return None
    s = str(raw).strip()
    low = s.lower()
    if low in ("", "-", "—", "－", "--", "n/a", "na", "null", "none", "不适用", "暂无", "无", "未披露"):
        return None
    # 尾部量级词（million/billion/thousand/trillion）
    scale = 1.0
    m = re.search(r"(trillion|billion|million|thousand)\s*$", low)
    if m:
        scale = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}[m.group(1)]
        s = s[: m.start()].strip()
    # 尾部 % 符号 → ÷100
    pct = False
    if s.endswith("%") or s.endswith("％"):
        pct = True
        s = s[:-1].strip()
    # 括号负值
    neg = False
    if (s.startswith("(") and s.endswith(")")) or (s.startswith("（") and s.endswith("）")):
        neg = True
        s = s[1:-1].strip()
    # 去货币符号、千分位、空白、全角逗号
    s = s.replace("$", "").replace("¥", "").replace("￥", "")
    s = s.replace(",", "").replace("，", "").replace(" ", "").replace("－", "-")
    # 个别 FinQA 答案含字面量 "\n"（反斜杠+n 两个字符，非真实换行），如 "$ 40444920\\n"
    s = s.rstrip("\\n\\t")
    if s in ("", "-", "--"):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    if neg:
        v = -v
    if pct:
        v = v / 100.0  # % → ÷100（设计稿统一口径）
    return v * scale


def normalize_year(head: str) -> Optional[str]:
    """从表头提取年份（"2023年12月31日"/"2023 年 12 月 31 日"/"2023" → "2023"）。"""
    m = re.search(r"(20\d{2})", str(head))
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# Markdown 表格工具
# ---------------------------------------------------------------------------
def md_table_to_rows(md: str) -> List[List[str]]:
    """Markdown 表格 → 行列表（去分隔行、去首尾管道产生的空壳）。"""
    rows: List[List[str]] = []
    for ln in md.splitlines():
        ln = ln.strip()
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip("|").split("|")]
        # 分隔行（|---|）跳过
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        rows.append(cells)
    return rows


def rows_to_df(rows: List[List[str]]) -> "object":
    """行列表 → pandas DataFrame（表头=首行，剩余为数据行）。"""
    import pandas as pd
    header = rows[0] if rows else []
    data = rows[1:] if len(rows) > 1 else []
    return pd.DataFrame(data, columns=header) if header else pd.DataFrame(data)


def df_to_records(df: "object") -> List[Dict[str, Any]]:
    """DataFrame → records（JSON 可序列化；NaN 转 None）。"""
    return json.loads(df.to_json(orient="records", force_ascii=False))


# ---------------------------------------------------------------------------
# 后端认证
# ---------------------------------------------------------------------------
def login_token(client: Optional[httpx.Client] = None) -> str:
    """登录后端并返回 Bearer token；失败抛 httpx.HTTPStatusError。"""
    cfg = load_config()
    b = cfg["backend"]
    url = b["base_url"] + b["login_path"]
    c = client or httpx.Client(timeout=15)
    resp = c.post(url, json={"username": b["username"], "password": b["password"]})
    resp.raise_for_status()
    data = resp.json()
    if not data.get("data") or not data["data"].get("token"):
        raise RuntimeError(f"登录响应缺少 token: {resp.text[:200]}")
    return data["data"]["token"]


def get_backend_client(with_auth: bool = True) -> Tuple[httpx.Client, str]:
    """创建后端 httpx 客户端（带鉴权头），返回 (client, token)。"""
    cfg = load_config()
    b = cfg["backend"]
    client = httpx.Client(base_url=b["base_url"], timeout=60)
    token = ""
    if with_auth:
        token = login_token(client)
        client.headers["Authorization"] = f"Bearer {token}"
    return client, token


def get_parse_client() -> httpx.Client:
    """创建 8801 解析服务 httpx 客户端（解析/计算共用）。"""
    cfg = load_config()
    return httpx.Client(base_url=cfg["python_parse"]["base_url"], timeout=cfg["python_parse"]["parse_timeout"])


# ---------------------------------------------------------------------------
# 报告输出
# ---------------------------------------------------------------------------
def write_json_report(path: Path, payload: Dict[str, Any]) -> Path:
    """写 JSON 报告（中文不转义），返回写入路径。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def timestamp_str() -> str:
    """报告时间戳 YYYYMMDD-HHMMSS。"""
    import datetime
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def date_str() -> str:
    """日期 YYYYMMDD（run_eval 汇总报告名）。"""
    import datetime
    return datetime.datetime.now().strftime("%Y%m%d")


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def pct(x: float, digits: int = 4) -> str:
    """百分比展示：0.8512 → '85.12%'。"""
    return f"{x * 100:.{digits}f}%"
