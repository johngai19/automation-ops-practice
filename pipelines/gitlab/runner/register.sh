gitlab-runner register \
  --non-interactive \
  --url "https://gitlab.example.com/" \
  --token "glrt-xxxxxxxxxxxx" \
  --executor "docker" \
  --docker-image "registry.example.com/caseapp/toolchain:2026.12" \
  --description "build-node-01" \
  --tag-list "docker,linux,build" \
  --run-untagged "false" \
  --locked "false"
