import { useState } from "react";
import { CaseView } from "./CaseView";
import { Queue } from "./Queue";

// No router: one piece of state says which case is open (read-only; approvals are M16.2).
export function App() {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <main>
      <h1>Exception queue</h1>
      {open === null ? (
        <Queue onOpen={setOpen} />
      ) : (
        <CaseView key={open} caseRef={open} onBack={() => setOpen(null)} />
      )}
    </main>
  );
}
