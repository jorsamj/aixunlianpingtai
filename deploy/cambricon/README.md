# MagicMind controlled runner registration

This directory is an administrator registration template for the existing
`platform_core/cambricon_runner.py` entry. It does not install, start, stop or
modify a production service or Docker daemon.

## Registration

1. Install a root-owned copy of the repository under
   `/opt/magicmind-runner/app` and a dedicated virtual environment under
   `/opt/magicmind-runner/venv`. Do not run the privileged service from a
   `vipuser`-writable checkout or another group/world-writable path.
2. Prepare `/etc/magicmind-runner/profile.json` from administrator-verified
   values. `tools/cambricon_register_profile.py --source-profile <template>
   --target-profile /etc/magicmind-runner/profile.json` defaults to a
   read-only plan; add explicit `--apply` only to create a missing profile.
   Existing identical profiles are unchanged and conflicting profiles are
   never overwritten; after any create, re-run the read-only preflight and
   re-detect the conversion resource. Numeric
   UID/GID values are explicit and must match the host accounts/groups below:
   - `image_digest` is the full local Image ID (`sha256:<64-hex>`). A Registry
     RepoDigest is accepted only after `docker --host unix://<docker_socket>
     image inspect` resolves that digest on the same daemon to one local Image
     ID. A tag in `image` is only a lookup clue; all runs use `--pull=never`
     and the resolved full local Image ID.
   - `container_user` is the explicit `runner_uid:caller_gid` mapping, e.g.
     `1001:1002`. `runner_uid` must be the UID of the dedicated
     `magicmind-runner` service account; `caller_gid` must equal
     `runner_socket_gid` (e.g. the `magicmind-callers` group GID). The runner
     service runs with this UID and primary GID, uses the same numeric identity
     for the container (`--user`), and creates each request output directory
     with `0770` ownership `runner_uid:caller_gid`. Output artifacts are
     normalized to `0640`.
   - `runner_socket_gid` is the shared caller/receiver group GID
     (`magicmind-callers`). `vipuser` (the Worker account) is a member of this
     group and nothing more; this grants chain A: `vipuser -> runner Unix
     Socket` (socket mode `0660`) and permission to read/rename/remove the
     received artifact in the per-request directory.
   - `docker_socket_gid` is the distinct group GID of
     `magicmind-docker` owning the independent Docker Socket (`0660`,
     root-owned). Only `magicmind-runner` is a supplementary member of
     `magicmind-docker`; this grants chain B: `runner -> independent Docker
     Socket`. `vipuser` and other platform accounts must not join it. The
     profile validator rejects using the same GID for both chains.
   - `docker_binary` and `docker_socket` are the administrator-owned Docker CLI
     and its independent Unix Socket. The Web/Worker accounts must not use this
     socket directly.
   - `entry_script` is a root-owned copy of the fixed MagicMind entry script.
   - `runner_socket` belongs to the runner service and is only shared with the
     configured caller UID(s).
