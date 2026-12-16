"""生成 THIRD_PARTY_NOTICES.md —— 交付目标 linux/amd64。"""
import io
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TMP = ROOT / ".tmp" / "license-audit"
OUT = ROOT / "THIRD_PARTY_NOTICES.md"

backend = json.load(io.open(TMP / "backend-licenses.json", encoding="utf-8"))
frontend = json.load(io.open(TMP / "frontend-prod-deps.json", encoding="utf-8"))

LICENSE_ALIASES = {
    "MIT License": "MIT",
    "MIT license": "MIT",
    "Apache Software License": "Apache-2.0",
    "Apache License 2.0": "Apache-2.0",
    "Apache 2.0": "Apache-2.0",
    "Apache License": "Apache-2.0",
    "BSD License": "BSD-3-Clause",
    "BSD-3-Clause License": "BSD-3-Clause",
    "BSD license (see license.txt for details), Copyright (c) 2000-2025, ReportLab Inc.": "BSD-3-Clause",
    "ISC License (ISCL)": "ISC",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "MIT AND PSF-2.0": "MIT AND PSF-2.0",
    "PSFL": "PSF-2.0",
    "The Unlicense (Unlicense)": "Unlicense",
}


def norm(lic: str) -> str:
    lic = (lic or "").strip()
    # 多行原始许可文本（如 Apache License 全文）归一为许可名
    if lic.startswith("Apache License"):
        return "Apache-2.0"
    return LICENSE_ALIASES.get(lic, lic) or "(未声明)"


def is_platform_binary(name: str) -> bool:
    return name.startswith("@img/sharp") or name.startswith("@next/swc")


def keep_for_linux(name: str) -> bool:
    """非 linux 目标的平台二进制不会进入 linux/amd64 镜像。"""
    if not is_platform_binary(name):
        return True
    return "linux" in name


def platform_license(name: str, lic: str) -> str:
    if lic and lic != "(未提供许可文件)":
        return norm(lic)
    # 平台二进制不携带 LICENSE 文件，许可继承自父包
    if "libvips" in name:
        return "LGPL-3.0-or-later"
    if name.startswith("@img/sharp"):
        return "Apache-2.0"
    if name.startswith("@next/swc"):
        return "MIT"
    return "(未声明)"


fe_rows = []
for r in frontend:
    if not keep_for_linux(r["name"]):
        continue
    fe_rows.append({
        "name": r["name"],
        "version": r["version"],
        "license": platform_license(r["name"], r["license"]),
        "ecosystem": "npm",
    })

# 本地 venv 的孤立包：不在 requirements.txt 依赖树内，也不进交付镜像（实测 Required-by 为空）
EXCLUDE_BACKEND = {"pymupdf", "mdurl", "pip-licenses"}

# scan_backend.py 输出小写字段（name/version/license/license_classifiers/url）；
# license 为空时回退到 License-Classifier（如 "License :: OSI Approved :: MIT License"）。
def backend_license(r: dict) -> str:
    lic = (r.get("license") or "").strip()
    if lic:
        return lic
    clf = r.get("license_classifiers") or []
    if clf:
        return clf[0].split("::")[-1].strip()
    return ""


be_rows = [
    {"name": r["name"], "version": r["version"], "license": norm(backend_license(r)), "ecosystem": "PyPI"}
    for r in backend
    if r["name"].lower() not in EXCLUDE_BACKEND
]

all_rows = be_rows + fe_rows
by_license = defaultdict(list)
for r in all_rows:
    by_license[r["license"]].append(r)


def sort_key(item):
    lic, rows = item
    if lic == "MIT":
        return (0, lic)
    if lic == "Apache-2.0":
        return (1, lic)
    if lic.startswith("BSD") or lic == "ISC":
        return (2, lic)
    if "LGPL" in lic or "MPL" in lic or "GPL" in lic:
        return (3, lic)
    return (4, lic)


lines = [
    "# 第三方组件许可声明（THIRD_PARTY_NOTICES）",
    "",
    "本软件 SolutionPilot 采用 **MIT 开源协议**发布（见 [`LICENSE`](LICENSE)）。软件内含下列第三方开源组件，",
    "这些组件由其各自作者授权，**独立适用其原有许可条款**。",
    "",
    "## 范围说明",
    "",
    f"- **交付目标**：Linux / amd64（Docker 镜像）。仅该平台实际分发的组件被列入。",
    f"- **后端**：Python 包 {len(be_rows)} 个，按 `backend/requirements.txt` 安装（含传递依赖）。",
    f"- **前端**：npm 包 {len(fe_rows)} 个 —— `package.json` 生产依赖及其传递依赖（`package-lock.json` 中 `dev != true`），",
    "  以及 Next.js standalone 产物中追踪到的运行时依赖。构建期与开发工具链（devDependencies）不随交付物分发，未列入。",
    f"- 合计 **{len(all_rows)}** 个组件。",
    "",
    "## 需特别履行的许可义务",
    "",
    "| 组件 | 许可 | 义务 |",
    "|---|---|---|",
]

obligations = [
    ("psycopg / psycopg-binary（PyPI）", "LGPL-3.0-only",
     "以库形式被 Python 动态导入（非静态链接）。需向接收方提供该组件源码或获取途径，并允许其替换该库。"),
    ("sharp-libvips（npm / @img/*）", "LGPL-3.0-or-later",
     "libvips 作为独立共享库被 sharp 调用。需向接收方提供该组件源码或获取途径，并允许其替换。"),
    ("certifi / pathspec（PyPI）", "MPL-2.0",
     "文件级 copyleft。未修改其源文件，无需开源本软件；需保留其许可声明。"),
    ("caniuse-lite（npm）", "CC-BY-4.0",
     "需署名。本文件即履行署名义务。"),
]
for name, lic, duty in obligations:
    lines.append(f"| {name} | {lic} | {duty} |")

lines += [
    "",
    "> 上述 LGPL 组件的源码可从其官方开源仓库获取（PyPI: `psycopg`；npm: `@img/sharp-libvips-*`），",
    "> 也可按组件名在 pypi.org / npmjs.com 检索。",
    "",
]

for lic, rows in sorted(by_license.items(), key=sort_key):
    rows.sort(key=lambda r: r["name"].lower())
    lines.append(f"## {lic}（{len(rows)} 个）")
    lines.append("")
    lines.append("| 组件 | 版本 | 来源 |")
    lines.append("|---|---|---|")
    for r in rows:
        eco = "PyPI" if r["ecosystem"] == "PyPI" else "npm"
        lines.append(f"| `{r['name']}` | {r['version']} | {eco} |")
    lines.append("")

lines += [
    "---",
    "",
    "## 维护说明",
    "",
    "本文件由依赖扫描生成，**应在依赖变更后重新生成**：",
    "",
    "```bash",
    "# 后端（在 backend/.venv 内）",
    "python -m piplicenses --format=json --with-urls",
    "# 前端（解析 package-lock.json 生产依赖 + 镜像内 standalone 实际依赖）",
    "```",
    "",
    "许可全文：各组件完整许可文本见其包内 LICENSE 文件，或对应官方仓库。",
    "对于本文件可能存在的识别偏差（例如包内未声明许可、双许可情形），以组件官方仓库的声明为准。",
    "",
]

io.open(OUT, "w", encoding="utf-8").write("\n".join(lines))
print(f"已生成 THIRD_PARTY_NOTICES.md：后端 {len(be_rows)} + 前端 {len(fe_rows)} = {len(all_rows)} 个组件")
print("许可分组:")
for lic, rows in sorted(by_license.items(), key=sort_key):
    print(f"  {len(rows):>3}  {lic}")
