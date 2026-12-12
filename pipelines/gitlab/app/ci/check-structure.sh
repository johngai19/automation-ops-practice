#!/bin/sh
# 结构核查（第 12 章 12.13 节）：在构建之前确认仓库布局与发布必需文件齐备，
# 缺项逐行打印并以非零码退出。核查对象是本流水线约定的目录与文件，
# 不检查文件内容。
set -eu

missing=0
for path in \
  "build.sh" \
  "deploy.sh" \
  "teardown.sh" \
  "ci/verify-image.sh" \
  "ci/scan-image.sh" \
  "Dockerfile"
do
  if [ ! -f "$path" ]; then
    echo "缺失文件：$path"
    missing=1
  fi
done

if [ "$missing" -ne 0 ]; then
  exit 1
fi
echo "结构核查通过"
