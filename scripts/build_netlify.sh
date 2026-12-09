#!/usr/bin/env bash
# Assemble the Netlify front end: deploy/netlify/public = index.html + /static/* (no server code, no roster).
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf deploy/netlify/public
mkdir -p deploy/netlify/public/static
cp -r static/. deploy/netlify/public/static/
cp static/index.html deploy/netlify/public/index.html
echo "Built deploy/netlify/public. Deploy with:  cd deploy/netlify && npx netlify-cli deploy --prod"
