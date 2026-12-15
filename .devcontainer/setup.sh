#!/usr/bin/env bash
# Подготовка Codespace: kind для Kubernetes и файл .env из шаблона.
set -euo pipefail
KIND_VERSION=v0.33.0
if ! command -v kind >/dev/null 2>&1; then
  curl -fsSLo /tmp/kind "https://kind.sigs.k8s.io/dl/${KIND_VERSION}/kind-linux-amd64"
  sudo install -m 0755 /tmp/kind /usr/local/bin/kind
fi
[ -f .env ] || cp .env.example .env
echo "Готово: $(docker --version 2>/dev/null || echo 'Docker запускается'), kind $(kind version 2>/dev/null | cut -d' ' -f2), $(kubectl version --client 2>/dev/null | head -1)"
