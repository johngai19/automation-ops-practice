#!/bin/sh
# 分批晋级执行（第 11 章 11.7 节）：按批次限定目标主机执行变更通道，
# 每批执行后立即走只读核查通道，核查出现差异即停批并以非零码退出。
#
# 用法：promote_batch.sh --env <环境> --batch <1|2|3>
#   批次与目标范围的对应关系：
#     1 —— 单机先行组（<环境>_batch1）
#     2 —— 扩面组（<环境>_batch2，真实规模下取目标环境的前四分之一主机）
#     3 —— 目标环境全部主机
# 批次到主机限定的换算由清单分组承担：案例清单为每个环境维护
# batch1、batch2 两个分组（见 inventories/case/hosts.yml），本脚本只做
# 组名拼接，不在脚本里计算主机比例；案例规模小，扩面组的成员按
# 「应用主机优先」取舍，比例口径在真实清单上按四分之一维护。
#
# 可覆盖的环境变量（供测试与不同控制端复用）：
#   PLAYBOOK_DIR   playbook 所在目录（默认 ansible/playbooks）
#   INVENTORY      清单路径（默认 ansible/inventories/case）
set -eu

ENV_NAME=""
BATCH=""
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_NAME="$2"; shift 2 ;;
    --batch) BATCH="$2"; shift 2 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

if [ -z "$ENV_NAME" ] || [ -z "$BATCH" ]; then
  echo "用法：promote_batch.sh --env <环境> --batch <1|2|3>" >&2
  exit 2
fi

case "$BATCH" in
  1) LIMIT_GROUP="${ENV_NAME}_batch1" ;;
  2) LIMIT_GROUP="${ENV_NAME}_batch2" ;;
  3) LIMIT_GROUP="${ENV_NAME}" ;;
  *) echo "批次只取 1、2、3，给定：$BATCH" >&2; exit 2 ;;
esac

PLAYBOOK_DIR="${PLAYBOOK_DIR:-ansible/playbooks}"
INVENTORY="${INVENTORY:-ansible/inventories/case}"

echo "晋级批次 $BATCH：环境 $ENV_NAME，目标组 $LIMIT_GROUP"
ansible-playbook -i "$INVENTORY" "$PLAYBOOK_DIR/site.yml" --limit "$LIMIT_GROUP"
ansible-playbook -i "$INVENTORY" "$PLAYBOOK_DIR/check.yml" --limit "$LIMIT_GROUP"
echo "批次 $BATCH 执行与核查完成"
