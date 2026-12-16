"""扫描后端已安装依赖的许可信息（在 backend/.venv 内运行）。"""
import importlib.metadata as md
import json

rows = []
for dist in md.distributions():
    meta = dist.metadata
    if meta is None:
        continue
    name = meta.get("Name")
    if not name:
        continue
    lic = (meta.get("License") or "").strip()
    classifiers = meta.get_all("Classifier") or []
    from_clf = [c.split("::")[-1].strip() for c in classifiers if c.startswith("License")]
    home = meta.get("Home-page") or ""
    for u in meta.get_all("Project-URL") or []:
        if u.lower().startswith(("homepage", "repository", "source")):
            home = home or u.split(",", 1)[-1].strip()
            break
    rows.append({
        "name": name,
        "version": dist.version,
        "license": lic[:120] or (from_clf[0] if from_clf else ""),
        "license_classifiers": from_clf,
        "url": home,
    })

rows.sort(key=lambda r: r["name"].lower())
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / ".tmp" / "license-audit" / "backend-licenses.json"
OUT.parent.mkdir(parents=True, exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(rows, f, ensure_ascii=False, indent=2)

print(f"共 {len(rows)} 个包")
unknown = [r["name"] for r in rows if not r["license"] and not r["license_classifiers"]]
print(f"许可未知: {len(unknown)} → {', '.join(unknown[:12])}")
