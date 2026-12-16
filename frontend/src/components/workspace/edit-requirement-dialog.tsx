"use client";
import { useState } from "react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAsyncData } from "@/lib/use-async-data";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { REQUIREMENT_CATEGORY_LABELS, type Requirement, type RequirementCategory, type RequirementPriority } from "@/lib/types";

export function EditRequirementDialog({ projectId, item, onSaved, onClose }: {
  projectId: string; item: Requirement | null; onSaved: () => void; onClose: () => void;
}) {
  const initial = {title: item?.title ?? "", description: item?.description ?? "", category: item?.category ?? "functional" as RequirementCategory,
    priority: item?.priority ?? "P1" as RequirementPriority, source_id: item?.source_id ?? "", source_quote: item?.source_quote ?? "", assumption: item?.assumption ?? ""};
  const [form, setForm] = useState(initial);
  const [saving, setSaving] = useState(false);
  const {data: inputs, error} = useAsyncData(() => api.listInputs(projectId), [projectId]);
  useUnsavedChanges(JSON.stringify(initial) !== JSON.stringify(form), undefined, undefined, onClose);
  const source = inputs?.find(i => i.id === form.source_id);
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (saving) return; setSaving(true);
    try {
      const payload = {...form, source_id: form.source_id || null, source_quote: form.source_quote || null};
      if (item) await api.updateRequirement(projectId, item.id, payload);
      else await api.createRequirement(projectId, payload);
      toast.success("需求已保存；内容变化的已确认需求需重新审核"); onSaved();
    } catch (err) {toast.error(err instanceof Error ? err.message : "保存失败");}
    finally {setSaving(false);}
  }
  return <Dialog open onOpenChange={open => !open && onClose()}><DialogContent className="sm:max-w-2xl max-h-[90vh] overflow-auto">
    <DialogHeader><DialogTitle>{item ? `编辑 ${item.code}` : "添加需求"}</DialogTitle><DialogDescription>客户义务写入正文，来源必须真实对应。文本材料不提供页码。</DialogDescription></DialogHeader>
    <form onSubmit={save} className="space-y-3">
      <Label htmlFor="req-title">标题</Label><Input id="req-title" required value={form.title} onChange={e => setForm({...form, title: e.target.value})}/>
      <Label htmlFor="req-body">完整正文与验收指标</Label><Textarea id="req-body" rows={5} value={form.description} onChange={e => setForm({...form, description: e.target.value})}/>
      <div className="flex gap-4"><label>分类 <select aria-label="分类" value={form.category} onChange={e => setForm({...form, category: e.target.value as RequirementCategory})}>{Object.entries(REQUIREMENT_CATEGORY_LABELS).map(([v,l]) => <option key={v} value={v}>{l}</option>)}</select></label>
      <label>优先级 <select aria-label="优先级" value={form.priority} onChange={e => setForm({...form, priority: e.target.value as RequirementPriority})}>{["P0","P1","P2","P3"].map(v => <option key={v}>{v}</option>)}</select></label></div>
      <label className="block">客户来源 <select aria-label="客户来源" value={form.source_id} onChange={e => setForm({...form, source_id: e.target.value})}><option value="">未知 / 待绑定</option>{inputs?.map(i => <option key={i.id} value={i.id}>{i.title}</option>)}</select></label>
      {error && <p role="alert">来源读取失败：{error}</p>}
      {source && <details><summary>查看完整来源原文（无页码）</summary><pre className="whitespace-pre-wrap max-h-48 overflow-auto text-xs">{source.content}</pre></details>}
      <Label htmlFor="req-quote">原文摘录</Label><Textarea id="req-quote" rows={4} value={form.source_quote} onChange={e => setForm({...form, source_quote: e.target.value})}/>
      <Label htmlFor="req-assumption">顾问假设 / 待确认事项</Label><Textarea id="req-assumption" value={form.assumption} onChange={e => setForm({...form, assumption: e.target.value})}/>
      <DialogFooter><Button type="button" variant="outline" onClick={onClose}>取消</Button><Button disabled={saving} type="submit">{saving ? "保存中…" : "保存需求"}</Button></DialogFooter>
    </form>
  </DialogContent></Dialog>;
}
