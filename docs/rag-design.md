# RAG 知识系统设计

## 1. Pipeline

1. **文档解析**：PDF（`pypdf`）、DOCX（`python-docx`）、Markdown、TXT；HTML 标签与不可见字符清洗
2. **Chunk 切分**：按段落与中英文句子边界递归切分，`chunk_size=220`、`overlap=40`
3. **Embedding**：`EmbeddingProvider` 抽象；离线默认 `LocalHashEmbedding`（字符 n-gram + 词特征哈希，L2 归一化，确定性可复现），生产可切换 `EMBEDDING_PROVIDER=openai` 调用 OpenAI-compatible `/embeddings`
4. **向量库**：`QdrantVectorStore`（内存/远程）+ NumPy 降级；payload 保存 doc_id/name/version/chunk_index/text
5. **BM25**：`rank_bm25.BM25Okapi` + jieba 中英文分词；对极小语料 idf<=0 设置正下限
6. **混合检索**：Qdrant 向量 Top-K 与 BM25 Top-K 经 RRF 融合（`1/(60+rank)`）
7. **Rerank**：默认 `LexicalReranker`（覆盖率 + 词对命中 + 标题加权），可选 `APIReranker` 对接兼容 rerank 端点
8. **Query Rewrite**：口语/同义词扩展与指代消解，支持可选 LLM 改写
9. **上下文与引用**：文档块包裹在 `<untrusted_documents>` 中并编号 `[i]`，输出 `citations`（doc_id/version/chunk_id）

## 2. 增量更新与版本管理

`DocumentRecord` 记录 `content_hash` 与 `version`：内容未变则跳过；内容变化则版本号 +1，先按 `doc_id` 删除旧向量再写入新向量，并重建 BM25 索引。同时校验向量库是否已有该文档，避免内存向量库重启后误判为「未变化」。

## 3. 离线检索策略对比实验结果

命令：`python scripts/run_rag_experiment.py`（25 条人工标注查询，真实检索计算，见 `data/evaluation/rag_experiment.json` 与 `.csv`）。

| 策略 | Recall@5 | MRR | NDCG@10 |
| --- | --- | --- | --- |
| bm25 | 1.0000 | 0.9400 | 0.9476 |
| vector | 1.0000 | 0.9800 | 0.9793 |
| hybrid (RRF) | 1.0000 | 0.9733 | 0.9751 |
| hybrid_rerank | 1.0000 | 0.9333 | 0.9505 |

**结果分析**：在 13 个 chunk 的小规模模拟语料上，本地哈希向量与关键词检索已能覆盖全部相关块（Recall@5=1.0）；词法 Reranker 因与 BM25 高度相关，在部分同主题 chunk 上反而轻微降低 MRR。该实验说明：Rerank 的收益取决于语料规模与 rerank 模型质量，生产环境建议接入真实 Cross-Encoder Reranker 并在更大规模语料上复测。评测指标来自真实检索输出，未做任何人工修饰。
