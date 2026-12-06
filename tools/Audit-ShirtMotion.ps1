param([string]$Blender = "D:\TooLS\blender.exe")
$ErrorActionPreference = "Stop"
if (!(Test-Path -LiteralPath $Blender -PathType Leaf)) { throw "Blender not found: $Blender" }
$root = Join-Path "D:\ClothingLab\Comparisons" ("MotionAudit_" + (Get-Date -Format "yyyyMMdd_HHmmss_fff"))
New-Item -ItemType Directory -Path $root -Force | Out-Null
$out = Join-Path $root "result"
$worker = Join-Path $PSScriptRoot "audit_shirt_motion.py"
& $Blender --background --factory-startup --python-exit-code 1 --python $worker -- --output $out | Tee-Object -FilePath (Join-Path $root "motion.log")
$exit = $LASTEXITCODE
$report = Join-Path $out "report.json"
if ($exit -ne 0 -or !(Test-Path $report)) { throw "Motion test failed. Log: $root\motion.log" }
$r = Get-Content -Raw $report | ConvertFrom-Json
$cards = @()
foreach ($f in $r.frames) {
    $dir = "frame_{0:000}" -f $f.frame
    $pics = @()
    foreach ($view in @("front", "back", "left_three_quarter", "right_three_quarter")) {
        if (Test-Path (Join-Path $out "$dir\$view.png")) {
            $pics += "<figure><img src='result/$dir/$view.png' alt='$view'><figcaption>$view</figcaption></figure>"
        }
    }
    $cards += "<section><h2>Frame $($f.frame)</h2><p>Suspected penetration: $($f.suspected_inside_percent)% | Maximum suspected depth: $($f.max_suspected_depth_mm) mm | Overlapping triangle pairs: $($f.overlapping_triangle_pairs) | Cloth vs skin-only P95: $($f.cloth_vs_skin_surface_mm.p95) mm</p><div class='views'>$($pics -join '')</div></section>"
}
$body = $cards -join [Environment]::NewLine
$html = @"
<!doctype html><html lang="en"><meta charset="utf-8"><title>Shirt motion test</title>
<style>body{font:16px system-ui;background:#20242b;color:#eee;margin:24px}section{border-top:1px solid #777;padding:16px 0}.views{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}figure{margin:0}img{width:100%}a{color:#9cd7ff}</style>
<h1>Earth Unremembered - Live shirt motion test</h1>
<p>Procedural arm and torso movement on the test avatar. Collision estimates are screening metrics, not visual acceptance. Live cache is not baked; replay from frame 1.</p>
<p>All frames evaluated: $($r.total_frames) | Frames with overlapping triangles: $($r.frames_with_triangle_overlap) | Frames with estimated penetration over 4 mm: $($r.frames_with_depth_over_4mm) | Peak P95 cloth-to-skin-only surface difference: $($r.peak_cloth_vs_skin_p95_mm) mm</p>
<p><a href="result/motion_live.blend">Open live Blender file</a> | <a href="result/report.json">Full report</a></p>
$body
</html>
"@
$page = Join-Path $root "index.html"
$html | Set-Content -Encoding UTF8 $page
Write-Host "Review: $page"
Start-Process $page
