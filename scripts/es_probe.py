"""直连 ES 验证（httpx, verify=False），并准备创建 A/B 评测索引的工具函数。"""
import httpx

ES = "https://127.0.0.1:9200"
AUTH = ("elastic", "123456")


def es_client() -> httpx.Client:
    return httpx.Client(base_url=ES, auth=AUTH, verify=False, timeout=60)


def main() -> None:
    with es_client() as c:
        r = c.get("/")
        print("ES root:", r.status_code, r.json().get("version", {}).get("number") if r.status_code == 200 else r.text[:120])
        r2 = c.get("/_cat/indices?v&h=index,docs.count,store.size")
        print("--- indices ---")
        print(r2.text)


if __name__ == "__main__":
    main()
