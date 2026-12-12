#!/bin/sh
# 部署（第 12 章 12.13 节）：把摘要引用的镜像部署到指定环境。
# 参数：<环境名> <镜像@sha256:摘要>。环境名同时用作部署目标的命名前缀，
# 评审环境以 review-<分支> 形态传入，与 teardown.sh 的参数口径一致。
set -eu

env_name="${1:-}"
image="${2:-}"
if [ -z "$env_name" ] || [ -z "$image" ]; then
  echo "用法：deploy.sh <环境名> <镜像@sha256:摘要>" >&2
  exit 2
fi
case "$image" in
  *@sha256:*) ;;
  *) echo "镜像必须以摘要引用：$image" >&2; exit 1 ;;
esac

echo "部署 $image 到 $env_name"
# 部署动作按目标平台在此处落具体命令（容器编排的滚动更新或主机侧的
# 服务切换），命令必须以 $image 的摘要为唯一版本依据，不回退到标签。
docker service update --image "$image" "${env_name}-app" 2>/dev/null \
  || docker run -d --name "${env_name}-app" --restart unless-stopped "$image"
echo "部署完成：$env_name"
