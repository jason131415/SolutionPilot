import { Suspense } from "react";
import { ProjectsDirectory } from "@/components/project/projects-directory";
import { LoadingState } from "@/components/product/primitives";
export default function ProjectsPage() {
  return <Suspense fallback={<LoadingState label="正在加载项目目录…" />}><ProjectsDirectory /></Suspense>;
}
