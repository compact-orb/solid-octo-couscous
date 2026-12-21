# solid-octo-couscous

Ansible playbook to provision a Gentoo Linux `gcm-control` server behind NGINX HTTPS and Bunny CDN.

## Prerequisites

Configure the `automatic-journey` Gentoo overlay and `optimize` profile (for example via `potential-memory`), and emerge `app-crypt/certbot`, `net-vpn/glowing-computing-machine`, and `www-servers/nginx`. Portage configuration and package installation are left to Portage rather than this playbook.

## Secrets Setup

Generate each secret with `openssl rand -hex 32` (run twice, once for `bootstrap_secret` and once for `control_secret`), then place host-specific secrets in `/etc/ansible/secrets.d/solid-octo-couscous.yml`:

```yaml
---
secrets:
  domain_name: "gcm.example.com"
  certbot_email: "admin@example.com"
  bootstrap_secret: "<64-hex-chars>"
  control_secret: "<64-hex-chars>"
  p2p_port: 41234  # optional Windscribe Ephemeral Port Forward port (0 = off)
```

Lock down permissions:

```bash
sudo install --directory --mode=0700 /etc/ansible/secrets.d
sudo chmod 0600 /etc/ansible/secrets.d/solid-octo-couscous.yml
```

Optional overrides in `vars/main.yml`: `gcm_dns_domain` (default `gcm.internal`), `gcm_dns_upstreams` (defaults to the personal Cloudflare Zero Trust Gateway DoT endpoints at `uzy7bzhftf.cloudflare-gateway.com` in `vars/main.yml`; other operators should override this with their own DoT upstreams), `gcm_p2p_port` (defaults to `secrets.p2p_port` or `0`). Secrets are written to `/etc/gcm-control/{bootstrap,control}.secret` and settings to `/etc/gcm-control/config.env`. After initial deployment, `ansible-apply-solid-octo-couscous.path` watches `/etc/ansible/secrets.d/solid-octo-couscous.yml` and re-applies `local.yml` automatically on save so `p2p_port` and secret updates take effect without waiting for a git commit.

## NGINX, TLS, and Bunny CDN

- **Shared virtual host & TLS 1.3:** `roles/nginx` writes `/etc/nginx/conf.d/<domain_name>.conf` (`server_tokens off`, canonical HTTP-to-HTTPS `301` redirect on port `80`, and TLS 1.3 only via `ssl_protocols TLSv1.3` on port `443`) and drops the `gcm-control` location snippet into `/etc/nginx/locations.d/<domain_name>/gcm-control.conf` so it co-hosts cleanly with other playbooks.
- **Rate limits & connection caps:** `/etc/nginx/conf.d/gcm-control-upstream.conf` defines per-IP rate limiting (`limit_req_zone` `gcm_ctl` at `10r/s`, applied with `burst=30 nodelay`) and per-IP connection caps (`limit_conn_zone` `gcm_ctl_conn`, applied at `8` concurrent connections), both returning HTTP `429` when exceeded.
- **Certbot automation:** `roles/nginx` issues certificates via `certbot certonly --webroot -w /var/www/letsencrypt` with `--deploy-hook "systemctl reload nginx.service"` and enables/starts `certbot.timer` for automated renewals.
- **Bunny CDN edge IP filtering:** `roles/bunny_cdn` installs `/usr/local/bin/update-bunny-ips.sh` and `update-bunny-ips.timer` to maintain `/etc/nginx/conf.d/bunny_ips.conf` (starting fail-closed until populated), and `/v1/` returns `403` whenever `$is_bunny_cdn = 0`. In Bunny Pull Zone settings, disable response buffering, compression, and caching on `/v1/events`.

## Deployment

On a host provisioned with `potential-memory` (which installs `/usr/local/sbin/verified-ansible-pull` and `/etc/ansible/{repo,github}.asc`), bootstrap with verified commit signature enforcement:

```bash
sudo /usr/local/sbin/verified-ansible-pull \
  --directory=/var/lib/ansible/solid-octo-couscous \
  --github-key-file=/etc/ansible/github.asc \
  --key-file=/etc/ansible/repo.asc \
  --url=https://github.com/compact-orb/solid-octo-couscous.git
```

For an initial bootstrap on a host without `verified-ansible-pull` yet installed, clone the repository, verify the commit signature against `roles/ansible_pull/files/repo.asc` (or `roles/ansible_pull/files/github.asc`), and run `local.yml` locally:

```bash
sudo ansible-playbook --connection=local --inventory=localhost, local.yml
```

Once applied, `ansible-pull-solid-octo-couscous.timer` runs hourly via `/usr/local/bin/ansible-pull-check.sh` and `/usr/local/sbin/verified-ansible-pull` (serialized with `/usr/bin/flock /run/ansible-local.lock`).

## Validation & CI

GitHub Actions (`.github/workflows/ci.yml`) validates every pull request and push to `main`:

- **Lint & syntax checks (`./lint.sh --lint-only`):** `bash -n` and `shellcheck` across all shell scripts (including `roles/`, `lint.sh`, `sync-probable-doodle.sh`, and `tests/test-update-bunny-ips.sh`), Python test compilation (`tests/*.py`), workflow YAML validation (`.github/workflows/*.yml`), `yamllint`, `ansible-lint`, and `ansible-playbook --syntax-check local.yml`.
- **Unit & regression tests:** `python3 -m unittest discover` and `bash tests/test-update-bunny-ips.sh`.
- **Shared `ansible-pull` parity:** `diff -u` of `repo.asc`, `github.asc`, `ansible-pull-check.sh`, and `verified-ansible-pull` against `potential-memory`.
- **Shared `probable-doodle` parity:** `diff -u` of the six files under `roles/bunny_cdn/`, `roles/nginx/handlers/main.yml`, and `roles/nginx/templates/vhost.conf` against `probable-doodle` (runs in phase-1 warn-only mode emitting GitHub warning annotations until `probable-doodle` merges the shared file sync, then promoted to blocking via `STRICT_PARITY=1`).

Run the full offline lint, unit, and regression test suite locally with:

```bash
./lint.sh
```

Check parity or sync the eight shared NGINX and Bunny CDN files into a sibling `../probable-doodle` checkout with:

```bash
./sync-probable-doodle.sh          # check mode (prints unified diffs)
./sync-probable-doodle.sh --sync   # copy all eight shared files (refuses dirty tree without --force)
```
