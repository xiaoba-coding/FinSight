"""收集 PDF 规模与 ES chunk 分布（速度对比的耗时估算依据）。"""
import os
import sys
from pathlib import Path

sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

roots = {
    "34份中文年报": r"E:\ai_test\PaiSmart-main\data\pdf",
    "GT 10家": r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data",
    "20份英文10-K(html)": r"E:\ai_test\PaiSmart-main\data\pdf_en",
}

print("=== PDF/HTML 文件规模 ===")
all_files = {}
for label, root in roots.items():
    if not os.path.isdir(root):
        print(f"{label}: 目录不存在")
        continue
    files = [f for f in Path(root).glob("*") if f.suffix.lower() in (".pdf", ".htm", ".html")]
    sizes = [f.stat().st_size / 1e6 for f in files]
    print(f"{label}: {len(files)} 个 | 大小 min={min(sizes):.1f}MB median={sorted(sizes)[len(sizes)//2]:.1f}MB max={max(sizes):.1f}MB | 合计 {sum(sizes):.0f}MB")
    for f in files:
        all_files[f.stem.lower()] = f.stat().st_size / 1e6

print("\n=== ES chunk 分布（按文件大小档位）===")
with es_client() as c:
    r = c.post("/knowledge_base/_search", json={
        "size": 0,
        "aggs": {"by_md5": {"terms": {"field": "fileMd5", "size": 100},
                            "aggs": {"chunks": {"value_count": {"field": "chunkId"}}}}}})
    buckets = r.json()["aggregations"]["by_md5"]["buckets"]
    print(f"文件数: {len(buckets)}")
    counts = sorted((b["doc_count"] for b in buckets), reverse=True)
    print(f"chunk 数: max={counts[0]} p90={counts[len(counts)//10]} median={counts[len(counts)//2]} min={counts[-1]} | 总计 {sum(counts)}")
    # 中文年报样本（按 chunk 数排序）
    print("chunk 数 Top8 文件:", [(b["key"][:10], b["doc_count"]) for b in buckets[:8]])
