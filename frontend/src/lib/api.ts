// Thin client for the FastAPI backend (TDD 5). Auth is an HTTP-only cookie,
// so every request sends credentials and no token is handled here.

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    throw new ApiError(response.status, `${response.status} ${response.statusText}`);
  }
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
  listProjects: () => request<Project[]>("/projects"),
  createProject: (name: string) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify({ name }) }),
};
