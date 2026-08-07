param(
    [Parameter(Mandatory = $true)][string]$InputPath,
    [Parameter(Mandatory = $true)][string]$OutputPath
)

$source = (Resolve-Path -LiteralPath $InputPath).Path
$destination = [System.IO.Path]::GetFullPath($OutputPath)
$parent = [System.IO.Path]::GetDirectoryName($destination)
New-Item -ItemType Directory -Force -Path $parent | Out-Null

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
$word.AutomationSecurity = 3
$word.Options.ConfirmConversions = $false
try {
    $document = $word.Documents.OpenNoRepairDialog($source, $false, $true, $false)
    try {
        $document.SaveAs2($destination, 16)
    }
    finally {
        $document.Close($false)
    }
}
finally {
    $word.Quit()
}

