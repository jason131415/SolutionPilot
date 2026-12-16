// 扫描 Next.js standalone 产物内实际分发的 node_modules，提取许可信息（在容器内运行）
const fs = require("fs");
const path = require("path");

const ROOT = "/app/node_modules";
const seen = new Map();

function addPkg(dir) {
  const pj = path.join(dir, "package.json");
  if (!fs.existsSync(pj)) return;
  try {
    const p = JSON.parse(fs.readFileSync(pj, "utf-8"));
    if (!p.name) return;
    const lic =
      typeof p.license === "string"
        ? p.license
        : p.license && p.license.type
          ? p.license.type
          : Array.isArray(p.licenses)
            ? p.licenses.map((l) => l.type).join(" OR ")
            : "";
    const key = `${p.name}@${p.version}`;
    if (!seen.has(key)) {
      seen.set(key, {
        name: p.name,
        version: p.version,
        license: lic || "(未声明)",
        url: (p.repository && (p.repository.url || p.repository)) || p.homepage || "",
      });
    }
  } catch {
    /* 忽略无法解析的 package.json */
  }
}

function walk(dir, depth = 0) {
  if (depth > 6) return;
  let entries = [];
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return;
  }
  for (const e of entries) {
    if (!e.isDirectory() || e.name.startsWith(".")) continue;
    const full = path.join(dir, e.name);
    if (e.name.startsWith("@")) {
      for (const s of fs.readdirSync(full, { withFileTypes: true })) {
        if (s.isDirectory()) {
          addPkg(path.join(full, s.name));
          walk(path.join(full, s.name, "node_modules"), depth + 1);
        }
      }
    } else {
      addPkg(full);
      walk(path.join(full, "node_modules"), depth + 1);
    }
  }
}

walk(ROOT);
const rows = [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
console.log(JSON.stringify(rows, null, 2));
