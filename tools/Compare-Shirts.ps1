param(
    [string]$Blender = "D:\TooLS\blender.exe",
    [string]$OutputRoot = "D:\ClothingLab\Comparisons"
)
$ErrorActionPreference = "Stop"
if (!(Test-Path -LiteralPath $Blender -PathType Leaf)) {
    throw "Blender executable not found: $Blender"
}
$worker = Join-Path $PSScriptRoot "compare_shirts.py"
if (!(Test-Path -LiteralPath $worker)) { throw "Missing worker: $worker" }
$root = Join-Path $OutputRoot ("Shirts_" + (Get-Date -Format "yyyyMMdd_HHmmss_fff"))
New-Item -ItemType Directory -Path $root | Out-Null
$cases = @("A_baseline", "B_shoulders", "C_physics", "D_combined")
$rows = @()
$cards = @()
foreach ($case in $cases) {
    Write-Host "=== $case ==="
    $dir = Join-Path $root $case
    $log = Join-Path $root ($case + ".log")
    & $Blender --background --factory-startup --python-exit-code 1 --python $worker -- --case $case --output $dir | Tee-Object -FilePath $log
    $exit = $LASTEXITCODE
    $reportPath = Join-Path $dir "report.json"
    if ($exit -ne 0 -or !(Test-Path $reportPath)) {
        $rows += [pscustomobject]@{case=$case; status="failed"; exit_code=$exit}
        $cards += "<section><h2>$case</h2><p>Failed. See $case.log.</p></section>"
        continue
    }
    $r = Get-Content -Raw $reportPath | ConvertFrom-Json
    $a = $r.after_finalize
    $l = $a.shoulder_coverage_proxy.arm_l
    $rr = $a.shoulder_coverage_proxy.arm_r
    $rows += [pscustomobject]@{
        case=$case; status="completed"; inside_percent=$a.inside_percent
        max_suspected_depth_mm=$a.max_suspected_depth_mm
        left_coverage=$l.coverage_proxy_percent; left_samples=$l.sample_count
        right_coverage=$rr.coverage_proxy_percent; right_samples=$rr.sample_count
        shoulder_half_width_m=$r.draft.shoulder_half_width_m
        seconds=$r.elapsed_seconds; render_error=$r.render_error
    }
    $pics = @()
    foreach ($view in @("front", "back", "three_quarter")) {
        $img = Join-Path $dir ($view + ".png")
        if (Test-Path $img) {
            $pics += "<figure><img src='$case/$view.png' alt='$view'><figcaption>$view</figcaption></figure>"
        }
    }
    $renderNote = if ($r.render_error) { "<p>Some renders failed; see report.json and log.</p>" } else { "" }
    $cards += "<section><h2>$case</h2><p>Suspected penetration: $($a.inside_percent)% | Left shoulder: $($l.coverage_proxy_percent)% ($($l.sample_count) samples) | Right shoulder: $($rr.coverage_proxy_percent)% ($($rr.sample_count) samples)</p><p><a href='$case/shirt.blend'>Blender file</a> | <a href='$case/report.json'>Full report</a></p>$renderNote<div class='views'>$($pics -join '')</div></section>"
}
$rows | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 (Join-Path $root "summary.json")
$body = $cards -join "\n"
$html = @"
<!doctype html><html lang="en"><meta charset="utf-8"><title>T-shirt comparison</title>
<style>body{font:16px system-ui;background:#20242b;color:#f2f2f2;margin:24px}section{padding:16px 0;border-top:1px solid #666}.views{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}figure{margin:0}img{width:100%;height:auto}a{color:#9cd7ff}figcaption{color:#ccc}</style>
<h1>Earth Unremembered - T-shirt fit comparison</h1>
<p>Four independent simulations. Coverage and penetration are approximate screening metrics; inspect the images before choosing. Higher shoulder coverage is preferable only where cloth should cover the skin. No automatic winner is selected.</p>
$body
</html>
"@
$review = Join-Path $root "index.html"
$html | Set-Content -Encoding UTF8 $review
Write-Host "Review: $review"
$rows | Format-Table -AutoSize
Start-Process $review
