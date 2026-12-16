// ---- architecture toolbar (split out of architecture-panel.tsx) ----
"use client";

import { Maximize2, Minimize2 } from "lucide-react";
import { Button } from "@/components/ui/button";

export function ArchitectureSvgToolbar({
  allCollapsed,
  onToggle,
}: {
  allCollapsed: boolean;
  onToggle: () => void;
}) {
  return (
    <Button variant="outline" size="sm" onClick={onToggle}>
      {allCollapsed ? (
        <Maximize2 className="mr-1.5 h-3.5 w-3.5" />
      ) : (
        <Minimize2 className="mr-1.5 h-3.5 w-3.5" />
      )}
      {allCollapsed ? "全部展开" : "全部折叠"}
    </Button>
  );
}
