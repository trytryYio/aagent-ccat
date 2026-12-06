$ErrorActionPreference = "Stop"
$dir = Join-Path $env:TEMP "wb_batches"
$outDir = Join-Path $env:TEMP "wb_resp"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$manifest = Get-Content (Join-Path $dir "manifest.json") -Raw -Encoding UTF8 | ConvertFrom-Json

foreach ($m in $manifest) {
    $resp = Join-Path $outDir ("resp-{0:D3}.json" -f [int]$m.idx)
    if (Test-Path $resp) {
        Write-Output ("skip {0}" -f $m.idx)
        continue
    }
    $req = Join-Path $dir $m.file
    curl.exe -s -X POST http://127.0.0.1:10086/command -H "Content-Type: application/json" --data-binary "@$req" -o $resp
    $size = (Get-Item $resp).Length
    $head = Get-Content $resp -Raw -Encoding UTF8
    if ($head.Length -gt 220) { $head = $head.Substring(0, 220) }
    Write-Output ("batch {0} {1} p{2}-{3} bytes={4} :: {5}" -f $m.idx, $m.cat, $m.from, $m.to, $size, $head)
    Start-Sleep -Milliseconds 600
}
Write-Output "ALL BATCHES DONE"
