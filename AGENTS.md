# AGENTS.md

Ansible (`ansible-pull`) playbook provisioning the Gentoo `gcm-control` server (`glowing-computing-machine`) behind NGINX HTTPS and Bunny CDN.

## Related Repositories

Sibling checkouts may exist at `../<repo>`:

- https://github.com/compact-orb/glowing-computing-machine — Upstream `gcm-control` server, config flags, and NGINX example config.
- https://github.com/compact-orb/probable-doodle — Co-hosted `mail-mcp` playbook sharing the same host, NGINX vhost, Bunny CDN IP list, and lock file.
- https://github.com/compact-orb/automatic-journey — Gentoo overlay (`net-vpn/glowing-computing-machine`, `acct-user/gcm-control`, `acct-group/gcm-control`).
- https://github.com/compact-orb/potential-memory — Host Gentoo baseline (`optimize` profile and overlay setup).

## Invariants & Conventions

- **Secrets & immediate apply:** Secrets live at `/etc/ansible/secrets.d/solid-octo-couscous.yml` (`0700` dir, `0600` file). Mark secret-bearing tasks `no_log: true`. `ansible-apply-solid-octo-couscous.path` re-applies `local.yml` automatically on secrets save without waiting for git (`--only-if-changed`); both `ansible-pull` and `ansible-apply` serialize via `/usr/bin/flock /run/ansible-local.lock`.
- **Shared NGINX vhost layout:** Both this repo and `probable-doodle` write the shared `server {}` block at `/etc/nginx/conf.d/{{ domain_name }}.conf` (`roles/nginx/templates/vhost.conf`) and drop location snippets into `/etc/nginx/locations.d/{{ domain_name }}/gcm-control.conf` (keep `proxy_buffering off;`, `proxy_http_version 1.1;`, and `proxy_read_timeout 3600s;` for `/v1/events` SSE).
- **Byte-identical co-hosting parity:** Keep `roles/bunny_cdn/`, `roles/nginx/templates/vhost.conf`, and `roles/nginx/handlers/main.yml` identical to `probable-doodle` so hourly runs never fight over shared NGINX files.
- **Systemd & scope:** Keep `[Section]` keys alphabetical (`C` locale) with single trailing newlines in `roles/ansible_pull/files/*`; leave Portage package management to Portage rather than Ansible.

## Verification

```bash
ansible-playbook --connection=local --inventory=localhost, --syntax-check local.yml
systemd-analyze verify roles/ansible_pull/files/*
diff -ru roles/bunny_cdn ../probable-doodle/roles/bunny_cdn
diff -u roles/nginx/templates/vhost.conf ../probable-doodle/roles/nginx/templates/vhost.conf
diff -u roles/nginx/handlers/main.yml ../probable-doodle/roles/nginx/handlers/main.yml
```
