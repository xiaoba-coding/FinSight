"""任意索引的归属迁移（test-eval -> 用户ID），用于 knowledge_base_bgem3 等评测索引。

用法: python scripts/es_ownership_migrate.py <index> [toUserId]
"""
import sys

from es_probe import es_client


def main() -> None:
    index = sys.argv[1] if len(sys.argv) > 1 else "knowledge_base_bgem3"
    to_user = sys.argv[2] if len(sys.argv) > 2 else "18"
    script = f"ctx._source.userId = '{to_user}'"
    with es_client() as c:
        r = c.post(f"/{index}/_update_by_query", json={
            "query": {"term": {"userId": "test-eval"}},
            "script": {"lang": "painless", "source": script},
            "conflicts": "proceed",
            "timeout": "15m",
            "wait_for_completion": True,
        }, timeout=1200)
        print(f"{index}: status={r.status_code} updated={r.json().get('updated')}")


if __name__ == "__main__":
    main()
