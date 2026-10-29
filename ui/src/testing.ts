import { vi } from "vitest";

export type Reply = [number, unknown];
export type Route = Reply | ((init?: RequestInit) => Reply | Promise<Reply>);

/**
 * Replaces fetch with a table of route -> reply. A GET route is its path; any other method is
 * "METHOD path". A route may be a function (to inspect the request, wait, or throw a network
 * error). No network is ever used.
 */
export function mockApi(routes: Record<string, Route>) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    const method = init?.method ?? "GET";
    const hit = routes[method === "GET" ? path : `${method} ${path}`];
    if (!hit) throw new Error(`unmocked fetch: ${method} ${path}`);
    const [status, body] = typeof hit === "function" ? await hit(init) : hit;
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** The writes a test sent: [method, path, headers, body]. */
export function writes(fetchMock: ReturnType<typeof mockApi>) {
  return fetchMock.mock.calls
    .filter(([, init]) => init?.method && init.method !== "GET")
    .map(([url, init]) => ({
      method: init!.method!,
      path: String(url),
      headers: init!.headers as Record<string, string>,
      body: JSON.parse(String(init!.body)) as Record<string, unknown>,
    }));
}

type Listener = (e: MessageEvent<string>) => void;

/** Stands in for the browser's EventSource: tests emit events by hand. No network. */
export class StubEventSource {
  static instances: StubEventSource[] = [];
  url: string;
  closed = false;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners: Record<string, Listener[]> = {};

  constructor(url: string) {
    this.url = url;
    StubEventSource.instances.push(this);
  }
  addEventListener(type: string, fn: Listener) {
    (this.listeners[type] ??= []).push(fn);
  }
  close() {
    this.closed = true;
  }
  emit(type: string, data: unknown) {
    for (const fn of this.listeners[type] ?? [])
      fn(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
}
