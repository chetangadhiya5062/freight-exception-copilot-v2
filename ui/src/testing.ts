import { vi } from "vitest";

/** Replaces fetch with a table of path -> [status, body]. No network is ever used. */
export function mockApi(routes: Record<string, [number, unknown]>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const path = String(input);
    const hit = routes[path];
    if (!hit) throw new Error(`unmocked fetch: ${path}`);
    const [status, body] = hit;
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}
