"use client";

import { useEffect, useMemo, useState } from "react";
import { FileStack, Loader2 } from "lucide-react";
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
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import type { Project } from "@/lib/types";

interface SaveTemplateDialogProps {
  project: Project;
  disabled?: boolean;
}

function groupKey(name: string): string {
  return name.replace(/\s+/g, "").toLowerCase();
}

export function SaveTemplateDialog({ project, disabled }: SaveTemplateDialogProps) {
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [industry, setIndustry] = useState(project.industry ?? "");
  const [latestVersions, setLatestVersions] = useState<Record<string, number>>({});

  // on open, learn the latest version per template family for the version hint
  useEffect(() => {
    if (!open) return;
    api
      .listTemplates()
      .then((ts) => {
        const m: Record<string, number> = {};
        ts.forEach((t) => {
          m[t.group_key] = Math.max(m[t.group_key] ?? 0, t.version);
        });
        setLatestVersions(m);
      })
      .catch(() => undefined);
  }, [open]);

  const nextVersion = useMemo(() => {
    const k = groupKey(name.trim());
    if (!k) return null;
    return (latestVersions[k] ?? 0) + 1;
  }, [name, latestVersions]);

  const isUpdate = nextVersion !== null && nextVersion > 1;

  function reset() {
    setName("");
    setDescription("");
    setIndustry(project.industry ?? "");
  }

  async function handleSubmit() {
    if (!name.trim()) {
      toast.error("请填写模板名称");
      return;
    }
    setSaving(true);
    try {
      const tpl = await api.createTemplate({
        name: name.trim(),
        description: description.trim() || null,
        industry: industry.trim() || null,
        project_id: project.id,
      });
      toast.success(`模板「${tpl.name}」v${tpl.version} 已创建，可在项目页复用`);
      setOpen(false);
      reset();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "沉淀模板失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        if (v) reset();
      }}
    >
      <DialogTrigger render={<Button variant="outline" size="sm" disabled={disabled} />}>
        <FileStack className="mr-1.5 h-4 w-4" />
        沉淀为模板
      </DialogTrigger>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>沉淀为项目模板</DialogTitle>
          <DialogDescription>
            将当前项目的需求、方案蓝图、组件与 AI 设计保存为可复用模板
          </DialogDescription>
        </DialogHeader>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSubmit();
          }}
          className="grid gap-4 py-2"
        >
          <div className="grid gap-2">
            <Label htmlFor="t-name">模板名称 *</Label>
            <Input
              id="t-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={`如：${project.name}（模板）`}
            />
            {nextVersion !== null && (
              <p className="text-[11.5px] text-muted-foreground">
                {isUpdate ? (
                  <>
                    该名称已有{" "}
                    <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                      v{nextVersion - 1}
                    </Badge>{" "}
                    版本，本次将保存为
                    <Badge
                      variant="default"
                      className="ml-1 px-1.5 py-0 text-[10px]"
                    >
                      v{nextVersion}
                    </Badge>
                  </>
                ) : (
                  <>
                    本次将保存为
                    <Badge variant="default" className="ml-1 px-1.5 py-0 text-[10px]">
                      v{nextVersion}
                    </Badge>
                    （新模板）
                  </>
                )}
              </p>
            )}
          </div>
          <div className="grid gap-2">
            <Label htmlFor="t-industry">适用行业</Label>
            <Input
              id="t-industry"
              value={industry}
              onChange={(e) => setIndustry(e.target.value)}
              placeholder="如：制造业 / 金融科技"
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="t-desc">描述</Label>
            <Textarea
              id="t-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="该模板适用于什么场景…"
              rows={2}
            />
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setOpen(false)}
              disabled={saving}
            >
              取消
            </Button>
            <Button type="submit" disabled={saving}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              保存模板
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
