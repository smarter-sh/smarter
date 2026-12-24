# The cert-manager ClusterIssuer of one custom domain: it issues the TLS certificate of each host on the
# domain, e.g. support.example.com, one certificate per host, never a wildcard. It answers Let's Encrypt's
# DNS-01 challenges in the custom domain's own DNS zone: the platform's ClusterIssuer can only write to the
# platform's zone. A ClusterIssuer, not a namespaced Issuer, because cert-manager lets only a ClusterIssuer
# use its own (ambient) cloud credentials. See smarter.apps.core.customdomain.cluster_issuer.
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata:
  name: ${name}
  labels:
    app.kubernetes.io/application-group: ${app_name}
    app.kubernetes.io/name: ${app_name}
    smarter.sh/namespace: ${environment_namespace}
    smarter.sh/custom-domain: ${domain}
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    email: ${email}
    # one ACME account for all of the environment's custom domains, so that deleting a domain's issuer
    # leaves no account key behind.
    privateKeySecretRef:
      name: ${account_key_secret}
    solvers:
      - selector:
          dnsZones:
            - ${domain}
        dns01:
          route53:
            region: ${aws_region}
            hostedZoneID: ${hosted_zone_id}
