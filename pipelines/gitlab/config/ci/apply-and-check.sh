#!/bin/sh
# 变更与核查三步（第 12 章 12.14 节）：对指定环境依次执行
#   1. 变更通道（site.yml）把期望状态应用到该环境；
#   2. 核查通道（check.yml）以只读方式复核同一份期望定义；
#   3. 断言核查无差异——核查报告中任一主机 changed 非零即以失败退出。
# 三步同属一个作业，中途失败即停，后一步不执行。
#
# 用法：apply-and-check.sh <dev|staging|production>
# 环境名到清单组名的映射在本脚本内固定：dev、staging 直接同名，
# production 对应清单的 prod 组。
set -eu

env_name="${1:-}"
case "$env_name" in
  dev) group="dev" ;;
  staging) group="staging" ;;
  production) group="prod" ;;
  *) echo "用法：apply-and-check.sh <dev|staging|production>" >&2; exit 2 ;;
esac

PLAYBOOK_DIR="${PLAYBOOK_DIR:-ansible/playbooks}"
INVENTORY="${INVENTORY:-ansible/inventories/case}"
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT

echo "第一步：变更通道应用到 $group"
ansible-playbook -i "$INVENTORY" "$PLAYBOOK_DIR/site.yml" --limit "$group"

echo "第二步：核查通道复核 $group"
ansible-playbook -i "$INVENTORY" "$PLAYBOOK_DIR/check.yml" --limit "$group" \
  | tee "$workdir/check.log"

echo "第三步：断言核查零差异"
if grep -E 'changed=[1-9][0-9]*' "$workdir/check.log" >/dev/null; then
  echo "核查发现差异，晋级中止" >&2
  grep -E 'changed=[1-9][0-9]*' "$workdir/check.log" >&2
  exit 1
fi
echo "三步完成：$env_name 已收敛且核查零差异"
