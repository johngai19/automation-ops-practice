#!/bin/sh
# 镜像扫描（第 12 章 12.13 节）：对摘要引用的镜像执行漏洞扫描。
# 扫描器以 trivy 为约定实现；扫描器缺失时明确失败，不静默跳过——
# 部署门禁依赖本步的结论，跳过等于放行未扫描的镜像。
set -eu

image="${1:-}"
if [ -z "$image" ]; then
  echo "用法：scan-image.sh <镜像@sha256:摘要>" >&2
  exit 2
fi

if ! command -v trivy >/dev/null 2>&1; then
  echo "扫描器 trivy 不在 PATH，扫描未执行" >&2
  exit 1
fi

trivy image --exit-code 1 --severity HIGH,CRITICAL "$image"
echo "镜像扫描通过：$image"
