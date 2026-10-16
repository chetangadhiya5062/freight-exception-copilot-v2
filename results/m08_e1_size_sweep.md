# M08.2 E1 image-size sweep (dev bundles only)

Purpose: dev-only tuning of the image size; not a reported result. Bundles 6, 7, 9, 10, 12, 16 (first two of each layout after the M08.1 trial).
Scored against the printed values and boxes in boxes.json. Max side 0 = full size.

| Run | Backend | Max side | Sent size | Pages | Page errors | Fields | Raw acc. | Norm. acc. | Box hit rate | Median IoU | s/page mean | s/page median |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ollama-0 | ollama | 0 | 1275x1650 | 30 | 0 | 156 | 0.962 | 0.987 | 0.949 | 0.705 | 33.946 | 32.377 |
| ollama-1280 | ollama | 1280 | 989x1280 | 30 | 0 | 156 | 0.974 | 0.987 | 0.917 | 0.644 | 21.492 | 20.957 |
| ollama-1024 | ollama | 1024 | 791x1024 | 30 | 0 | 156 | 0.987 | 0.994 | 0.814 | 0.645 | 19.697 | 19.986 |
| ollama-768 | ollama | 768 | 593x768 | 30 | 0 | 156 | 0.981 | 0.987 | 0.814 | 0.649 | 20.305 | 20.052 |
| tesseract-0 | tesseract | 0 | 1275x1650 | 30 | 0 | 156 | 0.872 | 0.917 | 0.968 | 0.736 | 0.328 | 0.316 |

Rule (fixed before the test run): smallest max side whose normalised accuracy >= full - acc_slack, box hit rate >= full - hit_slack and page errors <= full; else full size (0); acc_slack 0.010, hit_slack 0.020.

**Chosen max side for `ollama`: 0**