3. Prepare the accounts, groups and directories (or equivalent managed
   provisioning), keeping the two authorization chains separate:

   ```sh
   groupadd --gid 1002 magicmind-callers
   groupadd --gid 1003 magicmind-docker
   useradd --system --uid 1001 --no-create-home --shell /usr/sbin/nologin magicmind-runner
   usermod -aG magicmind-callers vipuser          # chain A caller only
   usermod -aG magicmind-docker magicmind-runner  # chain B daemon access only
   # Do NOT add vipuser or the Web account to magicmind-docker.
   ```

   The systemd unit sets `User=magicmind-runner`, `Group=magicmind-callers`
   and `SupplementaryGroups=magicmind-docker`, and creates
   `/run/magicmind-runner` with owner `magicmind-runner:magicmind-callers` and
   mode `0750`. The runner socket is `0660` with the same owner/group. The
   Worker account must be a member of `magicmind-callers` only (never
   `magicmind-docker`).

   **Public data root (admin, one-time):** the profile `work_root` is a
   Worker-owned directory (for example mode `0750`). It is *not* required to
   carry the caller group or set-group mode. The Worker runtime never modifies
   it. Audit and, after review, apply only the minimal named-group traverse ACL
   once with the administrator tool:

   ```sh
   # read-only audit by default
   /opt/magicmind-runner/venv/bin/python -s \
     /opt/magicmind-runner/app/tools/cambricon_prepare_public_root.py \
     --profile /etc/magicmind-runner/profile.json
   # explicit one-time apply: only adds group:<runner_socket_gid>:--x on work_root
   /opt/magicmind-runner/venv/bin/python -s \
     /opt/magicmind-runner/app/tools/cambricon_prepare_public_root.py \
     --profile /etc/magicmind-runner/profile.json --apply
   ```

   The tool refuses symlinks, non-directories and any mask change that would
   alter another named ACL entry; it never grants read/write on the root.

   **Per-task access (Worker runtime):** before spawning the conversion worker
   for the current attempt, the trusted TaskRuntime handler publishes the
   existing attempt anchor and then prepares only named-group POSIX ACL entries
   through `setfacl`/`getfacl`:
   - shared project/task-runtime ancestors get `--x` traverse only (kept across
     attempts because sibling tasks in the same project may still need them);
   - job/attempt-exclusive paths get traverse/read only: `jobs/<job_id>`,
     `work`, the current `job.json`, `task_runtime/artifacts/<task_id>/...` and
     the current `attempt-N.json` anchor; this task's own `execution-inputs/v1`
     directory is the single exception with `r-x` so the Runner can list only
     the attempt file names for its latest-attempt check, while old attempt
     files, other tasks and write access remain denied;
   - `work/magicmind-input.onnx` is exposed read-only to the mapped runner group
     right before the runner build request;
   - `work/.magicmind-runner` is created/verified Worker-owned with
     `runner_socket_gid` and mode `2770` (read back before use).
   `job.json` atomic replacements receive the same group-read ACL on the
   temporary file before `os.replace`, so progress/finalization never drops
   Runner read access; terminal jobs never regain the grant. When the attempt
   ends (success, failure or cancel) only the exclusive entries recorded by
   that attempt are revoked and only leftover per-request temp directories are
   removed; shared project traverse stays. Missing `setfacl`/`getfacl`,
   unsupported filesystems, wrong ownership, missing shared-group membership,
   symlinks and out-of-root paths fail closed with Chinese diagnostics — no
   runtime install, privilege escalation or wider-mode fallback.

   The runner verifies the Worker-owned handoff root without chowning it,
   creates only its per-request child directory (`0770`, mapped
   `runner_uid:caller_gid`), and normalizes the artifact to `0640`. The runner
   refuses with `MAGICMIND_OUTPUT_PERMISSION_REJECTED` before the Docker
   executor if the mapped UID/GID, shared handoff root, or `0770`/`0640`
   policy cannot be established; there is no `0777` fallback.
4. Install `magicmind-runner.service` as an administrator-owned systemd unit.
   The repository unit is a template only: replace `--allowed-uid` with the
   actual Worker UID(s), `ReadWritePaths=` with the actual profile `work_root`
   (and drop-ins if present), and keep `RuntimeDirectory`/socket paths aligned
   with `profile.runner_socket`. The Worker UID, `work_root` and group GIDs
   must be taken from the host's actual accounts, profile and unit — do not
   assume the example values. The service grants only `magicmind-docker`
   daemon access and uses `NoNewPrivileges=yes` with AF_UNIX-only networking.
5. Protect the independent Docker Socket as an administrator-managed socket:
   owner `root`, group `magicmind-docker` (GID equals `docker_socket_gid`) and
   mode `0660`; verify with `stat -c '%u:%g %a' /run/magicmind-docker/docker.sock`.
   Verify the fixed image identity read-only on the same daemon with
   `docker --host unix:///run/magicmind-docker/docker.sock image inspect --format '{{.Id}} {{json .RepoDigests}}' <profile.image>`;
   it must return the full `sha256:<64-hex>` in `image_digest` (or a RepoDigest
   mapped to that local Image ID). Missing/mismatched identity fails closed and
   is never auto-pulled.
