"""FinSight PDF 解析微服务（模块01）Python 包。

将年报 PDF 转为契约统一 JSON（paragraph/table 块，含 bbox、headingPath、tableMarkdown），
供 Java 端分块入库。本包仅实现解析，不做分块/向量化/检索/入库。
"""
