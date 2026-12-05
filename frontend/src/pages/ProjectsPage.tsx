import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";

import { ApiError, api } from "../lib/api";

export function ProjectsPage() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects, retry: false });
  const create = useMutation({
    mutationFn: () => api.createProject(name),
    onSuccess: () => {
      setName("");
      return queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
  });

  if (projects.error instanceof ApiError && projects.error.status === 401) {
    return <Navigate to="/login" replace />;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (name.trim()) create.mutate();
  }

  return (
    <main className="mx-auto mt-16 max-w-2xl px-4">
      <h1 className="font-serif text-3xl">Projects</h1>
      <form onSubmit={submit} className="mt-6 flex gap-2">
        <input
          aria-label="Project name"
          placeholder="New project name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="flex-1 rounded border border-line bg-card px-3 py-2"
        />
        <button
          type="submit"
          disabled={create.isPending}
          className="rounded bg-accent px-4 py-2 text-white disabled:opacity-50"
        >
          Create
        </button>
      </form>
      {create.isError && (
        <p role="alert" className="mt-2 text-sm text-contradicted">
          Could not create the project.
        </p>
      )}
      {projects.isPending && <p className="mt-6 text-muted">Loading…</p>}
      {projects.isError && <p className="mt-6 text-contradicted">Could not load projects.</p>}
      {projects.data && projects.data.length === 0 && (
        <p className="mt-6 text-muted">No projects yet.</p>
      )}
      <ul className="mt-6 space-y-2">
        {projects.data?.map((project) => (
          <li key={project.id} className="rounded border border-line bg-card px-4 py-3">
            {project.name}
          </li>
        ))}
      </ul>
    </main>
  );
}
