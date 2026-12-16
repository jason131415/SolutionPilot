"use client";

import { useMemo, useState } from "react";
import {
  Bot,
  Cpu,
  GitBranch,
  Loader2,
  Pencil,
  Shield,
  Sparkles,
  Target,
  Wand2,
  Workflow,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { AsyncError } from "@/components/async-error";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import { AI_CAPABILITY_LABELS, type AIDesign, type AICapability } from "@/lib/types";
import { useProjectAccess } from "@/lib/project-access";

interface AIDesignPanelProps {
  projectId: string;
}

export function AIDesignPanel({ projectId }: AIDesignPanelProps) {
  const { canEdit } = useProjectAccess();
  const {
    data: design,
    error,
    loading,
    reload,
    setData: setDesign,
  } = useAsyncData(() => api.getAIDesign(projectId), [projectId], {
    errorMessage: "AI 设计加载失败",
  });
  const [generating, setGenerating] = useState(false);
  const [editing, setEditing] = useState(false);

  async function handleGenerate() {
    setGenerating(true);
    try {
      setDesign(await api.generateAIDesign(projectId));
      toast.success("AI Design 已生成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "生成失败");
    } finally {
      setGenerating(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border px-6 py-12 text-[13px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        正在加载 AI 设计…
      </div>
    );
  }

  if (error) {
    return <AsyncError error={error} onRetry={reload} />;
  }

  if (!design) {
    return (
      <div className="flex flex-col items-center justify-center rounded-xl border border-dashed px-6 py-16 text-center">
        <Cpu className="mb-2 h-9 w-9 text-muted-foreground/50" />
        <p className="text-sm font-medium">暂无 AI 设计</p>
        <p className="mt-1 max-w-md text-[13px] text-muted-foreground">
          AI Design 独立维护、不与一般应用架构混为一体——回答是否 LLM/RAG/Agent/Workflow/Fine-tuning、
          Tool/MCP、多模型/本地模型，以及 Model/RAG/Agent/Tool/Evaluation/Safety Strategy。
        </p>
        <Button className="mt-4" onClick={handleGenerate} disabled={!canEdit || generating}>
          {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
          生成 AI Design
        </Button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-muted-foreground">
          AI Architecture Design — 独立于 Solution Blueprint 维护。
        </p>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setEditing((v) => !v)} disabled={!canEdit}>
            <Pencil className="mr-1.5 h-3.5 w-3.5" />
            {editing ? "完成编辑" : "编辑设计"}
          </Button>
          <Button variant="outline" size="sm" onClick={handleGenerate} disabled={!canEdit || generating}>
            {generating ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1.5 h-4 w-4" />}
            重新生成
          </Button>
        </div>
      </div>

      <Card className="rounded-xl">
        <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
          <Bot className="h-3.5 w-3.5 text-muted-foreground" />
          <CardTitle className="text-[13px] font-semibold">能力决策</CardTitle>
          <span className="text-[12px] text-muted-foreground">（是否需要）</span>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-1.5 px-4 pb-3.5">
          {(Object.keys(AI_CAPABILITY_LABELS) as AICapability[]).map((cap) => {
            const enabled = design.capabilities.includes(cap);
            return (
              <Badge
                key={cap}
                variant={enabled ? "default" : "outline"}
                className={enabled ? "bg-primary text-primary-foreground" : "text-muted-foreground opacity-60"}
              >
                {enabled ? "✓ " : "— "}
                {AI_CAPABILITY_LABELS[cap]}
              </Badge>
            );
          })}
        </CardContent>
      </Card>

      {editing ? (
        <AIDesignEditor projectId={projectId} design={design} onSaved={reload} onClose={() => setEditing(false)} />
      ) : (
        <div className="grid gap-3">
          <StrategySection icon={Cpu} title="模型策略" text={design.model_strategy} />
          <StrategySection icon={Sparkles} title="RAG 策略" text={design.rag_strategy} />
          <StrategySection icon={Workflow} title="Agent 策略" text={design.agent_strategy} />
          <StrategySection icon={GitBranch} title="工具策略" text={design.tool_strategy} />
          <StrategySection icon={Target} title="评测策略" text={design.evaluation_strategy} />
          <StrategySection icon={Shield} title="安全策略" text={design.safety_strategy} />
          {design.rationale.length > 0 && (
            <Card className="rounded-xl">
              <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
                <Sparkles className="h-3.5 w-3.5 text-muted-foreground" />
                <CardTitle className="text-[13px] font-semibold">决策依据</CardTitle>
                <span className="text-[12px] text-muted-foreground">（基于哪个需求/约束）</span>
              </CardHeader>
              <CardContent className="px-4 pb-3.5">
                <ul className="list-disc space-y-1 pl-4 text-[13px] leading-relaxed text-muted-foreground">
                  {design.rationale.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

function StrategySection({
  icon: Icon,
  title,
  text,
}: {
  icon: typeof Cpu;
  title: string;
  text?: string | null;
}) {
  return (
    <Card className="rounded-xl">
      <CardHeader className="flex-row items-center gap-2 space-y-0 px-4 py-2.5">
        <Icon className="h-3.5 w-3.5 text-muted-foreground" />
        <CardTitle className="text-[13px] font-semibold">{title}</CardTitle>
      </CardHeader>
      <CardContent className="px-4 pb-3.5 text-[13px] leading-relaxed text-muted-foreground">
        {text ? <p>{text}</p> : <p className="text-muted-foreground/60">—</p>}
      </CardContent>
    </Card>
  );
}

function AIDesignEditor({
  projectId,
  design,
  onSaved,
  onClose,
}: {
  projectId: string;
  design: AIDesign;
  onSaved: () => void;
  onClose: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [capabilities, setCapabilities] = useState<AICapability[]>(design.capabilities);
  const [form, setForm] = useState({
    model_strategy: design.model_strategy ?? "",
    rag_strategy: design.rag_strategy ?? "",
    agent_strategy: design.agent_strategy ?? "",
    tool_strategy: design.tool_strategy ?? "",
    evaluation_strategy: design.evaluation_strategy ?? "",
    safety_strategy: design.safety_strategy ?? "",
  });
  const dirty = useMemo(() => {
    const original: Record<keyof typeof form, string> = {
      model_strategy: design.model_strategy ?? "",
      rag_strategy: design.rag_strategy ?? "",
      agent_strategy: design.agent_strategy ?? "",
      tool_strategy: design.tool_strategy ?? "",
      evaluation_strategy: design.evaluation_strategy ?? "",
      safety_strategy: design.safety_strategy ?? "",
    };
    const formChanged = (Object.keys(original) as Array<keyof typeof form>).some(
      (k) => form[k] !== original[k],
    );
    const capsChanged =
      capabilities.length !== design.capabilities.length ||
      capabilities.some((c) => !design.capabilities.includes(c));
    return formChanged || capsChanged;
  }, [form, capabilities, design]);
  useUnsavedChanges(dirty, undefined, undefined, onClose);

  function toggleCap(cap: AICapability) {
    setCapabilities((prev) =>
      prev.includes(cap) ? prev.filter((c) => c !== cap) : [...prev, cap],
    );
  }

  async function handleSave() {
    setSaving(true);
    try {
      await api.updateAIDesign(projectId, {
        capabilities,
        model_strategy: form.model_strategy.trim() || null,
        rag_strategy: form.rag_strategy.trim() || null,
        agent_strategy: form.agent_strategy.trim() || null,
        tool_strategy: form.tool_strategy.trim() || null,
        evaluation_strategy: form.evaluation_strategy.trim() || null,
        safety_strategy: form.safety_strategy.trim() || null,
      });
      toast.success("AI Design 已更新");
      onSaved();
      onClose();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  const fields: Array<{ key: keyof typeof form; label: string }> = [
    { key: "model_strategy", label: "Model Strategy" },
    { key: "rag_strategy", label: "RAG Strategy" },
    { key: "agent_strategy", label: "Agent Strategy" },
    { key: "tool_strategy", label: "Tool Strategy" },
    { key: "evaluation_strategy", label: "Evaluation Strategy" },
    { key: "safety_strategy", label: "Safety Strategy" },
  ];

  return (
    <div className="space-y-3 rounded-xl border p-4">
      <div className="grid gap-1.5">
        <label className="text-[12px] font-medium text-muted-foreground">能力项</label>
        <div className="flex flex-wrap gap-1.5">
          {(Object.keys(AI_CAPABILITY_LABELS) as AICapability[]).map((cap) => {
            const on = capabilities.includes(cap);
            return (
              <button
                key={cap}
                type="button"
                onClick={() => toggleCap(cap)}
                className={`rounded-full border px-2.5 py-1 text-[12px] transition-colors ${
                  on
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border bg-card text-muted-foreground hover:bg-muted"
                }`}
              >
                {on ? "✓ " : "— "}
                {AI_CAPABILITY_LABELS[cap]}
              </button>
            );
          })}
        </div>
      </div>
      {fields.map((f) => (
        <div key={f.key} className="grid gap-1.5">
          <label className="text-[12px] font-medium text-muted-foreground">{f.label}</label>
          <textarea
            className="min-h-[64px] w-full rounded-lg border bg-card px-3 py-2 text-[13px] outline-none focus:ring-1 focus:ring-ring"
            value={form[f.key]}
            onChange={(e) => setForm((v) => ({ ...v, [f.key]: e.target.value }))}
          />
        </div>
      ))}
      <div className="flex justify-end gap-2">
        <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>
          取消
        </Button>
        <Button size="sm" onClick={handleSave} disabled={saving}>
          {saving && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
          保存
        </Button>
      </div>
    </div>
  );
}
