# AGENTS.md

Ansible (`ansible-pull`) playbook provisioning the Gentoo `gcm-control` server (`glowing-computing-machine`) behind NGINX HTTPS and Bunny CDN.

## Related Repositories

Sibling checkouts may exist at `../<repo>`:

- https://github.com/compact-orb/glowing-computing-machine — Upstream `gcm-control` server, config flags, and NGINX example config.
- https://github.com/compact-orb/probable-doodle — Co-hosted `mail-mcp` playbook sharing the same host, NGINX vhost, Bunny CDN IP list, and lock file.
- https://github.com/compact-orb/automatic-journey — Gentoo overlay (`net-vpn/glowing-computing-machine`, `acct-user/gcm-control`, `acct-group/gcm-control`).
- https://github.com/compact-orb/potential-memory — Host Gentoo baseline (`optimize` profile and overlay setup).

## Invariants & Conventions

- **Secrets & immediate apply:** Secrets live at `/etc/ansible/secrets.d/solid-octo-couscous.yml` (`0700` dir, `0600` file). Mark secret-bearing tasks `no_log: true`. `ansible-apply-solid-octo-couscous.path` re-applies `local.yml` automatically on secrets save without waiting for git; both `ansible-pull` and `ansible-apply` serialize via `/usr/bin/flock /run/ansible-local.lock`.
- **Verified `ansible-pull` parity:** Keep `roles/ansible_pull/files/{repo.asc,github.asc,ansible-pull-check.sh,verified-ansible-pull}` byte-identical to `potential-memory/roles/ansible_pull/files/` so co-hosting never conflicts on `/etc/ansible/{repo,github}.asc`, `/usr/local/bin/ansible-pull-check.sh`, or `/usr/local/sbin/verified-ansible-pull` and inherits `potential-memory`'s AppArmor profile.
- **Shared NGINX vhost layout:** Both this repo and `probable-doodle` write the shared `server {}` block at `/etc/nginx/conf.d/{{ domain_name }}.conf` (`roles/nginx/templates/vhost.conf`) and drop location snippets into `/etc/nginx/locations.d/{{ domain_name }}/gcm-control.conf` (keep `proxy_buffering off;`, `proxy_http_version 1.1;`, and `proxy_read_timeout 3600s;` for `/v1/events` SSE).
- **Byte-identical co-hosting parity:** Keep `roles/bunny_cdn/`, `roles/nginx/templates/vhost.conf`, and `roles/nginx/handlers/main.yml` identical to `probable-doodle` so hourly runs never fight over shared NGINX files.
- **Systemd & scope:** Keep `[Section]` keys alphabetical (`C` locale) with single trailing newlines in systemd unit files (`roles/ansible_pull/files/*.{service,timer,path}`, `roles/bunny_cdn/files/*.{service,timer}`); leave Portage package management to Portage rather than Ansible.

## Verification

```bash
ansible-playbook --syntax-check local.yml
yamllint -d "{extends: default, rules: {line-length: {max: 120}}}" local.yml vars/main.yml roles/
bash -n roles/ansible_pull/files/ansible-pull-check.sh roles/ansible_pull/files/verified-ansible-pull roles/bunny_cdn/files/update-bunny-ips.sh
shellcheck roles/ansible_pull/files/ansible-pull-check.sh roles/ansible_pull/files/verified-ansible-pull roles/bunny_cdn/files/update-bunny-ips.sh
systemd-analyze verify roles/ansible_pull/files/*.service roles/ansible_pull/files/*.timer roles/ansible_pull/files/*.path roles/bunny_cdn/files/*.service roles/bunny_cdn/files/*.timer
diff -u roles/ansible_pull/files/repo.asc ../potential-memory/roles/ansible_pull/files/repo.asc
diff -u roles/ansible_pull/files/github.asc ../potential-memory/roles/ansible_pull/files/github.asc
diff -u roles/ansible_pull/files/ansible-pull-check.sh ../potential-memory/roles/ansible_pull/files/ansible-pull-check.sh
diff -u roles/ansible_pull/files/verified-ansible-pull ../potential-memory/roles/ansible_pull/files/verified-ansible-pull
diff -ru roles/bunny_cdn ../probable-doodle/roles/bunny_cdn
diff -u roles/nginx/templates/vhost.conf ../probable-doodle/roles/nginx/templates/vhost.conf
diff -u roles/nginx/handlers/main.yml ../probable-doodle/roles/nginx/handlers/main.yml
```
