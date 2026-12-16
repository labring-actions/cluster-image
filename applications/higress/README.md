# Higress 集群镜像

## 构建和默认安装

在仓库根目录执行以下命令。示例使用本地镜像名，请在运行 Sealos 的机器上构建，或替换成实际可用的新镜像。已有同名上游镜像不一定包含此改动。

```bash
work=$(mktemp -d)
cp -R applications/higress/latest/. "$work/"
cd "$work"
bash init.sh amd64 higress v2.1.3
sealos build --isolation=chroot --platform linux/amd64 -t local/higress:v2.1.3-external -f Kubefile .
```

仓库的 `.github/scripts/apps.sh` 会将 latest 复制到版本目录，传入架构、应用名和版本，再用生成的 Kubefile 构建。arm64 构建时同时替换两处架构。外网模式仅支持已核对的 2.1.3。运行端需有 Bash 和 Helm 3（测试版本 3.12.3）。

```bash
image=local/higress:v2.1.3-external
sealos run "$image"
# 默认实例也可沿用原有 Helm 参数
sealos run --env HELM_OPTS="--set higress-console.domain=console.example.com" "$image"
```

默认仍用原始 umbrella Chart，在 higress-system 中安装或升级 higress，保留控制台、CRD、服务类型及原有权限。已有兼容实例时可跳过这一步。先核实共享 CRD 版本，不要为增加外网实例而覆盖原有安装。

## 保留已有定制镜像的默认安装

社区 Chart 默认值可能与已有发行版不同。先核对原镜像的安装脚本、Chart、IngressClass、服务端口、证书来源和附加资源。已有定制入口时，直接安装外网实例即可，无需重装原入口。

如果希望一个镜像同时保留原发行版默认安装逻辑，可以在上述 init.sh 完成后，用 Kubefile.extend 在本地构建派生镜像。BASE_IMAGE 应是本地已有、可信、同架构的 Higress 2.1.3 集群镜像，原入口必须是从工作目录执行 bash install.sh，且未占用 charts/external 或 higress-profile.sh。先检查两个离线仓库的同名镜像摘要一致。仅在已获授权的环境内使用派生镜像。

```bash
sealos build --pull=never --isolation=chroot --platform linux/amd64 \
  --build-arg BASE_IMAGE="$BASE_IMAGE" -t local/higress:derived -f Kubefile.extend .
```

派生镜像无参运行时调用原 install.sh，保留原 Chart、配置读取和 HELM_OPTS 行为。PROFILE=external 时使用独立的外网 Chart。两个构建方式都不会给原安装自动补齐动态分配的 NodePort。若依赖固定端口，优先原位升级，避免先卸载导致端口变化或依赖的自定义资源被删除。

## 添加外网实例

先准备独立的业务空间 external-apps 和其中的服务、TLS Secret。higress-external 用作专属控制面空间，可由 Helm 创建。不要与其他实例混用。安装账号需能读取 CRD、Namespace、所有 Service 和目标对象，并有创建对应资源、绑定权限及管理 Helm release 的权限。

```bash
sealos run --env NAME=higress-external --env NAMESPACE=higress-external \
  --env INGRESS_CLASS=external --env WATCH_NAMESPACE=external-apps \
  --env HTTPS_NODE_PORT=30443 --env PROFILE=external "$image"
```

Sealos v4.3.0 的 pkg/apply/args.go 用 StringSlice 接收多次 --env，pkg/apply/run.go 写入集群环境，pkg/guest/guest.go 通过 WrapperShell 导出到 CMD。镜像直接执行 bash install.sh。仅传可信参数，避免逗号和 shell 元字符。若集群或主机保留了旧环境，先核对生效值。外网模式要求全部五个配置项，拒绝 HELM_OPTS。名称使用小写字母开头的 DNS 标签，release 最长 53 字符，控制面空间最长 47 字符，端口限 30000–32767。

