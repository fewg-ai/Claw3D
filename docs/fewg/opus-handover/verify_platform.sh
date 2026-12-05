#!/usr/bin/env bash
set -u

# FEWG platform verification. Read-only. No LLM invocation. No secret
# values are printed; config checks report key presence/shape only.
# Output: one JSON object with checks[] statuses PASS/FAIL/WARNING/NOT_TESTED.
# Exit code: 0 when no FAIL, 1 when any FAIL, 2 when python3 is unavailable.

DEPLOY_DIR="${FEWG_DEPLOY_DIR:-/opt/fewg/claw3d}"
COMPOSE_FILE="${FEWG_COMPOSE_FILE:-$DEPLOY_DIR/compose.yml}"
PROJECT_NAME="${FEWG_COMPOSE_PROJECT:-fewg-claw3d}"
NETWORK_NAME="${FEWG_NETWORK:-fewg-claw3d-network}"

if ! command -v python3 >/dev/null 2>&1; then
  printf '{"status":"FAIL","error":"python3 is required to emit JSON results","checks":[]}\n'
  exit 2
fi

python3 - "$DEPLOY_DIR" "$COMPOSE_FILE" "$PROJECT_NAME" "$NETWORK_NAME" <<'PY'
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

deploy_dir = Path(sys.argv[1])
compose_file = Path(sys.argv[2])
project_name = sys.argv[3]
network_name = sys.argv[4]

checks = []

def add(name, status, evidence, remediation=""):
    checks.append({
        "name": name,
        "status": status,
        "evidence": evidence,
        "remediation": remediation,
    })

