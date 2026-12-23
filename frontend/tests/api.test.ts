import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, setCSRF, withQuery } from "../src/lib/api";
afterEach(() => {
  vi.unstubAllGlobals();
  setCSRF("");
});
describe("API integration contract", () => {
  it("encodes arrays separately and preserves zero and false", () =>
    expect(
      withQuery("/employees", {
        q: "A & B",
        status: ["active", "archived"],
        skip: 0,
        flag: false,
        empty: "",
        none: null,
      }),
    ).toBe("/employees?q=A+%26+B&status=active&status=archived&skip=0&flag=false"));
  it("uses same-origin cookies, CSRF and JSON for writes", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: "1" })));
    vi.stubGlobal("fetch", fetch);
    setCSRF("test-token");
    await expect(api("/employees", { method: "POST", body: { name: "Jane" } })).resolves.toEqual({ id: "1" });
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/employees",
      expect.objectContaining({
        credentials: "same-origin",
        method: "POST",
        headers: {
          "X-CSRF-Token": "test-token",
          "Content-Type": "application/json",
        },
        body: '{"name":"Jane"}',
      }),
    );
  });
  it("leaves multipart content type to browser", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response("{}"));
    vi.stubGlobal("fetch", fetch);
    setCSRF("csrf");
    const form = new FormData();
    form.append("file", new Blob(["Employee ID\n"]), "employees.csv");
    await api("/imports", { method: "POST", body: form });
    expect(fetch.mock.calls[0][1].headers).toEqual({ "X-CSRF-Token": "csrf" });
    expect(fetch.mock.calls[0][1].body).toBe(form);
  });
  it("exposes stale revision and validation messages", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: {
              code: "STALE_REVISION",
              message: "Data changed",
              details: [{ field: "data_revision" }],
            },
          }),
          { status: 409 },
        ),
      ),
    );
    await expect(api("/employees", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 409,
      code: "STALE_REVISION",
      message: "Data changed",
    });
  });
  it("notifies session expiration but not invalid login", async () => {
    const window = new EventTarget();
    vi.stubGlobal("window", window);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => Promise.resolve(new Response("{}", { status: 401 }))),
    );
    const handler = vi.fn();
    window.addEventListener("acme-session-expired", handler);
    await expect(api("/auth/login", { method: "POST", body: {} })).rejects.toBeInstanceOf(ApiError);
    expect(handler).not.toHaveBeenCalled();
    await expect(api("/reference-data")).rejects.toBeInstanceOf(ApiError);
    expect(handler).toHaveBeenCalledOnce();
  });
});
