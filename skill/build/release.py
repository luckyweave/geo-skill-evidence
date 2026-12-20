#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-command release (G-T06).

    python build/release.py --version X.Y.Z [--no-qa] [--skip-mall]

Steps:
  1. bump version in geo_core.py, site_audit.py, SKILL.md (all three must agree)
  2. run full QA (geo_audit.py qa) + consistency_check.py
  3. rebuild dist/geo-brand-visibility-audit-X.Y.Z.zip (top-level unique, depth<=3, no pyc/bak)
  4. compute sha256, write dist/SHA256SUMS-X.Y.Z.txt
  5. preflight: version/count agreement, no pycache, zip path style

Idempotence: running twice with the same version yields byte-identical zip
(the zip stores fixed timestamps derived from file content, not wall clock).
Standard library only, offline. Does NOT push to any remote (author decision).
"""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DIST_DIR = SKILL_DIR.parent / "dist"


def run(cmd, cwd=None):
    print("  $", " ".join(str(x) for x in cmd))
    r = subprocess.run([str(x) for x in cmd], cwd=cwd, capture_output=True, text=True)
    if r.stdout.strip():
        print(r.stdout.strip()[-1500:])
    if r.returncode != 0:
        print(r.stderr.strip()[-1500:], file=sys.stderr)
        raise SystemExit("release step failed (rc=%d): %s" % (r.returncode, cmd[0]))
    return r.stdout


def bump_version(version):
    targets = [
        (SKILL_DIR / "scripts" / "geo_core.py", r'(VERSION = ")[^"]+(")', r'\g<1>%s\g<2>' % version),
        (SKILL_DIR / "scripts" / "site_audit.py", r'(VERSION = ")[^"]+(")', r'\g<1>%s\g<2>' % version),
        (SKILL_DIR / "SKILL.md", r'(^version:\s*)[^\s]+', r'\g<1>%s' % version),
        # 只 bump 真正的版本锚点（第5行版本声明、第68行核对对象）；
        # 不匹配第9行历史描述「去掉「对应技能 1.1.2」的版本绑定」，避免改写历史。
        (SKILL_DIR / "tests" / "trigger-cases.md", r'(版本：\d+\.\d+（对应技能\s*)[0-9]+\.[0-9]+\.[0-9]+', r'\g<1>%s' % version),
        (SKILL_DIR / "tests" / "trigger-cases.md", r'(当前 description（技能\s*)[0-9]+\.[0-9]+\.[0-9]+', r'\g<1>%s' % version),
        (SKILL_DIR / "trigger-test-evidence" / "2026-12-20" / "static-coverage.md",
         r'(技能\s*)[0-9]+\.[0-9]+\.[0-9]+', r'\g<1>%s' % version),
    ]
    for path, pat, repl in targets:
        if not path.exists():
            print("  skip (missing)", path.relative_to(SKILL_DIR))
            continue
        s = path.read_text(encoding="utf-8")
        # trigger-cases has one anchored version; static-coverage may have several
        count = 1 if "static-coverage" in str(path) else 0
        s2, n = re.subn(pat, repl, s, count=count, flags=re.M)
        if n == 0:
            raise SystemExit("version bump: no match in %s (pattern %s)" % (path.name, pat))
        if s2 != s:
            path.write_text(s2, encoding="utf-8", newline="")
            print("  bumped", path.relative_to(SKILL_DIR), "(%d match)" % n)
        else:
            print("  already", path.relative_to(SKILL_DIR), "=", version)


def clean_pycache():
    for p in SKILL_DIR.rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)


def build_zip(version):
    out = DIST_DIR / ("geo-brand-visibility-audit-%s.zip" % version)
    files = []
    for root, dirs, fs in __import__("os").walk(SKILL_DIR):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", "build")]
        for f in fs:
            if f.endswith((".pyc", ".bak")) or "pre-split" in f:
                continue
            files.append(Path(root) / f)
    files.sort()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            arc = f.relative_to(SKILL_DIR.parent).as_posix()
            info = zipfile.ZipInfo(arc, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, f.read_bytes())
    # preflight
    names = zipfile.ZipFile(out).namelist()
    assert all("\\" not in n for n in names), "backslash path"
    assert not any("__pycache__" in n or n.endswith(".pyc") for n in names), "pyc in zip"
    assert max(n.count("/") for n in names) <= 3, "depth > 3"
    top = set(n.split("/")[0] for n in names)
    assert len(top) == 1, "top-level not unique: %s" % top
    assert "geo-brand-visibility-audit/SKILL.md" in names, "SKILL.md missing"
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    sums = DIST_DIR / ("SHA256SUMS-%s.txt" % version)
    sums.write_text("%s  %s\n" % (sha, out.name), encoding="utf-8")
    print("  zip: %s (%d files, %d KB)" % (out.name, len(names), out.stat().st_size // 1024))
    print("  sha256: %s" % sha)
    return out, sha


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True, help="target version X.Y.Z")
    ap.add_argument("--no-qa", action="store_true", help="skip QA (not recommended)")
    args = ap.parse_args()
    v = args.version
    if not re.match(r"^\d+\.\d+\.\d+$", v):
        raise SystemExit("version must be X.Y.Z")
    print("RELEASE", v)
    print("[1/5] bump version")
    bump_version(v)
    clean_pycache()
    if not args.no_qa:
        print("[2/5] QA + consistency")
        run([sys.executable, SKILL_DIR / "scripts" / "geo_audit.py", "qa"], cwd=SKILL_DIR)
        run([sys.executable, SKILL_DIR / "scripts" / "site_audit.py", "--selftest"], cwd=SKILL_DIR)
        run([sys.executable, SKILL_DIR / "scripts" / "consistency_check.py", "--dir", SKILL_DIR], cwd=SKILL_DIR)
    else:
        print("[2/5] QA skipped (--no-qa)")
    print("[3/5] build zip + sha256")
    build_zip(v)
    print("[4/5] verify version agreement")
    run([sys.executable, SKILL_DIR / "scripts" / "geo_audit.py", "version"], cwd=SKILL_DIR)
    print("[5/5] done (no git push; CHANGELOG/mall package are manual)")
    print("RELEASE OK:", v)


if __name__ == "__main__":
    main()
