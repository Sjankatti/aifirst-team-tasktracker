# AI FIRST Team task tracker: push the code to GitHub and publish the web app on Netlify.
# Run from the project folder (the one containing app\, static\ and deploy\):
#   powershell -ExecutionPolicy Bypass -File scripts\publish.ps1
# Needs: Git for Windows, Node.js (for npx). Create the empty PRIVATE repo
#   https://github.com/Sjankatti/aifirst-team-tasktracker   on github.com first (no README).

$ErrorActionPreference = "Stop"
$Repo   = "https://github.com/Sjankatti/aifirst-team-tasktracker.git"
$SiteId = "cb3a2cd7-ea89-4233-9f91-e614a8722150"   # Netlify project: aifirst-team-dsu
Set-Location (Split-Path $PSScriptRoot -Parent)

# ---- 1. GitHub ---------------------------------------------------------------
Write-Host "`n== Pushing to GitHub ==" -ForegroundColor Cyan
if (-not (Test-Path .git)) {
  git init -b main | Out-Null
  git add -A
  git commit -m "AI FIRST Team task tracker" | Out-Null
}
# Never publish secrets
$bad = git ls-files | Select-String -Pattern '(^|/)\.env$|creds|sign-in_details'
if ($bad) { throw "Refusing to push: secret-looking files are tracked: $bad" }
git branch -M main
if (git remote | Select-String -Quiet '^origin$') { git remote set-url origin $Repo } else { git remote add origin $Repo }
git push -u origin main       # a browser window opens the first time to sign in to GitHub

# ---- 2. Netlify --------------------------------------------------------------
Write-Host "`n== Building the Netlify site ==" -ForegroundColor Cyan
$pub = "deploy\netlify\public"
if (Test-Path $pub) { Remove-Item $pub -Recurse -Force }
New-Item -ItemType Directory -Force "$pub\static" | Out-Null
Copy-Item static\* "$pub\static" -Recurse -Force
Copy-Item static\index.html "$pub\index.html" -Force

Write-Host "`n== Deploying to Netlify ==" -ForegroundColor Cyan
Push-Location deploy\netlify
npx --yes netlify-cli login          # opens the browser once to authorise
npx --yes netlify-cli deploy --prod --dir public --site $SiteId
Pop-Location

Write-Host "`nDone. Open https://aifirst-team-dsu.netlify.app" -ForegroundColor Green
