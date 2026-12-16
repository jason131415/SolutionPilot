"use client";

/**
 * Sprint 35A: project-scoped write access for the workspace UI.
 *
 * The backend stamps `my_role` on every ProjectRead (superuser/org_admin/
 * owner/editor/viewer). Per §5.15 the frontend must render write controls as
 * disabled instead of letting a viewer click and eat a 403.
 *
 * `canEdit` mirrors the backend's EDITOR_ROLES (everyone except a pure
 * viewer). `canManage` mirrors MANAGER_ROLES (owner/org_admin/superuser) for
 * member management / delete — those routes are not exposed in the workspace
 * UI yet, but the flag is provided for completeness.
 */
import { createContext, useContext } from "react";

export type ProjectRole =
  | "superuser"
  | "org_admin"
  | "owner"
  | "editor"
  | "viewer";

interface ProjectAccess {
  role: ProjectRole | null;
  canEdit: boolean;
  canManage: boolean;
}

const FALLBACK: ProjectAccess = { role: null, canEdit: true, canManage: true };

const ProjectAccessContext = createContext<ProjectAccess>(FALLBACK);

const EDITOR_ROLES = new Set(["editor", "owner", "org_admin", "superuser"]);
const MANAGER_ROLES = new Set(["owner", "org_admin", "superuser"]);

export function projectAccessFromRole(role: string | null | undefined): ProjectAccess {
  const r = (role as ProjectRole | null | undefined) ?? null;
  return {
    role: r,
    canEdit: r === null ? true : EDITOR_ROLES.has(r),
    canManage: r === null ? true : MANAGER_ROLES.has(r),
  };
}

export function ProjectAccessProvider({
  role,
  children,
}: {
  role: string | null | undefined;
  children: React.ReactNode;
}) {
  const value = projectAccessFromRole(role);
  return (
    <ProjectAccessContext.Provider value={value}>
      {children}
    </ProjectAccessContext.Provider>
  );
}

export function useProjectAccess(): ProjectAccess {
  return useContext(ProjectAccessContext);
}