6. Run the read-only preflight before starting the service:

   ```sh
   # Provenance: write the deployed candidate SHA into the root-owned install
   # tree once, from the platform checkout that was actually pushed/deployed.
   sudo install -o root -g root -m 0644 /dev/stdin \
     /opt/magicmind-runner/app/DEPLOYMENT_CANDIDATE_SHA <<<"$(git rev-parse HEAD)"

   /opt/magicmind-runner/venv/bin/python -s \
     /opt/magicmind-runner/app/tools/cambricon_runner_preflight.py \
     --profile /etc/magicmind-runner/profile.json \
     --runner-script /opt/magicmind-runner/app/platform_core/cambricon_runner.py \
     --runner-python /opt/magicmind-runner/venv/bin/python \
     --unit-file /etc/systemd/system/magicmind-runner.service \
     --runner-user magicmind-runner --worker-user vipuser \
     --expected-deployment-sha "$(git rev-parse HEAD)"
   ```

   The preflight also checks that `setfacl`/`getfacl` exist, that the filesystem
   backing `work_root` is a mounted read-write ACL-capable filesystem (known
   types: ext2/3/4, xfs, btrfs, tmpfs, overlay, f2fs, zfs, jfs, reiserfs; unknown
   types fail closed with the concrete path), that the installed
   `cambricon_*.py` modules and `entry_script` digest manifest matches when
   `--expected-files-digest` is supplied, the installed `RUNNER_PROTOCOL`
   (must be `magicmind-runner-v2`; an old `magicmind-runner-v1` Runner that
   still terminates conversion at a configured timeout fails with
   `INSTALLED_RUNNER_PROTOCOL_INCOMPATIBLE:magicmind-runner-v1`, and the new
   Worker maps its response to `MAGICMIND_RUNNER_UPGRADE_REQUIRED` instead of
   silently falling back to the old limit), and that the unit's
   `ReadWritePaths` covers `work_root`. `DEPLOYMENT_CANDIDATE_SHA` missing or
   different from `--expected-deployment-sha` fails the check.

   Conversion execution has no wall-clock timeout. Old profiles that still
   contain `limits.timeout_seconds` are accepted and preserved only as legacy
   metadata for profile identity; that value is never used as a build/inspect
   deadline. New requests omit `timeout_seconds`. The Worker/Runner connection
   handshake, request-line read, status queries, locks and cancellation/cleanup
   remain bounded; the capability `probe` keeps its bounded probe budget
   (60s) and response wait, while once a build/inspect request is delivered the
   response wait has no total deadline and ends only on completion, real
   failure, nonzero process exit, explicit cancellation/client disconnect, or
   service stop. After Worker and Runner v2 are synced, re-run existing
   MagicMind resource detection: protocol version participates in the
   environment identity digest, so old probe receipts may trigger
   `MAGICMIND_IDENTITY_CHANGED`; refresh via the existing re-detection entry
   instead of bypassing identity validation.
   New conversions serialize to `<name>_<chip>_<precision>.magicmind`
   (`mlu370-s4-fp16.magicmind`). Historical `.mm_model` and `.mm` files keep
   their original file name/path/bytes and must not be renamed or copied into
   `.magicmind`; only actual `.magicmind` artifacts with bound deserialization
   evidence may enter ChangLian publish review (and no ChangLian `.magicmind`
   contract is assumed until independently confirmed).
   Production sync must update all of
   `platform_core/cambricon_runner.py`, `platform_core/cambricon_container.py`,
   `platform_core/cambricon_runtime.py`,
   `platform_core/cambricon_permissions.py`,
   `platform_core/cambricon_artifact.py`,
   `tools/cambricon_runner_preflight.py`,
   `tools/cambricon_prepare_public_root.py` and the fixed
   `magicmind-entry.py`, then rewrite `DEPLOYMENT_CANDIDATE_SHA` and pass the
   candidate-derived `--expected-files-digest`. Mixed versions are rejected by
   the runner input/output filename contract; legacy files are never silently
   overwritten or deleted. The entry script must use the output path supplied
   by the runner and be re-installed from the verified candidate copy.

   The preflight only reads files and reports JSON; it does not modify the
   profile, socket, Docker daemon or service. It distinguishes and validates:
   chain A (worker UID/groups -> `magicmind-callers` GID -> runner socket
   parent/socket mode and ownership), chain B (runner account membership ->
   `magicmind-docker` GID -> independent Docker socket owner/group/mode), the
   systemd unit identity/groups, work-root permissions, profile validation,
   required Python modules and fixed image identity via read-only
   `docker image inspect` on the configured endpoint. Missing accounts/groups,
   wrong owners/modes, mixed authorization groups, unreadable paths and image
   work-root free disk space against the profile `limits.disk_mb` budget
   (`WORK_ROOT_DISK_INSUFFICIENT`), and fixed-image/probe identity
   mismatches are reported as concrete reasons (for example
   `RUNNER_NOT_IN_DOCKER_GROUP`, `WORKER_NOT_IN_RUNNER_SOCKET_GROUP`,
   `WORKER_IN_DOCKER_GROUP_FORBIDDEN`, `DOCKER_SOCKET_MISSING`,
   `RUNNER_SOCKET_PARENT_MISSING`, `MAGICMIND_IMAGE_IDENTITY_MISMATCH`).
   The current Detect contract covers YOLO11 n/s/m/l/x ordinary Detect with
   single/multiple classes and static 640/800 input. Dynamic axes, ambiguous
   output layouts, mismatched label binding, end-to-end/NMS output, INT8,
   Pose/Segment/Classify/OBB and unverified YOLO26 are rejected before
   creation. The resource card and catalog expose a compatibility matrix that
   separates the platform contract from real SDK compile, independent
   deserialization and board inference; absent real evidence stays
   `SDK_REAL_NOT_VERIFIED` / `HARDWARE_PENDING`.
   Use `--skip-image-inspect` only for an offline/isolated preflight where the
   daemon cannot be contacted; that result is explicitly marked `NOT_VERIFIED`.

