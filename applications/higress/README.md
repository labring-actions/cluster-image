## Higress

默认安装或升级 release `higress`，命名空间为 `higress-system`。将下方镜像名替换为包含本脚本的集群镜像。

```shell
image=local/higress:v2.1.3
sealos run "$image"
```

使用官方 Chart 2.1.3 安装第二个实例时，选择独立的命名空间、未占用的 IngressClass 和 NodePort。以下示例仅在网关 Service 上发布 HTTPS。

```shell
sealos run --env NAME=higress-external --env NAMESPACE=higress-external \
  --env HELM_OPTS="--set global.ingressClass=external \
    --set higress-core.gateway.service.type=NodePort \
    --set higress-core.gateway.service.ports[0].name=https \
    --set higress-core.gateway.service.ports[0].port=443 \
    --set higress-core.gateway.service.ports[0].targetPort=443 \
    --set higress-core.gateway.service.ports[0].nodePort=30443" \
  "$image"
```

`NAME` 和 `NAMESPACE` 留空时使用各自的默认值。仅向 `HELM_OPTS` 传入可信、以空格分隔的 Helm 参数。Ingress 使用 `spec.ingressClassName: external` 选择该实例。`global.watchNamespace` 可限制监听范围，但不会收窄 Chart 授予的 RBAC 权限。
