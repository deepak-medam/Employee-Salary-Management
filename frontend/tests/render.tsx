// Renders components inside the app's providers, with the backend replaced by a fetch stub.
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import type { References } from "../src/lib/api";
import { WorkspaceProvider } from "../src/lib/context";

export type Request = { method: string; path: string; body: unknown };
type Reply = unknown | [number, unknown];

/** Stub fetch: ``reply`` maps each request to a JSON body (or [status, body]); requests are recorded. */
export function stubApi(reply: (request: Request) => Reply) {
  const requests: Request[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const request = {
        method: init.method ?? "GET",
        path: url.replace("/api/v1", ""),
        body: typeof init.body === "string" ? JSON.parse(init.body) : init.body,
      };
      requests.push(request);
      const result = reply(request);
      const [status, body] = Array.isArray(result) && typeof result[0] === "number" ? result : [200, result];
      return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
    }),
  );
  return requests;
}

const ref = (code: string, name: string, id: string | null = code.toLowerCase(), active = true) => ({
  code,
  name,
  id,
  active,
});

export const references: References = {
  data_revision: 7,
  countries: [ref("IN", "India", null), ref("US", "United States", null)],
  departments: [ref("ENG", "Engineering"), ref("OPS", "Operations"), ref("OLD", "Legacy", "old", false)],
  job_titles: [ref("DEV", "Developer")],
  job_grades: [
    { ...ref("G1", "Grade 1"), level: 1 },
    { ...ref("G2", "Grade 2"), level: 2 },
  ],
};

/** Render ``element`` at ``path`` (matched against ``route``) inside the workspace providers. */
export function renderPage(element: ReactNode, { path = "/", route = "/" } = {}) {
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={queries}>
      <MemoryRouter initialEntries={[path]}>
        <WorkspaceProvider>
          <Routes>
            <Route path={route} element={element} />
          </Routes>
        </WorkspaceProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
