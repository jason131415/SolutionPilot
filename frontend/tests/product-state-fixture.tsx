"use client";

import { useState } from "react";
import {
  PageHeader, SectionHeader, Toolbar, StatusBadge, EmptyState,
  ErrorState, LoadingState, AsyncActionButton, TableSurface, DetailSurface,
} from "../src/components/product/primitives";

/** 仅供测试宿主挂载；不注册正式路由，不取业务数据。 */
export function ProductStateFixture() {
  const [retries, setRetries] = useState(0);
  return <div>
    <PageHeader title="公共状态测试夹具" description="仅测试组件，不代表项目业务状态。" />
    <div className="space-y-6 p-4 md:p-8">
      <SectionHeader title="状态与操作" />
      <Toolbar>
        <div className="flex flex-wrap gap-2">
          <StatusBadge>未开始</StatusBadge><StatusBadge tone="info">处理中</StatusBadge>
          <StatusBadge tone="success">已保存</StatusBadge><StatusBadge tone="warning">待人工审核</StatusBadge>
          <StatusBadge tone="danger">失败</StatusBadge>
        </div>
        <AsyncActionButton busy busyLabel="正在保存…">保存</AsyncActionButton>
      </Toolbar>
      <EmptyState title="暂无内容" description="成功加载后未返回记录；本区域为组件测试。" />
      <ErrorState error="测试错误：暂时无法加载，请重试。" onRetry={() => setRetries((value) => value + 1)} />
      <p role="status">已触发重试 {retries} 次</p>
      <LoadingState label="正在加载测试内容" />
      <DetailSurface><SectionHeader title="详情容器" /><p>长文本应自然换行，并保持段落可读。</p></DetailSurface>
      <TableSurface><table className="w-full text-left text-sm"><caption className="sr-only">测试表格</caption><thead><tr><th className="p-4">项目</th><th className="p-4">状态</th></tr></thead><tbody><tr><td className="p-4">测试行</td><td className="p-4">仅用于布局验证</td></tr></tbody></table></TableSurface>
    </div>
  </div>;
}
