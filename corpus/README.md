# corpus/ — 判决语料、法条库与评测清单

**职责**：给推演、体检和评测提供可核对的文本依据。

| 路径 | 负责什么 |
|---|---|
| `parsed/judgments.jsonl` | 14 份相邻关系判决正文（起诉 / 答辩 / 查明 / 说理 / 判项） |
| `statutes/statutes.jsonl` | 60 条精选法条，BM25 检索用 |
| `statutes/statutes_full.jsonl` | 民法典全库，按条号直查 |
| `statutes/other_laws.jsonl` | 消防法、城乡规划法等 |
| `manifest.jsonl` | 语料来源、案号、sha256，便于复现 |

**许可**：民法典条文不受著作权保护；判决语料不在 MIT 覆盖范围内，见根目录 [NOTICE](../NOTICE) 与 [docs/开源说明.md](../docs/开源说明.md)。
