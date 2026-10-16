# M08.1 bounding-box calibration

Run: backend `ollama`, model `qwen3-vl:4b`, digest `1343d82ebee3`, prompt `extract_page/v1`, bundles 1-5.

Boxes compared: 130 (fields with a model box and a rendered box).
Hit = IoU >= 0.5. A mode is recommended only at hit rate >= 0.5.

| Hypothesis | Median IoU | Hit rate | Hits |
| --- | --- | --- | --- |
| pixels | 0.000 | 0.000 | 0 |
| norm1000 | 0.704 | 0.946 | 123 |
| norm1 | 0.000 | 0.000 | 0 |

Median true/raw coordinate ratio: x 1.272, y 1.658.
Values exactly equal to the printed value (on these boxes): 126 / 130.

**Recommended BBOX_MODE: `norm1000`**
