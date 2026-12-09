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

```bash
sudo ansible-pull \
  --directory=/var/lib/ansible/solid-octo-couscous \
  --url=https://github.com/compact-orb/solid-octo-couscous.git
```
