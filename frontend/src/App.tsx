import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { ThemeToggle } from "./components/ThemeToggle";
import { LoginPage } from "./pages/LoginPage";
import { ProjectsPage } from "./pages/ProjectsPage";

const queryClient = new QueryClient();

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="*" element={<Navigate to="/projects" replace />} />
        </Routes>
        <div className="fixed right-3 top-3">
          <ThemeToggle />
        </div>
        <footer className="fixed bottom-2 right-3 text-xs text-muted">
          Version {__APP_VERSION__}
        </footer>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