- 独立 core Chart 部署控制器 Deployment 和网关 DaemonSet，无控制台。IngressClass 不设为默认，禁止使用 nginx 或 higress。业务 Ingress 指定 spec.ingressClassName 为 external，移除冲突的旧 class 注解，在 spec.tls 指定域名及同空间 secretName。自动签证和 Ingress 状态写入已关闭。
- 控制器和 Pilot 分别设置 --watchNamespace 和 ISTIO_WATCH_NAMESPACE。业务空间仅授予读取权限，包括该空间全部 Secret，应单独划分信任边界。集群级权限限于读取节点、空间、IngressClass、CRD，列举和监听 MutatingWebhookConfiguration（Pilot 同步默认修订所需），以及创建认证和鉴权审查。默认实例仍保留原 Chart 的全局权限，请另行检查原控制器是否监听所有 class。
- 独立控制面使用 Pilot 生成的自签 CA。网关仅挂载 istio-ca-secret 的 ca-cert.pem 为 root-cert.pem，避免等待跨空间模式下未生成的 CA ConfigMap。SDS 通过 SubjectAccessReview 检查网关在自身空间的 Secret list 权限，该权限可读该空间全部 Secret。网关不自动挂载默认 API 令牌，仅投射 istio-ca 令牌，不授予业务空间 Secret 访问权限。不要在控制面空间运行不可信工作负载。
- 外网网关每节点预留 100m CPU、256Mi 内存，保留上游 2 核、2Gi 上限，上线前按流量评估容量。仅外网模式可用 --env GATEWAY_CPU_REQUEST=100m 调整 CPU 请求，范围 1m 到 2000m。较小请求仅适合低负载测试。网关不启用 hostNetwork、hostPort，仅发布 TCP 30443 → 443，externalTrafficPolicy 为 Local。节点仅在有本地就绪网关时接收流量。限制防火墙和上游负载均衡的入口及目标节点。该配置不关闭 Pod 内部 HTTP 监听，也不会限制原实例的公网入口。
- 复用 wasmplugins、http2rpcs、mcpbridges、envoyfilters 四项 CRD，检查 served 版本，不安装或删除它们。安装前核对 Service 的 nodePort 和 healthCheckNodePort，端口分配最终以 API Server 为准。另行核对节点进程、hostPort 和自定义端口范围。
- 原命令可重复升级，允许修改端口。Sealos 5.1.2-rc6 重跑同一镜像时会提示确认，核对应用名后可用 sealos run --force 跳过交互。这只影响 Sealos 的应用覆盖确认，不给 Helm 传 --force。遇到归属冲突、身份记录丢失、class 或业务空间变更时停止。不要强制接管、改写 Helm 注解或并发修改资源。升级使用 --atomic，失败后检查 helm history 和 Pod 日志。

## 验收与卸载

```bash
helm list -A
kubectl get ingressclass higress external -o yaml
kubectl -n higress-external get deploy,ds,svc,pods -o wide
kubectl -n higress-external logs deploy/higress-controller --all-containers
kubectl auth can-i list secrets -n higress-system --as=system:serviceaccount:higress-external:higress-controller
```

最后一项应返回 no。用带正确 SNI 的 HTTPS 请求验证证书和路由，同时验证其他空间、其他 class 和无 class 的测试路由均未接入外网。检查 Pilot 和控制器日志中是否有 Forbidden 或缓存同步失败，尤其是启用额外 Istio API 时。不要为排错直接授予全局 Secret 权限。

先摘除外网流量，在仓库 applications/higress 目录执行以下命令。确保 Helm 和 kubectl 使用同一集群上下文，检查期间暂停其他变更。脚本需要 Python 3 和 PyYAML，逐项检查 18 个对象的 Helm 归属，缺失或归属不符时中止。检查与卸载之间没有事务锁。

```bash
python3 uninstall.py higress-external higress-external
python3 uninstall.py higress-external higress-external --execute
```

卸载保留两个命名空间、业务资源、共享 CRD 及默认实例。不要删除整个命名空间或批量清理 CRD。卸载后复查默认实例及业务路由。

## 回归

在 applications/higress 下运行 `python3 -B test.py`。需要 Bash、Helm 3、Python 3、PyYAML 和访问 Chart 仓库的网络。测试在临时目录下载真实 Chart，对比默认清单和双实例资源，模拟集群查询检查端口、归属、升级和卸载保护。测试不会连接 Kubernetes。真实 Sealos 构建、Pod 就绪、权限、TLS 流量及回滚仍需在独立测试集群验收。
