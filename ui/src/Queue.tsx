import { listCases } from "./api";
import { useLoad } from "./useLoad";

export function Queue({ onOpen }: { onOpen: (caseRef: string) => void }) {
  const cases = useLoad(listCases);
  if (cases.status === "loading") return <p>Loading cases...</p>;
  if (cases.status === "error") return <p role="alert">Could not load cases: {cases.message}</p>;
  if (cases.data.length === 0) return <p>No cases yet.</p>;
  return (
    <table aria-label="Exception queue">
      <thead>
        <tr>
          <th>Case</th>
          <th>Container</th>
          <th>State</th>
          <th>Findings</th>
          <th>Created</th>
        </tr>
      </thead>
      <tbody>
        {cases.data.map((c) => (
          <tr key={c.case_ref}>
            <td>
              <button type="button" onClick={() => onOpen(c.case_ref)}>
                {c.case_ref}
              </button>
            </td>
            <td>{c.container_no ?? "-"}</td>
            <td>{c.state}</td>
            <td>{c.finding_count}</td>
            <td>{c.created_at}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
