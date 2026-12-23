#!/usr/bin/env bash
set -euo pipefail

CERT_DIR="${1:-nginx/certs}"
mkdir -p "$CERT_DIR"

MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*" \

# 禁用 MSYS/MSYS2 的 POSIX 路径转换，防止 Git Bash 把 -subj 的 /CN=... 转成 Windows 路径
MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*" \
openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout "$CERT_DIR/server.key" \
  -out "$CERT_DIR/server.crt" \
  -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"

chmod 600 "$CERT_DIR/server.key"
chmod 644 "$CERT_DIR/server.crt"

echo "自签证书已生成: $CERT_DIR/server.crt"
