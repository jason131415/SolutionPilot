"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BadgeCheck,
  CircleAlert,
  Loader2,
  Plus,
  Search,
  Shield,
  ShieldCheck,
  Trash2,
  UserRound,
  UsersRound,
} from "lucide-react";
import { toast } from "sonner";
import { Pagination } from "@/components/pagination";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
import { cn } from "@/lib/utils";
import { api } from "@/lib/api";
import { useAuth } from "@/app/providers";
import type { OrgAdminRead, OrgMemberRead, UserAdminRead } from "@/lib/types";

type Tab = "users" | "members";

function RoleBadge({ role, superuser }: { role?: string; superuser?: boolean }) {
  if (superuser) {
    return (
      <Badge className="border-violet-500/40 bg-violet-500/10 text-violet-600 dark:text-violet-300">
        <ShieldCheck className="mr-1 h-3 w-3" /> 平台管理员
      </Badge>
    );
  }
  if (role === "admin") {
    return (
      <Badge className="border-cyan-500/40 bg-cyan-500/10 text-cyan-600 dark:text-cyan-300">
        <Shield className="mr-1 h-3 w-3" /> 组织管理员
      </Badge>
    );
  }
  return (
    <Badge className="border-slate-500/30 bg-slate-500/10 text-slate-500 dark:text-slate-300">
      <UserRound className="mr-1 h-3 w-3" /> 成员
    </Badge>
  );
}

function StatusBadge({ active }: { active: boolean }) {
  return active ? (
    <Badge className="border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-300">
      正常
    </Badge>
  ) : (
    <Badge className="border-rose-500/40 bg-rose-500/10 text-rose-600 dark:text-rose-300">
      已停用
    </Badge>
  );
}

function fmtDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString("zh-CN", { hour12: false });
}

// ---------------------------------------------------------------------------
// Users tab (superuser)
// ---------------------------------------------------------------------------

