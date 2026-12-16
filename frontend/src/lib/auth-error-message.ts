const messages: Record<string, string> = {
  "Incorrect email or password": "邮箱或密码不正确，请重新输入。",
  "Incorrect password": "当前密码不正确，请重新输入。",
  "Email already registered": "该邮箱已注册，请登录或重置密码。",
  "Email is required": "请输入邮箱地址。",
  "Invalid or expired reset token": "重置凭证无效或已过期，请重新申请重置密码。",
  "Invalid or expired token": "登录凭证无效或已过期，请重新登录。",
  "Invalid or inactive account": "当前账号无法登录，请联系管理员。",
};
export function authErrorMessage(error: unknown): string {
  const message = error instanceof Error ? error.message : "";
  if (error instanceof Error && "status" in error) {
    if (error.status === 429) return "操作过于频繁，请稍后重试。";
    if (typeof error.status === "number" && error.status >= 500) return "服务暂时不可用，请稍后重试。";
    if (error.status === 422 && "detail" in error && Array.isArray(error.detail)) {
      const emailIssue = error.detail.some(item => item && typeof item === "object" && Array.isArray(item.loc) && item.loc.includes("email"));
      return emailIssue ? "邮箱格式不受支持，请检查邮箱地址。" : "填写内容未通过校验，请检查后重试。";
    }
  }
  if (Object.hasOwn(messages, message)) return messages[message];
  if (/429|too many|rate limit/i.test(message)) return "操作过于频繁，请稍后重试。";
  if (/fetch|network|load failed/i.test(message)) return "暂时无法连接服务，请检查网络后重试。";
  if (/HTTP 5\d\d/i.test(message)) return "服务暂时不可用，请稍后重试。";
  if (/[\u4e00-\u9fff]/.test(message) && !message.startsWith("[")) return message;
  return "操作未成功，请检查填写内容后重试。";
}
