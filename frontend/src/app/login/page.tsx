"use client";

import { authErrorMessage } from "@/lib/auth-error-message";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, FileInput, GitBranch, FileCheck2 } from "lucide-react";
import { Brand } from "@/components/product/brand";
import { PasswordInput } from "@/components/product/password-input";
import { AsyncActionButton } from "@/components/product/primitives";
import { ThemeToggle } from "@/components/theme-toggle";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/app/providers";
import { api } from "@/lib/api";

type Mode = "login" | "register" | "forgot" | "reset";

export default function LoginPage() {
  const router = useRouter();
  const { login, register } = useAuth();
  const [mode, setMode] = useState<Mode>("login");
  const [submitting, setSubmitting] = useState(false);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [organizationName, setOrganizationName] = useState("");
  const [token, setToken] = useState("");

  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  function switchMode(next: Mode) {
    if (submitting) return;
    setMode(next);
    setError("");
    setNotice("");
    setPassword("");
    setToken("");
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setError("");
    setNotice("");
    try {
      if (mode === "login") {
        await login(email, password);
        router.replace("/");
      } else if (mode === "register") {
        await register({
          email,
          password,
          display_name: displayName,
          organization_name: organizationName,
        });
        router.replace("/");
      } else if (mode === "forgot") {
        await api.requestPasswordReset(email);
        setNotice("申请已受理。如邮箱已注册，系统将按组织配置提供重置令牌；如未收到，请联系管理员。");
        setMode("login");
      } else {
        await api.confirmPasswordReset(token.trim(), password);
        setNotice("密码已重置，请使用新密码登录。");
        setMode("login");
        setPassword("");
        setToken("");
      }
    } catch (err) {
      setError(authErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  const titles = { login: "登录工作空间", register: "创建你的工作空间", forgot: "找回账户访问权限", reset: "设置新密码" };
  const descriptions = { login: "继续推进你的项目，让每一步都有据可循。", register: "注册账户并创建组织，开始协作设计解决方案。", forgot: "输入注册邮箱，申请一次性重置令牌。", reset: "使用有效的重置令牌，为账户设置新密码。" };
  const linkStyle = "min-h-11 text-sm text-primary hover:underline underline-offset-4 disabled:opacity-50";
  return (
    <main className="grid min-h-dvh bg-card lg:grid-cols-[minmax(0,1fr)_minmax(480px,1fr)]">
      <section className="hidden flex-col justify-between border-r bg-sidebar px-12 py-10 lg:flex xl:px-20">
        <Brand />
        <div className="mx-auto w-full max-w-lg py-16">
          <p className="mb-5 text-sm font-medium text-primary">AI 解决方案工作空间</p>
          <h1 className="text-4xl font-semibold leading-[1.45] tracking-tight xl:text-[44px]">把复杂需求，<br />变成可交付的方案。</h1>
          <p className="mt-6 max-w-md text-base leading-8 text-muted-foreground">汇集客户输入、梳理方案决策、组织验证与交付。在同一工作空间中，保留从需求到文档的完整依据。</p>
          <div className="mt-12 space-y-0 rounded-xl border bg-card px-6">
            {[{ icon: FileInput, title: "汇集输入", description: "整理客户材料，明确问题与约束" }, { icon: GitBranch, title: "设计与验证", description: "形成方案，记录取舍与验证过程" }, { icon: FileCheck2, title: "审核与交付", description: "确认内容，输出可追溯的交付物" }].map((step, index) => <div key={step.title} className="flex items-center gap-4 border-b py-5 last:border-0">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"><step.icon className="size-5" aria-hidden="true" /></span>
              <div className="flex-1"><h2 className="text-sm font-semibold">{step.title}</h2><p className="mt-1 text-xs text-muted-foreground">{step.description}</p></div><span className="text-xs tabular-nums text-muted-foreground">0{index + 1}</span>
            </div>)}
          </div>
        </div>
        <p className="text-xs text-muted-foreground">AI 生成内容需经人工审核后交付。</p>
      </section>
      <section className="flex min-w-0 flex-col px-6 py-6 sm:px-12 lg:px-16">
        <div className="flex items-center justify-between lg:justify-end"><span className="lg:hidden"><Brand /></span><ThemeToggle /></div>
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">
          {mode !== "login" && <button type="button" disabled={submitting} onClick={() => switchMode("login")} className="mb-5 flex min-h-11 items-center gap-2 self-start text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" />返回登录</button>}
          <h2 className="text-2xl font-semibold tracking-tight">{titles[mode]}</h2>
          <p className="mb-8 mt-2 text-sm leading-6 text-muted-foreground">{descriptions[mode]}</p>
          {notice && <p role="status" className="mb-5 rounded-md border border-primary/20 bg-accent p-3 text-sm text-accent-foreground">{notice}</p>}
          <form onSubmit={onSubmit} aria-busy={submitting} aria-describedby={error ? "auth-error" : undefined}>
            <fieldset disabled={submitting} className="space-y-5 disabled:opacity-70">
              {mode === "register" && <div className="space-y-2"><Label htmlFor="displayName">显示名（可选）</Label><Input className="h-11 text-sm" id="displayName" value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="你的名字" autoComplete="name" /></div>}
              <div className="space-y-2"><Label htmlFor="email">邮箱</Label><Input className="h-11 text-sm" id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" autoComplete="email" /></div>
              {mode === "reset" && <div className="space-y-2"><Label htmlFor="resetToken">重置令牌</Label><Input className="h-11 text-sm" id="resetToken" required value={token} onChange={(e) => setToken(e.target.value)} placeholder="输入收到的一次性重置令牌" autoComplete="off" /></div>}
              {mode !== "forgot" && <div className="space-y-2"><Label htmlFor="password">{mode === "reset" ? "新密码" : "密码"}</Label><PasswordInput key={mode} id="password" required minLength={mode === "login" ? undefined : 8} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} placeholder={mode === "login" ? "请输入密码" : "至少 8 位"} aria-describedby={mode === "login" ? undefined : "password-help"} />{mode !== "login" && <p id="password-help" className="text-xs text-muted-foreground">请使用至少 8 位密码。</p>}</div>}
              {mode === "register" && <div className="space-y-2"><Label htmlFor="orgName">组织名（可选）</Label><Input className="h-11 text-sm" id="orgName" value={organizationName} onChange={(e) => setOrganizationName(e.target.value)} placeholder="默认以显示名命名" /></div>}
              {mode === "login" && <div className="flex justify-between"><button type="button" onClick={() => switchMode("reset")} className={linkStyle}>已有重置令牌</button><button type="button" onClick={() => switchMode("forgot")} className={linkStyle}>忘记密码？</button></div>}
              {mode === "forgot" && <p className="text-sm leading-6 text-muted-foreground">请按组织提供的方式获取重置令牌；如未收到邮件，请联系管理员。令牌在 30 分钟内有效。<button type="button" onClick={() => switchMode("reset")} className={linkStyle}>已有令牌？前往重置</button></p>}
              {error && <p id="auth-error" role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
              <AsyncActionButton type="submit" className="h-11 w-full" busy={submitting} busyLabel="正在提交…">{mode === "login" ? "登录工作空间" : mode === "register" ? "注册并进入" : mode === "forgot" ? "申请重置" : "重置密码"}<ArrowRight className="size-4" /></AsyncActionButton>
            </fieldset>
          </form>
          {mode === "login" && <p className="mt-6 text-center text-sm text-muted-foreground">还没有账户？ <button type="button" disabled={submitting} onClick={() => switchMode("register")} className={linkStyle}>创建工作空间</button></p>}
          {mode === "register" && <p className="mt-5 text-center text-xs text-muted-foreground">注册即创建你的组织空间。</p>}
        </div>
        <p className="text-center text-xs text-muted-foreground">SolutionPilot · 让方案设计有据可循</p>
      </section>
    </main>
  );
}
