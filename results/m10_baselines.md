# M10 - keyword, BM25 and vector baselines

Rule `retrieval-baselines-v1`: 83 CBP rulings (description only) against the leaves in force on the ruling date. Keyword and BM25 call no model (model tokens per query: 0). BM25 k1=1.2, b=0.75, not tuned.

## Accuracy

| Method | Set | Rulings | Top-1 (10 digits) | Top-3 (10 digits) | Top-1 (6 digits) | Top-3 (6 digits) |
| --- | --- | --- | --- | --- | --- | --- |
| keyword | all | 83 | 8/83 (0.096) | 10/83 (0.120) | 15/83 (0.181) | 20/83 (0.241) |
| keyword | reachable | 83 | 8/83 (0.096) | 10/83 (0.120) | 15/83 (0.181) | 20/83 (0.241) |
| bm25 | all | 83 | 9/83 (0.108) | 18/83 (0.217) | 18/83 (0.217) | 37/83 (0.446) |
| bm25 | reachable | 83 | 9/83 (0.108) | 18/83 (0.217) | 18/83 (0.217) | 37/83 (0.446) |
| vector | all | 83 | 2/83 (0.024) | 9/83 (0.108) | 15/83 (0.181) | 31/83 (0.373) |
| vector | reachable | 83 | 2/83 (0.024) | 9/83 (0.108) | 15/83 (0.181) | 31/83 (0.373) |

Reachable means the ruling's code is a leaf in force on the ruling date. Rulings whose code is not reachable: 0.

Vector baseline (ADR-025): model `nomic-embed-text:latest` (backend ollama 0.40.5), digest `0a109f422b47`, 768 dimensions; prompt `embed_tariff/v1` (sha256 `acf4015f1a57`), document prefix `search_document: `, query prefix `search_query: `; cosine distance in pgvector, exact scan, ties by code; embed tokens per query (mean): 170.6; API cost 0 USD (local). The prefixes, leaf texts and distance were fixed before the first run; nothing is tuned.

## Per heading

| Heading | Rulings | Method | Top-1 (10) | Top-3 (10) | Top-1 (6) | Top-3 (6) |
| --- | --- | --- | --- | --- | --- | --- |
| 8443 | 5 | keyword | 1/5 (0.200) | 1/5 (0.200) | 1/5 (0.200) | 1/5 (0.200) |
| 8443 | 5 | bm25 | 2/5 (0.400) | 2/5 (0.400) | 2/5 (0.400) | 5/5 (1.000) |
| 8443 | 5 | vector | 0/5 (0.000) | 1/5 (0.200) | 4/5 (0.800) | 5/5 (1.000) |
| 8471 | 14 | keyword | 3/14 (0.214) | 3/14 (0.214) | 4/14 (0.286) | 5/14 (0.357) |
| 8471 | 14 | bm25 | 1/14 (0.071) | 4/14 (0.286) | 5/14 (0.357) | 9/14 (0.643) |
| 8471 | 14 | vector | 1/14 (0.071) | 1/14 (0.071) | 2/14 (0.143) | 3/14 (0.214) |
| 8473 | 12 | keyword | 0/12 (0.000) | 0/12 (0.000) | 1/12 (0.083) | 2/12 (0.167) |
| 8473 | 12 | bm25 | 0/12 (0.000) | 1/12 (0.083) | 1/12 (0.083) | 2/12 (0.167) |
| 8473 | 12 | vector | 0/12 (0.000) | 0/12 (0.000) | 0/12 (0.000) | 2/12 (0.167) |
| 8504 | 14 | keyword | 0/14 (0.000) | 0/14 (0.000) | 0/14 (0.000) | 0/14 (0.000) |
| 8504 | 14 | bm25 | 1/14 (0.071) | 2/14 (0.143) | 3/14 (0.214) | 7/14 (0.500) |
| 8504 | 14 | vector | 0/14 (0.000) | 1/14 (0.071) | 4/14 (0.286) | 4/14 (0.286) |
| 8517 | 14 | keyword | 2/14 (0.143) | 2/14 (0.143) | 7/14 (0.500) | 8/14 (0.571) |
| 8517 | 14 | bm25 | 3/14 (0.214) | 5/14 (0.357) | 4/14 (0.286) | 5/14 (0.357) |
| 8517 | 14 | vector | 1/14 (0.071) | 6/14 (0.429) | 3/14 (0.214) | 7/14 (0.500) |
| 8528 | 10 | keyword | 0/10 (0.000) | 0/10 (0.000) | 0/10 (0.000) | 0/10 (0.000) |
| 8528 | 10 | bm25 | 0/10 (0.000) | 1/10 (0.100) | 0/10 (0.000) | 2/10 (0.200) |
| 8528 | 10 | vector | 0/10 (0.000) | 0/10 (0.000) | 0/10 (0.000) | 3/10 (0.300) |
| 8544 | 14 | keyword | 2/14 (0.143) | 4/14 (0.286) | 2/14 (0.143) | 4/14 (0.286) |
| 8544 | 14 | bm25 | 2/14 (0.143) | 3/14 (0.214) | 3/14 (0.214) | 7/14 (0.500) |
| 8544 | 14 | vector | 0/14 (0.000) | 0/14 (0.000) | 2/14 (0.143) | 7/14 (0.500) |

Heading 8443 has only 5 rulings, so its numbers are not meaningful on their own (D24).

Public rulings and the public HTS only; the numbers say how three simple baselines do on this set, not how a broker would.
