"""从 package-lock.json 提取完整生产依赖树并附上许可信息。"""
import io
import json
import os

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = str(ROOT / "frontend")
lock = json.load(io.open(os.path.join(BASE, "package-lock.json"), encoding="utf-8"))
pkgs = lock.get("packages", {})

rows = []
for path, info in pkgs.items():
    if not path.startswith("node_modules/"):
        continue
    if info.get("dev") is True:
        continue
    if info.get("optional") is True and not info.get("version"):
        continue
    name = info.get("name") or path.split("node_modules/")[-1]
    if not name:
        continue
    # 从本地 node_modules 读许可字段
    pj = os.path.join(BASE, path.replace("/", os.sep), "package.json")
    lic = ""
    if os.path.exists(pj):
        try:
            p = json.load(io.open(pj, encoding="utf-8"))
            l = p.get("license")
            if isinstance(l, str):
                lic = l
            elif isinstance(l, dict):
                lic = l.get("type", "")
            elif isinstance(p.get("licenses"), list):
                lic = " OR ".join(x.get("type", "") for x in p["licenses"])
        except Exception:
            pass
    rows.append({"name": name, "version": info.get("version", ""), "license": lic or "(未声明)"})

rows.sort(key=lambda r: (r["license"], r["name"].lower()))
out_path = ROOT / ".tmp" / "license-audit" / "frontend-prod-deps.json"
out_path.parent.mkdir(parents=True, exist_ok=True)
out = str(out_path)
json.dump(rows, io.open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

from collections import Counter

print(f"生产依赖总数: {len(rows)}")
c = Counter(r["license"] for r in rows)
for k, v in c.most_common(15):
    print(f"  {v:>3}  {k[:60]}")
print("\n=== 需在声明中特别说明的许可 ===")
for r in rows:
    l = r["license"].lower()
    if any(k in l for k in ["gpl", "mpl", "cc-by", "eupl", "unlicense", "wtfpl", "cc0"]):
        print(f"  {r['name']:<34} {r['version']:<12} {r['license']}")
