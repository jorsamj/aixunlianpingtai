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
   mode `0750`. The runner socket is `0660` with the same owner/group. Ensure
   `/var/lib/magicmind-platform/data` is owned `vipuser:magicmind-callers`
   with mode `2770` so Worker-created directories inherit the shared
   caller/receiver group. Before calling the runner, the Worker conversion path
   creates/verifies `work/.magicmind-runner` with mode `2770` (same inherited
   group); the runner verifies this shared handoff root without chowning it,
   creates only its per-request child directory (`0770`, mapped
   `runner_uid:caller_gid`), and normalizes the artifact to `0640`. The task
   work directory itself remains Worker-owned and is not widened. The runner
   refuses with `MAGICMIND_OUTPUT_PERMISSION_REJECTED` before the Docker
   executor if the mapped UID/GID, shared handoff root, or `0770`/`0640`
   policy cannot be established; there is no `0777` fallback.
4. Install `magicmind-runner.service` as an administrator-owned systemd unit.
   Replace `--allowed-uid 1001` with the explicit non-empty caller UID allowlist
   (`vipuser` UID; repeat `--allowed-uid` as needed). The service grants only
   `magicmind-docker` daemon access and uses `NoNewPrivileges=yes` with
   AF_UNIX-only networking.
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
   /opt/magicmind-runner/venv/bin/python -s \
     /opt/magicmind-runner/app/tools/cambricon_runner_preflight.py \
     --profile /etc/magicmind-runner/profile.json \
     --runner-script /opt/magicmind-runner/app/platform_core/cambricon_runner.py \
     --runner-python /opt/magicmind-runner/venv/bin/python \
     --unit-file /etc/systemd/system/magicmind-runner.service \
     --runner-user magicmind-runner --worker-user vipuser
   ```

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
