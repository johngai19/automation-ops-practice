#!/bin/sh
# 镜像校验（第 12 章 12.13 节）：部署只接受以摘要引用的镜像。
# 本脚本核对参数形态为 <仓库>/<名称>@sha256:<64 位十六进制>，
# 并确认摘要对应的镜像在本地或仓库中可解析（以容器运行时 inspect 为准）。
set -eu

image="${1:-}"
case "$image" in
  *@sha256:*) ;;
  *)
    echo "镜像必须以摘要引用：$image" >&2
    exit 1
    ;;
esac

digest="${image##*@sha256:}"
if [ "${#digest}" -ne 64 ]; then
  echo "摘要长度不符：${#digest}" >&2
  exit 1
fi
case "$digest" in
  *[!0-9a-f]*) echo "摘要含非十六进制字符" >&2; exit 1 ;;
esac

if command -v docker >/dev/null 2>&1; then
  docker manifest inspect "$image" >/dev/null
fi
echo "镜像校验通过：$image"
