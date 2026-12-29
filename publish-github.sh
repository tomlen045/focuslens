#!/bin/bash
# focuslens GitHub 发布（GH_TOKEN 走钥匙串）
set -e
REPO="focuslens"
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

GH_TOKEN=$(security find-generic-password -s GH_TOKEN -a tomlen045 -w 2>/dev/null)
[ -z "$GH_TOKEN" ] && echo "NO GH_TOKEN (skip github)" && exit 0

code=$(curl -s -o /tmp/fl_gh.json -w '%{http_code}' -X POST \
  -H "Authorization: token $GH_TOKEN" \
  -H "Accept: application/vnd.github+json" \
  https://api.github.com/user/repos \
  -d '{"name":"focuslens","description":"spotlight index archaeology lens: mdutil per-volume switches, mdfind visibility oracles, .Spotlight-V100 store census, dmg ghost-mount morgue; zero deps, read-only","private":false}')
echo "create: $code $(head -c 150 /tmp/fl_gh.json)"

git remote remove gh 2>/dev/null || true
git remote add gh "https://tomlen045:$GH_TOKEN@github.com/tomlen045/$REPO.git"
export GIT_TERMINAL_PROMPT=0
for i in 1 2 3 4; do
  if git push -q -u gh main 2>/dev/null; then echo "pushed (main) attempt $i"; break; fi
  echo "push attempt $i failed, retry after ${i}x4s"; sleep $((i*4));
done

echo "--- github anonymous readback ---"
echo "api:  $(curl -s -o /dev/null -w '%{http_code}' -m 15 https://api.github.com/repos/tomlen045/$REPO)"
echo "raw:  $(curl -s -o /dev/null -w '%{http_code}' -L -m 15 https://raw.githubusercontent.com/tomlen045/$REPO/main/README.md)"
echo "cdn:  $(curl -s -o /dev/null -w '%{http_code}' -L -m 15 https://gcore.jsdelivr.net/gh/tomlen045/$REPO@main/README.md)"
