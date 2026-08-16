#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_10k.py — 从美国 SEC EDGAR 批量下载美股上市公司 10-K 年报（英文语料）
==========================================================================

功能概述
--------
本脚本为 FinSight RAG 系统（中英文年报检索问答）提供英文语料采集能力：
从美国 SEC EDGAR 系统获取指定公司最近一份 10-K 年度报告，优先下载 PDF 版本；
若公司只有 HTML 版本，则下载 HTML 主文档并注明（可用 --skip-html-only 跳过）。

数据来源（SEC EDGAR 公开接口）
------------------------------
- 公司提交记录 API : https://data.sec.gov/submissions/CIK##########.json
  （返回公司最近一年约 1000 条提交记录，含表类型 / 受理号 / 主文档名）
- 文件索引 API     : https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/index.json
  （返回一次提交内的全部文件清单，用于查找 PDF 版本）
- 归档文档 URL     : https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/<文件名>

SEC EDGAR 的公开披露文件属于公有领域，可自由下载使用，无版权顾虑。

合规要求（EDGAR 使用规范）
--------------------------
- 合法 User-Agent（须包含联系方式），见常量 USER_AGENT；
- 请求限速：每次请求间隔 0.1~0.5 秒（EDGAR 官方限速 10 次/秒），见 _sleep_rate_limit()；
- 对 403 / 429 响应读取 Retry-After 头并退避重试，见 _request_with_retry()。

用法示例
--------
    python scripts/fetch_10k.py                              # 默认 20 家公司
    python scripts/fetch_10k.py --companies AAPL,MSFT,NVDA   # 只下载指定公司
    python scripts/fetch_10k.py --limit 12                   # 只处理前 12 家
    python scripts/fetch_10k.py --output-dir data/pdf_en     # 自定义输出目录
    python scripts/fetch_10k.py --skip-html-only             # 仅有 HTML 版本时跳过
    python scripts/fetch_10k.py --check-network              # 仅检测网络连通性后退出

运行后会在输出目录生成 MANIFEST.md（公司名 / 年份 / 文件名 / 大小 / 来源URL）。

依赖
----
- Python 3.8+
- 可选依赖 requests（若未安装，自动回退到标准库 urllib.request，无需联网安装）
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# 可选依赖：优先使用 requests，未安装时回退标准库 urllib
try:
    import requests  # type: ignore
    _HAS_REQUESTS = True
except ImportError:  # pragma: no cover - 取决于运行环境
    _HAS_REQUESTS = False

# ---------------------------------------------------------------------------
# 常量配置
# ---------------------------------------------------------------------------

# EDGAR 要求的合法 User-Agent：格式 "<应用名> <联系邮箱>"，缺一不可
USER_AGENT = "FinSightRAG finsight@example.com"

# 各接口 URL 模板
EDGAR_SUBMISSIONS = "https://data.sec.gov/submissions/CIK{0:010d}.json"
EDGAR_FILING_INDEX = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/index.json"
EDGAR_DOCUMENT = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{doc}"

# 限速参数：每次请求前随机等待 0.1~0.5 秒（EDGAR 官方上限 10 请求/秒，留有余量）
RATE_MIN, RATE_MAX = 0.15, 0.50
MAX_RETRIES = 3          # 单个请求最大重试次数
REQUEST_TIMEOUT = 30     # API JSON 请求超时（秒）
DOWNLOAD_TIMEOUT = 180   # 大文件下载超时（秒），10-K 正文可达数十 MB

