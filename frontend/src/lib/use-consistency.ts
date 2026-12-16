"use client";

import { api } from "@/lib/api";
import type { ConsistencyStatus } from "@/lib/types";
import { useAsyncData } from "@/lib/use-async-data";
import { useProjectRuntime } from "@/components/workspace/project-runtime";

/**
 * RC4-A: project freshness snapshot. Reloads on `sp:project-updated`
 * (every upstream edit fires it) and whenever the job observer bumps its
 * revision (so the banner clears as soon as a recompute job finishes).
 */
export function useConsistency(projectId: string) {
  const { jobs } = useProjectRuntime();
  return useAsyncData<ConsistencyStatus>(
    () => api.getConsistency(projectId),
    [projectId, jobs.revision],
  );
}
