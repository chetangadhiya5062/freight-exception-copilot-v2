# R7 - Review-routing signal (D36)

Bundles 101-200, 2570 printed fields; saved E1 outputs only, no model run. The VLM made 33 errors (normalised, E1 scoring).

## Facts

Headline is the OCR signal alone; the all-signal line is next to it.

| Rule | Routed | Share of fields | VLM errors caught | Accepted right (accuracy) |
| --- | --- | --- | --- | --- |
| Headline: OCR missing or OCR disagrees | 323 | 0.126 | 32 of 33 | 2246 of 2247 (1.000) |
| Primary: all signals (OCR or a check) | 397 | 0.154 | 32 of 33 | 2172 of 2173 (1.000) |
| Secondary: missing OCR does not route | 219 | 0.085 | 28 of 33 | 2346 of 2351 (0.998) |

Where the 33 VLM errors were caught (43 bundles carry an injected error):

| Caught by | VLM errors |
| --- | --- |
| ocr_signals | 32 |
| reconciliation_only_injected_bundle | 0 |
| reconciliation_only_clean_bundle | 0 |
| not_caught | 1 |

Per reason (each routes alone; a field can carry several reasons):

| Rule | Routed | Share of fields | VLM errors caught | Accepted right (accuracy) |
| --- | --- | --- | --- | --- |
| CONSIGNEE_MISMATCH | 12 | 0.005 | 4 of 33 | 2529 of 2558 (0.989) |
| CONTAINER_MISMATCH | 44 | 0.017 | 14 of 33 | 2507 of 2526 (0.992) |
| HTS_MISMATCH | 12 | 0.005 | 0 of 33 | 2525 of 2558 (0.987) |
| QUANTITY_MISMATCH | 21 | 0.008 | 0 of 33 | 2516 of 2549 (0.987) |
| UNREADABLE_NUMBER | 1 | 0.000 | 1 of 33 | 2537 of 2569 (0.988) |
| WEIGHT_VARIANCE | 14 | 0.005 | 1 of 33 | 2524 of 2556 (0.987) |
| ocr_disagrees | 134 | 0.052 | 24 of 33 | 2427 of 2436 (0.996) |
| ocr_missing | 189 | 0.074 | 8 of 33 | 2356 of 2381 (0.990) |

Baseline: route a VLM field when Tesseract's value is missing or its confidence is below the threshold (P50: confidences are uncalibrated):

| Threshold | Routed | Share of fields | VLM errors caught | Accepted right (accuracy) |
| --- | --- | --- | --- | --- |
| 0.5 | 288 | 0.112 | 10 of 33 | 2259 of 2282 (0.990) |
| 0.8 | 384 | 0.149 | 14 of 33 | 2167 of 2186 (0.991) |
| 0.9 | 580 | 0.226 | 16 of 33 | 1973 of 1990 (0.991) |
| 0.95 | 1304 | 0.507 | 25 of 33 | 1258 of 1266 (0.994) |

M08.2 confidence routing (quoted from results/m08_e1.json, not recomputed):

- Tesseract, threshold 0.5: review 288 (0.112), accepted accuracy 0.963
- Tesseract, threshold 0.8: review 384 (0.149), accepted accuracy 0.974
- Tesseract, threshold 0.9: review 580 (0.226), accepted accuracy 0.980
- Tesseract, threshold 0.95: review 1304 (0.507), accepted accuracy 0.982
- VLM, threshold 0.5: review 0 (0.000), accepted accuracy 0.987
- VLM, threshold 0.8: review 0 (0.000), accepted accuracy 0.987
- VLM, threshold 0.9: review 0 (0.000), accepted accuracy 0.987
- VLM, threshold 0.95: review 0 (0.000), accepted accuracy 0.987

VLM errors: 33; the list with reasons, both values and the bundle is in `r7_review_routing.json` (`errors`).

## Assumptions and limits

- The rules were fixed in ADR-039 before this measurement; no threshold exists.
- Failed checks on a correctly read field (a bundle with an injected error) count as routed: that is review work, not a miss.
- Accepted accuracy is the share of unrouted VLM fields that are right.
- Measured on the E1 test bundles 101-200. The rules were fixed before the first measurement from existing code (E1 normaliser, reconcile rules); there is no separate held-out set, so the number may be optimistic.
- Reconciliation-only catches are split by whether the bundle carries an injected error (from the `injected` list of ground_truth.json, used only for this split).
- One synthetic split; no confidence interval is claimed.

## Recommendations

- Wiring into the case pipeline and the API is not done; M16.1 will expose `route()`.
