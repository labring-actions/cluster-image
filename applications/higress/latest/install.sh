#!/bin/bash
set -euo pipefail

die() { echo "higress: $*" >&2; exit 1; }

case ${PROFILE:-default} in
    default)
        [[ -z ${NAME:-}${NAMESPACE:-}${INGRESS_CLASS:-}${WATCH_NAMESPACE:-}${HTTPS_NODE_PORT:-}${GATEWAY_CPU_REQUEST:-} ]] ||
            die "custom instance settings require PROFILE=external"
        # The derived image keeps its original install.sh and chart untouched.
        if [[ ${1:-} == --base-install ]]; then
            [[ -f install.sh && ! "$0" -ef install.sh ]] || die "missing base installer"
            exec bash install.sh
        fi
        # Preserve historical word splitting for trusted Helm arguments.
        exec helm upgrade --install higress -n higress-system charts/higress --create-namespace --render-subchart-notes ${HELM_OPTS:-}
        ;;
    external) ;;
    *) die "unknown PROFILE" ;;
esac

[[ -d charts/external ]] || die "external requires v2.1.3"
[[ -z ${HELM_OPTS:-} ]] || die "HELM_OPTS is disabled for external"
for key in NAME NAMESPACE WATCH_NAMESPACE INGRESS_CLASS; do
    value=${!key:-}
    [[ $value =~ ^[a-z]([-a-z0-9]*[a-z0-9])?$ && ${#value} -le 63 ]] || die "invalid $key"
done
[[ ${#NAME} -le 53 && $NAME != higress ]] || die "invalid external release"
[[ ${#NAMESPACE} -le 47 && $NAMESPACE != "$WATCH_NAMESPACE" ]] || die "invalid gateway namespace"
for ns in "$NAMESPACE" "$WATCH_NAMESPACE"; do
    case $ns in higress-system|kube-*) die "reserved namespace $ns" ;; esac
done
case $INGRESS_CLASS in nginx|higress|true|false|null|yes|no|on|off|y|n) die "reserved class" ;; esac
[[ ${HTTPS_NODE_PORT:-} =~ ^[0-9]{5}$ && $HTTPS_NODE_PORT -ge 30000 && $HTTPS_NODE_PORT -le 32767 ]] ||
    die "HTTPS_NODE_PORT must be 30000..32767"

cpu=${GATEWAY_CPU_REQUEST:-100m}
[[ $cpu =~ ^([1-9][0-9]{0,2}|1[0-9]{3}|2000)m$ ]] || die "GATEWAY_CPU_REQUEST must be 1m..2000m"

exec helm upgrade --install "$NAME" charts/external -n "$NAMESPACE" \
    --create-namespace --skip-crds --reset-values --atomic \
    --set checkCluster=true,global.local=false,global.kind=false,global.enableStatus=false \
    --set-string "global.ingressClass=$INGRESS_CLASS,global.watchNamespace=$WATCH_NAMESPACE" \
    --set controller.automaticHttps.enabled=false,gateway.kind=DaemonSet,gateway.hostNetwork=false \
    --set-string "gateway.resources.requests.cpu=$cpu,gateway.resources.requests.memory=256Mi" \
    --set gateway.service.type=NodePort,gateway.service.externalTrafficPolicy=Local \
    --set-json "gateway.service.ports=[{\"name\":\"https\",\"protocol\":\"TCP\",\"port\":443,\"targetPort\":443,\"nodePort\":$HTTPS_NODE_PORT}]"
