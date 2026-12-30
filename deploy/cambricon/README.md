# MagicMind controlled runner registration

This directory is an administrator registration template for the existing
`platform_core/cambricon_runner.py` entry. It does not install, start, stop or
modify a production service or Docker daemon.

## Registration

1. Install a root-owned copy of the repository under
   `/opt/magicmind-runner/app` and a dedicated virtual environment under
   `/opt/magicmind-runner/venv`. Do not run the privileged service from a
   `vipuser`-writable checkout or another group/world-writable path.
2. Copy `profile.example.json` to `/etc/magicmind-runner/profile.json` and
   replace every placeholder with administrator-verified values:
   - `image_digest` is the full local Image ID (`sha256:<64-hex>`). A Registry
     RepoDigest is accepted only after `docker --host ... image inspect`
     resolves that digest on the same daemon to one local Image ID.
   - `docker_binary` and `docker_socket` are the administrator-owned Docker CLI
     and its independent Unix Socket. The Web/Worker accounts must not join the
     Docker group and must not use this socket directly.
   - `entry_script` is a root-owned copy of the fixed MagicMind entry script.
   - `runner_socket` belongs to the runner service and is only shared with the
     configured caller UID(s).
3. Install `magicmind-runner.service` as an administrator-owned systemd unit.
   Replace `--allowed-uid 1001` with the explicit non-empty caller UID allowlist
   (repeat `--allowed-uid` as needed). The service grants only `magicmind-docker`
   daemon access and uses `NoNewPrivileges=yes` with AF_UNIX-only networking.
4. Run the read-only preflight before starting the service:

   ```sh
   /opt/magicmind-runner/venv/bin/python -s \
     /opt/magicmind-runner/app/tools/cambricon_runner_preflight.py \
     --profile /etc/magicmind-runner/profile.json \
     --runner-script /opt/magicmind-runner/app/platform_core/cambricon_runner.py \
     --runner-python /opt/magicmind-runner/venv/bin/python
   ```

   The preflight only reads files and reports JSON; it does not modify the
   profile, socket, Docker daemon or service. It checks admin ownership/mode,
   entry script, Docker CLI/socket paths, profile validation and required
   Python modules.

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
