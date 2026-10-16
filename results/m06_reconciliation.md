# M06.2 Reconciliation scoring

Data set `e3858a9ba6d66b1efe23101acd090da76342f3bd58d8c9e8324025ea1a088950` (synth-v1, seed 42, 200 bundles). System: workflow.investigate (reconcile + check_invoice + required documents).

| Error type | Expected label | Bundles | TP | FP | FN | Precision | Recall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| WEIGHT_TRANSPOSED | WEIGHT_VARIANCE | 12 | 12 | 0 | 0 | 1.000 | 1.000 |
| HTS_SWAPPED | HTS_MISMATCH | 12 | 12 | 0 | 0 | 1.000 | 1.000 |
| QUANTITY_CHANGED | QUANTITY_MISMATCH | 12 | 12 | 0 | 0 | 1.000 | 1.000 |
| FREE_TIME_WRONG | FREE_TIME_MISMATCH | 11 | 11 | 0 | 0 | 1.000 | 1.000 |
| FMC_STATEMENT_MISSING | MISSING_CONTENT | 11 | 11 | 0 | 0 | 1.000 | 1.000 |
| INVOICE_LATE | LATE_ISSUE | 11 | 11 | 0 | 0 | 1.000 | 1.000 |
| HOUSE_BL_MISSING | WAITING_DOCS | 11 | 11 | 0 | 0 | 1.000 | 1.000 |
| **All labels** | | 200 | 80 | 0 | 0 | 1.000 | 1.000 |

F1 (all labels): 1.000

| Negative control | Bundles | False alarms |
| --- | --- | --- |
| CONSIGNEE_FORMAT | 15 | 0 |
| CONTAINER_SPACED | 15 | 0 |

Clean bundles with any false alarm: 0
Unexpected labels: none
WEIGHT_VARIANCE findings with a transposition hint: 12 / 12

Labels: non-info reconciliation findings, D&D invoice defects, and WAITING_DOCS. Synthetic data only; these numbers say the rules match the generator, not real documents.
