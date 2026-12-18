import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";

import { App } from "./App";
import { LoginPage } from "./pages/LoginPage";
import { ProjectsPage } from "./pages/ProjectsPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows the version and sends an unauthenticated user to the login page", async () => {
  // Vitest runs with the frontend directory as its working directory.
  const version = readFileSync(resolve(process.cwd(), "../VERSION"), "utf8").trim();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("{}", { status: 401, statusText: "Unauthorized" })),
  );

  render(<App />);

  expect(screen.getByText(`Version ${version}`)).toBeDefined();
  expect(await screen.findByRole("heading", { name: "CiteGuard" })).toBeDefined();
  expect(screen.getByRole("button", { name: "Sign in" })).toBeDefined();
});

test("the theme toggle switches the dark class on the page", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("{}", { status: 401, statusText: "Unauthorized" })),
  );
  render(<App />);

  const before = document.documentElement.classList.contains("dark");
  fireEvent.click(screen.getByRole("button", { name: /switch to (dark|light) mode/i }));

  expect(document.documentElement.classList.contains("dark")).toBe(!before);
});

test("signing in drops another user's cached projects", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["projects"], [{ id: "p1", name: "Alice draft" }]);
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith("/auth/dev/login")) return new Response("{}", { status: 200 });
      // Never resolves, so whatever the list shows can only have come from the cache.
      return new Promise<Response>(() => {});
    }),
  );

  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/login"]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );

  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "bob@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

  expect(await screen.findByText("Loading…")).toBeDefined();
  expect(screen.queryByText("Alice draft")).toBeNull();
});


test("the project list renders what the API actually returns", async () => {
  // The shape is the backend's ProjectOut (W1-10): id, title, created_at. The
  // page read `name` until this test was written, so the list rendered blank
  // against the real API while every mocked test passed.
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const sent: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "POST") {
        sent.push(JSON.parse(String(init.body)));
        return new Response("{}", { status: 201 });
      }
      return new Response(
        JSON.stringify([
          { id: "01a2", title: "Thesis draft", created_at: "2026-12-18T10:00:00Z" },
        ]),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }),
  );

  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/projects"]}>
        <Routes>
          <Route path="/projects" element={<ProjectsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );

  expect(await screen.findByText("Thesis draft")).toBeDefined();

  fireEvent.change(screen.getByLabelText("Project title"), {
    target: { value: "  A new project  " },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));

  // The API field is `title`, and it rejects an untrimmed empty string.
  await vi.waitFor(() => expect(sent).toEqual([{ title: "A new project" }]));
});
