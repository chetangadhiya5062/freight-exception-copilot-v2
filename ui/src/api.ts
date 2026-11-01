// Read-only client for the FastAPI app, through the Vite dev proxy (/api). Money and quantities
// are strings, exactly as the API sends them; nothing here parses a number (rule 1).

export interface CaseOut {
  case_ref: string;
  container_no: string | null;
  state: string;
  finding_count: number;
  created_at: string;
  /** Highest stored finding severity; null when the case has no findings. */
  top_severity: string | null;
  /** USD as the API's string, from the stored proposal; null when not stored. */
  demurrage_accrued: string | null;
}

/** Page and box as the API sends them: integers, never parsed from a string (rule 1). */
export interface Box {
  doc_ref: string;
  page: number;
  /** [x0, y0, x1, y1] in the page frame's coordinates, origin top-left. */
  bbox: number[];
}

export interface EvidenceBox extends Box {
  /** The evidence string this box was matched to (equal to it). */
  ref: string;
}

export interface FindingOut {
  rule_id: string;
  severity: string;
  message: string;
  values: Record<string, unknown>;
  evidence: string[];
  hypothesis: string | null;
  evidence_boxes: EvidenceBox[];
}

export interface ActionOut {
  index: number;
  action_type: string;
  target_system: string;
  payload: Record<string, unknown>;
  payload_hash: string;
  risk: string;
  required_role: string;
  rationale: string;
}

export interface ProposalOut {
  case_ref: string;
  facts: string[];
  assumptions: string[];
  open_questions: string[];
  money: Record<string, string>;
  actions: ActionOut[];
  created_at: string;
}

export interface ReviewField {
  doc_ref: string;
  doc_type: string;
  field: string;
  value: unknown;
  /** null when the field is expected but the case did not store it. */
  page: number | null;
  bbox: number[] | null;
  reasons: string[];
}

export interface PageFrame {
  width: number;
  height: number;
  origin: "top-left";
  units: string;
}

export interface ReviewOut {
  case_ref: string;
  page_frame: PageFrame;
  second_reading: "not_stored";
  fields: ReviewField[];
}

export interface ActionStatus {
  index: number;
  decision: "approve" | "reject" | null;
  approver: string | null;
  execution_status: string | null;
}

export interface CaseStatus {
  case_ref: string;
  state: string;
  /** Sent by the API from the state machine: true when the state has no exit. */
  finished: boolean;
  actions: ActionStatus[];
}

export interface ApprovalBody {
  action_index: number;
  approver: string;
  role: string;
  decision: "approve" | "reject";
  payload_hash: string;
  licence_id?: string;
}

export interface ExecutionOut {
  action_index: number;
  action_type: string;
  idempotency_key: string;
  status: string;
  tool_status: string;
  ref: string;
}

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function fail(res: Response): Promise<never> {
  let code = "http_error";
  let message = `${res.status} ${res.statusText}`;
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } };
    code = body.error?.code ?? code;
    message = body.error?.message ?? message;
  } catch {
    // not the API's error shape; keep the status line
  }
  throw new ApiError(res.status, code, message);
}

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { Accept: "application/json" } });
  if (!res.ok) return fail(res);
  return (await res.json()) as T;
}

async function post<T>(
  path: string,
  body: unknown,
  headers: Record<string, string> = {},
): Promise<{ status: number; data: T }> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json", ...headers },
    body: JSON.stringify(body),
  });
  if (!res.ok) return fail(res);
  return { status: res.status, data: (await res.json()) as T };
}

const ref = (caseRef: string) => encodeURIComponent(caseRef);

export const listCases = () => get<CaseOut[]>("/cases");
export const getCase = (caseRef: string) => get<CaseOut>(`/cases/${ref(caseRef)}`);
export const getFindings = (caseRef: string) =>
  get<FindingOut[]>(`/cases/${ref(caseRef)}/findings`);
export const getProposal = (caseRef: string) =>
  get<ProposalOut>(`/cases/${ref(caseRef)}/proposal`);
export const getReview = (caseRef: string) => get<ReviewOut>(`/cases/${ref(caseRef)}/review`);

/** One approval or rejection. The API checks the hash, the role and the licence; nothing here decides. */
export const approve = (caseRef: string, body: ApprovalBody) =>
  post<unknown>(`/cases/${ref(caseRef)}/approvals`, body);

/** The caller owns the key: one per user decision, reused on retry. 200 means the API replayed. */
export const execute = (caseRef: string, index: number, payloadHash: string, key: string) =>
  post<ExecutionOut>(
    `/cases/${ref(caseRef)}/executions`,
    { action_index: index, payload_hash: payloadHash },
    { "Idempotency-Key": key },
  );

export const eventsUrl = (caseRef: string) => `/api/cases/${ref(caseRef)}/events`;
