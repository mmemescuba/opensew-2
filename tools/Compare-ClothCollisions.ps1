param([string]$Blender = "D:\TooLS\blender.exe")
$ErrorActionPreference = "Stop"
if (!(Test-Path -LiteralPath $Blender -PathType Leaf)) { throw "Blender not found: $Blender" }
$root = Join-Path "D:\ClothingLab\Comparisons" ("Collision_" + (Get-Date -Format "yyyyMMdd_HHmmss_fff"))
New-Item -ItemType Directory -Path $root -Force | Out-Null
$worker = Join-Path $PSScriptRoot "audit_shirt_motion.py"
$cards = @()
$rows = @()
foreach ($profile in @("baseline", "precision", "clearance")) {
    Write-Host "=== $profile ==="
    $out = Join-Path $root $profile
    & $Blender --background --factory-startup --python-exit-code 1 --python $worker -- --output $out --profile $profile | Tee-Object -FilePath (Join-Path $root "$profile.log")
    $exit = $LASTEXITCODE
    $reportPath = Join-Path $out "report.json"
    if ($exit -ne 0 -or !(Test-Path $reportPath)) {
        $cards += "<section><h2>$profile</h2><p>Failed. <a href='$profile.log'>Log</a></p></section>"
        continue
    }
    $r = Get-Content -Raw $reportPath | ConvertFrom-Json
    $peak = ($r.timeline | Measure-Object max_suspected_depth_mm -Maximum).Maximum
    $pairs = ($r.timeline | Measure-Object overlapping_triangle_pairs -Maximum).Maximum
    $rows += [pscustomobject]@{
        profile=$profile; total_frames=$r.total_frames
        overlap_frames=$r.frames_with_triangle_overlap
        depth_over_4mm_frames=$r.frames_with_depth_over_4mm
        peak_depth_mm=$peak; peak_triangle_pairs=$pairs
        peak_cloth_p95_mm=$r.peak_cloth_vs_skin_p95_mm
    }
    $pics = @()
    $worst = $r.timeline | Sort-Object @{Expression="max_suspected_depth_mm";Descending=$true}, @{Expression="overlapping_triangle_pairs";Descending=$true} | Select-Object -First 1
    $worstDir = "frame_{0:000}" -f $worst.frame
    foreach ($frameDir in @("frame_025", $worstDir, "frame_049") | Select-Object -Unique) {
        foreach ($view in @("front","right_three_quarter")) {
            if (Test-Path (Join-Path $out "$frameDir\$view.png")) {
                $pics += "<figure><img src='$profile/$frameDir/$view.png'><figcaption>$frameDir - $view</figcaption></figure>"
            }
        }
    }
    $cards += "<section><h2>$profile</h2><p>Overlap frames: $($r.frames_with_triangle_overlap)/$($r.total_frames) | Depth over 4 mm: $($r.frames_with_depth_over_4mm) | Peak measured depth: $peak mm | Peak cloth P95: $($r.peak_cloth_vs_skin_p95_mm) mm</p><p><a href='$profile/motion_live.blend'>Live Blender file</a> | <a href='$profile/report.json'>Full report</a></p><div class='views'>$($pics -join '')</div></section>"
}
$rows | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 (Join-Path $root "summary.json")
$body = $cards -join [Environment]::NewLine
$html = @"
<!doctype html><html lang="en"><meta charset="utf-8"><title>Cloth collision comparison</title>
<style>body{font:16px system-ui;background:#20242b;color:#eee;margin:24px}section{border-top:1px solid #777;padding:16px 0}.views{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}figure{margin:0}img{width:100%;height:auto}a{color:#9cd7ff}</style>
<h1>Earth Unremembered - Cloth collision comparison</h1>
<p>Same mesh and animation: baseline, increased solver precision, and increased precision with 6 mm collision clearance. Aim for fewer intersections while retaining independent cloth deformation. Metrics are approximate; inspect appearance too. No automatic acceptance.</p>
$body
"@
$page = Join-Path $root "index.html"
$html | Set-Content -Encoding UTF8 $page
$rows | Format-Table -AutoSize
Write-Host "Review: $page"
Start-Process $page
