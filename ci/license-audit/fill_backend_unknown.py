"""为后端 metadata 未声明许可的包，从 .venv 的 dist-info 内 LICENSE 文件识别许可类型。

上游：scan_backend.py 输出 backend-licenses.json；本脚本就地补全 license 字段，
再交给 gen_notices.py 生成 THIRD_PARTY_NOTICES.md。
"""
import glob
import io
import json
import os
import re

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = str(ROOT / "backend" / ".venv" / "Lib" / "site-packages")
SRC = str(ROOT / ".tmp" / "license-audit" / "backend-licenses.json")

# name(小写)@version -> dist-info 目录
dist_map = {}
for d in glob.glob(os.path.join(SITE, "*.dist-info")):
    meta = os.path.join(d, "METADATA")
    if not os.path.exists(meta):
        continue
    name = version = None
    for line in io.open(meta, encoding="utf-8", errors="ignore"):
        if line.startswith("Name: "):
            name = line[6:].strip().lower()
        elif line.startswith("Version: "):
            version = line[9:].strip()
            break
    if name and version:
        dist_map[f"{name}@{version}"] = d

PATTERNS = [
    (r"Permission is hereby granted, free of charge", "MIT"),
    (r"Apache License\s*,?\s*Version 2\.0|Licensed under the Apache License, Version 2\.0", "Apache-2.0"),
    (r"Redistribution and use in source and binary forms[\s\S]*?Neither the name", "BSD-3-Clause"),
    (r"Redistribution and use in source and binary forms", "BSD-2-Clause"),
    (r"Permission to use, copy, modify, and(/or)? distribute this software", "ISC"),
    (r"This is free and unencumbered software released into the public domain", "Unlicense"),
    (r"Creative Commons", "CC"),
    (r"Mozilla Public License", "MPL-2.0"),
    (r"GNU LESSER GENERAL PUBLIC LICENSE", "LGPL"),
    (r"GNU GENERAL PUBLIC LICENSE", "GPL"),
]


# 个别包的 LICENSE 文本与版本化许可名之间的已知对应（公开声明）
SPECIAL = {
    "packaging": "Apache-2.0 OR BSD-2-Clause",   # LICENSE: either of Apache-2.0 / BSD-2-Clause
    "psycopg": "LGPL-3.0-only",                  # GNU LESSER GPL Version 3
    "psycopg-binary": "LGPL-3.0-only",
}


def detect_license(directory: str) -> str:
    for root, _, files in os.walk(directory):
        for f in files:
            if re.match(r"^(LICEN[CS]E|COPYING)", f, re.I):
                try:
                    text = io.open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
                except Exception:
                    continue
                for pat, label in PATTERNS:
                    if re.search(pat, text, re.I):
                        return label
                head = " ".join(text.split())[:80]
                return f"见包内 {f}（{head}…）"
    return ""


rows = json.load(io.open(SRC, encoding="utf-8"))
fixed = 0
for r in rows:
    if r["name"].lower() in SPECIAL:
        r["license"] = SPECIAL[r["name"].lower()]
        fixed += 1
        continue
    if (r.get("license") or "").strip() or (r.get("license_classifiers") or []):
        continue
    d = dist_map.get(f"{r['name'].lower()}@{r['version']}")
    got = detect_license(d) if d else ""
    r["license"] = got or "(未提供许可文件)"
    if got:
        fixed += 1

json.dump(rows, io.open(SRC, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

from collections import Counter

c = Counter(r["license"] for r in rows)
print(f"后端补全 {fixed} 个；仍无法识别 {sum(1 for r in rows if r['license'] == '(未提供许可文件)')} 个")
for k, v in c.most_common(12):
    print(f"  {v:>3}  {k[:60]}")
