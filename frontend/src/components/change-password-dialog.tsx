"use client";

import { authErrorMessage } from "@/lib/auth-error-message";

import { useState } from "react";
import { KeyRound, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { PasswordInput } from "@/components/product/password-input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/app/providers";

/** Sprint 24: authenticated password change. On success the server bumps
 * token_version and revokes every refresh token, so the session dies and the
 * provider redirects back to /login with the new password. */
export function ChangePasswordDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { changePassword } = useAuth();
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [saving, setSaving] = useState(false);

  const [error, setError] = useState("");

  function reset() {
    setError("");
    setOldPassword("");
    setNewPassword("");
    setConfirm("");
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (saving) return;
    setError("");
    if (newPassword.length < 8) {
      setError("新密码至少 8 位");
      return;
    }
    if (newPassword !== confirm) {
      setError("两次输入的新密码不一致");
      return;
    }
    setSaving(true);
    try {
      await changePassword(oldPassword, newPassword);
      toast.success("密码已修改，请使用新密码重新登录");
    } catch (err) {
      setError(authErrorMessage(err));
      setSaving(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        if (saving) return;
        onOpenChange(v);
        if (!v) reset();
      }}
    >
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <KeyRound className="h-4 w-4" />
            修改密码
          </DialogTitle>
          <DialogDescription>
            修改成功后所有设备将退出登录，请使用新密码重新登录
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} aria-busy={saving} aria-describedby={error ? "cp-error" : undefined} className="grid gap-3.5 py-2">
          <div className="grid gap-1.5">
            <Label htmlFor="cp-old">当前密码</Label>
            <PasswordInput
              id="cp-old"
              disabled={saving}
              required
              autoComplete="current-password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
              placeholder="当前登录密码"
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="cp-new">新密码</Label>
            <PasswordInput
              id="cp-new"
              disabled={saving}
              required
              minLength={8}
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="至少 8 位"
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="cp-confirm">确认新密码</Label>
            <PasswordInput
              id="cp-confirm"
              disabled={saving}
              required
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              placeholder="再次输入新密码"
            />
          </div>
          {error && <p id="cp-error" role="alert" className="rounded-md bg-destructive/5 p-3 text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              onClick={() => { reset(); onOpenChange(false); }}
              disabled={saving}
            >
              取消
            </Button>
            <Button type="submit" className="min-h-11" disabled={saving}>
              {saving && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />}
              确认修改
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
