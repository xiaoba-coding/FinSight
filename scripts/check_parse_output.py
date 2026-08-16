"""检查 Python /parse 输出的 blocks 文本/表格长度分布。"""
import httpx, json

for pdf in [r"E:\ai_test\PaiSmart-main\data\FinAR-Bench\pdf_data\pdf_data\603421.pdf",
            r"E:\ai_test\PaiSmart-main\data\pdf\2023-002-1.pdf"]:
    try:
        r = httpx.post("http://127.0.0.1:8801/parse", json={"filePath": pdf}, timeout=600)
        d = r.json()
        blocks = d.get("blocks", [])
        tables = [b for b in blocks if b.get("blockType") == "table"]
        lens_t = sorted(len(b.get("tableMarkdown") or "") for b in tables)
        lens_p = sorted(len(b.get("text") or "") for b in blocks if b.get("blockType") != "table")
        print(f"== {pdf.split(chr(92))[-1]} status={r.status_code} blocks={len(blocks)} tables={len(tables)}")
        if lens_t:
            print(f"  table md len: max={lens_t[-1]} p90={lens_t[int(len(lens_t)*0.9)]} median={lens_t[len(lens_t)//2]}")
        if lens_p:
            print(f"  para len: max={lens_p[-1]} p90={lens_p[int(len(lens_p)*0.9)]} median={lens_p[len(lens_p)//2]}")
    except Exception as e:
        print(f"== {pdf}: ERR {e}")