## Real-Linux isolated handoff verification

In an authorized disposable Linux VM/WSL instance (root required to impersonate
the numeric Worker/runner/container identities), run:

```sh
python3 tools/verify_cambricon_linux_handoff.py --report /tmp/linux-handoff-report.json
```

Add `--provision-test-accounts --with-preflight` to also provision ephemeral
`vipuser`/`magicmind-runner` test accounts and run the read-only preflight
against an isolated root-owned installation tree. The script removes its
ephemeral accounts/directories and never installs the runner, starts Docker or
a container, runs MagicMind or touches production. It verifies the real Linux
handoff chain: Worker creates task work directories and the shared `2770`
`.magicmind-runner` root; the runner validates that shared root without
chowning it, creates only a per-request `0770` directory owned by the mapped
UID/GID, normalizes the mapped-identity artifact to `0640`, and the Worker
reads/receives it. Missing or insufficient permissions are rejected with
`MAGICMIND_OUTPUT_PERMISSION_REJECTED` before the executor with no `0777`
creation.

## A800 version check, independent runner sync, preflight and rollback

These are commands for the administrator to run on the A800 host after review.
They are not executed by the platform or CI; the actual host state (checkout,
running service, installed runner identity and profile/unit contents) must be
verified on site — only actual unit/drop-in, profile, process and UID/GID
evidence can establish a configuration mismatch. The repository examples and
the example unit values are only references.

