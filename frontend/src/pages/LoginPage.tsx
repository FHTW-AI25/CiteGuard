import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { api } from "../lib/api";

export function LoginPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => api.login(email, password),
    onSuccess: () => navigate("/projects"),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate();
  }

  return (
    <main className="mx-auto mt-24 max-w-sm px-4">
      <h1 className="font-serif text-3xl">CiteGuard</h1>
      <form onSubmit={submit} className="mt-6 space-y-4 rounded-lg border border-line bg-card p-6">
        <label className="block text-sm">
          Email
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="mt-1 w-full rounded border border-line px-3 py-2"
          />
        </label>
        <label className="block text-sm">
          Password
          <input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="mt-1 w-full rounded border border-line px-3 py-2"
          />
        </label>
        {login.isError && (
          <p role="alert" className="text-sm text-contradicted">
            Login failed. Check your email and password.
          </p>
        )}
        <button
          type="submit"
          disabled={login.isPending}
          className="w-full rounded bg-accent px-3 py-2 text-white disabled:opacity-50"
        >
          Sign in
        </button>
      </form>
    </main>
  );
}
