export function notifyProjectChanged(projectId: string) {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("sp:project-updated", { detail: projectId }));
}
