"""蓝绿切换：确认 v2 完成后，删除旧 knowledge_base 物理索引，建别名 knowledge_base -> knowledge_base_v2。

用法: python scripts/es_switch_alias.py [--force]
"""
import sys

from es_probe import es_client

V2 = "knowledge_base_v2"
ALIAS = "knowledge_base"


def main() -> None:
    force = "--force" in sys.argv
    with es_client() as c:
        # 1) 确认 v2 文档数
        n2 = c.post(f"/{V2}/_count", json={"query": {"match_all": {}}}).json().get("count", 0)
        if n2 < 100000 and not force:
            print(f"v2 文档数 {n2} < 10万，未确认完成，中止（加 --force 跳过）")
            return
        print(f"v2 docs={n2}")

        # 2) 当前 knowledge_base 是物理索引还是别名？
        r = c.get(f"/_alias/{ALIAS}")
        is_alias = r.status_code == 200 and ALIAS in r.json()
        print(f"knowledge_base 当前为{'别名' if is_alias else '物理索引'}")

        # 3) 删除旧物理索引（如存在且不是别名）
        if not is_alias:
            exists = c.head(f"/{ALIAS}").status_code == 200
            if exists:
                d = c.delete(f"/{ALIAS}")
                print("删除旧物理索引:", d.status_code, d.json().get("acknowledged"))
        else:
            # 已是别名：先移除旧指向
            old = [k for k in r.json().get(ALIAS, {}) if k != V2]
            for idx in old:
                c.delete(f"/{ALIAS}/_alias/{idx}")
                print(f"移除旧别名指向 {idx}")

        # 4) 建别名（若 v2 不在别名指向中）
        check = c.get(f"/_alias/{ALIAS}")
        targets = list(check.json().get(ALIAS, {}).keys()) if check.status_code == 200 else []
        if V2 not in targets:
            a = c.post(f"/_aliases", json={"actions": [{"add": {"index": V2, "alias": ALIAS}}]})
            print("建别名 knowledge_base -> knowledge_base_v2:", a.status_code, a.json())

        # 5) 验证
        r2 = c.get(f"/_alias/{ALIAS}")
        print("knowledge_base 别名指向:", list(r2.json().get(ALIAS, {}).keys()))
        total = c.post(f"/{ALIAS}/_count", json={"query": {"match_all": {}}}).json().get("count")
        print("通过别名查询文档数:", total)


if __name__ == "__main__":
    main()
