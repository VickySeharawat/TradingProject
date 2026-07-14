param(
    [Parameter(Mandatory = $true, ValueFromRemainingArguments = $true)]
    [string[]]$PythonArgs
)

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
& cmd.exe /c python @PythonArgs
