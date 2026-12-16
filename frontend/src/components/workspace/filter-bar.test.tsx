import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { FilterBar } from "@/components/workspace/filter-bar";
import { FilterEmptyState } from "@/components/workspace/filter-bar";

const SELECTS = [
  {
    value: "all",
    onChange: vi.fn(),
    ariaLabel: "按类型筛选",
    allLabel: "全部类型",
    options: [
      { value: "text", label: "Text" },
      { value: "pdf", label: "PDF" },
    ],
  },
];

describe("FilterBar", () => {
  it("渲染搜索框、下拉筛选与计数", () => {
    render(
      <FilterBar
        searchValue=""
        onSearchChange={() => {}}
        searchPlaceholder="搜索标题…"
        selects={SELECTS}
        matched={3}
        total={7}
        onClear={() => {}}
      />,
    );
    expect(screen.getByLabelText("搜索标题…")).toBeInTheDocument();
    expect(screen.getByLabelText("按类型筛选")).toBeInTheDocument();
    expect(screen.getByText("3 / 7 条")).toBeInTheDocument();
  });

  it("输入触发 onSearchChange（受控输入）", async () => {
    const onSearchChange = vi.fn();
    const { rerender } = render(
      <FilterBar
        searchValue=""
        onSearchChange={onSearchChange}
        selects={[]}
        matched={0}
        total={0}
        onClear={() => {}}
      />,
    );
    const input = screen.getByRole("textbox");
    await userEvent.type(input, "a");
    expect(onSearchChange).toHaveBeenLastCalledWith("a");
    rerender(
      <FilterBar
        searchValue="a"
        onSearchChange={onSearchChange}
        selects={[]}
        matched={1}
        total={9}
        onClear={() => {}}
      />,
    );
    expect(input).toHaveValue("a");
  });

  it("有筛选时显示清除按钮并触发 onClear；无筛选时不显示", () => {
    const onClear = vi.fn();
    const { rerender } = render(
      <FilterBar
        searchValue="kw"
        onSearchChange={() => {}}
        selects={[]}
        matched={1}
        total={5}
        onClear={onClear}
      />,
    );
    expect(screen.getByRole("button", { name: /清除/ })).toBeInTheDocument();
    rerender(
      <FilterBar
        searchValue=""
        onSearchChange={() => {}}
        selects={[]}
        matched={5}
        total={5}
        onClear={onClear}
      />,
    );
    expect(screen.queryByRole("button", { name: /清除/ })).not.toBeInTheDocument();
  });

  it("select 受控 value 变化透传（aria-label 定位稳定）", () => {
    const { rerender } = render(
      <FilterBar
        searchValue=""
        onSearchChange={() => {}}
        selects={[{ ...SELECTS[0], value: "all" }]}
        matched={0}
        total={0}
        onClear={() => {}}
      />,
    );
    const trigger = screen.getByLabelText("按类型筛选");
    expect(trigger).toBeInTheDocument();
    rerender(
      <FilterBar
        searchValue=""
        onSearchChange={() => {}}
        selects={[{ ...SELECTS[0], value: "pdf" }]}
        matched={0}
        total={0}
        onClear={() => {}}
      />,
    );
    expect(trigger).toBeInTheDocument();
  });
});

describe("FilterEmptyState", () => {
  it("渲染空态文案与清除按钮", async () => {
    const onClear = vi.fn();
    render(<FilterEmptyState onClear={onClear} />);
    expect(screen.getByText("没有匹配的结果")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "清除筛选" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });
});
