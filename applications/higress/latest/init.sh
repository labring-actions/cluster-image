#!/bin/bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
version=${3:-$(basename "$PWD")}
version=${version#v}
[[ $version != latest ]] || version=2.1.3

rm -rf charts && mkdir charts
helm pull higress --repo https://higress.io/helm-charts --version "$version" -d charts --untar

# Helm can leave an empty archive-named directory beside the unpacked chart.
# Sealos scans every child of charts/ as a chart.
archive="charts/higress-$version.tgz"
if [[ -d $archive ]]; then
    rmdir "$archive"
fi

# Only the audited version gets an external variant. Keep the umbrella intact.
if [[ $version == 2.1.3 ]]; then
    cp -R charts/higress/charts/higress-core charts/external
    cd charts/external
    rm -r crds
    rm templates/{clusterrole,controller-clusterrole,controller-role,role}.yaml
    cp ../../external/*.yaml templates/
    # With a separate watch namespace Pilot does not populate the gateway CA
    # ConfigMap. Project only the public self-signed CA, never its private key.
    awk '
        /^    - name: higress-ca-root-cert$/ {
            print
            if (getline != 1 || $0 != "      configMap:") exit 1
            if (getline != 1 || $0 != "        name: higress-ca-root-cert") exit 1
            print "      secret:"
            print "        secretName: istio-ca-secret"
            print "        items:"
            print "          - key: ca-cert.pem"
            print "            path: root-cert.pem"
            replaced++
            next
        }
        { print }
        END { if (replaced != 1) exit 1 }
    ' templates/_pod.tpl > _pod.tmp
    mv _pod.tmp templates/_pod.tpl
    # SDS checks list permission via SubjectAccessReview. The gateway itself
    # only needs the explicitly projected istio-ca token.
    printf "\nautomountServiceAccountToken: false\n" >> templates/serviceaccount.yaml
    cd ../..
fi

cat <<'KUBE' > Kubefile
FROM scratch
COPY charts charts
COPY registry registry
COPY install.sh install.sh
CMD ["bash install.sh"]
KUBE
