#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GEO audit evidence chain: deterministic sealing and independent verification.

Standard library only. No network. No timestamps. Same input -> byte-identical output.

Chain file: <client_dir>/evidence_chain.json
Verify:     python geo_audit.py verify --dir <client_dir>  -> <client_dir>/verify_result.json

What the chain proves:
    the answer rows (answers.csv) and attachments (artifacts/) that the report was
    built from are byte-for-byte the ones sealed when analyze ran.
What it does NOT prove:
    that a platform really produced the answer text, that an attachment content is
    authentic, or that any platform will cite/recommend the brand. It is a tamper
    evidence seal for the audit file set, not a platform-side attestation.
"""
import csv
import hashlib
import json
import re
from pathlib import Path

CHAIN_VERSION = "1.0.0"
CHAIN_SCHEMA = "geo-audit-evidence-chain/v1"
CHAIN_RULE_ID = "geo-evidence-chain/1"
CHAIN_FILE = "evidence_chain.json"
VERIFY_FILE = "verify_result.json"
ARTIFACTS_DIR = "artifacts"

# Fields of an answers.csv row that are sealed into the per-row hash.
ANSWER_CHAIN_FIELDS = [
    "answer_id", "query_id", "engine", "round", "sampled_at", "answer_text",
    "cited_urls", "source_capture", "screenshot_note", "operator_note",
]

# Projection of an entry used by chain_digest (all other fields are informational).
ENTRY_PROJECTION = [
    "answer_id", "query_id", "engine", "round", "sampled_at", "source_capture",
    "answer_sha256", "artifact_ref", "artifact_sha256",
]

META_PROJECTION = ["client_id", "brand", "is_demo", "rubric_sha256", "valid_runs"]

DIGEST_RULE = {
    "rule_id": CHAIN_RULE_ID,
    "algorithm": "sha256",
    "encoding": "utf-8, no BOM, no trailing newline",
    "canonicalization": "json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))",
    "hashed_object": "{chain_version, meta: meta_projection, entries: sorted by answer_id, artifacts: sorted by ref}",
    "meta_projection": META_PROJECTION,
    "entry_projection": ENTRY_PROJECTION,
    "artifact_projection": ["ref", "sha256", "bytes"],
}

DISCLAIMER = (
    "证据链仅证明交付时的回答记录与附件同封存时逐字节一致，用于发现事后改动；"
    "不证明平台回答内容真实、完整，不证明附件内容真实，也不代表任何 AI 平台会引用或推荐品牌。"
)


class ChainError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------
# Canonicalization & hashing
# --------------------------------------------------------------------------
def canonical_json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_text_lf(value):
    """Normalize line endings and strip BOM; keep everything else byte-faithful."""
    s = "" if value is None else str(value)
    if s.startswith("\ufeff"):
        s = s[1:]
    return s.replace("\r\n", "\n").replace("\r", "\n")


def answer_payload(row):
    payload = {}
    for k in ANSWER_CHAIN_FIELDS:
        v = row.get(k, "")
        payload[k] = norm_text_lf(v).strip() if k in ("answer_id", "query_id", "engine", "round", "sampled_at", "source_capture") else norm_text_lf(v)
    return payload


def answer_sha256(row):
    return sha256_text(canonical_json(answer_payload(row)))


# --------------------------------------------------------------------------
# Reading inputs
# --------------------------------------------------------------------------
def read_answers(outdir):
    path = Path(outdir) / "answers.csv"
    if not path.is_file():
        raise ChainError("E-CHAIN-INPUT", "缺少 answers.csv：%s" % path.name)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = [dict(r) for r in csv.DictReader(f)]
    return rows


def list_artifacts(outdir):
    """All regular files under <outdir>/artifacts, sorted by POSIX relative ref."""
    base = Path(outdir)
    root = base / ARTIFACTS_DIR
    items = []
    if root.is_dir():
        for p in sorted(root.rglob("*"), key=lambda x: x.relative_to(base).as_posix()):
            if p.is_file():
                ref = p.relative_to(base).as_posix()
                items.append({"ref": ref, "sha256": sha256_file(p), "bytes": p.stat().st_size})
    return items


# --------------------------------------------------------------------------
# Seal
# --------------------------------------------------------------------------
def compute_chain_digest(chain):
    entries = sorted(chain.get("entries") or [], key=lambda e: str(e.get("answer_id")))
    meta = chain.get("meta") or {}
    artifacts = sorted(chain.get("artifacts") or [], key=lambda a: str(a.get("ref")))
    root = {
        "chain_version": chain.get("chain_version"),
        "meta": {k: meta.get(k) for k in META_PROJECTION},
        "entries": [{k: e.get(k) for k in ENTRY_PROJECTION} for e in entries],
        "artifacts": [{"ref": a.get("ref"), "sha256": a.get("sha256"), "bytes": a.get("bytes")} for a in artifacts],
    }
    return sha256_text(canonical_json(root))


def build_chain(outdir, profile, rows, meta_extra=None):
    """Build the chain dict from answers rows and artifacts on disk."""
    outdir = Path(outdir)
    artifacts = list_artifacts(outdir)
    by_name = {}
    for a in artifacts:
        by_name.setdefault(a["ref"].split("/")[-1], []).append(a)
    art_by_ref = {a["ref"]: a for a in artifacts}

    entries = []
    for row in sorted(rows, key=lambda r: str(r.get("answer_id") or "")):
        note = (row.get("screenshot_note") or "").strip()
        artifact_ref = None
        artifact_sha = None
        if note:
            cand = by_name.get(note) or by_name.get(note.split("/")[-1])
            if cand and len(cand) == 1:
                artifact_ref = cand[0]["ref"]
                artifact_sha = cand[0]["sha256"]
        entries.append({
            "answer_id": (row.get("answer_id") or "").strip(),
            "query_id": (row.get("query_id") or "").strip(),
            "engine": (row.get("engine") or "").strip(),
            "round": (row.get("round") or "").strip(),
            "sampled_at": (row.get("sampled_at") or "").strip(),
            "source_capture": (row.get("source_capture") or "").strip().lower(),
            "answer_sha256": answer_sha256(row),
            "answer_chars": len(norm_text_lf(row.get("answer_text") or "").strip()),
            "artifact_ref": artifact_ref,
            "artifact_sha256": artifact_sha,
        })

    brand = ((profile or {}).get("brand") or {}).get("name") or ""
    meta = {
        "skill_version": "",
        "rubric_version": "",
        "rubric_sha256": "",
        "client_id": str((profile or {}).get("client_id") or "demo"),
        "brand": str(brand),
        "is_demo": bool((profile or {}).get("is_demo")),
        "valid_runs": len(entries),
        "source_file": "answers.csv",
        "artifacts_dir": ARTIFACTS_DIR,
        "note": "逐条回答的 sha256 覆盖 answer_id/query_id/engine/round/sampled_at/answer_text/cited_urls/source_capture/screenshot_note/operator_note；artifacts/ 下每个文件单独哈希。",
    }
    if meta_extra:
        meta.update(meta_extra)

    chain = {
        "schema": CHAIN_SCHEMA,
        "chain_version": CHAIN_VERSION,
        "rule_id": CHAIN_RULE_ID,
        "meta": meta,
        "entries": entries,
        "artifacts": artifacts,
        "counts": {
            "entries": len(entries),
            "artifacts": len(artifacts),
            "bound_artifacts": sum(1 for e in entries if e.get("artifact_ref")),
            "captured": sum(1 for e in entries if e["source_capture"] == "captured"),
            "none": sum(1 for e in entries if e["source_capture"] == "none"),
            "missing": sum(1 for e in entries if e["source_capture"] == "missing"),
        },
        "digest_rule": DIGEST_RULE,
        "chain_digest": "",
    }
    chain["chain_digest"] = compute_chain_digest(chain)
    return chain


def write_chain(outdir, chain):
    path = Path(outdir) / CHAIN_FILE
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(chain, ensure_ascii=False, indent=2) + "\n")
    return path


# --------------------------------------------------------------------------
# Verify
# --------------------------------------------------------------------------
def _structure_problems(chain):
    probs = []
    if not isinstance(chain, dict):
        return ["顶层不是 JSON 对象"]
    if not isinstance(chain.get("chain_version"), str) or not chain.get("chain_version"):
        probs.append("chain_version 缺失或非字符串")
    rule = chain.get("digest_rule")
    if not isinstance(rule, dict) or rule.get("rule_id") != CHAIN_RULE_ID:
        probs.append("digest_rule.rule_id 应为 %s" % CHAIN_RULE_ID)
    dg = chain.get("chain_digest")
    if not isinstance(dg, str) or not re.match(r"^[0-9a-f]{64}$", dg):
        probs.append("chain_digest 不是 64 位小写十六进制")
    entries = chain.get("entries")
    if not isinstance(entries, list) or not entries:
        probs.append("entries 缺失或为空数组")
    else:
        seen = set()
        for i, e in enumerate(entries):
            if not isinstance(e, dict):
                probs.append("entries[%d] 不是对象" % i); continue
            aid = e.get("answer_id")
            if not isinstance(aid, str) or not aid.strip():
                probs.append("entries[%d].answer_id 缺失" % i)
            elif aid in seen:
                probs.append("entries[%d].answer_id 重复：%s" % (i, aid))
            else:
                seen.add(aid)
            h = e.get("answer_sha256")
            if not isinstance(h, str) or not re.match(r"^[0-9a-f]{64}$", h):
                probs.append("entries[%d].answer_sha256 非法" % i)
            ar = e.get("artifact_ref")
            if ar is not None and not isinstance(ar, str):
                probs.append("entries[%d].artifact_ref 类型非法" % i)
            asha = e.get("artifact_sha256")
            if asha is not None and (not isinstance(asha, str) or not re.match(r"^[0-9a-f]{64}$", asha)):
                probs.append("entries[%d].artifact_sha256 非法" % i)
    artifacts = chain.get("artifacts")
    if not isinstance(artifacts, list):
        probs.append("artifacts 缺失或不是数组")
    else:
        for i, a in enumerate(artifacts):
            if not isinstance(a, dict) or not isinstance(a.get("ref"), str) or not re.match(r"^[0-9a-f]{64}$", str(a.get("sha256"))):
                probs.append("artifacts[%d] 字段非法" % i)
    return probs


def verify(outdir):
    """Recompute everything from answers.csv + artifacts and compare with the sealed chain."""
    outdir = Path(outdir)
    result = {
        "schema": "geo-audit-verify-result/v1",
        "skill_version": "",
        "checked_file": CHAIN_FILE,
        "chain_version": None,
        "structure_ok": False,
        "digest": {"rule_id": CHAIN_RULE_ID, "expected": None, "computed": None, "ok": False},
        "ok": False,
        "reason_code": None,
        "structure_problems": [],
        "counts": {"entries": 0, "ok": 0, "hash_mismatch": 0, "missing_answer": 0,
                   "missing_artifact": 0, "artifact_mismatch": 0, "artifact_unsealed": 0, "unbound_rows": 0},
        "entry_results": [],
        "artifact_results": [],
        "summary_zh": "",
        "disclaimer": DISCLAIMER,
    }
    chain_path = outdir / CHAIN_FILE
    if not chain_path.is_file():
        raise ChainError("E-CHAIN-MISSING", "找不到 %s；请先运行 analyze 生成证据链" % CHAIN_FILE)
    try:
        chain = json.loads(chain_path.read_text(encoding="utf-8-sig"))
    except Exception as e:
        result["structure_problems"] = ["evidence_chain.json 无法解析：%s" % e]
        result["reason_code"] = "E-CHAIN-STRUCTURE"
        result["summary_zh"] = "证据链结构校验未通过：JSON 无法解析。"
        return result

    result["chain_version"] = chain.get("chain_version") if isinstance(chain, dict) else None
    probs = _structure_problems(chain)
    if probs:
        result["structure_problems"] = probs[:12]
        result["reason_code"] = "E-CHAIN-STRUCTURE"
        result["summary_zh"] = "证据链结构校验未通过（%d 项问题），未进入哈希复算；请从 analyze 重新生成证据链。" % len(probs)
        return result
    result["structure_ok"] = True

    expected = chain["chain_digest"]
    computed = compute_chain_digest(chain)
    result["digest"] = {"rule_id": CHAIN_RULE_ID, "expected": expected, "computed": computed, "ok": expected == computed}

    try:
        rows = read_answers(outdir)
    except ChainError:
        rows = []
    rows_by_id = {}
    dup_in_csv = set()
    for r in rows:
        aid = (r.get("answer_id") or "").strip()
        if aid in rows_by_id:
            dup_in_csv.add(aid)
        rows_by_id.setdefault(aid, r)

    cur_artifacts = list_artifacts(outdir)
    cur_art = {a["ref"]: a for a in cur_artifacts}
    sealed_refs = set()

    for e in sorted(chain["entries"], key=lambda x: str(x.get("answer_id"))):
        aid = e["answer_id"]
        sealed_refs.add(aid)
        er = {"answer_id": aid, "status": "ok", "expected_sha256": e["answer_sha256"],
              "actual_sha256": None, "message_zh": ""}
        row = rows_by_id.get(aid)
        if row is None:
            er["status"] = "missing-answer"
            er["message_zh"] = "answers.csv 中找不到该 answer_id（记录被删除或改名）"
            result["counts"]["missing_answer"] += 1
        else:
            actual = answer_sha256(row)
            er["actual_sha256"] = actual
            if aid in dup_in_csv:
                er["status"] = "hash-mismatch"
                er["message_zh"] = "answers.csv 中该 answer_id 出现多次，无法与封存记录一一对应"
                result["counts"]["hash_mismatch"] += 1
            elif actual != e["answer_sha256"]:
                er["status"] = "hash-mismatch"
                er["message_zh"] = "回答记录内容与封存哈希不一致（回答文本、引用 URL、时间或备注被改动）"
                result["counts"]["hash_mismatch"] += 1
            else:
                er["status"] = "ok"
                result["counts"]["ok"] += 1
        # bound artifact check
        if e.get("artifact_ref"):
            art = cur_art.get(e["artifact_ref"])
            if art is None:
                if er["status"] == "ok":
                    er["status"] = "missing-artifact"
                    er["message_zh"] = "绑定的附件不存在：%s" % e["artifact_ref"]
                result["counts"]["missing_artifact"] += 1
            elif art["sha256"] != e.get("artifact_sha256"):
                if er["status"] == "ok":
                    er["status"] = "artifact-mismatch"
                    er["message_zh"] = "绑定的附件内容与封存哈希不一致：%s" % e["artifact_ref"]
                result["counts"]["artifact_mismatch"] += 1
        result["entry_results"].append(er)

    unbound = sorted(aid for aid in rows_by_id if aid and aid not in sealed_refs)
    result["counts"]["unbound_rows"] = len(unbound)
    sealed_art = set()
    for a in sorted(chain.get("artifacts") or [], key=lambda x: str(x.get("ref"))):
        ref = a["ref"]
        sealed_art.add(ref)
        ar = {"ref": ref, "status": "ok", "expected_sha256": a["sha256"], "actual_sha256": None, "message_zh": ""}
        cur = cur_art.get(ref)
        if cur is None:
            ar["status"] = "missing"
            ar["message_zh"] = "附件文件不存在（被移动或删除）"
            result["counts"]["missing_artifact"] += 1
        else:
            ar["actual_sha256"] = cur["sha256"]
            if cur["sha256"] != a["sha256"]:
                ar["status"] = "mismatch"
                ar["message_zh"] = "附件内容与封存哈希不一致"
                result["counts"]["artifact_mismatch"] += 1
        result["artifact_results"].append(ar)
    for a in cur_artifacts:
        if a["ref"] not in sealed_art:
            result["artifact_results"].append({"ref": a["ref"], "status": "unsealed", "expected_sha256": None,
                                               "actual_sha256": a["sha256"], "message_zh": "封存后新增的附件，未纳入证据链"})
            result["counts"]["artifact_unsealed"] += 1

    result["counts"]["entries"] = len(chain["entries"])
    result["counts"]["ok"] = sum(1 for er in result["entry_results"] if er["status"] == "ok")
    c = result["counts"]
    if not result["digest"]["ok"]:
        result["reason_code"] = "E-CHAIN-DIGEST"
    elif (c["hash_mismatch"] or c["missing_answer"] or c["missing_artifact"] or c["artifact_mismatch"]
          or c["artifact_unsealed"] or c["unbound_rows"]):
        result["reason_code"] = "E-CHAIN-MISMATCH"
    else:
        result["reason_code"] = None
    result["ok"] = result["digest"]["ok"] and result["reason_code"] is None

    if result["ok"]:
        result["summary_zh"] = (
            "证据链复核通过：%d 条回答记录逐条哈希一致，%d 个附件哈希一致，chain_digest 复算一致（%s…）。"
            % (c["entries"], len(chain.get("artifacts") or []), computed[:16]))
    elif not result["digest"]["ok"]:
        result["summary_zh"] = (
            "证据链复核未通过：chain_digest 复算不一致（记录 %s…，复算 %s…），证据链文件本身被改动；需从 analyze 重新生成。"
            % (str(expected)[:16], computed[:16]))
    else:
        result["summary_zh"] = (
            "证据链复核未通过：哈希不一致 %d 条、记录缺失 %d 条、附件问题 %d 项、未封存新增行 %d 条、未封存附件 %d 个；"
            "请核对 answers.csv 与 artifacts/ 是否被改动后再决定是否重跑 analyze。"
            % (c["hash_mismatch"], c["missing_answer"], c["missing_artifact"] + c["artifact_mismatch"],
               c["unbound_rows"], c["artifact_unsealed"]))
    return result


def write_verify(outdir, result):
    path = Path(outdir) / VERIFY_FILE
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return path
