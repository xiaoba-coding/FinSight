"""TEI bge-m3 语义正确性验证：相似文本应高相似，无关文本应低相似。"""
import httpx, math

def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))

texts = [
    "公司2023年实现营业总收入4,110.5万元，同比增长12.3%",
    "公司营业收入同比大幅增长，业绩表现良好",
    "资产负债表显示公司总资产为8.9亿元，负债总额3.2亿元",
    "The company's revenue grew by 12.3% in 2023",
    "央行宣布下调存款准备金率0.5个百分点",
]
r = httpx.post("http://127.0.0.1:8802/v1/embeddings",
               json={"input": texts, "model": "bge-m3"}, timeout=60).json()
vs = [d["embedding"] for d in r["data"]]
names = ["营收中", "营收同", "资产负债表", "EN营收", "宏观"]
print("语义相似度矩阵（越高越相似）:")
for i in range(5):
    row = "  ".join(f"{cos(vs[i], vs[j]):.3f}" for j in range(5))
    print(f"{names[i]}: {row}")