# 默认公司清单：覆盖不同行业（科技 / 半导体 / 软件 / 消费 / 金融 / 零售 / 传媒）
# 格式: ticker -> (CIK, 展示名称)；CIK 为公司唯一标识，建议使用前核对 EDGAR 官网
COMPANIES: Dict[str, Tuple[int, str]] = {
    "AAPL": (320193, "Apple Inc."),                        # 消费电子
    "MSFT": (789019, "Microsoft Corporation"),             # 软件
    "NVDA": (1045810, "NVIDIA Corporation"),               # 半导体（GPU）
    "AMZN": (1018724, "Amazon.com, Inc."),                 # 电商 / 云计算
    "GOOGL": (1652044, "Alphabet Inc."),                   # 互联网搜索
    "TSLA": (1318605, "Tesla, Inc."),                      # 新能源汽车
    "META": (1326801, "Meta Platforms, Inc."),             # 社交媒体
    "INTC": (50863, "Intel Corporation"),                  # 半导体（CPU）
    "AMD": (2488, "Advanced Micro Devices, Inc."),         # 半导体
    "ORCL": (1341439, "Oracle Corporation"),               # 数据库 / 企业软件
    "CRM": (1108524, "Salesforce, Inc."),                  # SaaS
    "ADBE": (796343, "Adobe Inc."),                        # 创意软件
    "JPM": (19617, "JPMorgan Chase & Co."),                # 银行
    "BAC": (70858, "Bank of America Corporation"),         # 银行
    "WMT": (104169, "Walmart Inc."),                       # 零售
    "PG": (80424, "The Procter & Gamble Company"),         # 日用消费品
    "KO": (21344, "The Coca-Cola Company"),                # 饮料
    "PEP": (77476, "PepsiCo, Inc."),                       # 饮料 / 休闲食品
    "DIS": (1744489, "The Walt Disney Company"),           # 传媒娱乐
    "NFLX": (1065280, "Netflix, Inc."),                    # 流媒体
}

# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class Filing:
    """一次 10-K 提交的基本信息（来自 submissions API）。"""

    accession: str    # 受理号，含连字符，如 "0000320193-25-000123"
    filing_date: str  # 提交日期 YYYY-MM-DD
    report_date: str  # 报告期（财年截止日）YYYY-MM-DD
    primary_doc: str  # 主文档文件名（通常为完整年报 HTML）
    year: int         # 财年（取 report_date 的年份）


@dataclass
class DocItem:
    """文件索引（index.json）中的一条记录。"""

    name: str   # 文件名
    size: int   # 文件大小（字节）


@dataclass
class DownloadResult:
    """单个公司的下载结果，用于生成清单与汇总。"""

    ticker: str
    company: str
    year: int
    file_path: str       # 本地保存路径
    size_bytes: int      # 文件大小（字节），0 表示未下载成功
    kind: str            # "PDF" / "HTML" / "-"
    source_url: str      # EDGAR 来源 URL
    status: str          # "ok" / "skipped" / "error"
    note: str = ""       # 失败或跳过的原因说明


# ---------------------------------------------------------------------------
# HTTP 工具层（requests 优先，urllib 兜底）
# ---------------------------------------------------------------------------


class _Resp:
    """统一封装 requests.Response 与 urllib 的 HTTPResponse，抹平两者差异。"""

    def __init__(self, status: int, headers: Any, raw: Any) -> None:
        self.status = status
        self.headers = headers
        self.raw = raw
        self._requests_style = _HAS_REQUESTS

    def json(self) -> Any:
        """解析 JSON 响应体。"""
        if self._requests_style:
            return self.raw.json()
        return json.loads(self.raw.read().decode("utf-8"))

    def iter_chunks(self, chunk_size: int = 65536) -> Any:
        """按块迭代响应体（用于大文件流式下载）。"""
        if self._requests_style:
            for chunk in self.raw.iter_content(chunk_size=chunk_size):
                yield chunk
        else:
            while True:
                chunk = self.raw.read(chunk_size)
                if not chunk:
                    break
                yield chunk

    def close(self) -> None:
        """释放连接。"""
        self.raw.close()


def _sleep_rate_limit() -> None:
    """限速：每次请求前随机等待 0.1~0.5 秒，避免触发 EDGAR 限流（官方上限 10 次/秒）。"""
    time.sleep(random.uniform(RATE_MIN, RATE_MAX))


def _request(url: str, timeout: int = REQUEST_TIMEOUT, allow_gzip: bool = True) -> Optional[_Resp]:
    """发送单个 GET 请求（自动限速），失败返回 None。

    参数:
        url:        请求地址
        timeout:    超时秒数
        allow_gzip: 是否请求 gzip 压缩（仅 requests 路径生效；
                    urllib 不自动解压，故始终发送 identity，保证大小校验准确）
    """
    _sleep_rate_limit()
    # 构造请求头：User-Agent 必须包含联系方式，否则 EDGAR 会拒绝访问
    headers: Dict[str, str] = {"User-Agent": USER_AGENT}
    if allow_gzip and _HAS_REQUESTS:
        headers["Accept-Encoding"] = "gzip, deflate"
    try:
        if _HAS_REQUESTS:
            # stream=True：大文件流式下载，避免一次性载入内存
            resp = requests.get(url, headers=headers, timeout=timeout, stream=True)
            return _Resp(resp.status_code, resp.headers, resp)
        # 标准库兜底路径（无需 pip 安装任何依赖）
        req = urllib.request.Request(url, headers=headers)
        resp = urllib.request.urlopen(req, timeout=timeout)
        return _Resp(resp.status, resp.headers, resp)
    except Exception as exc:  # 网络错误 / 超时 / DNS 失败等
        print(f"    [warn] 请求异常 {url}: {exc}", file=sys.stderr)
        return None


