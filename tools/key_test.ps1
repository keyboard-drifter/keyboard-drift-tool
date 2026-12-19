# Live keyboard test: shows which driving keys Windows sees as pressed right now.
# Press Ctrl+C to exit.
Add-Type -Namespace Win32 -Name Keys -MemberDefinition @'
[DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vKey);
'@

$keys = [ordered]@{
    'UP (gas)'     = 0x26
    'DOWN (brake)' = 0x28
    'LEFT'         = 0x25
    'RIGHT'        = 0x27
    'SPACE'        = 0x20
    'SHIFT'        = 0x10
    'CTRL'         = 0x11
    'W'            = 0x57
    'S'            = 0x53
    'A'            = 0x41
    'D'            = 0x44
}

$maxSeen = 0
$best = ''
[Console]::CursorVisible = $false
Clear-Host
while ($true) {
    $down = @()
    foreach ($k in $keys.Keys) {
        if ([Win32.Keys]::GetAsyncKeyState($keys[$k]) -band 0x8000) { $down += $k }
    }
    if ($down.Count -gt $maxSeen) { $maxSeen = $down.Count; $best = ($down -join ' + ') }
    [Console]::SetCursorPosition(0, 0)
    Write-Host 'KEYBOARD TEST - hold key combos, Ctrl+C to exit                    '
    Write-Host ''
    foreach ($k in $keys.Keys) {
        $on = $down -contains $k
        $mark = if ($on) { '[####]' } else { '[    ]' }
        $color = if ($on) { 'Green' } else { 'DarkGray' }
        Write-Host ("{0} {1,-14}" -f $mark, $k) -ForegroundColor $color
    }
    Write-Host ''
    Write-Host ("Pressed now: {0,-60}" -f ($down -join ' + '))
    Write-Host ("Most at once: {0}  ({1})                              " -f $maxSeen, $best)
    Start-Sleep -Milliseconds 30
}
