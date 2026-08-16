import { request } from '../request';

/**
 * 混合检索（KNN + BM25 + 可选 Reranker 精排）
 *
 * @param params query 查询词；topK 返回条数；rerankEnabled 是否精排（A/B 评测新旧两路）；
 *               index 目标索引（knowledge_base / knowledge_base_qwen3）
 */
export function fetchHybridSearch(params: Api.KnowledgeBase.SearchParams) {
  return request<Api.KnowledgeBase.SearchResult[]>({
    url: '/search/hybrid',
    params
  });
}
