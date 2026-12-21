# Convert only the server's private temporary copy. Do not close an existing PowerPoint session.
param([Parameter(Mandatory)][string]$SourceFile, [Parameter(Mandatory)][string]$OutputFile)
$ErrorActionPreference = 'Stop'
$zero = 0
$word = [IO.Path]::GetExtension($SourceFile) -in '.doc', '.docx'
$app = $null
$document = $null
try {
    if ($word) {
        $app = New-Object -ComObject Word.Application
        $app.Visible = $false
        $app.DisplayAlerts = 0
    } else {
        $app = New-Object -ComObject PowerPoint.Application
    }
    $security = $app.AutomationSecurity
    try {
        $app.AutomationSecurity = 3
        if ($word) {
            # ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False.
            $document = $app.Documents.Open($SourceFile, $false, $true, $false, 'no-password')
        } else {
            $document = $app.Presentations.Open($SourceFile, -1, 0, 0)
        }
    } finally {
        $app.AutomationSecurity = $security
    }
    if ($word) {
        $document.ExportAsFixedFormat($OutputFile, 17)
    } else {
        $document.SaveAs($OutputFile, 32)
    }
} finally {
    if ($null -ne $document) {
        if ($word) { $document.Close([ref]$zero) } else { $document.Close() }
    }
    if ($word -and $null -ne $app) { $app.Quit([ref]$zero) }
}
