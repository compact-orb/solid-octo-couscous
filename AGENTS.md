# AGENTS.md

Ansible (`ansible-pull`) playbook provisioning the Gentoo `gcm-control` server (`glowing-computing-machine`) behind NGINX HTTPS and Bunny CDN.

## Related Repositories

Sibling checkouts may exist at `../<repo>`:

- https://github.com/compact-orb/glowing-computing-machine — Upstream `gcm-control` server, config flags, and NGINX example config.
- https://github.com/compact-orb/probable-doodle — Co-hosted `mail-mcp` playbook sharing the same host, NGINX vhost, Bunny CDN IP list, and lock file.
- https://github.com/compact-orb/automatic-journey — Gentoo overlay (`net-vpn/glowing-computing-machine`, `acct-user/gcm-control`, `acct-group/gcm-control`).
- https://github.com/compact-orb/potential-memory — Host Gentoo baseline (`optimize` profile and overlay setup).

## Invariants & Conventions

- **Secrets & immediate apply:** Secrets live at `/etc/ansible/secrets.d/solid-octo-couscous.yml` (`0700` dir, `0600` file). Mark secret-bearing tasks `no_log: true`. `ansible-apply-solid-octo-couscous.path` re-applies `local.yml` automatically on secrets save without waiting for git; `ansible-pull`, `ansible-apply`, and `update-bunny-ips` serialize via `/usr/bin/flock /run/ansible-local.lock`.
- **Verified `ansible-pull` parity:** Keep `roles/ansible_pull/files/{repo.asc,github.asc,ansible-pull-check.sh,verified-ansible-pull}` byte-identical to `potential-memory/roles/ansible_pull/files/` so co-hosting never conflicts on `/etc/ansible/{repo,github}.asc`, `/usr/local/bin/ansible-pull-check.sh`, or `/usr/local/sbin/verified-ansible-pull` and inherits `potential-memory`'s AppArmor profile.
- **Shared NGINX vhost layout & hardening:** Both this repo and `probable-doodle` write the shared `server {}` block at `/etc/nginx/conf.d/{{ domain_name }}.conf` (`roles/nginx/templates/vhost.conf`: `server_tokens off`, HTTP-to-HTTPS `301` redirect, TLS 1.3 only via `ssl_protocols TLSv1.3`) and drop location snippets into `/etc/nginx/locations.d/{{ domain_name }}/gcm-control.conf` (keep `proxy_buffering off;`, `proxy_http_version 1.1;`, and `proxy_read_timeout 3600s;` for `/v1/events` SSE). Keep per-IP rate limits (`limit_req_zone` `gcm_ctl`, `10r/s`, `burst=30 nodelay`, HTTP `429`), per-IP connection caps (`limit_conn_zone` `gcm_ctl_conn`, `8` connections, HTTP `429`), Certbot webroot issuance (`/var/www/letsencrypt`, `--deploy-hook "systemctl reload nginx.service"`) with `certbot.timer`, and Bunny CDN edge IP filtering (`roles/bunny_cdn`, fail-closed `/etc/nginx/conf.d/bunny_ips.conf`, `update-bunny-ips.timer`, `$is_bunny_cdn = 0` returning `403` on `/v1/`).
- **Byte-identical co-hosting parity:** Keep `roles/bunny_cdn/`, `roles/nginx/templates/vhost.conf`, and `roles/nginx/handlers/main.yml` identical to `probable-doodle` so hourly runs never fight over shared NGINX files.
- **Systemd & scope:** Keep `[Section]` keys alphabetical (`C` locale) with single trailing newlines in systemd unit files (`roles/ansible_pull/files/*.{service,timer,path}`, `roles/bunny_cdn/files/*.{service,timer}`); leave Portage package management to Portage rather than Ansible.

## Verification

`./lint.sh` runs `bash -n` and `shellcheck` across all shell scripts (including `roles/`, `lint.sh`, `sync-probable-doodle.sh`, and `tests/test-update-bunny-ips.sh`), Python test compilation (`tests/*.py`), workflow YAML validation (`.github/workflows/*.yml`), `yamllint`, `ansible-lint`, `ansible-playbook --syntax-check local.yml`, `python3 -m unittest discover`, and `bash tests/test-update-bunny-ips.sh`. Use `./sync-probable-doodle.sh` (check mode by default, `--sync` to copy all eight shared files into a clean `../probable-doodle` checkout, or `--sync --force` to overwrite a dirty working tree) to keep `probable-doodle` in parity:

```bash
./lint.sh
./sync-probable-doodle.sh
./sync-probable-doodle.sh --sync
systemd-analyze verify roles/ansible_pull/files/*.service roles/ansible_pull/files/*.timer roles/ansible_pull/files/*.path roles/bunny_cdn/files/*.service roles/bunny_cdn/files/*.timer
diff -u roles/ansible_pull/files/repo.asc ../potential-memory/roles/ansible_pull/files/repo.asc
diff -u roles/ansible_pull/files/github.asc ../potential-memory/roles/ansible_pull/files/github.asc
diff -u roles/ansible_pull/files/ansible-pull-check.sh ../potential-memory/roles/ansible_pull/files/ansible-pull-check.sh
diff -u roles/ansible_pull/files/verified-ansible-pull ../potential-memory/roles/ansible_pull/files/verified-ansible-pull
diff -ru roles/bunny_cdn ../probable-doodle/roles/bunny_cdn
diff -u roles/nginx/templates/vhost.conf ../probable-doodle/roles/nginx/templates/vhost.conf
diff -u roles/nginx/handlers/main.yml ../probable-doodle/roles/nginx/handlers/main.yml
```
