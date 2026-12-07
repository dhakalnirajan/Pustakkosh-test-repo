# Edge CDN, WAF and origin hardening

Pustakosh contains origin reverse-proxy examples, not a managed CDN or WAF appliance. The production operator must provision one of:

- Cloudflare CDN + WAF with the OWASP Core Ruleset/managed WAF rules, or
- AWS CloudFront + AWS WAF managed rule groups, or an equivalent provider.

## Required deployment behavior

1. Terminate public TLS at the edge using TLS 1.2+ (TLS 1.3 preferred). Redirect HTTP to HTTPS. Enable HSTS only after HTTPS works on every hostname.
2. Enable managed OWASP CRS rules in log/detection mode first. Review false positives for book metadata, Unicode Nepali/Hindi text, ISBN punctuation and JSON bodies. Then switch appropriate rules to blocking mode.
3. Add bot/credential-stuffing controls on `/api/v1/auth/login`, `/register`, and `/refresh`. Rate-limit recommendations by authenticated tenant and user at the API/Redis layer; edge IP limits alone are insufficient for a multi-tenant API.
4. Restrict the origin firewall/security group to CDN/WAF egress ranges. Reject direct-to-origin requests and spoofed forwarding headers. Configure the trusted proxy list explicitly (`FORWARDED_ALLOW_IPS`); never trust all proxy IPs by default.
5. Cache only unauthenticated public GET routes under `/api/v1/catalog/*`. Do not cache `/recommendations`, `/profiles`, `/collections`, `/activities`, `/ratings`, `/reading`, `/admin`, authorization responses, or any response with cookies/authorization. Cache keys must include query-string parameters that alter catalog output.
6. Enforce request body size, header size, upload size, method and content-type restrictions at the edge. Public API does not accept book-content uploads.
7. Send WAF events, rate-limit events, authentication failures, privileged-action audit events and origin access logs to the monitoring/SIEM sink. Redact authorization headers, refresh tokens, secrets and personal reading details.
8. Keep the inference service, Redis, database and SQS endpoints private. Public traffic must not route directly to them.

## Origin templates in this repository

- `infrastructure/nginx/pustakosh.conf`: non-Docker native deployment sample with TLS termination, security headers and coarse Nginx rate/size restrictions. Replace example domain and certificate paths. Set real proxy address ranges, not wildcard trust.
- `infrastructure/nginx/gateway.conf`: Docker Compose Nginx origin gateway. It applies request-size limits, per-peer rate limits, request IDs, security headers and JSON access logs. It does not perform OWASP CRS inspection and should only be reachable behind the managed WAF in production.
- `infrastructure/inference-haproxy.cfg`: internal model-service load balancer. It is not exposed on a host port.

## Verification checklist

- Direct origin access from the public internet is blocked.
- CDN/WAF bypass via alternate host, IP, IPv6 or untrusted `X-Forwarded-For` is blocked.
- CRS test payloads are blocked without breaking valid ISBNs, multilingual queries and catalog descriptions.
- Authorization-bearing responses are never stored in shared cache.
- Credential stuffing, tenant recommendation quota exhaustion, large JSON bodies and method/path abuse produce bounded responses and actionable logs.
- WAF and edge config are version-controlled/IaC-managed and drift monitored.
