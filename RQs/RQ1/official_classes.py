"""Which classes in DSH's official packages are service classes: classes whose instance becomes ctx.<service>.

A bundle that extends one of these classes provides that service under the parent's name (e.g.
`class X extends CompactionEngine` provides ctx.compaction). A bundle that extends another official class (e.g.
LlmAdapter, a base for model adapters that register into ctx.llm) does not.

Source: the built code of the official packages of the DSH release in ~/dsh-sandbox (0.2.1-rc.2, one release
candidate before the end-of-collection commit d02ea37 / 0.2.1-rc.3).
  direct     a class whose body calls super(ctx, '<service>')
  inherited  a class that extends a service class (followed until nothing changes)
Exported aliases (`export { A as B }`) are added under both names.
Output: data/official_service_classes.csv (package, class, service, how)
"""

import csv
import re
from pathlib import Path

NM = Path.home() / "dsh-sandbox" / "app" / "node_modules" / "@deepseek-ai"
OUT = Path(__file__).resolve().parent / "data" / "official_service_classes.csv"
CLASS = re.compile(r"\bclass\s+(\w+)(?:\s+extends\s+([\w.]+))?|\b(\w+)\s*=\s*class(?:\s+(?!extends\b)\w+)?(?:\s+extends\s+([\w.]+))?")
SUPER = re.compile(r"\bsuper\(\s*(?:ctx|context|parent)\s*,\s*['\"](\w+)['\"]")
ALIAS = re.compile(r"export\s*\{([^}]*)\}")

classes = {}      # (package, class) -> parent class name
service = {}      # class name -> service
where = {}        # class name -> package
aliases = []      # (package, local, exported)
for pkg in sorted(NM.iterdir()):
    for f in sorted((pkg / "lib").glob("*.js")) if (pkg / "lib").is_dir() else []:
        t = f.read_text(errors="replace")
        decls = [(m.start(), m.group(1) or m.group(3), m.group(2) or m.group(4)) for m in CLASS.finditer(t)]
        for _, name, parent in decls:
            classes[("@deepseek-ai/" + pkg.name, name)] = (parent or "").split(".")[-1]
            where.setdefault(name, "@deepseek-ai/" + pkg.name)
        for m in SUPER.finditer(t):
            before = [d for d in decls if d[0] < m.start()]
            if before:
                service.setdefault(before[-1][1], (m.group(1), "direct"))
        for block in ALIAS.findall(t):
            for part in block.split(","):
                if " as " in part:
                    a, b = (x.strip() for x in part.split(" as "))
                    aliases.append(("@deepseek-ai/" + pkg.name, a, b))

changed = True
while changed:
    changed = False
    for (pkg, name), parent in classes.items():
        if name not in service and parent in service:
            service[name] = (service[parent][0], "inherited")
            changed = True

rows = [{"package": where[c], "class": c, "service": s, "how": how} for c, (s, how) in service.items() if c in where]
for pkg, a, b in aliases:
    if a in service and b not in service:
        rows.append({"package": pkg, "class": b, "service": service[a][0], "how": service[a][1] + " (alias)"})
rows.sort(key=lambda r: (r["service"], r["class"]))
with open(OUT, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["package", "class", "service", "how"])
    w.writeheader()
    w.writerows(rows)
print(f"{len(rows)} service classes for {len({r['service'] for r in rows})} services -> {OUT}")
