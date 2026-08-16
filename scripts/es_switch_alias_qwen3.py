"""修复：knowledge_base 别名只指向 knowledge_base_qwen3（移除 v2）。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

NEW = "knowledge_base_qwen3"
ALIAS = "knowledge_base"

with es_client() as c:
    r = c.get(f"/_alias/{ALIAS}")
    data = r.json() if r.status_code == 200 else {}
    targets = [k for k, v in data.items() if ALIAS in (v.get("aliases") or {})]
    print("实际指向的物理索引:", targets)
    for t in targets:
        if t != NEW:
            d = c.delete(f"/{ALIAS}/_alias/{t}")
            print(f"移除 {t}: {d.status_code}")
    # 验证
    r2 = c.get(f"/_alias/{ALIAS}")
    data2 = r2.json() if r2.status_code == 200 else {}
    final = [k for k, v in data2.items() if ALIAS in (v.get("aliases") or {})]
    print("最终指向:", final)
    total = c.post(f"/{ALIAS}/_count", json={"query": {"match_all": {}}}).json().get("count")
    print("通过别名 count:", total)
