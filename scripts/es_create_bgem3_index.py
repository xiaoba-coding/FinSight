"""创建 A/B 评测索引 knowledge_base_bgem3（dims=1024，与 knowledge_base v2 同构，_meta.version=3）。"""
import json

from es_probe import es_client

INDEX = "knowledge_base_bgem3"

MAPPING = {
    "mappings": {
        "_meta": {"version": 3, "note": "A/B eval index: bge-m3 1024-dim"},
        "properties": {
            "fileMd5": {"type": "keyword"},
            "chunkId": {"type": "keyword"},
            "textContent": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart"},
            "vector": {"type": "dense_vector", "dims": 1024, "index": True, "similarity": "cosine"},
            "modelVersion": {"type": "keyword"},
            "userId": {"type": "keyword"},
            "orgTag": {"type": "keyword"},
            "isPublic": {"type": "boolean"},
            "blockType": {"type": "keyword"},
            "headingPath": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart",
                            "fields": {"keyword": {"type": "keyword", "ignore_above": 512}}},
            "pageNo": {"type": "integer"},
            "tableMarkdown": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart"},
            "parentChunkId": {"type": "keyword"},
        },
    }
}


def main() -> None:
    with es_client() as c:
        r = c.head(f"/{INDEX}")
        if r.status_code == 200:
            print(f"{INDEX} 已存在，跳过创建")
        elif r.status_code == 404:
            r2 = c.put(f"/{INDEX}", json=MAPPING)
            print(f"创建 {INDEX}: {r2.status_code} {r2.text[:120]}")
        else:
            print(f"HEAD {INDEX}: {r.status_code} {r.text[:120]}")
        # 验证
        r3 = c.get(f"/{INDEX}/_mapping")
        vec = r3.json().get(INDEX, {}).get("mappings", {}).get("properties", {}).get("vector", {})
        print("vector mapping:", vec)


if __name__ == "__main__":
    main()
