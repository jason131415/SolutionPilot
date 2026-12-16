"""为未声明许可的前端包，从包内 LICENSE 文件识别许可类型。"""
import io
import json
import os
import re

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = str(ROOT / "frontend")
SRC = str(ROOT / ".tmp" / "license-audit" / "frontend-prod-deps.json")
lock = json.load(io.open(os.path.join(BASE, "package-lock.json"), encoding="utf-8"))

# 建立 name@version -> 目录 的映射
dir_map = {}
for path in lock.get("packages", {}):
    if not path.startswith("node_modules/"):
        continue
    pj = os.path.join(BASE, path.replace("/", os.sep), "package.json")
    if not os.path.exists(pj):
        continue
    try:
        p = json.load(io.open(pj, encoding="utf-8"))
        dir_map[f"{p.get('name')}@{p.get('version')}"] = os.path.join(BASE, path.replace("/", os.sep))
    except Exception:
        pass

PATTERNS = [
    (r"Permission is hereby granted, free of charge", "MIT"),
    (r"Apache License\s*,?\s*Version 2\.0|Licensed under the Apache License, Version 2\.0", "Apache-2.0"),
    (r"Redistribution and use in source and binary forms", "BSD"),
    (r"Permission to use, copy, modify, and(/or)? distribute this software", "ISC"),
    (r"This is free and unencumbered software released into the public domain", "Unlicense"),
    (r"Creative Commons", "CC"),
    (r"Mozilla Public License", "MPL-2.0"),
    (r"GNU LESSER GENERAL PUBLIC LICENSE", "LGPL"),
    (r"GNU GENERAL PUBLIC LICENSE", "GPL"),
]


def detect(directory: str) -> str:
    try:
        entries = os.listdir(directory)
    except Exception:
        return ""
    for name in entries:
        if re.match(r"^(LICEN[CS]E|COPYING)", name, re.I):
            try:
                text = io.open(os.path.join(directory, name), encoding="utf-8", errors="ignore").read()
            except Exception:
                continue
            for pat, label in PATTERNS:
                if re.search(pat, text, re.I):
                    return label
            head = " ".join(text.split())[:80]
            return f"见包内 {name}（{head}…）"
    return ""


rows = json.load(io.open(SRC, encoding="utf-8"))
fixed = 0
for r in rows:
    if r["license"] in ("(未声明)", ""):
        d = dir_map.get(f"{r['name']}@{r['version']}")
        got = detect(d) if d else ""
        r["license"] = got or "(未提供许可文件)"
        if got:
            fixed += 1

json.dump(rows, io.open(SRC, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

from collections import Counter

print(f"补全 {fixed} 个")
print("仍无法识别:", [f"{r['name']}@{r['version']}" for r in rows if r["license"] == "(未提供许可文件)"])
print()
c = Counter(r["license"] for r in rows)
for k, v in c.most_common(10):
    print(f"  {v:>3}  {k[:60]}")
