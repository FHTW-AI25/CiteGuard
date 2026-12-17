// Auth is an HTTP-only cookie, so requests send credentials and no token is handled here.

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// A 401 from these means wrong credentials, not an expired session.
const LOGIN_PATHS = new Set(["/auth/dev/login"]);

function send(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`/api/v1${path}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

function failure(response: Response): ApiError {
  return new ApiError(response.status, `${response.status} ${response.statusText}`);
}

async function postRefresh(): Promise<void> {
  const response = await send("/auth/refresh", { method: "POST" });
  // A 401 is left to the repeated request: another tab may just have refreshed the
  // cookies. Anything else is an outage, which must not look like a lost session.
  if (!response.ok && response.status !== 401) throw failure(response);
}

let refreshing: Promise<void> | null = null;

// A refresh token works only once, so requests that fail together share one refresh,
// and the lock makes other tabs wait until the new cookies are stored.
function refreshSession(): Promise<void> {
  refreshing ??= lockedRefresh().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

async function lockedRefresh(): Promise<void> {
  // Browsers offer Web Locks only on HTTPS and localhost.
  const locks = navigator.locks as LockManager | undefined;
  await (locks ? locks.request("citeguard-refresh", postRefresh) : postRefresh());
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response = await send(path, init);
  if (response.status === 401 && !LOGIN_PATHS.has(path)) {
    await refreshSession();
    // Repeated once only. The API rejects a 401 before acting on it, so this is safe for a POST.
    response = await send(path, init);
  }
  if (!response.ok) throw failure(response);
  return (await response.json()) as T;
}

export interface Project {
  id: string;
  name: string;
}

export const api = {
  login: (email: string, password: string) =>
    request<unknown>("/auth/dev/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  // GET /projects is not in the TDD API table yet; this shape is an assumption.
  listProjects: () => request<Project[]>("/projects"),
  createProject: (name: string) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify({ name }) }),
};
