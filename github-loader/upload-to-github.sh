#!/usr/bin/env bash
# Universal Kiosk GitHub Repository Loader
set -euo pipefail

REPO_NAME="ha-universal-kiosk"
BRANCH="main"

if ! command -v git >/dev/null 2>&1; then
  echo "Hata: git kurulu değil."
  exit 1
fi

read -r -p "GitHub Kullanıcı Adınız: " GH_USER
read -r -p "Depo gizli olsun mu? (e/H): " IS_PRIV

if [ ! -d ".git" ]; then
  git init -b "$BRANCH"
fi

git add .
git commit -m "feat: initialize Universal Kiosk Home Assistant integration" || true

if command -v gh >/dev/null 2>&1; then
  VIS_FLAG="--public"
  if [[ "$IS_PRIV" =~ ^[EeYy]$ ]]; then
    VIS_FLAG="--private"
  fi
  gh repo create "$GH_USER/$REPO_NAME" $VIS_FLAG --source=. --remote=origin --push
else
  REMOTE_URL="https://github.com/$GH_USER/$REPO_NAME.git"
  git remote remove origin 2>/dev/null || true
  git remote add origin "$REMOTE_URL"
  git push -u origin "$BRANCH"
fi

echo "Tamamlandı! HACS Özel Depo URL: https://github.com/$GH_USER/$REPO_NAME"
