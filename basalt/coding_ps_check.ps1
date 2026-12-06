# basalt_coding_eval.py 가 부르는 PowerShell 검사 도우미.
#   pwsh -NoProfile -File coding_ps_check.ps1 -Path script.ps1
# 파서 오류, 주석을 뺀 토큰열, 주석, 문자열, 함수마다 매개변수와 주석 기반 도움말을 JSON 한 줄로 출력한다.
param([Parameter(Mandatory = $true)][string]$Path)

$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors)

$skip = @('NewLine', 'EndOfInput', 'LineContinuation')
$code = @()
$comments = @()
$strings = @()
foreach ($t in $tokens) {
    $kind = $t.Kind.ToString()
    if ($kind -eq 'Comment') { $comments += $t.Text; continue }
    if ($skip -contains $kind) { continue }
    if (@('StringLiteral', 'StringExpandable', 'HereStringLiteral', 'HereStringExpandable') -contains $kind) { $strings += $t.Text }
    $code += $t.Text
}

$functions = @()
$defs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)
foreach ($f in $defs) {
    $params = @()
    if ($f.Body.ParamBlock) { $params += $f.Body.ParamBlock.Parameters | ForEach-Object { $_.Name.VariablePath.UserPath } }
    if ($f.Parameters) { $params += $f.Parameters | ForEach-Object { $_.Name.VariablePath.UserPath } }
    $help = $f.GetHelpContent()
    $h = $null
    if ($help) {
        $h = [ordered]@{
            synopsis    = $help.Synopsis
            description = $help.Description
            parameters  = @($help.Parameters.Keys)
            examples    = $help.Examples.Count
            outputs     = @($help.Outputs).Count
        }
    }
    $functions += [ordered]@{ name = $f.Name; params = @($params); help = $h }
}

[ordered]@{
    errors    = @($errors | ForEach-Object { $_.Message })
    code      = ($code -join ' ')
    comments  = @($comments)
    strings   = @($strings)
    functions = @($functions)
} | ConvertTo-Json -Depth 6 -Compress
