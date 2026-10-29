import { useEffect, useState } from "react";
import { eventsUrl } from "./api";
import type { CaseStatus } from "./api";

export type Connection = "connecting" | "live" | "reconnecting" | "finished";

/**
 * Live status over the browser's own EventSource (through the Vite proxy). Read-only, so React
 * StrictMode running the effect twice only opens and closes one extra stream.
 *
 * EventSource reconnects by itself whenever the server closes the stream. That is wanted after the
 * server's lifetime ends, but not for a finished case, so the hook closes it itself when the API
 * says `finished` (or sends `end`). The UI holds no list of states: the API decides.
 */
export function useCaseEvents(caseRef: string) {
  const [status, setStatus] = useState<CaseStatus | null>(null);
  const [connection, setConnection] = useState<Connection>("connecting");

  useEffect(() => {
    const es = new EventSource(eventsUrl(caseRef));
    const finish = () => {
      es.close();
      setConnection("finished");
    };
    es.onopen = () => setConnection((c) => (c === "finished" ? c : "live"));
    es.onerror = () => setConnection((c) => (c === "finished" ? c : "reconnecting"));
    es.addEventListener("case", (ev) => {
      const next = JSON.parse((ev as MessageEvent<string>).data) as CaseStatus;
      setStatus(next);
      if (next.finished) finish();
      else setConnection("live");
    });
    es.addEventListener("end", finish);
    return () => es.close();
  }, [caseRef]);

  return { status, connection };
}
