"use client";

import { useRef, useState } from "react";
import { Loader2, Pencil } from "lucide-react";
import { toast } from "sonner";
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
import { PROJECT_STAGE_NAMES } from "@/lib/project-list";
import { api } from "@/lib/api";
import { STAGE_LABELS, type Project, type ProjectStage } from "@/lib/types";

const STAGE_OPTIONS = Object.keys(STAGE_LABELS) as ProjectStage[];

interface UpdateProjectDialogProps {
  project: Project;
  onUpdated: () => void;
  disabled?: boolean;
  defaultOpen?: boolean;
  onClosed?: () => void;
}

export function UpdateProjectDialog({
  project,
  onUpdated,
  disabled,
  defaultOpen = false,
  onClosed,
}: UpdateProjectDialogProps) {
  const [open, setOpen] = useState(defaultOpen);
  const pending = useRef(false);
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);

  const [name, setName] = useState(project.name);
  const [customer, setCustomer] = useState(project.customer ?? "");
  const [industry, setIndustry] = useState(project.industry ?? "");
  const [background, setBackground] = useState(project.background ?? "");
  const [goals, setGoals] = useState(project.goals ?? "");
  const [stage, setStage] = useState<ProjectStage>(project.stage);
  const [brandColor, setBrandColor] = useState(project.brand_color ?? "");

  function close() { setOpen(false); onClosed?.(); }
  function changeOpen(next: boolean) {
    if (pending.current) return;
    if (!next) { close(); return; }
    setName(project.name); setCustomer(project.customer ?? ""); setIndustry(project.industry ?? "");
    setBackground(project.background ?? ""); setGoals(project.goals ?? ""); setStage(project.stage); setBrandColor(project.brand_color ?? ""); setSubmitError(""); setOpen(true);
  }
  async function handleSubmit() {
    if (pending.current || disabled) return;
    if (!name.trim()) {
      toast.error("请填写项目名称");
      return;
    }
    pending.current = true;
    setSubmitError("");
    setSaving(true);
    try {
      await api.updateProject(project.id, {
        name: name.trim(),
        customer: customer.trim() || null,
        industry: industry.trim() || null,
        background: background.trim() || null,
        goals: goals.trim() || null,
        stage,
        brand_color: brandColor.trim() || null,
      });
      toast.success("项目已更新");
      close();
      onUpdated();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "更新失败，请重试");
    } finally {
      pending.current = false;
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={changeOpen}>
      {!defaultOpen && <DialogTrigger render={<Button variant="outline" size="sm" disabled={disabled} />}>
        <Pencil className="mr-1.5 h-3.5 w-3.5" />
        编辑
      </DialogTrigger>}
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>编辑项目</DialogTitle>
          <DialogDescription>
            更新项目信息与当前阶段。
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={(e) => { e.preventDefault(); handleSubmit(); }} className="grid gap-4 py-2">
          {submitError && <p role="alert" className="text-sm text-destructive">{submitError}</p>}
          <fieldset disabled={saving || disabled} className="grid min-w-0 gap-4">
          <div className="grid gap-2">
            <Label htmlFor="u-name">名称 *</Label>
            <Input
              id="u-name" required maxLength={200}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="grid gap-2">
              <Label htmlFor="u-customer">客户</Label>
              <Input
                id="u-customer" maxLength={200}
                value={customer}
                onChange={(e) => setCustomer(e.target.value)}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="u-industry">行业</Label>
              <Input
                id="u-industry" maxLength={100}
                value={industry}
                onChange={(e) => setIndustry(e.target.value)}
              />
            </div>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="u-background">背景</Label>
            <Textarea
              id="u-background"
              value={background}
              onChange={(e) => setBackground(e.target.value)}
              rows={2}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="u-goals">目标</Label>
            <Textarea
              id="u-goals"
              value={goals}
              onChange={(e) => setGoals(e.target.value)}
              rows={2}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="u-brand-color">交付品牌主色（导出文档封面 / 目录 / 表格主题色）</Label>
            <div className="flex flex-wrap items-center gap-2">
              {["#1F4E79", "#0B5CAB", "#7A1F2B", "#14634B", "#6B3FA0", "#B3541E"].map((c) => (
                <button
                  key={c}
                  type="button"
                  title={c}
                  aria-label={`使用品牌色 ${c}`} aria-pressed={brandColor === c}
                  onClick={() => setBrandColor(c)}
                  className={"h-9 w-9 max-md:h-11 max-md:w-11 rounded-full border transition-transform " +
                    (brandColor === c ? "scale-110 ring-2 ring-ring" : "hover:scale-105")}
                  style={{ backgroundColor: c }}
                />
              ))}
              <Input
                id="u-brand-color"
                className="h-8 w-28 font-mono text-xs"
                value={brandColor}
                placeholder="#1F4E79"
                onChange={(e) => setBrandColor(e.target.value)}
              />
            </div>
          </div>
          <div className="grid gap-2">
            <Label htmlFor="u-stage">阶段</Label>
            <Select
              value={stage}
              onValueChange={(v) => setStage(v as ProjectStage)}
            >
              <SelectTrigger className="w-full" id="u-stage">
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
          </fieldset>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => changeOpen(false)}
              disabled={saving}
            >
              取消
            </Button>
            <Button type="submit" className="min-h-11 md:min-h-9" disabled={saving || disabled || !name.trim()}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              {saving ? "正在保存…" : "保存更改"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
