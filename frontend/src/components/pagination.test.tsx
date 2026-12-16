import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Pagination, pageSequence } from "@/components/pagination";

describe("pageSequence", () => {
  it("pages ≤ 7：全量显示，无省略号", () => {
    expect(pageSequence(1, 7)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  });

  it("pages > 7 且当前页居中：首尾 + 当前 ±1，两侧省略", () => {
    expect(pageSequence(5, 12)).toEqual([1, "…", 4, 5, 6, "…", 12]);
  });

  it("当前页靠前：展开前段，尾部省略", () => {
    expect(pageSequence(2, 12)).toEqual([1, 2, 3, 4, "…", 12]);
  });

  it("当前页靠后：头部省略，展开尾段", () => {
    expect(pageSequence(11, 12)).toEqual([1, "…", 9, 10, 11, 12]);
  });
});

describe("Pagination", () => {
  it("pages ≤ 1 不渲染", () => {
    const { container } = render(<Pagination page={1} pages={1} onPageChange={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("首页/末页跳转；当前页 aria-current 高亮", async () => {
    const onPageChange = vi.fn();
    render(<Pagination page={5} pages={12} onPageChange={onPageChange} label="项目分页" />);
    expect(screen.getByLabelText("项目分页")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "第 5 页" })).toHaveAttribute("aria-current", "page");
    await userEvent.click(screen.getByLabelText("跳到首页"));
    expect(onPageChange).toHaveBeenLastCalledWith(1);
    await userEvent.click(screen.getByLabelText("跳到末页"));
    expect(onPageChange).toHaveBeenLastCalledWith(12);
  });

  it("边界禁用：第 1 页时首页/上一页禁用", () => {
    render(<Pagination page={1} pages={12} onPageChange={() => {}} />);
    expect(screen.getByLabelText("跳到首页")).toBeDisabled();
    expect(screen.getByLabelText("上一页")).toBeDisabled();
    expect(screen.getByLabelText("下一页")).toBeEnabled();
  });

  it("disabled 时全部按钮禁用", () => {
    render(<Pagination page={5} pages={12} disabled onPageChange={() => {}} />);
    for (const name of ["跳到首页", "上一页", "下一页", "跳到末页"]) {
      expect(screen.getByLabelText(name)).toBeDisabled();
    }
  });

  it("点击页码回调对应页", async () => {
    const onPageChange = vi.fn();
    render(<Pagination page={5} pages={12} onPageChange={onPageChange} />);
    await userEvent.click(screen.getByRole("button", { name: "第 6 页" }));
    expect(onPageChange).toHaveBeenLastCalledWith(6);
  });
});
