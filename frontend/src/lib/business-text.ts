/** 只转换展示用枚举；接口及门禁仍使用原始协议值。 */
export function businessText(text: string): string {
  return text.replaceAll("pending_confirmation（待确认）", "待确认").replaceAll("pending_confirmation", "待确认");
}
