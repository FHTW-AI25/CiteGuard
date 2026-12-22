import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Navigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ApiError, MAX_PROJECT_TITLE_LENGTH, api } from "@/lib/api";

export function ProjectsPage() {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects, retry: false });
  const create = useMutation({
    mutationFn: () => api.createProject(title.trim()),
    onSuccess: () => {
      setTitle("");
      return queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
  });

  if (projects.error instanceof ApiError && projects.error.status === 401) {
    return <Navigate to="/login" replace />;
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (title.trim()) create.mutate();
  }

  return (
    <main className="mx-auto mt-16 max-w-2xl px-4">
      <h1 className="font-serif text-3xl">Projects</h1>
      <form onSubmit={submit} className="mt-6 flex gap-2">
        <Input
          aria-label="Project title"
          placeholder="New project title"
          maxLength={MAX_PROJECT_TITLE_LENGTH}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <Button type="submit" disabled={create.isPending || !title.trim()}>
          Create
        </Button>
      </form>
      {create.isError && (
        <p role="alert" className="mt-2 text-sm text-contradicted">
          Could not create the project.
        </p>
      )}
      {projects.isPending && <p className="mt-6 text-muted">Loading…</p>}
      {projects.isError && <p className="mt-6 text-contradicted">Could not load projects.</p>}
      {projects.data?.length === 0 && <p className="mt-6 text-muted">No projects yet.</p>}
      <ul className="mt-6 space-y-2">
        {projects.data?.map((project) => (
          <li key={project.id}>
            <Card className="px-4 py-3">{project.title}</Card>
          </li>
        ))}
      </ul>
    </main>
  );
}