def _request_with_retry(url: str, timeout: int = REQUEST_TIMEOUT, allow_gzip: bool = True) -> Optional[_Resp]:
    """带退避重试的 GET 请求。

    策略:
    1. 网络层失败 / 5xx      -> 指数退避后重试，最多 MAX_RETRIES 次；
    2. HTTP 403 / 429       -> 读取 Retry-After 头按指示等待后重试（EDGAR 限流标准做法）；
    3. HTTP 400 / 404       -> 目标不存在，重试无意义，直接返回 None。
    """
    for attempt in range(1, MAX_RETRIES + 1):
        resp = _request(url, timeout=timeout, allow_gzip=allow_gzip)
        if resp is None:
            # 网络异常：退避后重试
            if attempt < MAX_RETRIES:
                time.sleep(RATE_MAX * attempt)
                continue
            return None
        status = resp.status
        if status == 200:
            return resp
        if status in (400, 404):
            resp.close()
            return None
        # 读取 Retry-After（秒），用于 403/429 限流退避
        retry_after: Optional[float] = None
        try:
            raw = resp.headers.get("Retry-After")
            retry_after = float(raw) if raw else None
        except (TypeError, ValueError):
            retry_after = None
        wait = retry_after or (RATE_MAX * attempt)
        if attempt < MAX_RETRIES:
            print(f"    [warn] HTTP {status} -> 等待 {wait:.1f}s 后重试 ({attempt}/{MAX_RETRIES}): {url}", file=sys.stderr)
            resp.close()
            time.sleep(min(wait, 30.0))
            continue
        # 重试次数用尽仍未成功
        resp.close()
        return None
    return None


def _get_json(url: str) -> Optional[Dict[str, Any]]:
    """GET 并解析 JSON；网络失败或解析失败返回 None。"""
    resp = _request_with_retry(url)
    if resp is None:
        return None
    try:
        return resp.json()
    except Exception as exc:  # JSON 格式异常
        print(f"    [warn] JSON 解析失败 {url}: {exc}", file=sys.stderr)
        return None
    finally:
        resp.close()


def _download(url: str, dest: Path, timeout: int = DOWNLOAD_TIMEOUT) -> Optional[int]:
    """流式下载文件到 dest，返回实际字节数；失败（含大小校验不过）返回 None。

    说明: 请求时禁用 gzip（identity 编码），保证 Content-Length 与落盘字节数一致，
    从而能在下载完成后校验文件完整性。
    """
    resp = _request_with_retry(url, timeout=timeout, allow_gzip=False)
    if resp is None:
        return None
    try:
        # 读取预期的 Content-Length 用于完整性校验
        expected: Optional[int] = None
        cl = resp.headers.get("Content-Length")
        if cl:
            try:
                expected = int(cl)
            except (TypeError, ValueError):
                expected = None
        total = 0
        with open(dest, "wb") as fh:
            for chunk in resp.iter_chunks():
                if not chunk:
                    continue
                fh.write(chunk)
                total += len(chunk)
        # 大小校验：不一致说明下载中断或不完整，删除并视为失败
        if expected is not None and total != expected:
            print(f"    [warn] 大小不匹配 expected={expected} got={total}，删除不完整文件 {dest}", file=sys.stderr)
            dest.unlink(missing_ok=True)
            return None
        return total
    finally:
        resp.close()


# ---------------------------------------------------------------------------
# EDGAR 数据获取
# ---------------------------------------------------------------------------


