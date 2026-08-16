"""homepage 展示页品牌改名（FinSight RAG）：替换显示文本，保留 github URL。"""
import re
from pathlib import Path


def rename_brand(path: Path) -> None:
    """替换文件中的品牌显示文本（派聪明/PaiSmart → FinSight），保留 URL 中的原仓库名。"""
    s = path.read_text(encoding="utf-8")
    s = s.replace("派聪明", "FinSight RAG")
    # alt 属性中的 logo 名
    s = re.sub(r'alt="[^"]*PaiSmart[^"]*"', 'alt="FinSight logo"', s)
    # 非 URL 上下文（非 itwanger/ 后）的 PaiSmart → FinSight
    s = re.sub(r"(?<!itwanger/)PaiSmart", "FinSight", s)
    path.write_text(s, encoding="utf-8")
    print(f"done: {path.name}")


if __name__ == "__main__":
    rename_brand(Path(r"E:\ai_test\PaiSmart-main\homepage\index.html"))
    rename_brand(Path(r"E:\ai_test\PaiSmart-main\homepage\readme.md"))
