"""Every service DSH's own code provides at the end-of-collection commit, host and client side, with the packages
that provide it. The capability catalog (official_services.csv, 99) lists only host services; the browser client
provides its own (slots, layout, locale, configForms, ...). Read from the full clone of deepseek-harness
(~/dsh-src/deepseek-harness-full): super(ctx, 'x') / .provide('x') in packages/ and apps/ TypeScript.
side: client when every providing package is a client package (packages/client/*, or a package whose package.json
has dsh.client and no host entry), host otherwise. role: from the catalog when listed.
Output: data/official_services_full.csv (service, side, role, packages)."""

import collections as C
import csv
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "dsh-src" / "deepseek-harness-full"
COMMIT = "d02ea370ee15556a643207eeb21810c29ca8c437"
PAT = r"""super\(\s*(ctx|context|parent)\s*,\s*['"][A-Za-z0-9_]+['"]|\.provide\(\s*['"][A-Za-z0-9_]+['"]"""
git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True).stdout

pkgs = C.defaultdict(set)
for line in git("grep", "-nE", PAT, COMMIT, "--", "packages/*.ts", "packages/*.tsx", "apps/*.ts", "apps/*.tsx").splitlines():
    path = line.split(":", 2)[1]
    if re.search(r"(^|/)(test|tests|__tests__|fixtures?)/|\.test\.|\.spec\.|/test-support/", path):
        continue
    parts = path.split("/")
    pkg = "/".join(parts[:3]) if parts[0] == "packages" else "/".join(parts[:2])
    for s in re.findall(r"""(?:super\(\s*\w+\s*,\s*|\.provide\(\s*)['"]([A-Za-z0-9_]+)['"]""", line):
        pkgs[s].add(pkg)


def client_pkg(p):
    if p.startswith("packages/client/") or "/client-" in p or p.endswith("-client"):
        return True
    try:
        j = json.loads(git("show", f"{COMMIT}:{p}/package.json"))
    except json.JSONDecodeError:
        return False
    d = j.get("dsh", {})
    return bool(d.get("client")) and "." not in (j.get("exports") or {})


ROLE = {r["service"]: r["role"] for r in csv.DictReader(open(HERE / "data" / "official_services.csv"))}
isc = {p: client_pkg(p) for p in {p for v in pkgs.values() for p in v}}
with open(HERE / "data" / "official_services_full.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["service", "side", "role", "packages"])
    for s in sorted(pkgs):
        side = "client" if all(isc[p] for p in pkgs[s]) else "host"
        w.writerow([s, side, ROLE.get(s, ""), " ".join(sorted(pkgs[s]))])
n = C.Counter("client" if all(isc[p] for p in v) else "host" for v in pkgs.values())
print(len(pkgs), "services", dict(n), "| in catalog", sum(s in ROLE for s in pkgs), "| catalog not found",
      sorted(set(ROLE) - set(pkgs)))
