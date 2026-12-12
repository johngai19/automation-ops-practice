#!/bin/sh
# 环境回收（第 12 章 12.9、12.13 节）：评审环境到期或分支合并后回收。
# 参数为环境名，口径与 deploy.sh 一致。回收只针对以该环境名创建的对象，
# 生产与预发环境名不在本脚本的接受范围内。
set -eu

env_name="${1:-}"
if [ -z "$env_name" ]; then
  echo "用法：teardown.sh <环境名>" >&2
  exit 2
fi
case "$env_name" in
  production|staging) echo "拒绝回收受保护环境：$env_name" >&2; exit 1 ;;
esac

echo "回收环境：$env_name"
docker rm -f "${env_name}-app" 2>/dev/null || true
docker service rm "${env_name}-app" 2>/dev/null || true
echo "回收完成：$env_name"
