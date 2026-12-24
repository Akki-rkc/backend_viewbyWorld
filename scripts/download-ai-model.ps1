$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$target = Join-Path (Split-Path $repoRoot -Parent) '.ai-model'
New-Item -ItemType Directory -Force $target | Out-Null
$base = 'https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/6ef1ebc8b0766a7a8d11b146462c99cdf74dd22d/'
$files = @(
    @{ Name='tokenizer.json'; Remote='tokenizer.json'; SHA='F7F3B7AF117D467B58374797691A6438D3E6B9E9CEF800DFD5DCED7F697A90CD' },
    @{ Name='text_model_quantized.onnx'; Remote='onnx/text_model_quantized.onnx'; SHA='73BAAB855D406190DA9FAA498CFEDF65F15CF309F4CC7385B7B032E6D08E5C3A' },
    @{ Name='vision_model_quantized.onnx'; Remote='onnx/vision_model_quantized.onnx'; SHA='583FD1110A514667812FEE7D684952AAF82A99B959760C8D7DCA7E0AB9839299' }
)
foreach ($f in $files) {
    $path=Join-Path $target $f.Name
    if ((Test-Path -LiteralPath $path) -and (Get-FileHash -LiteralPath $path).Hash -eq $f.SHA) { continue }
    $temp=$path+'.download'
    curl.exe --fail --location --retry 2 --max-time 600 --silent --show-error ($base+$f.Remote) --output $temp
    if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $temp).Hash -ne $f.SHA) { throw ('Model integrity check failed: '+$f.Name) }
    Move-Item -LiteralPath $temp -Destination $path -Force
}
Write-Host 'CLIP model weights downloaded and verified. Run python manage.py index_photos from backend.'
