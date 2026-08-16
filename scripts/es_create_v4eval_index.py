"""建 knowledge_base_v4eval（dims=2048）——GT-only 子集 v4 向量，用于与 bge-m3 子集严格对照。"""
import sys
sys.path.insert(0, r"E:\ai_test\PaiSmart-main\scripts")
from es_probe import es_client

INDEX = "knowledge_base_v4eval"

MAPPING = {
    "mappings": {
        "_meta": {"version": 2, "note": "A/B strict eval: GT-only text-embedding-v4 2048-dim"},
        "properties": {
            "fileMd5": {"type": "keyword"},
            "chunkId": {"type": "keyword"},
            "textContent": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart"},
            "vector": {"type": "dense_vector", "dims": 2048, "index": True, "similarity": "cosine"},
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
    "settings": {"index": {"number_of_replicas": 0}},
}


def main() -> None:
    with es_client() as c:
        r = c.head(f"/{INDEX}")
        if r.status_code == 200:
            print(f"{INDEX} 已存在")
        else:
            r2 = c.put(f"/{INDEX}", json=MAPPING)
            print(f"创建 {INDEX}: {r2.status_code} {r2.text[:150]}")


if __name__ == "__main__":
    main()
