// Read-only client for the FastAPI app, through the Vite dev proxy (/api). Money and quantities
// are strings, exactly as the API sends them; nothing here parses a number (rule 1).

export interface CaseOut {
  case_ref: string;
  container_no: string | null;
  state: string;
  finding_count: number;
  created_at: string;
}

export interface FindingOut {
  rule_id: string;
  severity: string;
  message: string;
  values: Record<string, unknown>;
  evidence: string[];
  hypothesis: string | null;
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
  reasons: string[];
}

export interface ReviewOut {
  case_ref: string;
  second_reading: "not_stored";
  fields: ReviewField[];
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

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { Accept: "application/json" } });
  if (!res.ok) {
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
  return (await res.json()) as T;
}

const ref = (caseRef: string) => encodeURIComponent(caseRef);

export const listCases = () => get<CaseOut[]>("/cases");
export const getCase = (caseRef: string) => get<CaseOut>(`/cases/${ref(caseRef)}`);
export const getFindings = (caseRef: string) =>
  get<FindingOut[]>(`/cases/${ref(caseRef)}/findings`);
export const getProposal = (caseRef: string) =>
  get<ProposalOut>(`/cases/${ref(caseRef)}/proposal`);
export const getReview = (caseRef: string) => get<ReviewOut>(`/cases/${ref(caseRef)}/review`);