def run(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except Exception as exc:
        return 127, "", f"{type(exc).__name__}: {exc}"

hostname = socket.gethostname()
add("hostname", "PASS" if hostname == "fewg.publicvm.com" else "WARNING", hostname, "Run on fewg.publicvm.com for production evidence.")

for cmd_name in ["docker", "python3", "git", "openssl"]:
    path = shutil.which(cmd_name)
    add(f"binary:{cmd_name}", "PASS" if path else "FAIL", path or "not found", f"Install or repair {cmd_name} through FEWG infra GitOps.")

rc, out, err = run(["docker", "--version"])
add("docker_version", "PASS" if rc == 0 and "29." in out else ("WARNING" if rc == 0 else "FAIL"), out or err, "Expected Docker 29.x on FEWG VM.")
rc, out, err = run(["docker", "compose", "version"])
add("docker_compose_version", "PASS" if rc == 0 else "FAIL", out or err, "Expected Docker Compose v5.x on FEWG VM.")

add("compose_file", "PASS" if compose_file.exists() else "FAIL", str(compose_file), "Deploy FEWG Claw3D before running platform verification.")
if compose_file.exists():
    rc, out, err = run(["docker", "compose", "--project-name", project_name, "-f", str(compose_file), "config", "--quiet"])
    add("compose_config_valid", "PASS" if rc == 0 else "FAIL", "docker compose config --quiet ok" if rc == 0 else err[:500], "Fix compose config through PR/deploy.")

expected_containers = ["fewg-reverse-proxy", "fewg-oauth2-proxy", "fewg-claw3d", "fewg-openclaw"]
for name in expected_containers:
    rc, out, err = run(["docker", "inspect", "-f", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}} {{.Config.Image}}", name])
    if rc != 0:
        add(f"container:{name}", "FAIL", err[:300] or "inspect failed", "Deploy or restore the FEWG stack.")
    else:
        status = "PASS" if out.startswith("running healthy") else "WARNING"
        add(f"container:{name}", status, out, "Check docker logs and smoke-test output.")

rc, out, err = run(["docker", "network", "inspect", network_name, "--format", "{{range .IPAM.Config}}{{.Subnet}}{{end}}"])
add("docker_network", "PASS" if rc == 0 and out == "172.18.0.0/16" else ("WARNING" if rc == 0 else "FAIL"), out or err[:300], "FEWG trusted-proxy expects subnet 172.18.0.0/16.")

rc, out, err = run(["docker", "exec", "fewg-openclaw", "node", "openclaw.mjs", "--version"])
add("openclaw_version", "PASS" if rc == 0 and "2026.12.2" in out else ("WARNING" if rc == 0 else "FAIL"), out or err[:300], "Expected OpenClaw 2026.12.2.")
rc, out, err = run(["docker", "exec", "fewg-claw3d", "node", "-v"])
add("claw3d_node_version", "PASS" if rc == 0 else "FAIL", out or err[:300], "Claw3D container should provide Node 20.x.")

rc, out, err = run(["docker", "exec", "fewg-claw3d", "node", "-e", "fetch('http://fewg-claw3d:3000/api/health').then(r=>{console.log(r.status);process.exit(r.status===401||r.status===200?0:1)}).catch(e=>{console.error(e.message);process.exit(1)})"])
add("claw3d_internal_health", "PASS" if rc == 0 else "FAIL", out or err[:300], "401 without Studio cookie is expected internally; 200 with cookie is also healthy.")

rc, out, err = run(["docker", "exec", "fewg-openclaw", "node", "openclaw.mjs", "agents", "list", "--json"], timeout=60)
if rc == 0:
    try:
        data = json.loads(out)
        text = json.dumps(data)
        add("openclaw_agents_list", "PASS" if "pop-amma" in text and "main" in text else "WARNING", "agents list JSON parsed; main/pop-amma presence checked", "Seed main and pop-amma through FEWG deploy.")
    except Exception as exc:
        add("openclaw_agents_list", "WARNING", f"agents list returned non-JSON: {exc}", "Check OpenClaw CLI output shape.")
else:
    add("openclaw_agents_list", "FAIL", err[:300] or out[:300], "Check gateway logs and config seed.")

rc, out, err = run(["docker", "exec", "fewg-openclaw", "node", "openclaw.mjs", "cron", "list", "--json"], timeout=60)
add("openclaw_cron_list", "PASS" if rc == 0 else "FAIL", "cron list ok" if rc == 0 else (err[:300] or out[:300]), "Check cron seed/ensure in deploy.sh.")

# Lobster is optional. Report plugin presence without installing or enabling anything.
rc, out, err = run(["docker", "exec", "fewg-openclaw", "node", "openclaw.mjs", "plugins", "inspect", "lobster"], timeout=60)
if rc == 0:
    add("lobster_availability", "PASS", out[:500], "Lobster plugin is installed; verify enabled status before use.")
elif "Plugin not found: lobster" in err:
    add("lobster_availability", "WARNING", "Plugin not found: lobster (optional plugin absent)", "Install/enable Lobster only with owner approval; do not assume Lobster workflows run today.")
else:
    add("lobster_availability", "NOT_TESTED", (err or out)[:500], "Check OpenClaw plugins list/inspect output.")

rc, out, err = run(["docker", "exec", "fewg-openclaw", "node", "openclaw.mjs", "cron", "add", "--help"], timeout=60)
zero_token_options = ["--command", "--command-argv", "--script", "--trigger-script"]
missing_options = [opt for opt in zero_token_options if opt not in out]
add("cron_zero_token_payload_options", "PASS" if rc == 0 and not missing_options else "FAIL", "cron add help exposes command/script/trigger payload options" if not missing_options else f"missing {missing_options}", "OpenClaw 2026.12.2 should expose command/script/trigger payloads for deterministic automations.")

for path_str, label in [
    ("/var/lib/docker/volumes/fewg-claw3d-claw3d-data/_data/openclaw/claw3d/settings.json", "studio_settings_file"),
    ("/var/lib/docker/volumes/fewg-claw3d-openclaw-config/_data/openclaw.json", "openclaw_config_file"),
    ("/var/lib/docker/volumes/fewg-claw3d-openclaw-config/_data/workspace-pop-amma", "pop_amma_workspace"),
    ("/var/lib/docker/volumes/fewg-claw3d-openclaw-workspace/_data", "main_workspace_volume"),
]:
    p = Path(path_str)
    add(label, "PASS" if p.exists() else "FAIL", path_str, "Restore FEWG volumes or redeploy seed.")

settings_path = Path("/var/lib/docker/volumes/fewg-claw3d-claw3d-data/_data/openclaw/claw3d/settings.json")
if settings_path.exists():
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        gateway = settings.get("gateway") or {}
        office = (settings.get("office") or {}).get("ws://fewg-openclaw:18789") or {}
        ok = gateway.get("url") == "ws://fewg-openclaw:18789" and gateway.get("adapterType") == "openclaw"
        add("studio_gateway_settings", "PASS" if ok else "FAIL", f"url={gateway.get('url')} adapter={gateway.get('adapterType')}", "Re-seed Studio settings; do not leave localhost/custom backend selected.")
        add("fewg_company_settings", "PASS" if office.get("companyName") == "Fewg" else "WARNING", f"title={office.get('title')} company={office.get('companyName')}", "Deploy Fewg company seed or re-seed settings.")
    except Exception as exc:
        add("studio_settings_parse", "FAIL", f"{type(exc).__name__}: {exc}", "Restore settings.json from backup or re-seed.")

config_path = Path("/var/lib/docker/volumes/fewg-claw3d-openclaw-config/_data/openclaw.json")
if config_path.exists():
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        gateway = cfg.get("gateway") or {}
        auth = gateway.get("auth") or {}
        add("gateway_trusted_proxy", "PASS" if auth.get("mode") == "trusted-proxy" and gateway.get("trustedProxies") == ["172.18.0.0/16"] else "FAIL", f"mode={auth.get('mode')} trustedProxies={gateway.get('trustedProxies')}", "Restore FEWG trusted-proxy seed.")
        tools = cfg.get("tools") or {}
        add("tools_minimal_profile", "PASS" if tools.get("profile") == "minimal" else "WARNING", f"profile={tools.get('profile')}", "FEWG zero-idle base expects minimal tools with per-agent alsoAllow.")
        add("gateway_token_env_absent", "PASS" if "OPENCLAW_GATEWAY_TOKEN" not in os.environ else "WARNING", "checked verifier process env only", "Gateway service must not set OPENCLAW_GATEWAY_TOKEN with password fallback.")
    except Exception as exc:
        add("openclaw_config_parse", "FAIL", f"{type(exc).__name__}: {exc}", "Restore openclaw.json from backup or re-seed.")

rc, out, err = run(["df", "-P", "/"])
if rc == 0:
    lines = out.splitlines()
    add("disk_root", "PASS", lines[-1] if len(lines) > 1 else out, "Alert before root filesystem reaches 80% used.")
else:
    add("disk_root", "FAIL", err[:300], "Check VM disk.")
rc, out, err = run(["free", "-m"])
add("memory_free", "PASS" if rc == 0 else "WARNING", out.splitlines()[1] if rc == 0 and len(out.splitlines()) > 1 else (err[:300] or out[:300]), "Alert on sustained low available memory or swap growth.")
rc, out, err = run(["docker", "system", "df"])
add("docker_storage", "PASS" if rc == 0 else "WARNING", out[:1000] if rc == 0 else err[:300], "Prune only through reviewed maintenance; never delete FEWG volumes casually.")

for timer in ["fewg-claw3d-monitor.timer", "fewg-claw3d-backup.timer"]:
    rc, out, err = run(["systemctl", "is-enabled", timer])
    add(f"timer:{timer}", "PASS" if rc == 0 and out == "enabled" else "WARNING", out or err[:200], "Install FEWG timers through deploy.")

summary = {"PASS": 0, "FAIL": 0, "WARNING": 0, "NOT_TESTED": 0}
for c in checks:
    summary[c["status"]] = summary.get(c["status"], 0) + 1
overall = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] or summary["NOT_TESTED"] else "PASS")
print(json.dumps({"status": overall, "summary": summary, "checks": checks}, indent=2, sort_keys=True))
sys.exit(1 if summary["FAIL"] else 0)
PY
