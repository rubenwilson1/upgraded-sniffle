[CmdletBinding()]
param(
    [Parameter(Mandatory)][int] $AppProcessId,
    [Parameter(Mandatory)][string] $Profile,
    [Parameter(Mandatory)][ValidateSet('rename','edit-passes','verify')][string] $Action
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') { throw 'Disposable hosted Windows runner only' }
$fixtureRoot = [System.IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd('\') + '\'
if (![System.IO.Path]::GetFullPath($Profile).StartsWith($fixtureRoot, [StringComparison]::OrdinalIgnoreCase)) { throw 'Not a disposable profile path' }
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class SrbTestMouse {
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint count, UIntPtr extra);
}
'@
$root = [System.Windows.Automation.AutomationElement]::RootElement
$all = [System.Windows.Automation.TreeScope]::Descendants
$type = [System.Windows.Automation.ControlType]
function Criteria($property,$value) { return [System.Windows.Automation.PropertyCondition]::new($property,$value) }
function Expect-UI($parent, [string]$name, $controlType = $null, [int]$seconds = 18) {
    $a=[System.Windows.Automation.AutomationElement]
    $conditions=@((Criteria $a::NameProperty $name),(Criteria $a::IsOffscreenProperty $false))
    if ($controlType) { $conditions+=@(Criteria $a::ControlTypeProperty $controlType) }
    if ($parent -eq $root) { $conditions+=@(Criteria $a::ProcessIdProperty $AppProcessId) }
    $condition=[System.Windows.Automation.AndCondition]::new([System.Windows.Automation.Condition[]]$conditions)
    $until=[DateTime]::UtcNow.AddSeconds($seconds)
    do {
        $e=$parent.FindFirst($all,$condition)
        if ($null -ne $e -and $e.Current.IsEnabled) { return $e }
        Start-Sleep -Milliseconds 160
    } while ([DateTime]::UtcNow -lt $until)
    throw "No visible and enabled UI target: $name"
}
function Click-UI($e) {
    # Mouse activation posts asynchronously, including buttons that open modal dialogs.
    $pt=$e.GetClickablePoint()
    if (![SrbTestMouse]::SetCursorPos([int]$pt.X,[int]$pt.Y)) { throw 'Could not place pointer' }
    [SrbTestMouse]::mouse_event(2,0,0,0,[UIntPtr]::Zero)
    [SrbTestMouse]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
}
function Wait-DialogClose($element) {
    $until=[DateTime]::UtcNow.AddSeconds(15)
    do {
        try { if ($element.Current.IsOffscreen) { return } }
        catch [System.Windows.Automation.ElementNotAvailableException] { return }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $until)
    throw 'A modal dialog did not close'
}
function Accept-Button($dialog) {
    foreach ($caption in @('Aceptar','OK','Guardar')) {
        try { return (Expect-UI $dialog $caption $type::Button 1) }
        catch { if ($caption -eq 'Guardar') { throw } }
    }
}
$beforeName = 'SRB compat 614'
$afterName = 'SRB compat 614 editado'
$app = Expect-UI $root 'Servicios Radio Broadcaster - Perfil: Principal' $type::Window
$app.SetFocus()
[System.Windows.Forms.SendKeys]::SendWait('^o')
$settings = Expect-UI $root 'Configuración - Servicios Radio Broadcaster' $type::Window
Click-UI (Expect-UI $settings 'Locuciones' $type::TabItem)
Click-UI (Expect-UI $settings 'Programas enlatados' $type::TabItem)
$name = if ($Action -eq 'rename') { $beforeName } else { $afterName }
[void](Expect-UI $settings "$name. Desactivado" $type::ListItem)
Click-UI (Expect-UI $settings 'Editar programa…' $type::Button)
$edit = Expect-UI $root 'Editar programa enlatado' $type::Window
Click-UI (Expect-UI $edit 'Carpetas' $type::TabItem)
foreach ($relative in @('alfa\episodio.wav','beta\episodio.wav','raiz.wav')) {
    [void](Expect-UI $edit $relative $type::ListItem)
}
if ($Action -eq 'edit-passes') {
    Click-UI (Expect-UI $edit 'beta\episodio.wav' $type::ListItem)
    Click-UI (Expect-UI $edit 'Subir archivo en orden de emisión' $type::Button)
    Click-UI (Expect-UI $edit 'beta\episodio.wav' $type::ListItem)
    Click-UI (Expect-UI $edit 'Usar en el próximo pase' $type::Button)
}
if ($Action -eq 'rename') {
    $inputName = Expect-UI $edit 'Nombre del programa' $type::Edit
    $pattern = $inputName.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    if ($pattern.Current.Value -ne $beforeName) { throw 'The wrong programme is open' }
    $pattern.SetValue($afterName)
}
if ($Action -in @('rename','edit-passes')) {
    Click-UI (Accept-Button $edit)
    Wait-DialogClose $edit
    Click-UI (Accept-Button $settings)
    Wait-DialogClose $settings
    $until = [DateTime]::UtcNow.AddSeconds(12)
    $saved = $false
    do {
        $stored = Get-Content -LiteralPath $Profile -Raw | ConvertFrom-Json
        $saved = @($stored.system.enlatados.programmes | Where-Object {$_.id -eq 'lab-nested-614' -and $_.name -eq $afterName -and
            ($Action -eq 'rename' -or $_.next_folder_file.file -ceq 'beta\episodio.wav')}).Count -eq 1
        if (!$saved) { Start-Sleep -Milliseconds 160 }
    } while (!$saved -and [DateTime]::UtcNow -lt $until)
    if (!$saved) {
        throw 'Installed editor did not save the expected programme name'
    }
} else {
    [void](Expect-UI $edit 'Próximo pase: beta\episodio.wav. Solo una vez, sin cambiar el orden.')
    Click-UI (Expect-UI $edit 'Cancelar' $type::Button)
    Wait-DialogClose $edit
    try { $cancel = Expect-UI $settings 'Cancelar' $type::Button 1 }
    catch { $cancel = Expect-UI $settings 'Cancel' $type::Button 1 }
    Click-UI $cancel
    Wait-DialogClose $settings
}
Write-Host "PASS INSTALLED ENLATADOS UI: $Action, distinct nested entries and editor commit path verified."
