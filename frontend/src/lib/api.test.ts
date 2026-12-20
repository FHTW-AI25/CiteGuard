import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { ApiError, api } from "./api";

const REFRESH = "/api/v1/auth/refresh";
const PROJECTS = "/api/v1/projects";

let calls: string[];
let accessValid: boolean;
let refreshStatus: number;

function respond(status: number, body: unknown = {}) {
  return new Response(JSON.stringify(body), { status });
}

beforeEach(() => {
  calls = [];
  accessValid = false;
  refreshStatus = 200;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      calls.push(`${init?.method ?? "GET"} ${path}`);
      if (path === REFRESH) {
        // Lets every parallel request reach its 401 before the refresh ends.
        await new Promise((resolve) => setTimeout(resolve, 10));
        if (refreshStatus === 200) accessValid = true;
        return respond(refreshStatus);
      }
      return accessValid ? respond(200, []) : respond(401);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("an expired access token is refreshed and the request repeated", async () => {
  await expect(api.listProjects()).resolves.toEqual([]);
  expect(calls).toEqual([`GET ${PROJECTS}`, `POST ${REFRESH}`, `GET ${PROJECTS}`]);
});

test("a repeated POST keeps its method and body", async () => {
  await api.createProject("My thesis");
  const posts = vi.mocked(fetch).mock.calls.filter(([path]) => path === PROJECTS);
  expect(posts).toHaveLength(2);
  expect(posts[1]).toEqual(posts[0]);
});

test("parallel requests share one refresh", async () => {
  await Promise.all([api.listProjects(), api.listProjects(), api.listProjects()]);
  expect(calls.filter((call) => call.endsWith(REFRESH))).toHaveLength(1);
});

test("a later expiry is refreshed again", async () => {
  await api.listProjects();
  accessValid = false;
  await api.listProjects();
  expect(calls.filter((call) => call.endsWith(REFRESH))).toHaveLength(2);
});

test("an invalid refresh token gives a 401 without a loop", async () => {
  refreshStatus = 401;
  await expect(api.listProjects()).rejects.toMatchObject({ status: 401 });
  expect(calls).toEqual([`GET ${PROJECTS}`, `POST ${REFRESH}`, `GET ${PROJECTS}`]);
});

test("a refresh lost to another tab still succeeds with that tab's cookies", async () => {
  refreshStatus = 401;
  const result = api.listProjects();
  setTimeout(() => {
    accessValid = true;
  }, 5);
  await expect(result).resolves.toEqual([]);
});

test("an outage during the refresh is not reported as a lost session", async () => {
  refreshStatus = 503;
  const error = await api.listProjects().catch((e: unknown) => e);
  expect(error).toBeInstanceOf(ApiError);
  expect((error as ApiError).status).toBe(503);
  expect(calls).toHaveLength(2);
});

test("a wrong password is not followed by a refresh", async () => {
  await expect(api.login("a@example.com", "wrong")).rejects.toMatchObject({ status: 401 });
  expect(calls).toEqual(["POST /api/v1/auth/dev/login"]);
});

test("the refresh runs inside a lock shared between tabs", async () => {
  const request = vi.fn(async (_name: string, callback: () => Promise<void>) => callback());
  vi.stubGlobal("navigator", { locks: { request } });
  await api.listProjects();
  expect(request).toHaveBeenCalledOnce();
  expect(calls).toContain(`POST ${REFRESH}`);
});