```sh
# 1) Read-only identity check (platform checkout, running worker, runner install)
cd /data/platform/aixunlianpingtai
git rev-parse HEAD; git status --short --branch
systemctl cat magicmind-runner.service            # actual unit + drop-ins
systemctl show -p User,Group,SupplementaryGroups,ExecStart,Environment magicmind-runner.service
ps -o pid,user,group,args -C python3 | grep -E 'cambricon_runner|deployment_worker' || true
stat -c '%U:%G %a %n' /data/platform-data /opt/magicmind-runner/app
cat /etc/magicmind-runner/profile.json

# 2) Generate the expected files digest from the VERIFIED RELEASE CANDIDATE COPY
#    (never from the currently installed /opt files). Use the verified candidate's
#    cambricon_runtime.py verbatim as the fixed entry: Docker mounts only this
#    file at /opt/magicmind/entry.py and runs it directly with Python -I.
#    Platform package modules are not mounted into the container.
#    Replace any locally patched entry with this exact candidate file.
CANDIDATE_DIR="/path/to/verified-release-candidate"
CANDIDATE_ENTRY="$CANDIDATE_DIR/platform_core/cambricon_runtime.py"
git rev-parse HEAD; sha256sum "$CANDIDATE_ENTRY"
python3 -s tools/cambricon_runner_preflight.py --print-expected-digest \
  --candidate-root "$CANDIDATE_DIR" \
  --candidate-entry "$CANDIDATE_ENTRY" \
  | tee /tmp/magicmind-expected-files.json
# Alternative (independent trusted manifest):
#   --candidate-root "$CANDIDATE_DIR" --trusted-entry-sha256 <entry_sha256_from_manifest>
EXPECTED_FILES_DIGEST="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["files_digest"])' \
  /tmp/magicmind-expected-files.json)"

# 3) Back up the current runner install, marker, unit/drop-ins, profile and
#    original service state before syncing anything. BACKUP_DIR is root-only,
#    0700, so service-state writes/reads run inside `sudo sh -c`.
BACKUP_DIR="/var/backups/magicmind-runner/$(date +%Y%m%d%H%M%S)"
sudo install -d -o root -g root -m 0700 "$BACKUP_DIR"
sudo sh -c "systemctl is-enabled magicmind-runner.service >'$BACKUP_DIR/service.enabled' 2>&1 || true"
sudo sh -c "systemctl is-active magicmind-runner.service >'$BACKUP_DIR/service.active' 2>&1 || true"
sudo cp -a /opt/magicmind-runner/app "$BACKUP_DIR/app"
sudo cp -a /opt/magicmind-runner/entry/magicmind-entry.py "$BACKUP_DIR/magicmind-entry.py"
sudo cp -a /etc/magicmind-runner/profile.json "$BACKUP_DIR/profile.json"
sudo cp -a /etc/systemd/system/magicmind-runner.service "$BACKUP_DIR/magicmind-runner.service"
sudo cp -a /etc/systemd/system/magicmind-runner.service.d "$BACKUP_DIR/unit-dropins" 2>/dev/null || true
if sudo test -f /opt/magicmind-runner/app/DEPLOYMENT_CANDIDATE_SHA; then
  sudo cp -a /opt/magicmind-runner/app/DEPLOYMENT_CANDIDATE_SHA "$BACKUP_DIR/DEPLOYMENT_CANDIDATE_SHA"
fi

# 4) Sync the independent runner install from the verified candidate
#    (root-owned; never point ExecStart at a vipuser-writable checkout), install
#    the candidate entry script and preflight tool, then write the provenance
#    marker only after every file is installed. Preflight below compares the
#    installed files and entry against the precomputed EXPECTED_FILES_DIGEST.
for f in cambricon_runner.py cambricon_container.py cambricon_runtime.py \
         cambricon_permissions.py cambricon_artifact.py; do
  sudo install -o root -g root -m 0644 "$CANDIDATE_DIR/platform_core/$f" \
    "/opt/magicmind-runner/app/platform_core/$f"
done
sudo install -o root -g root -m 0644 "$CANDIDATE_DIR/tools/cambricon_runner_preflight.py" \
  /opt/magicmind-runner/app/tools/cambricon_runner_preflight.py
sudo install -o root -g root -m 0644 "$CANDIDATE_DIR/tools/cambricon_prepare_public_root.py" \
  /opt/magicmind-runner/app/tools/cambricon_prepare_public_root.py
sudo install -o root -g root -m 0644 "$CANDIDATE_ENTRY" \
  /opt/magicmind-runner/entry/magicmind-entry.py
sudo install -o root -g root -m 0644 /dev/stdin \
  /opt/magicmind-runner/app/DEPLOYMENT_CANDIDATE_SHA <<<"$(git rev-parse HEAD)"

# 5) One-time permission initialization (only if not already present)
#    a. shared group membership for the actual Worker account (chain A only;
#       never add the Worker to the Docker group):
#       id vipuser ; verify the runner_socket_gid group is listed.
#    b. public root traverse ACL (read-only audit first, then explicit apply):
/opt/magicmind-runner/venv/bin/python -s \
  /opt/magicmind-runner/app/tools/cambricon_prepare_public_root.py \
  --profile /etc/magicmind-runner/profile.json
/opt/magicmind-runner/venv/bin/python -s \
  /opt/magicmind-runner/app/tools/cambricon_prepare_public_root.py \
  --profile /etc/magicmind-runner/profile.json --apply

# 6) Read-only preflight (must be ok before restarting anything). Both the
#    candidate SHA and the candidate files digest are required; old runner
#    files with a new SHA marker fail INSTALLED_FILES_DIGEST_MISMATCH.
/opt/magicmind-runner/venv/bin/python -s \
  /opt/magicmind-runner/app/tools/cambricon_runner_preflight.py \
  --profile /etc/magicmind-runner/profile.json \
  --runner-script /opt/magicmind-runner/app/platform_core/cambricon_runner.py \
  --runner-python /opt/magicmind-runner/venv/bin/python \
  --unit-file /etc/systemd/system/magicmind-runner.service \
  --runner-user magicmind-runner --worker-user vipuser \
  --expected-deployment-sha "$(git rev-parse HEAD)" \
  --expected-files-digest "$EXPECTED_FILES_DIGEST"

# 7) Service change (only after preflight ok)
sudo systemctl daemon-reload
sudo systemctl restart magicmind-runner.service
systemctl status magicmind-runner.service --no-pager

# 7b) After Worker and Runner v2 are both synced/restarted, re-run the existing
#     MagicMind resource detection/probe entry in the platform (resource card /
#     existing detection endpoint, same administrator flow as before).
#     RUNNER_PROTOCOL (magicmind-runner-v2) is part of the environment identity
#     digest, so old probe receipts may now report MAGICMIND_IDENTITY_CHANGED.
#     Use the existing re-detection entry to refresh that receipt; do not bypass
#     identity checks or hand-edit the receipt.

# 8) Rollback of this change / service
#    Before rollback, record the current service state (captured by command
#    substitution, no non-root redirection into root-owned directories):
CURRENT_ACTIVE="$(systemctl is-active magicmind-runner.service 2>&1 || true)"
CURRENT_ENABLED="$(systemctl is-enabled magicmind-runner.service 2>&1 || true)"
echo "$CURRENT_ACTIVE" >/tmp/magicmind-current.active
echo "$CURRENT_ENABLED" >/tmp/magicmind-current.enabled
#    a. stop magicmind-runner.service only (never the shared Docker daemon)
sudo systemctl stop magicmind-runner.service
#    b. restore the old runner files and the old marker (or remove the marker if
#       none existed) from BACKUP_DIR; restore old unit/drop-ins/profile backups
if [ -f "$BACKUP_DIR/DEPLOYMENT_CANDIDATE_SHA" ]; then
  sudo cp -a "$BACKUP_DIR/DEPLOYMENT_CANDIDATE_SHA" /opt/magicmind-runner/app/DEPLOYMENT_CANDIDATE_SHA
else
  sudo rm -f /opt/magicmind-runner/app/DEPLOYMENT_CANDIDATE_SHA
fi
for f in cambricon_runner.py cambricon_container.py cambricon_runtime.py \
         cambricon_permissions.py cambricon_artifact.py; do
  if [ -f "$BACKUP_DIR/app/platform_core/$f" ]; then
    sudo cp -a "$BACKUP_DIR/app/platform_core/$f" "/opt/magicmind-runner/app/platform_core/$f"
  else
    sudo rm -f "/opt/magicmind-runner/app/platform_core/$f"
  fi
done
if [ -f "$BACKUP_DIR/magicmind-entry.py" ]; then
  sudo cp -a "$BACKUP_DIR/magicmind-entry.py" /opt/magicmind-runner/entry/magicmind-entry.py
else
  sudo rm -f /opt/magicmind-runner/entry/magicmind-entry.py
fi
sudo cp -a "$BACKUP_DIR/magicmind-runner.service" /etc/systemd/system/magicmind-runner.service
if [ -d "$BACKUP_DIR/unit-dropins" ]; then
  sudo rm -rf /etc/systemd/system/magicmind-runner.service.d
  sudo cp -a "$BACKUP_DIR/unit-dropins" /etc/systemd/system/magicmind-runner.service.d
fi
if [ -f "$BACKUP_DIR/profile.json" ]; then
  sudo cp -a "$BACKUP_DIR/profile.json" /etc/magicmind-runner/profile.json
fi
sudo systemctl daemon-reload
#    c. restore the original service enabled/active state recorded in BACKUP_DIR
if [ "$(sudo cat "$BACKUP_DIR/service.enabled")" = "enabled" ]; then
  sudo systemctl enable magicmind-runner.service
else
  sudo systemctl disable magicmind-runner.service
fi
if [ "$(sudo cat "$BACKUP_DIR/service.active")" = "active" ]; then
  sudo systemctl start magicmind-runner.service
fi
systemctl status magicmind-runner.service --no-pager
#    d. verify restored files against the old candidate digest, then confirm
#       the restored service state matches BACKUP_DIR; re-run read-only preflight.
#    e. revoke the one-time public-root ACL entry added by the tool (optional,
#       only if no runner will use the root again):
#       setfacl -x group:<runner_socket_gid> <work_root>
#    f. per-task ACLs granted by the Worker runtime are revoked/restored by the
#       attempt itself; any stale entry on a terminal job does not authorize
#       execution (terminal status and anchor/attempt checks still reject).
```

