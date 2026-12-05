#!/usr/bin/env python3
"""Idempotent FEWG agent registration planner.

Default mode is dry-run: it validates an agent spec and prints the
GitOps files and gateway payloads that would be used. It does not
contact OpenClaw and does not write files unless --write-gitops is
provided.

Gateway apply is intentionally not implemented as a blind production
mutation in this template. FEWG production agents should be promoted
through GitOps. If Opus implements a gateway adapter, it must use the
version-specific calls documented in AGENT_DEVELOPMENT_GUIDE.md:
config.get -> agents.create {name, workspace} -> agents.files.set ->
config.set/config.patch with baseHash for skills/tools/model overrides.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

AGENT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,63}$")
SUPPORTED_FILES = {"AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "MEMORY.md"}
UNSUPPORTED_FILES = {"TOOLS.md", "HEARTBEAT.md"}


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not slug:
        raise ValueError("name produced an empty agent id")
    return slug


def load_spec(path: Path) -> dict:
    spec = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object")
    name = str(spec.get("name") or "").strip()
    if not name:
        raise ValueError("spec.name is required")
    agent_id = str(spec.get("id") or slugify(name)).strip()
    if not AGENT_ID_RE.match(agent_id):
        raise ValueError("spec.id must match ^[a-z][a-z0-9-]{1,63}$")
    department = str(spec.get("department") or "fewg").strip().lower()
    if not re.match(r"^[a-z][a-z0-9-]{1,31}$", department):
        raise ValueError("spec.department must be a short slug")
    files = spec.get("files") or {}
    if not isinstance(files, dict):
        raise ValueError("spec.files must be an object")
    unsupported = sorted(set(files) & UNSUPPORTED_FILES)
    if unsupported:
        raise ValueError(f"unsupported FEWG agent files: {', '.join(unsupported)}")
    unknown = sorted(set(files) - SUPPORTED_FILES)
    if unknown:
        raise ValueError(f"unknown agent files: {', '.join(unknown)}")
    skills = spec.get("skills") or []
    if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
        raise ValueError("spec.skills must be a list of strings")
    model = spec.get("model") or {"primary": "openai/gpt-6-luna"}
    if not isinstance(model, dict) or not model.get("primary"):
        raise ValueError("spec.model.primary is required")
    tools = spec.get("tools") or {"alsoAllow": ["session_status"]}
    if not isinstance(tools, dict):
        raise ValueError("spec.tools must be an object")
    return {
        "id": agent_id,
        "name": name,
        "department": department,
        "role": str(spec.get("role") or name).strip(),
        "theme": str(spec.get("theme") or f"Fewg {spec.get('role') or name}").strip(),
        "files": files,
        "skills": skills,
        "model": model,
        "tools": tools,
        "execApprovals": spec.get("execApprovals") or [],
    }


def default_files(spec: dict) -> dict[str, str]:
    files = dict(spec["files"])
    files.setdefault(
        "IDENTITY.md",
        f"# IDENTITY.md\n\n- **Name:** {spec['id']}\n- **Company:** Fewg\n"
        f"- **Department:** {spec['department']}\n- **Employment:** Employee agent of Fewg\n"
        f"- **Role:** {spec['role']}\n",
    )
    files.setdefault(
        "AGENTS.md",
        f"# AGENTS.md — {spec['id']}\n\nYou are {spec['id']}, an employee agent of Fewg "
        f"in the {spec['department']} department. Stay within your role, return structured "
        "evidence, and escalate external side effects for approval.\n",
    )
    files.setdefault(
        "SOUL.md",
        f"# SOUL.md\n\nYou are {spec['id']}, a Fewg employee agent. Be concise, factual, and explicit about unknowns.\n",
    )
    return files


def build_plan(spec: dict) -> dict:
    files = default_files(spec)
    workspace = f"/home/node/.openclaw/workspace-{spec['id']}"
    agent_dir = f"/home/node/.openclaw/agents/{spec['id']}/agent"
    seed_entry = {
        "name": spec["id"],
        "workspace": workspace,
        "agentDir": agent_dir,
        "identity": {"name": spec["id"], "theme": spec["theme"]},
        "model": spec["model"],
        "tools": spec["tools"],
        "skills": spec["skills"],
    }
    gateway_calls = [
        {"method": "config.get", "params": {}, "purpose": "read config path/hash and existing agents.list"},
        {
            "method": "agents.create",
            "params": {"name": spec["name"], "workspace": workspace},
            "purpose": "create agent if agents.list does not already contain the id",
            "idempotency": "skip when id exists; treat not-found/already-exists according to gateway response",
        },
    ]
    for filename, content in sorted(files.items()):
        gateway_calls.append(
            {
                "method": "agents.files.set",
                "params": {"agentId": spec["id"], "name": filename, "content": content},
                "purpose": "write supported workspace file",
            }
        )
    gateway_calls.append(
        {
            "method": "config.set",
            "params": {
                "raw": "<full config JSON with agents.list upserted>",
                "baseHash": "<hash from config.get>",
            },
            "purpose": "upsert agents.list entry for model/tools/skills overrides; retry once after config.get on hash mismatch",
        }
    )
    if spec["execApprovals"]:
        gateway_calls.append(
            {
                "method": "exec.approvals.set",
                "params": {
                    "agentId": spec["id"],
                    "security": "allowlist",
                    "ask": "on-miss",
                    "allowlist": [{"pattern": p} for p in spec["execApprovals"]],
                },
                "purpose": "narrow shell approvals; verify exact gateway payload in installed docs before apply",
            }
        )
    return {
        "dryRun": True,
        "agent": {"id": spec["id"], "department": spec["department"], "workspace": workspace, "agentDir": agent_dir},
        "gitopsFiles": {
            f"deployment/fewg/agents/{spec['id']}/{name}": content for name, content in sorted(files.items())
        },
        "seedEntry": seed_entry,
        "gatewayCalls": gateway_calls,
        "restartRequired": "unknown_until_gateway_apply_tested",
        "notes": [
            "FEWG durable path is GitOps seed + deploy; gateway-only registration is for experiments.",
            "Do not use TOOLS.md or HEARTBEAT.md for required behavior on FEWG/OpenClaw 2026.12.2.",
            "Config writes must use baseHash from config.get and retry once on hash mismatch.",
        ],
    }


def write_gitops(plan: dict, root: Path, force: bool) -> list[str]:
    changed: list[str] = []
    for rel, content in plan["gitopsFiles"].items():
        path = root / rel
        if path.exists() and path.read_text(encoding="utf-8") == content:
            continue
        if path.exists() and not force:
            raise FileExistsError(f"refusing to overwrite different file without --force: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        changed.append(str(path))
    seed_patch = root / f"deployment/fewg/agents/{plan['agent']['id']}/seed-entry.json"
    seed_text = json.dumps({plan["agent"]["id"]: plan["seedEntry"]}, indent=2, sort_keys=True) + "\n"
    if not seed_patch.exists() or seed_patch.read_text(encoding="utf-8") != seed_text:
        if seed_patch.exists() and not force:
            raise FileExistsError(f"refusing to overwrite different file without --force: {seed_patch}")
        seed_patch.parent.mkdir(parents=True, exist_ok=True)
        seed_patch.write_text(seed_text, encoding="utf-8")
        changed.append(str(seed_patch))
    return changed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", required=True, help="agent spec JSON")
    parser.add_argument("--write-gitops", help="repo root to write deployment/fewg/agents/<id> files")
    parser.add_argument("--force", action="store_true", help="overwrite differing generated files")
    parser.add_argument("--apply-gateway", action="store_true", help="reserved; refuses blind production mutation")
    args = parser.parse_args()

    if args.apply_gateway:
        print(json.dumps({"status": "BLOCKED_BY_OWNER_APPROVAL", "reason": "gateway apply requires a reviewed adapter and production approval"}, indent=2))
        return 3

    spec = load_spec(Path(args.spec))
    plan = build_plan(spec)
    if args.write_gitops:
        changed = write_gitops(plan, Path(args.write_gitops), args.force)
        plan["dryRun"] = False
        plan["changedFiles"] = changed
    print(json.dumps(plan, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
