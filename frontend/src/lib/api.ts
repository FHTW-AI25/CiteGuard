// Auth is an HTTP-only cookie, so requests send credentials and no token is handled here.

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
  title: string;
  created_at: string;
}

export interface User {
  id: string;
  email: string;
  display_name: string | null;
  auth_provider: string;
}

// The API trims the title and rejects an empty one; mirrored here so the form
// can say so before a round trip.
export const MAX_PROJECT_TITLE_LENGTH = 200;

export const api = {
  login: (email: string, password: string) =>
    request<User>("/auth/dev/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  currentUser: () => request<User>("/auth/me"),
  listProjects: () => request<Project[]>("/projects"),
  createProject: (title: string) =>
    request<Project>("/projects", { method: "POST", body: JSON.stringify({ title }) }),
};
