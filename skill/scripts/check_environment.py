#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only environment check for geo-brand-visibility-audit (no network, no writes).

Prints one JSON object:
    {"status": "ready|needs_setup|unavailable", "python": "3.x.y", "skill_version": "...",
     "rubric_version": "...", "checks": [{"id", "ok", "detail"}]}

Exit codes: 0 ready / 1 needs_setup or unavailable / 2 unexpected checker error.
"""
import json
import sys
from pathlib import Path

MIN_PY = (3, 8)
SKILL_DIR = Path(__file__).resolve().parent.parent
REQUIRED_FILES = [
    "SKILL.md",
    "data/rubric.json",
    "scripts/geo_audit.py",
    "scripts/geo_core.py",
    "scripts/geo_report.py",
    "scripts/evidence_chain.py",
    "scripts/deliver_pack.py",
    "scripts/site_audit.py",
    "references/methodology.md",
    "references/qa-checklist.md",
    "templates/client_profile.template.json",
]


def main():
    # 强制 stdout 以 UTF-8 输出：Windows runner / 非 UTF-8 locale 下，中文 detail
    # 会因控制台编码（如 cp1252）抛 UnicodeEncodeError（E-ENV-CHECK，rc=2）。
    # reconfigure 自 Python 3.7 可用，与本脚本 3.8 下限一致；不支持时静默跳过。
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    checks = []
    py_ok = sys.version_info[:2] >= MIN_PY
    checks.append({
        "id": "python-38", "ok": py_ok,
        "detail": "Python %d.%d.%d%s" % (sys.version_info[0], sys.version_info[1], sys.version_info[2],
                                          "" if py_ok else "（需 3.8 及以上，请按 python.org 官方指引安装）"),
    })
    missing = [r for r in REQUIRED_FILES if not (SKILL_DIR / r).is_file()]
    checks.append({"id": "skill-files", "ok": not missing,
                   "detail": "齐全（%d 项）" % len(REQUIRED_FILES) if not missing else "缺少：" + "、".join(missing)})
    rubric_version = None
    try:
        rubric = json.loads((SKILL_DIR / "data" / "rubric.json").read_text(encoding="utf-8-sig"))
        ok = isinstance(rubric, dict) and bool(rubric.get("rubric_version")) and isinstance(rubric.get("dimensions"), list) \
            and sum(d.get("weight", 0) for d in rubric["dimensions"] if isinstance(d, dict)) == 100
        rubric_version = rubric.get("rubric_version") if isinstance(rubric, dict) else None
        checks.append({"id": "rubric-load", "ok": bool(ok),
                       "detail": "rubric_version=%s，权重合计 100" % rubric_version if ok else "data/rubric.json 结构不合法（版本缺失或权重合计≠100）"})
    except Exception as e:
        checks.append({"id": "rubric-load", "ok": False, "detail": "无法解析 data/rubric.json：%s" % e})

    if not py_ok:
        status = "unavailable"
    elif not all(c["ok"] for c in checks):
        status = "needs_setup"
    else:
        status = "ready"
    skill_version = None
    try:
        md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        for line in md.splitlines():
            if line.startswith("version:"):
                skill_version = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    print(json.dumps({"status": status, "python": "%d.%d.%d" % sys.version_info[:3], "skill_version": skill_version,
                      "rubric_version": rubric_version, "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if status == "ready" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # pragma: no cover
        print("ERROR [E-ENV-CHECK] %s" % e, file=sys.stderr)
        sys.exit(2)
