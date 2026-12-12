#!/bin/sh
# 镜像构建（第 12 章 12.13 节）：构建后把镜像摘要写入 digest.txt，
# 供后续作业以 dotenv 报告传递摘要（见 .gitlab-ci.yml 的 build 作业）。
# 部署链路只使用摘要，不使用可变标签。
set -eu

image_repo="${IMAGE_REPO:-registry.example.com/caseapp}"
tag="${CI_COMMIT_SHA:-local}"

docker build -t "${image_repo}:${tag}" .
docker push "${image_repo}:${tag}"

digest="$(docker inspect --format '{{index .RepoDigests 0}}' "${image_repo}:${tag}")"
printf '%s\n' "$digest" > digest.txt
echo "IMAGE_DIGEST=${digest}" > image.env
echo "构建完成：$digest"
