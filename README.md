# solid-octo-couscous

Ansible playbook to provision a Gentoo Linux `gcm-control` server directly behind NGINX HTTPS.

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

Optional overrides in `vars/main.yml`: `gcm_dns_domain` (default `gcm.internal`), `gcm_dns_upstreams` (default Quad9 and Cloudflare DoT), `gcm_p2p_port` (defaults to `secrets.p2p_port` or `0`). Secrets are written to `/etc/gcm-control/{bootstrap,control}.secret` and settings to `/etc/gcm-control/config.env`. After initial deployment, `ansible-apply-solid-octo-couscous.path` watches `/etc/ansible/secrets.d/solid-octo-couscous.yml` and re-applies `local.yml` automatically on save so `p2p_port` and secret updates take effect without waiting for a git commit.

NGINX restricts `/v1/` to Bunny CDN edge IPs via `roles/bunny_cdn` and co-hosts cleanly with other playbooks via `/etc/nginx/conf.d/<domain_name>.conf` and `/etc/nginx/locations.d/<domain_name>/*.conf`. In Bunny Pull Zone settings, disable response buffering, compression, and caching on `/v1/events`.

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

GitHub Actions (`.github/workflows/ci.yml`) validates every pull request and push to `main` with:

```bash
ansible-playbook --syntax-check local.yml
yamllint -d "{extends: default, rules: {line-length: {max: 120}}}" local.yml vars/main.yml roles/
bash -n roles/ansible_pull/files/ansible-pull-check.sh roles/ansible_pull/files/verified-ansible-pull roles/bunny_cdn/files/update-bunny-ips.sh
shellcheck roles/ansible_pull/files/ansible-pull-check.sh roles/ansible_pull/files/verified-ansible-pull roles/bunny_cdn/files/update-bunny-ips.sh
```
