# RC4-B Product Benchmark — 只读辅助脚本

本目录是 RC4 Product Benchmark（见 [`../../docs/RC4-PRODUCT-BENCHMARK.md`](../../docs/RC4-PRODUCT-BENCHMARK.md)）的支撑设施。

**红线：这里的一切都不能伪造 Product Benchmark PASS。** 没有真实 B1/B2/B3 项目材料时，
Product Acceptance 固定为 `BLOCKED — waiting for real benchmark projects`。

## 文件

| 文件 | 类型 | 说明 |
|---|---|---|
| `benchmark-record.template.json` | 模板 | 单案例评测记录，字段与文档 §4/§5 对齐；复制后填写，不得直接提交真实客户内容 |
| `snapshot-project.py` | **只读** | 用 GET 请求抓取项目全部产物作为证据快照；永不发送 POST/PUT/PATCH/DELETE |
| `validate-record.py` | **只读** | 机械校验已填写记录的完整性与硬 Gate 一致性；不做质量判断 |

## 典型用法

```bash
# 1) 真实跑完一个项目后，用只读账号抓取证据快照（建议 viewer 角色 token）
SP_API_TOKEN=xxx python scripts/benchmark/snapshot-project.py \
  --base-url http://localhost:8000/api/v1 \
  --project-id <uuid> \
  --include-document-content \
  --out benchmark/records/B1-001/snapshot.json

# 2) 复制模板，人工对照 Manual baseline 填写评测记录
cp scripts/benchmark/benchmark-record.template.json benchmark/records/B1-001/record.json

# 3) 校验记录完整性与 Gate 一致性
python scripts/benchmark/validate-record.py benchmark/records/B1-001/record.json
```

## 安全与保密

- 真实客户材料与记录默认放在仓库**外**，或放在仓库根的 `benchmark/records/`
  （该目录已被 `.gitignore` 排除），不要提交客户原文；
- `snapshot-project.py` 建议使用 **viewer 只读账号** token；脚本只发 GET；
- 两个 Python 脚本仅使用标准库，Python 3.10+ 可直接运行。
