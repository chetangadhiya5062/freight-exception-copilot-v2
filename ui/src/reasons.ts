// Plain-language labels for the review_route reasons of ADR-039.
export const REASON_LABELS: Record<string, string> = {
  ocr_missing: "No second reading stored for this field, so nothing confirms the value",
  ocr_disagrees: "A second reading of the field differs",
  vlm_missing: "No value was extracted",
  CONTAINER_MISMATCH: "Container number differs between documents",
  QUANTITY_MISMATCH: "Quantity differs between documents",
  WEIGHT_VARIANCE: "Gross weight differs between documents",
  HTS_MISMATCH: "HTS code differs between documents",
  VALUE_MISMATCH: "Declared value differs between documents",
  ORIGIN_MISMATCH: "Country of origin differs between documents",
  CONSIGNEE_MISMATCH: "Consignee differs between documents",
  UNREADABLE_NUMBER: "A number in this field could not be read",
};