One-time initialization scope and migration: only the public root traverse ACL
and Worker membership in `runner_socket_gid` are administrator-managed. New
projects, new tasks and valid new attempts are prepared automatically by the
existing conversion preparation entry. Existing terminal/historical jobs need
no migration and must not be re-authorized; in-flight jobs from before this
change should be restarted as a new attempt through the normal entry. No
database schema or profile schema change is required; existing profile fields
(`runner_socket_gid`, `docker_socket_gid`, `container_user`, `work_root`) are
reused. Prod permission changes, installs, image pulls and real conversions
are outside this repository change and must be arranged separately.

Minimal real-Linux verification proposal (NOT applied; requires separate workflow
authorization because existing workflows have no entry for this script): add a
single GitHub-hosted `ubuntu-24.04` job that checks out the exact candidate SHA,
installs only the `acl` package (`sudo apt-get update && sudo apt-get install -y acl`),
and runs
`sudo python3 tools/verify_cambricon_linux_handoff.py --provision-test-accounts --with-preflight --report artifacts/cambricon-linux-handoff-report.json`.
The script needs root only for isolated ephemeral UID/GID accounts/directories,
cleans them up afterwards, never starts Docker or a real MagicMind SDK, and
emits the identities, fixture modes, ACL readbacks and preflight/stub-image
limitations. Until that job is authorized and green, real Linux UID/GID/ACL
acceptance stays `BLOCKED/NOT_VERIFIED` (Windows tests and in-memory ACL doubles
prove only the contract).

