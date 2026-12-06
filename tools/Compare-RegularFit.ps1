param([string]$Blender = "D:\TooLS\blender.exe")
$ErrorActionPreference = "Stop"
if (!(Test-Path -LiteralPath $Blender -PathType Leaf)) { throw "Blender not found: $Blender" }
$root = Join-Path "D:\ClothingLab\Comparisons" ("RegularFit_" + (Get-Date -Format "yyyyMMdd_HHmmss_fff"))
New-Item -ItemType Directory -Path $root -Force | Out-Null
$worker = Join-Path $PSScriptRoot "regular_fit_shirt.py"
$cards = @()
foreach ($case in @("A_geometry", "B_drape", "C_loose_drape")) {
    Write-Host "=== $case ==="
    $dir = Join-Path $root $case
    & $Blender --background --factory-startup --python-exit-code 1 --python $worker -- --case $case --output $dir | Tee-Object -FilePath (Join-Path $root "$case.log")
    $exit = $LASTEXITCODE
    $report = Join-Path $dir "report.json"
    if ($exit -ne 0 -or !(Test-Path $report)) {
        $cards += "<section><h2>$case</h2><p>Failed; see <a href='$case.log'>log</a>.</p></section>"
        continue
    }
    $r = Get-Content -Raw $report | ConvertFrom-Json
    $t = $r.topology
    $f = $r.final
    $pics = @()
    foreach ($view in @("front", "back", "left_three_quarter", "right_three_quarter")) {
        if (Test-Path (Join-Path $dir "$view.png")) {
            $pics += "<figure><img src='$case/$view.png' alt='$view'><figcaption>$view</figcaption></figure>"
        }
    }
    $note = if ($r.render_error) {"<p>Render incomplete. See report.</p>"} else {""}
    $cards += "<section><h2>$case</h2><p>Topology gate: $($r.topology_pass) | Open boundaries: $($t.boundary_components) (expected 4) | Connected components: $($t.connected_components) | Simulated: $($r.simulated) | Suspected penetration: $($f.inside_percent)% | Chest clearance median: $($f.chest_front_clearance_mm.median) mm | Waist clearance median: $($f.waist_front_clearance_mm.median) mm</p><p><a href='$case/report.json'>Report</a> | <a href='$case/shirt.blend'>Blender file</a></p>$note<div class='views'>$($pics -join '')</div></section>"
}
$body = $cards -join [Environment]::NewLine
$html = @"
<!doctype html><html lang="en"><meta charset="utf-8"><title>Regular fit experiment</title>
<style>body{font:16px system-ui;background:#20242b;color:#eee;margin:24px}section{border-top:1px solid #777;padding:16px 0}.views{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}figure{margin:0}img{width:100%;height:auto}a{color:#9cd7ff}</style>
<h1>Earth Unremembered - Regular-fit T-shirt experiment</h1>
<p>Rounded torso envelope; no sewing springs. Four expected openings: collar, hem and two cuffs. Passing topology does not establish realism. These are static review assets, not game-ready clothing.</p>
$body
</html>
"@
$page = Join-Path $root "index.html"
$html | Set-Content -Encoding UTF8 $page
Write-Host "Review: $page"
Start-Process $page
