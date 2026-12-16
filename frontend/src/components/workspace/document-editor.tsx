"use client";
import { useState } from "react";
import { toast } from "sonner";
import { businessText } from "@/lib/business-text";
import { api } from "@/lib/api";
import { type ProjectDocument } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { useUnsavedChanges } from "@/components/workspace/navigation-guard";

function editableContent(content:string) {
  return businessText(content).replace(/<!-- SP_ARCH:[A-Za-z0-9+/=]+ -->/g, "").trim();
}

export function DocumentEditor({doc,onSaved}: {doc:ProjectDocument;onSaved:(doc:ProjectDocument)=>void}) {
  const [content,setContent]=useState(editableContent(doc.content)), [editing,setEditing]=useState(false), [busy,setBusy]=useState(false);
  useUnsavedChanges(editing && content!==editableContent(doc.content));
  async function act(verify:boolean) {
    if(busy)return;setBusy(true);
    try {
      const updated=verify?await api.verifyDocument(doc.project_id,doc.id):await api.saveDocument(doc.project_id,doc.id,content,doc.source_hash??"");
      onSaved(updated);setEditing(false);
      toast.success(verify?`重验结果：${updated.verification_status==="verified"?"核验通过":"仍需核对"}`:`已保存新版本 v${updated.version}，请重新核验`);
    }catch(e){toast.error(e instanceof Error?e.message:"操作失败");}finally{setBusy(false);}
  }
  return <div className="min-w-0 space-y-2 mb-3 rounded-lg border p-3">
    <p className="text-xs text-muted-foreground">架构图由结构化方案维护，保存正文保留原图。更改组件或关系后请重新生成文档。</p>
    <p className="text-xs">v{doc.version} · {doc.verification_status==="verified"?"文档内容核验通过，交付仍取决于当前项目资格":"草案 / 待核验"}。保存创建新版本并保留旧版，导出不改变核验状态。</p>
    <div className="flex gap-2"><Button size="sm" variant="outline" disabled={busy} onClick={()=>setEditing(!editing)}>{editing?"取消编辑":"编辑文档正文"}</Button>
    {editing&&<Button size="sm" disabled={busy||!content.trim()} onClick={()=>act(false)}>保存新版本</Button>}
    <Button size="sm" disabled={busy||editing} onClick={()=>act(true)}>重新核验本文档</Button></div>
    {editing&&<textarea aria-label="文档正文编辑" rows={25} className="w-full rounded border p-3 font-mono text-sm" value={content} onChange={e=>setContent(e.target.value)}/>}
  </div>;
}
