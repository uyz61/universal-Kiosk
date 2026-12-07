# Universal Kiosk GitHub Repository Loader (Windows PowerShell)
param(
  [Parameter(Mandatory=$true)][string]$GitHubUser,
  [string]$RepoName = "ha-universal-kiosk",
  [string]$Branch = "main",
  [switch]$Private
)

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  Write-Error "Git kurulu degil. https://git-scm.com adresinden yukleyin."
  exit 1
}

if (-not (Test-Path ".git")) {
  git init -b $Branch
}

git add .
git commit -m "feat: initialize Universal Kiosk Home Assistant integration"

if (Get-Command gh -ErrorAction SilentlyContinue) {
  $vis = if ($Private) { "--private" } else { "--public" }
  gh repo create "$GitHubUser/$RepoName" $vis --source=. --remote=origin --push
} else {
  $remote = "https://github.com/$GitHubUser/$RepoName.git"
  git remote remove origin 2>$null
  git remote add origin $remote
  git push -u origin $Branch
}

Write-Host "Yukleme tamamlandi! HACS Custom Repository URL: https://github.com/$GitHubUser/$RepoName" -ForegroundColor Green
