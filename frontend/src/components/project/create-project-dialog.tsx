"use client";

import { useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Loader2, Plus, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { ErrorState } from "@/components/product/primitives";
import { PROJECT_STAGE_NAMES } from "@/lib/project-list";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import {
  STAGE_LABELS,
  type ProjectStage,
  type ProjectTemplate,
} from "@/lib/types";

const STAGE_OPTIONS = Object.keys(STAGE_LABELS) as ProjectStage[];

type CreateMode = "blank" | "template";

interface CreateProjectDialogProps {
  onCreated: () => void;
  initialTemplate?: ProjectTemplate;
}

export function CreateProjectDialog({ onCreated, initialTemplate }: CreateProjectDialogProps) {
  const router = useRouter();
  const pending = useRef(false);
  const [submitError, setSubmitError] = useState("");
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState<CreateMode>("blank");
  const [templateId, setTemplateId] = useState<string>("");

  const [name, setName] = useState("");
  const [customer, setCustomer] = useState("");
  const [industry, setIndustry] = useState("");
  const [background, setBackground] = useState("");
  const [goals, setGoals] = useState("");
  const [stage, setStage] = useState<ProjectStage>("discovery");

  const { data: loadedTemplates, error: templateError, loading: templateLoading, reload: reloadTemplates } = useAsyncData(
    () => api.listTemplates(),
    [open, mode],
    { enabled: open && mode === "template", errorMessage: "模板加载失败" },
  );

  const templates = useMemo(() => initialTemplate && loadedTemplates && !loadedTemplates.some(t => t.id === initialTemplate.id)
    ? [initialTemplate, ...loadedTemplates] : loadedTemplates, [initialTemplate, loadedTemplates]);

  // first template pre-selected once the list arrives (adjust during render)
  if (templates && templates.length > 0 && !templateId) {
    setTemplateId(templates[0].id);
  }

  function reset() {
    setName("");
    setCustomer("");
    setIndustry("");
    setBackground("");
    setGoals("");
    setStage("discovery");
    setMode(initialTemplate ? "template" : "blank");
    setTemplateId(initialTemplate?.id ?? "");
    setIndustry(initialTemplate?.industry ?? "");
    setSubmitError("");
  }

  const selectedTemplate =
    templates?.find((t) => t.id === templateId) ?? null;

  // ---- Sprint 19-B: industry-aware template recommendations ----
  const normalized = (s: string) => s.replace(/\s+/g, "").toLowerCase();

  // Chinese industry words are 2-4 char compounds ("制造业" vs "智能制造"):
  // any shared 2-char bigram counts as related
  const sharesBigram = (a: string, b: string): boolean => {
    if (a.length < 2 || b.length < 2) return a.includes(b) || b.includes(a);
    for (let i = 0; i + 2 <= a.length; i += 1) {
      if (b.includes(a.slice(i, i + 2))) return true;
    }
    return false;
  };

  const recommended = useMemo(() => {
    if (!templates || templates.length === 0) return [];
    const ind = normalized(industry.trim());
    const scored = templates.map((t) => {
      if (!ind) {
        // no industry chosen -> newest first (最近沉淀)
        return { tpl: t, score: 0, reason: "最近沉淀" as string };
      }
      const tind = normalized(t.industry ?? "");
      if (!tind) return { tpl: t, score: -2, reason: "" as string };
      if (tind === ind) return { tpl: t, score: 3, reason: "同行业" as string };
      if (tind.includes(ind) || ind.includes(tind) || sharesBigram(tind, ind))
        return { tpl: t, score: 2, reason: "行业相关" as string };
      return { tpl: t, score: 1, reason: "" as string };
    });
    return scored
      .sort((a, b) => {
        if (b.score !== a.score) return b.score - a.score;
        return (
          new Date(b.tpl.updated_at).getTime() - new Date(a.tpl.updated_at).getTime()
        );
      })
      .slice(0, 3);
  }, [templates, industry]);

  const topReason = (reason: string) =>
    reason || (industry.trim() ? "其他行业" : "最近沉淀");

  function handleModeChange(next: CreateMode) {
    setMode(next);
    if (next === "blank") {
      if (!industry && selectedTemplate?.industry) setIndustry("");
    } else if (selectedTemplate?.industry) {
      setIndustry(selectedTemplate.industry);
    }
  }

  function handleTemplateChange(id: string | null) {
    if (!id) return;
    setTemplateId(id);
    const tpl = templates?.find((t) => t.id === id);
    if (tpl?.industry && !industry) setIndustry(tpl.industry);
  }

  async function handleSubmit() {
    if (pending.current) return;
    if (mode === "template" && (templateLoading || templateError || !selectedTemplate)) return;
    if (!name.trim()) {
      toast.error("请填写项目名称");
      return;
    }
    pending.current = true;
    setSubmitError("");
    setSaving(true);
    try {
      const base = {
        name: name.trim(),
        customer: customer.trim() || null,
        industry: industry.trim() || null,
        background: background.trim() || null,
        goals: goals.trim() || null,
      };
      let createdId: string | null = null;
      if (mode === "template") {
        if (!templateId) {
          toast.error("请选择模板");
          return;
        }
        const created = await api.instantiateTemplate(templateId, base);
        createdId = created?.id ?? null;
        toast.success("项目已从模板创建，正在进入工作区…");
      } else {
        const created = await api.createProject({ ...base, stage });
        createdId = created?.id ?? null;
        toast.success("项目已创建，正在进入工作区…");
      }
      setOpen(false);
      reset();
      onCreated();
      if (createdId) {
        router.push(`/projects/${createdId}`);
      }
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "创建失败，请重试");
    } finally {
      pending.current = false;
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        if (pending.current) return;
        setOpen(v);
        if (v) reset();
      }}
    >
      <DialogTrigger render={<Button size="sm" variant={initialTemplate ? "outline" : "default"} className="min-h-11 md:min-h-9" />}>
        <Plus className="mr-1.5 h-4 w-4" />
        {initialTemplate ? "从此模板创建" : "新建项目"}
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{initialTemplate ? "从模板创建项目" : "创建项目"}</DialogTitle>
          <DialogDescription>
            填写项目信息，或选择模板复用已有需求和方案。
          </DialogDescription>
        </DialogHeader>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSubmit();
          }}
          className="grid gap-4 py-2"
        >
          {submitError && <p role="alert" className="text-sm text-destructive">{submitError}</p>}
          <fieldset disabled={saving} className="grid min-w-0 gap-4">
          <div className="flex items-center gap-1 rounded-lg border p-1">
            <button
              type="button"
              onClick={() => handleModeChange("blank")}
              className={
                "flex-1 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors " +
                (mode === "blank"
                  ? "bg-primary/10 text-foreground"
                  : "text-muted-foreground hover:text-foreground")
              }
            >
              空白项目
            </button>
            <button
              type="button"
              onClick={() => handleModeChange("template")}
              className={
                "flex-1 rounded-md px-3 py-1.5 text-[13px] font-medium transition-colors " +
                (mode === "template"
                  ? "bg-primary/10 text-foreground"
                  : "text-muted-foreground hover:text-foreground")
              }
            >
              从模板创建
            </button>
          </div>

          {mode === "template" && (
            <>
              {templates !== null && templates.length > 0 && (
                <div className="grid gap-1.5">
                  <Label className="flex items-center gap-1.5">
                    <Sparkles className="h-3.5 w-3.5 text-amber-500" />
                    推荐模板
                  </Label>
                  {recommended.map(({ tpl, reason }) => {
                    const active = tpl.id === templateId;
                    return (
                      <button
                        key={tpl.id}
                        type="button"
                        onClick={() => handleTemplateChange(tpl.id)}
                        className={
                          "flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left transition-colors " +
                          (active
                            ? "border-primary/50 bg-primary/5 ring-1 ring-primary/30"
                            : "hover:bg-muted/60")
                        }
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="truncate text-[12.5px] font-medium">
                              {tpl.name}
                            </span>
                            <Badge variant="outline" className="shrink-0 px-1.5 py-0 text-[10px] text-muted-foreground">
                              v{tpl.version}
                            </Badge>
                            {tpl.industry && (
                              <Badge variant="secondary" className="shrink-0 px-1.5 py-0 text-[10px]">
                                {tpl.industry}
                              </Badge>
                            )}
                          </div>
                          <p className="mt-0.5 text-[11px] text-muted-foreground">
                            {tpl.snapshot.requirements.length} 需求 ·{" "}
                            {tpl.snapshot.components.length} 组件
                          </p>
                        </div>
                        <Badge
                          variant="outline"
                          className={
                            "shrink-0 px-2 py-0.5 text-[10px] " +
                            (reason
                              ? "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400"
                              : "text-muted-foreground")
                          }
                        >
                          {topReason(reason)}
                        </Badge>
                      </button>
                    );
                  })}
                </div>
              )}
              <div className="grid gap-2">
                <Label htmlFor="p-template">全部模板</Label>
                {templateError ? <ErrorState error={templateError} onRetry={reloadTemplates} compact /> : templateLoading || templates === null ? (
                  <div className="flex items-center gap-2 rounded-md border px-3 py-2 text-[13px] text-muted-foreground">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    正在加载模板…
                  </div>
                ) : templates.length === 0 ? (
                  <div className="rounded-md border px-3 py-2 text-[13px] text-muted-foreground">
                    暂无模板——先在任意项目概览页「沉淀为模板」
                  </div>
                ) : (
                  <Select value={templateId} onValueChange={handleTemplateChange}>
                    <SelectTrigger className="w-full" id="p-template">
                      <SelectValue>{selectedTemplate ? `${selectedTemplate.name} · v${selectedTemplate.version}` : "选择模板"}</SelectValue>
                    </SelectTrigger>
                    <SelectContent>
                      {templates.map((t) => (
                        <SelectItem key={t.id} value={t.id}>
                          {t.name} · v{t.version}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </div>
              {selectedTemplate && (
                <div className="rounded-md border bg-muted/40 px-3 py-2 text-[12px] text-muted-foreground">
                  <div className="flex flex-wrap items-center gap-2">
                    <span>
                      需求 <b className="text-foreground">{selectedTemplate.snapshot.requirements.length}</b>
                    </span>
                    <span>
                      组件 <b className="text-foreground">{selectedTemplate.snapshot.components.length}</b>
                    </span>
                    {selectedTemplate.industry && (
                      <Badge variant="outline">{selectedTemplate.industry}</Badge>
                    )}
                  </div>
                  <p className="mt-1 line-clamp-2">
                    {selectedTemplate.description || "—"}
                  </p>
                </div>
              )}
            </>
          )}

          <div className="grid gap-2">
            <Label htmlFor="p-name">名称 *</Label>
            <Input
              id="p-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如：企业知识助手建设"
              required maxLength={200}
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="p-customer">客户</Label>
              <Input
                id="p-customer" maxLength={200}
                value={customer}
                onChange={(e) => setCustomer(e.target.value)}
                placeholder="如：某某科技有限公司"
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="p-industry">行业</Label>
              <Input
                id="p-industry" maxLength={100}
                value={industry}
                onChange={(e) => setIndustry(e.target.value)}
                placeholder="如：制造业 / 金融科技"
              />
            </div>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="p-background">背景</Label>
            <Textarea
              id="p-background"
              value={background}
              onChange={(e) => setBackground(e.target.value)}
              placeholder="客户背景、已知约束…"
              rows={2}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="p-goals">目标</Label>
            <Textarea
              id="p-goals"
              value={goals}
              onChange={(e) => setGoals(e.target.value)}
              placeholder="客户希望达成的目标…"
              rows={2}
            />
          </div>
          {mode === "blank" && (
            <div className="grid gap-2">
              <Label htmlFor="p-stage">阶段</Label>
              <Select value={stage} onValueChange={(v) => setStage(v as ProjectStage)}>
                <SelectTrigger className="w-full" id="p-stage">
                  <SelectValue>{PROJECT_STAGE_NAMES[stage]}</SelectValue>
                </SelectTrigger>
                <SelectContent>
                  {STAGE_OPTIONS.map((s) => (
                    <SelectItem key={s} value={s}>
                      {PROJECT_STAGE_NAMES[s]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setOpen(false)}
              disabled={saving}
            >
              取消
            </Button>
            <Button type="submit" className="min-h-11 md:min-h-9" disabled={saving || !name.trim() || (mode === "template" && (templateLoading || !!templateError || !selectedTemplate))}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              {saving ? "正在创建…" : "创建项目"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
