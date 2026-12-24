$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$directory = Join-Path (Split-Path $repoRoot -Parent) '.ai-model'
New-Item -ItemType Directory -Force -Path $directory | Out-Null
$models = @(
    @{Name='u2netp.onnx'; Url='https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx'; Hash='309C8469258DDA742793DCE0EBEA8E6DD393174F89934733ECC8B14C76F4DDD8'},
    @{Name='super-resolution-10.onnx'; Url='https://huggingface.co/onnxmodelzoo/super-resolution-10/resolve/395472c4b6b92f788357237983d83fd913cfe7e3/super-resolution-10.onnx'; Hash='85F36FF88CC504A24AF5E0602148BC56A8AA09A58ECA8C0DA2756F3E8186035E'}
)
foreach ($model in $models) {
    $path = Join-Path $directory $model.Name
    if ((Test-Path -LiteralPath $path) -and (Get-FileHash -LiteralPath $path).Hash -eq $model.Hash) { continue }
    $pending = $path + '.download'
    Invoke-WebRequest -Uri $model.Url -OutFile $pending
    if ((Get-FileHash -LiteralPath $pending).Hash -ne $model.Hash) { throw "Model hash mismatch for $($model.Name)" }
    Move-Item -LiteralPath $pending -Destination $path -Force
}