Diagnostics (Chinese stage/reason and admin action, credentials never shown):
- `MAGICMIND_ACL_TOOL_UNAVAILABLE` / `MAGICMIND_ACL_UNSUPPORTED`: install/repair
  the ACL tool package or filesystem options; runtime never installs or widens.
- `MAGICMIND_PUBLIC_ROOT_NOT_PREPARED`: run the public-root audit above.
- `MAGICMIND_SHARED_GROUP_UNAVAILABLE`: Worker is not in `runner_socket_gid`.
- `MAGICMIND_PATH_REJECTED` / `MAGICMIND_TASK_AUTHORIZATION_REJECTED` from the
  runner now distinguish path traverse, job.json, attempt anchor and ONNX
  permission failures in the task log.
- `MAGICMIND_OUTPUT_PERMISSION_REJECTED`: handoff root owner/group/mode or
  mapped UID/GID mismatch; fix handoff root/profile before retrying.

## Rollback / revocation

1. Stop and disable only `magicmind-runner.service`; do not stop the shared
   Docker daemon or other platform services.
2. Remove access to the runner socket (or remove the service unit after
   stopping it) so Web/Worker callers can no longer submit requests.
3. Restore the previous `/etc/magicmind-runner/profile.json` and unit backup
   if one existed; otherwise leave the service disabled. Re-run the read-only
   preflight and confirm the runner socket no longer accepts requests.
4. Do not delete the fixed image, task work directories or final artifacts as
   part of rollback. Check for labeled `magicmind-*` containers only through
   the same administrator Docker endpoint before any separate cleanup decision.