def get_latest_10k(cik: int) -> Optional[Filing]:
    """查询公司最近一份 10-K 提交信息。

    步骤:
    1. 请求 submissions API（recent 内含最近一年约 1000 条提交记录）；
    2. 逆序遍历 recent，取第一条 form == "10-K"（最新一份年度报告，
       注意 "10-K/A" 修订稿不属于年度报告，不匹配）；
    3. 若 recent 中未找到（极少见，例如刚换 CIK 的公司），
       继续翻阅 filings.files 中的历史归档 JSON 文件（最多 5 个，约 5000 条）。
    """
    url = EDGAR_SUBMISSIONS.format(cik)
    data = _get_json(url)
    if not data:
        return None

    recent = data.get("filings", {}).get("recent", {}) or {}
    forms = recent.get("form") or []

    # 扫描全部记录，取提交日期最新的一份 10-K（不依赖数组排序方向，
    # 无论 EDGAR 返回正序还是倒序都能得到正确结果）
    best = _newest_10k(recent, forms)

    # 归档回退：recent 中未找到 10-K，翻阅历史档案（每个文件约含 1000 条记录）
    if best is None:
        files = data.get("filings", {}).get("files") or []
        for f in files[:5]:
            arch_url = "https://data.sec.gov/submissions/" + f.get("name", "")
            arch = _get_json(arch_url)
            if not arch:
                continue
            cand = _newest_10k(arch, arch.get("form") or [])
            if cand is not None and (best is None or cand.filing_date > best.filing_date):
                best = cand
    return best


def _newest_10k(rec: Dict[str, Any], forms: List[str]) -> Optional[Filing]:
    """在一条提交记录数组中取提交日期最新的一份 10-K，没有则返回 None。"""
    best: Optional[Filing] = None
    for i in range(len(forms)):
        if forms[i] == "10-K":
            cand = _to_filing(rec, i)
            # filing_date 为 ISO 格式字符串，可直接按字典序比较
            if best is None or cand.filing_date > best.filing_date:
                best = cand
    return best


def _to_filing(rec: Dict[str, Any], i: int) -> Filing:
    """从 submissions 记录中提取第 i 条为 Filing 对象。"""
    acc = rec["accessionNumber"][i]
    rep = rec["reportDate"][i]
    fil = rec["filingDate"][i]
    prim = rec["primaryDocument"][i]
    # 财年取报告期（财年截止日）的年份；缺失时退回提交年份
    year = int(rep[:4]) if rep and len(rep) >= 4 else int(fil[:4])
    return Filing(accession=acc, filing_date=fil, report_date=rep, primary_doc=prim, year=year)


