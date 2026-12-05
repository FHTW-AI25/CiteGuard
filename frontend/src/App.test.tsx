import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { App } from "./App";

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
