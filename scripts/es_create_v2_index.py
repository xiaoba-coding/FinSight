"""创建蓝绿重建索引 knowledge_base_v2（dims=1024，bge-m3）用于全量重向量化。

完成后将执行：删除旧 knowledge_base 物理索引 → 建别名 knowledge_base -> knowledge_base_v2。
"""
import json
import sys

from es_probe import es_client

INDEX = "knowledge_base_v2"

MAPPING = {
    "mappings": {
        "_meta": {"version": 3, "note": "bge-m3 1024-dim production v2 (blue-green rebuild)"},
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
    },
    "settings": {"index": {"number_of_replicas": 0, "refresh_interval": "30s"}},
}


def main() -> None:
    with es_client() as c:
        r = c.head(f"/{INDEX}")
        if r.status_code == 200:
            print(f"{INDEX} 已存在")
        else:
            r2 = c.put(f"/{INDEX}", json=MAPPING)
            print(f"创建 {INDEX}: {r2.status_code} {r2.text[:150]}")
        r3 = c.get(f"/{INDEX}/_mapping")
        vec = r3.json().get(INDEX, {}).get("mappings", {}).get("properties", {}).get("vector", {})
        print("vector mapping:", vec)


if __name__ == "__main__":
    main()