function UsersTab({ meId }: { meId: string }) {
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<UserAdminRead[] | null>(null);
  const [total, setTotal] = useState(0);
  const [busyId, setBusyId] = useState<string | null>(null);
  const PAGE_SIZE = 20;

  const load = useCallback(() => {
    api
      .listAdminUsers({ q, page, page_size: PAGE_SIZE })
      .then((res) => {
        setRows(res.items);
        setTotal(res.total);
      })
      .catch((err: unknown) => {
        setRows([]);
        toast.error(err instanceof Error ? err.message : "加载用户失败");
      });
  }, [q, page]);

  useEffect(() => {
    load();
  }, [load]);

  const patch = (userId: string, payload: { is_active?: boolean; is_superuser?: boolean }) => {
    setBusyId(userId);
    api
      .patchAdminUser(userId, payload)
      .then(() => {
        toast.success(payload.is_active === false ? "用户已停用" : payload.is_active === true ? "用户已启用" : "已更新");
        load();
      })
      .catch((err: unknown) => toast.error(err instanceof Error ? err.message : "更新失败"))
      .finally(() => setBusyId(null));
  };

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <div className="relative max-w-xs flex-1">
          <Search className="absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
            placeholder="搜索邮箱或显示名…"
            className="pl-8"
          />
        </div>
        <span className="text-[12px] text-muted-foreground">共 {total} 个账号</span>
      </div>

      <Card className="rounded-xl">
        <CardContent className="p-0">
          {rows === null ? (
            <div className="flex items-center justify-center gap-2 px-6 py-12 text-[13px] text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> 正在加载用户…
            </div>
          ) : rows.length === 0 ? (
            <div className="flex items-center justify-center gap-2 px-6 py-12 text-[13px] text-muted-foreground">
              <CircleAlert className="h-4 w-4" /> 没有匹配的用户
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[13px]">
                <thead className="border-b bg-muted/40 text-[12px] uppercase tracking-wide text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3 font-medium">用户</th>
                    <th className="px-4 py-3 font-medium">组织</th>
                    <th className="px-4 py-3 font-medium">角色</th>
                    <th className="px-4 py-3 font-medium">状态</th>
                    <th className="px-4 py-3 font-medium">注册时间</th>
                    <th className="px-4 py-3 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {rows.map((u) => (
                    <tr key={u.id} className={cn("transition-colors hover:bg-muted/30", u.id === meId && "bg-cyan-500/5")}>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-cyan-400 to-sky-600 text-[12px] font-bold text-white">
                            {(u.display_name || u.email || "?").slice(0, 1).toUpperCase()}
                          </div>
                          <div className="min-w-0">
                            <div className="truncate font-medium">
                              {u.display_name || "—"}
                              {u.id === meId && <span className="ml-1.5 text-[11px] text-cyan-500">(我)</span>}
                            </div>
                            <div className="truncate text-[12px] text-muted-foreground">{u.email}</div>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        {u.organizations.length === 0 ? (
                          <span className="text-muted-foreground">—</span>
                        ) : (
                          <div className="flex max-w-[240px] flex-wrap gap-1">
                            {u.organizations.map((o) => (
                              <Badge key={o.id} variant="outline" className="text-[11px]">
                                {o.name}
                              </Badge>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        {/* highest-role badge: any org admin role wins over member */}
                        <RoleBadge
                          superuser={u.is_superuser}
                          role={
                            u.organizations.some((o) => o.role === "admin")
                              ? "admin"
                              : u.organizations[0]?.role ?? "member"
                          }
                        />
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge active={u.is_active} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">{fmtDate(u.created_at)}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busyId === u.id || u.id === meId}
                            title={u.id === meId ? "不能修改自己的账号" : u.is_superuser ? "取消平台管理员" : "设为平台管理员"}
                            onClick={() => patch(u.id, { is_superuser: !u.is_superuser })}
                          >
                            {busyId === u.id ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : u.is_superuser ? (
                              <BadgeCheck className="h-3.5 w-3.5" />
                            ) : (
                              <Shield className="h-3.5 w-3.5" />
                            )}
                            <span className="ml-1">{u.is_superuser ? "取消超管" : "设超管"}</span>
                          </Button>
                          <Button
                            variant={u.is_active ? "ghost" : "outline"}
                            size="sm"
                            disabled={busyId === u.id || u.id === meId}
                            title={u.id === meId ? "不能修改自己的账号" : u.is_active ? "停用该账号（立即失效）" : "重新启用"}
                            className={u.is_active ? "text-rose-500 hover:text-rose-600" : "text-emerald-500 hover:text-emerald-600"}
                            onClick={() => patch(u.id, { is_active: !u.is_active })}
                          >
                            {busyId === u.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                            {u.is_active ? "停用" : "启用"}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      <div className="flex justify-end">
        <Pagination label="用户分页" page={page} pages={pages} onPageChange={setPage} size="sm" />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Members tab (org admin / superuser)
// ---------------------------------------------------------------------------

function MembersTab({
  myOrgId,
  myOrgName,
  isSuperuser,
}: {
  myOrgId: string | null;
  myOrgName: string | null;
  isSuperuser: boolean;
}) {
  const [orgs, setOrgs] = useState<OrgAdminRead[] | null>(null);
  const [orgId, setOrgId] = useState<string>(myOrgId ?? "");
  const [rows, setRows] = useState<OrgMemberRead[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addEmail, setAddEmail] = useState("");
  const [addRole, setAddRole] = useState<"admin" | "member">("member");
  const [adding, setAdding] = useState(false);

  // superuser picks an org; org admins are pinned to their own org
  useEffect(() => {
    if (!isSuperuser) return;
    api
      .listAdminOrgs({ page_size: 100 })
      .then((res) => {
        let items = res.items;
        // the current user's own org may sit outside the first 100 orgs; make
        // sure it is selectable and shows its name instead of the raw id
        if (myOrgId && !items.some((o) => o.id === myOrgId)) {
          items = [
            {
              id: myOrgId,
              name: myOrgName ?? "当前组织",
              created_at: "",
              member_count: 0,
            },
            ...items,
          ];
        }
        setOrgs(items);
        if (!orgId && items.length > 0) setOrgId(items[0].id);
      })
      .catch(() => setOrgs([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isSuperuser, myOrgId, myOrgName]);

  const load = useCallback(() => {
    if (!orgId) return;
    api
      .listOrgMembers(orgId)
      .then((rows) => {
        setRows(rows);
        // keep the org dropdown member_count in sync with the real members
        // list (the self-org item inserted at the top starts at 0)
        setOrgs((prev) =>
          prev ? prev.map((o) => (o.id === orgId ? { ...o, member_count: rows.length } : o)) : prev
        );
      })
      .catch((err: unknown) => {
        setRows([]);
        toast.error(err instanceof Error ? err.message : "加载成员失败");
      });
  }, [orgId]);

  useEffect(() => {
    if (!orgId) return;
    load();
  }, [load, orgId]);

  const changeRole = (userId: string, role: "admin" | "member") => {
    setBusy(userId);
    api
      .setOrgMemberRole(orgId, userId, role)
      .then(() => {
        toast.success("角色已更新");
        load();
      })
      .catch((err: unknown) => toast.error(err instanceof Error ? err.message : "更新失败"))
      .finally(() => setBusy(null));
  };

  const remove = (userId: string, name: string) => {
    if (!window.confirm(`确定将 ${name} 移出该组织？`)) return;
    setBusy(userId);
    api
      .removeOrgMember(orgId, userId)
      .then(() => {
        toast.success("已移出组织");
        load();
      })
      .catch((err: unknown) => toast.error(err instanceof Error ? err.message : "移除失败"))
      .finally(() => setBusy(null));
  };

  const submitAdd = () => {
    setAdding(true);
    api
      .addOrgMember(orgId, { email: addEmail.trim(), role: addRole })
      .then(() => {
        toast.success("成员已添加");
        setAddOpen(false);
        setAddEmail("");
        setAddRole("member");
        load();
      })
      .catch((err: unknown) => toast.error(err instanceof Error ? err.message : "添加失败"))
      .finally(() => setAdding(false));
  };

  const currentOrgName = useMemo(() => {
    if (isSuperuser) {
      const found = orgs?.find((o) => o.id === orgId);
      if (found) return found.name;
      // current user's own org may sit outside the first 100 fetched orgs
      if (orgId === myOrgId && myOrgName) return myOrgName;
      return "组织";
    }
    return myOrgName ?? "组织";
  }, [isSuperuser, orgs, orgId, myOrgId, myOrgName]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {isSuperuser ? (
            <Select value={orgId} onValueChange={(v) => v && setOrgId(v)}>
              <SelectTrigger className="w-[260px]">
                <SelectValue placeholder="选择组织">{currentOrgName}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {orgs?.map((o) => (
                  <SelectItem key={o.id} value={o.id}>
                    {o.name}（{o.member_count}）
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            <span className="text-[13px] font-medium">{currentOrgName}</span>
          )}
          <span className="text-[12px] text-muted-foreground">
            {rows ? `${rows.length} 位成员` : "加载中…"}
          </span>
        </div>
        <Dialog open={addOpen} onOpenChange={setAddOpen}>
          <DialogTrigger render={<Button size="sm" disabled={!orgId} />}>
            <Plus className="mr-1 h-4 w-4" /> 添加成员
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>添加组织成员</DialogTitle>
              <DialogDescription>
                输入已注册的邮箱，将该用户加入当前组织并指定角色。
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-4 py-2">
              <div className="space-y-1.5">
                <Label htmlFor="member-email">邮箱</Label>
                <Input
                  id="member-email"
                  type="email"
                  value={addEmail}
                  onChange={(e) => setAddEmail(e.target.value)}
                  placeholder="user@example.com"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="member-role">角色</Label>
                <Select
                  value={addRole}
                  onValueChange={(v) => v && setAddRole(v as "admin" | "member")}
                >
                  <SelectTrigger id="member-role" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="member">成员（仅可见被授权项目）</SelectItem>
                    <SelectItem value="admin">组织管理员（可见全部组织项目 + 管理成员）</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <DialogFooter>
              <Button variant="outline" onClick={() => setAddOpen(false)}>
                取消
              </Button>
              <Button onClick={submitAdd} disabled={adding || !addEmail.trim()}>
                {adding && <Loader2 className="mr-1 h-4 w-4 animate-spin" />}
                添加
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </div>

      <Card className="rounded-xl">
        <CardContent className="p-0">
          {rows === null ? (
            <div className="flex items-center justify-center gap-2 px-6 py-12 text-[13px] text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> 正在加载成员…
            </div>
          ) : rows.length === 0 ? (
            <div className="flex items-center justify-center gap-2 px-6 py-12 text-[13px] text-muted-foreground">
              <CircleAlert className="h-4 w-4" /> 该组织暂无成员
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[13px]">
                <thead className="border-b bg-muted/40 text-[12px] uppercase tracking-wide text-muted-foreground">
                  <tr>
                    <th className="px-4 py-3 font-medium">成员</th>
                    <th className="px-4 py-3 font-medium">角色</th>
                    <th className="px-4 py-3 font-medium">加入时间</th>
                    <th className="px-4 py-3 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {rows.map((m) => (
                    <tr key={m.user_id} className="transition-colors hover:bg-muted/30">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-slate-400 to-slate-600 text-[12px] font-bold text-white">
                            {(m.display_name || m.email || "?").slice(0, 1).toUpperCase()}
                          </div>
                          <div className="min-w-0">
                            <div className="truncate font-medium">{m.display_name || "—"}</div>
                            <div className="truncate text-[12px] text-muted-foreground">{m.email}</div>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <Select
                          value={m.role}
                          onValueChange={(v) => v && changeRole(m.user_id, v as "admin" | "member")}
                          disabled={busy === m.user_id}
                        >
                          <SelectTrigger className="h-8 w-[150px]">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="member">成员</SelectItem>
                            <SelectItem value="admin">组织管理员</SelectItem>
                          </SelectContent>
                        </Select>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-muted-foreground">{fmtDate(m.joined_at)}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end">
                          <Button
                            variant="ghost"
                            size="sm"
                            className="text-rose-500 hover:text-rose-600"
                            disabled={busy === m.user_id}
                            onClick={() => remove(m.user_id, m.display_name || m.email)}
                          >
                            {busy === m.user_id ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="h-3.5 w-3.5" />
                            )}
                            <span className="ml-1">移除</span>
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function AdminPage() {
  const { user, org } = useAuth();
  const [tab, setTab] = useState<Tab>(user?.is_superuser ? "users" : "members");

  const isSuperuser = user?.is_superuser === true;
  const canManageMembers = isSuperuser || org?.role === "admin";

  const tabs = useMemo(
    () =>
      [
        isSuperuser && { key: "users" as Tab, label: "用户管理", icon: UsersRound },
        { key: "members" as Tab, label: "组织成员", icon: UserRound },
      ].filter(Boolean) as Array<{ key: Tab; label: string; icon: typeof UsersRound }>,
    [isSuperuser],
  );

  if (!canManageMembers) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-2 p-12 text-[13px] text-muted-foreground">
        <Shield className="h-8 w-8 opacity-40" />
        当前账号无管理权限
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-4">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">管理后台</h1>
          <p className="text-[13px] text-muted-foreground">
            用户与组织成员管理（平台管理员 / 组织管理员）
          </p>
        </div>
        <div className="flex items-center gap-1.5">
          {tabs.map((t) => (
            <Button
              key={t.key}
              variant={tab === t.key ? "default" : "ghost"}
              size="sm"
              onClick={() => setTab(t.key)}
            >
              <t.icon className="mr-1.5 h-4 w-4" />
              {t.label}
            </Button>
          ))}
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1400px] flex-1 space-y-4 p-6">
        {tab === "users" && isSuperuser ? (
          <UsersTab meId={user!.id} />
        ) : (
          <MembersTab myOrgId={org?.id ?? null} myOrgName={org?.name ?? null} isSuperuser={isSuperuser} />
        )}
      </main>
    </div>
  );
}
