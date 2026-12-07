/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, clearTokens, getAccessToken, getRefreshToken, saveTokens } from "./api";

const jsonResponse = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status,
  headers: { "Content-Type": "application/json" },
});

describe("Pustakosh API client", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    localStorage.clear();
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("sends the access token as a bearer credential", async () => {
    saveTokens("access-1", "refresh-1");
    fetchMock.mockResolvedValueOnce(jsonResponse({ ok: true }));

    await expect(api<{ ok: boolean }>("/auth/me")).resolves.toEqual({ ok: true });
    const [, request] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(new Headers(request.headers).get("Authorization")).toBe("Bearer access-1");
  });

  it("rotates an expired access token and retries the protected request once", async () => {
    saveTokens("expired-access", "refresh-1");
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ detail: "expired" }, 401))
      .mockResolvedValueOnce(jsonResponse({ access_token: "access-2", refresh_token: "refresh-2", token_type: "bearer", expires_in: 900 }))
      .mockResolvedValueOnce(jsonResponse({ items: [] }));

    await expect(api<{ items: unknown[] }>("/collections")).resolves.toEqual({ items: [] });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(getAccessToken()).toBe("access-2");
    expect(getRefreshToken()).toBe("refresh-2");
    const [, retryRequest] = fetchMock.mock.calls[2] as [string, RequestInit];
    expect(new Headers(retryRequest.headers).get("Authorization")).toBe("Bearer access-2");
  });

  it("clears credentials when refresh is rejected", async () => {
    saveTokens("expired-access", "revoked-refresh");
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ detail: "expired" }, 401))
      .mockResolvedValueOnce(jsonResponse({ detail: "refresh rejected" }, 401));

    await expect(api("/collections")).rejects.toBeInstanceOf(ApiError);
    expect(getAccessToken()).toBe("");
    expect(getRefreshToken()).toBe("");
  });

  it("parses server validation and authorization errors", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "Not allowed" }, 403));
    await expect(api("/catalog/works")).rejects.toMatchObject({ status: 403, message: "Not allowed" });
    clearTokens();
  });
});
