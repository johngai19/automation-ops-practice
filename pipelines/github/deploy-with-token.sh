#!/bin/sh
# 以 OIDC 换得的短期凭据执行部署（第 13 章 13.7、13.13 节）。
#
# 用法：deploy-with-token.sh <staging|prod> <发布包文件>
# 凭据经环境变量 DEPLOY_TOKEN 注入：它由工作流向平台 OIDC 端点换取，
# 只在本次作业内有效。脚本不落盘、不回显凭据，只做参数与凭据护栏，
# 通过后把实际分批执行交给 promote_batch.sh 的第一批。
set -eu

if [ "$#" -ne 2 ]; then
  echo "用法：deploy-with-token.sh <staging|prod> <发布包文件>" >&2
  exit 2
fi

env_name="$1"
package="$2"

case "$env_name" in
  staging|prod) ;;
  *)
    echo "不支持的环境：$env_name（只允许 staging 或 prod）" >&2
    exit 2
    ;;
esac

if [ -z "${DEPLOY_TOKEN:-}" ]; then
  echo "DEPLOY_TOKEN 未设置：部署凭据必须由 OIDC 换取后经环境变量注入" >&2
  exit 1
fi

if [ ! -f "$package" ]; then
  echo "发布包不存在：$package" >&2
  exit 1
fi

echo "部署 $package 到 $env_name：凭据经 OIDC 换取，脚本不回显"
exec "$(dirname "$0")/../promote_batch.sh" --env "$env_name" --batch 1
