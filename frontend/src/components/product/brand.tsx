import { Layers3 } from "lucide-react";

export function Brand() {
  return (
    <span className="inline-flex items-center gap-2.5 text-lg font-semibold tracking-tight">
      <span className="flex size-8 items-center justify-center rounded-lg bg-foreground text-background">
        <Layers3 className="size-5" aria-hidden="true" />
      </span>
      SolutionPilot
    </span>
  );
}