def get_filing_documents(cik: int, filing: Filing) -> List[DocItem]:
    """获取一次提交的全部文档清单（index.json），失败返回空列表。"""
    acc_no_dash = filing.accession.replace("-", "")
    url = EDGAR_FILING_INDEX.format(cik=cik, accession=acc_no_dash)
    data = _get_json(url)
    if not data:
        return []
    # EDGAR 各版本接口对根键命名不一致，这里兼容 "directory" / "adirectory" 两种
    directory = data.get("directory") or data.get("adirectory") or {}
    items = directory.get("item") or data.get("item") or []
    docs: List[DocItem] = []
    for it in items:
        name = it.get("name", "")
        if not name:
            continue
        try:
            size = int(it.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        docs.append(DocItem(name=name, size=size))
    return docs


def pick_target(docs: List[DocItem], primary_doc: str) -> Tuple[Optional[DocItem], str]:
    """从文件清单中挑选下载目标，返回 (目标文档, 类型)。

    优先策略（逐级降级）:
    1. 主文档本身是 PDF             -> 直接用主文档（部分公司直接以 PDF 提交）；
    2. 与主文档同名的 PDF           -> 视为完整年报 PDF（如 aapl-20240928.pdf 对应主文档 .htm）；
    3. 其余 PDF 中取最大者          -> 可能是完整年报 PDF（也可能是大体积展品，需人工核对）；
    4. 均无 PDF                    -> 退回下载 HTML 主文档（类型标记为 "html"）。
    """
    if primary_doc.lower().endswith(".pdf"):
        return DocItem(name=primary_doc, size=0), "pdf"
    primary_stem = Path(primary_doc).stem.lower()
    pdfs = [d for d in docs if d.name.lower().endswith(".pdf")]
    # 优先同名 PDF：与主文档共享文件名前缀，基本可断定是完整年报
    for d in pdfs:
        if Path(d.name).stem.lower() == primary_stem:
            return d, "pdf"
    # 其次选最大 PDF（可能是完整年报，也可能是大展品，注释提醒）
    if pdfs:
        biggest = max(pdfs, key=lambda d: d.size)
        return biggest, "pdf"
    # 都没有 PDF -> 退回 HTML 主文档
    return DocItem(name=primary_doc, size=0), "html"


def document_url(cik: int, accession: str, doc_name: str) -> str:
    """构造 EDGAR 归档文档下载 URL（文件名需 URL 编码以处理空格等特殊字符）。"""
    acc_no_dash = accession.replace("-", "")
    quoted = urllib.parse.quote(doc_name)
    return EDGAR_DOCUMENT.format(cik=cik, accession=acc_no_dash, doc=quoted)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def fetch_company(ticker: str, cik: int, name: str, output_dir: Path, skip_html_only: bool) -> DownloadResult:
    """下载单家公司最近一份 10-K，返回结果对象。

    流程:
    1. 查询最新 10-K 提交信息（get_latest_10k）；
    2. 拉取该提交的文件清单并挑选 PDF / HTML 目标（get_filing_documents + pick_target）；
    3. 流式下载并校验大小（_download）；
    4. 本地文件命名: <TICKER>_<财年>_10K.pdf / .htm。
    """
    print(f"[{ticker}] {name}: 查询最新 10-K ...")
    filing = get_latest_10k(cik)
    if filing is None:
        return DownloadResult(ticker, name, 0, "", 0, "", "", "error", "未找到 10-K 提交记录或接口不可达")

    docs = get_filing_documents(cik, filing)
    if not docs:
        return DownloadResult(ticker, name, filing.year, "", 0, "", "", "error", "无法读取文件清单 index.json")

    target, kind = pick_target(docs, filing.primary_doc)
    if target is None:
        return DownloadResult(ticker, name, filing.year, "", 0, "", "", "error", "文件清单为空")

    url = document_url(cik, filing.accession, target.name)

    # 仅有 HTML 版本时的策略：默认下载 HTML 并注明；--skip-html-only 则跳过
    if kind == "html" and skip_html_only:
        return DownloadResult(
            ticker, name, filing.year, "", 0, "HTML", url, "skipped",
            "该 10-K 仅有 HTML 版本，按 --skip-html-only 跳过",
        )

    ext = "pdf" if kind == "pdf" else "htm"
    file_name = f"{ticker}_{filing.year}_10K.{ext}"
    dest = output_dir / file_name

    size = _download(url, dest)
    if size is None:
        return DownloadResult(ticker, name, filing.year, str(dest), 0, kind.upper(), url, "error", "下载失败（网络错误或大小校验不通过）")

    print(f"    -> 已保存 {dest.name} ({size / 1024 / 1024:.2f} MB, {kind.upper()})")
    return DownloadResult(ticker, name, filing.year, str(dest), size, kind.upper(), url, "ok")


def write_manifest(results: List[DownloadResult], output_dir: Path) -> Path:
    """把下载结果写入 MANIFEST.md（公司名 / 年份 / 文件名 / 大小 / 来源URL）。"""
    ok = [r for r in results if r.status == "ok"]
    lines = [
        "# 英文 10-K 年报语料清单 (MANIFEST)",
        "",
        f"- 生成时间: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        "- 数据来源: SEC EDGAR (https://www.sec.gov)，公开披露文件，公有领域可自由使用",
        "- 采集脚本: scripts/fetch_10k.py",
        "- 说明: 优先下载 PDF 版本；仅有 HTML 版本时下载 HTML 并标注（RAG 解析阶段需将 HTML 转为纯文本）。",
        "",
        "| # | 公司 (Ticker) | 年份 | 文件名 | 大小 | 类型 | 状态 | 来源 URL |",
        "|---|---------------|------|--------|------|------|------|----------|",
    ]
    for i, r in enumerate(ok, 1):
        size_str = f"{r.size_bytes / 1024 / 1024:.2f} MB" if r.size_bytes else "-"
        lines.append(
            f"| {i} | {r.company} ({r.ticker}) | {r.year} | `{Path(r.file_path).name}` | "
            f"{size_str} | {r.kind} | ok | {r.source_url} |"
        )
    # 未成功条目也登记在案，便于排查
    for r in results:
        if r.status != "ok":
            year = r.year if r.year else "-"
            kind = r.kind if r.kind else "-"
            lines.append(f"| - | {r.company} ({r.ticker}) | {year} | - | - | {kind} | {r.status} | {r.note} |")

    # 汇总统计
    n_ok = len(ok)
    n_skip = sum(1 for r in results if r.status == "skipped")
    n_err = sum(1 for r in results if r.status == "error")
    total_mb = sum(r.size_bytes for r in ok) / 1024 / 1024
    lines += [
        "",
        "## 汇总",
        f"- 成功下载: {n_ok} 份（共 {total_mb:.2f} MB）",
        f"- 跳过: {n_skip} 份",
        f"- 失败: {n_err} 份",
        f"- 合计处理: {len(results)} 家",
    ]

    manifest = output_dir / "MANIFEST.md"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def check_network() -> bool:
    """检测到 SEC EDGAR 的网络连通性（用于排查沙箱 / 代理 / 防火墙问题）。"""
    print("检测 SEC EDGAR 网络连通性 ...")
    probes = [
        "https://data.sec.gov/submissions/CIK0000320193.json",
        "https://www.sec.gov/Archives/edgar/data/320193/000032019325000012/index.json",
    ]
    ok = False
    for url in probes:
        resp = _request(url, timeout=15)
        if resp is None:
            print(f"  [x] 无法访问: {url}")
            continue
        status = resp.status
        resp.close()
        if status == 200:
            print(f"  [ok] HTTP {status}: {url}")
            ok = True
        else:
            print(f"  [!] HTTP {status}: {url}")
    return ok


def main() -> int:
    """命令行入口：解析参数 -> 批量下载 -> 写 MANIFEST.md -> 控制台输出清单。"""
    parser = argparse.ArgumentParser(
        description="从 SEC EDGAR 下载美股上市公司 10-K 年报（英文语料，供 FinSight RAG 使用）"
    )
    parser.add_argument(
        "--companies",
        help="公司 ticker 列表，逗号分隔，如 AAPL,MSFT,NVDA；默认使用内置 20 家",
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help="最多处理前 N 家公司（默认全部，即 0）",
    )
    parser.add_argument(
        "--output-dir",
        default=str(Path(__file__).resolve().parent.parent / "data" / "pdf_en"),
        help="输出目录（默认 data/pdf_en）",
    )
    parser.add_argument(
        "--skip-html-only", action="store_true",
        help="公司只有 HTML 版本 10-K 时跳过（默认下载 HTML 并注明）",
    )
    parser.add_argument(
        "--check-network", action="store_true",
        help="仅检测 SEC EDGAR 网络连通性后退出",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 网络连通性自检模式
    if args.check_network:
        ok = check_network()
        print("网络连通: 正常" if ok else "网络连通: 失败（HTTPS 443 可能被沙箱 / 防火墙拦截）")
        return 0 if ok else 1

    # 组装公司清单：支持 --companies 自定义，默认使用内置清单
    if args.companies:
        tickers = [t.strip().upper() for t in args.companies.split(",") if t.strip()]
        unknown = [t for t in tickers if t not in COMPANIES]
        if unknown:
            print(f"[error] 未知 ticker: {unknown}；可用: {', '.join(COMPANIES)}", file=sys.stderr)
            return 2
        companies = [(t, *COMPANIES[t]) for t in tickers]
    else:
        companies = [(t, cik, name) for t, (cik, name) in COMPANIES.items()]
    if args.limit and args.limit > 0:
        companies = companies[: args.limit]

    print(f"共 {len(companies)} 家公司，输出目录: {output_dir}")
    print(f"User-Agent: {USER_AGENT}（请求间隔 {RATE_MIN * 1000:.0f}~{RATE_MAX * 1000:.0f} ms）")

    # 逐家公司下载
    results: List[DownloadResult] = []
    for ticker, cik, name in companies:
        results.append(fetch_company(ticker, cik, name, output_dir, args.skip_html_only))
        print()  # 公司之间空行分隔

    # 生成清单文件
    manifest = write_manifest(results, output_dir)

    # 控制台输出清单：保存路径 | 公司名 | 年份 | 文件大小
    print("=" * 100)
    print("输出清单：保存路径 | 公司名 | 年份 | 文件大小")
    for r in results:
        if r.status == "ok":
            size_mb = r.size_bytes / 1024 / 1024
            print(f"  [OK]   {r.file_path} | {r.company} ({r.ticker}) | {r.year} | {size_mb:.2f} MB | {r.kind} | {r.source_url}")
        else:
            print(f"  [{r.status.upper()}] {r.ticker} {r.company} | {r.note}")
    print("=" * 100)
    n_ok = sum(1 for r in results if r.status == "ok")
    print(f"成功 {n_ok} / {len(results)} 份；清单已写入: {manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
