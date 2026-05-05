$WikiPath = Join-Path $env:USERPROFILE ".cursor/projects/wsl-localhost-Ubuntu-22-04-home-sgs7742-decomps-pokefirered/uploads/add-physical-special-split-0.md"
$Hr = "\\wsl.localhost\Ubuntu-22.04\home\sgs7742\decomps\pokefirered\src\data\battle_moves.h"
if (!(Test-Path $WikiPath)) { Write-Error "Missing wiki markdown: $WikiPath"; exit 1 }

$mapping = @{}
$curMove = $null
Get-Content -LiteralPath $WikiPath | ForEach-Object {
    if ($_ -match '^\s*\[(MOVE_\w+)\]\s*=') {
        $curMove = $Matches[1]
    } elseif ($_ -match '^\s*\.category=\s*(MOVE_CATEGORY_\w+),?\s*$') {
        if ($null -ne $curMove) {
            $mapping[$curMove] = $Matches[1]
            $curMove = $null
        }
    }
}
if ($mapping.Count -ne 355) { Write-Error "Expected 355 mappings, got $($mapping.Count)"; exit 2 }

$hrLines = Get-Content -LiteralPath $Hr
$out = New-Object System.Collections.Generic.List[string]
$i = 0
while ($i -lt $hrLines.Length) {
    $ln = $hrLines[$i]
    if ($ln -match '^\s*\[(MOVE_\w+)\]\s*=') {
        $moveName = $Matches[1]
        $cat = $mapping[$moveName]
        if ($null -eq $cat) { Write-Error "No category for $moveName"; exit 3 }

        $out.Add($ln)
        $i++

        while ($i -lt $hrLines.Length) {
            $bl = $hrLines[$i]
            if ($bl -match '^\s+\.category\s*=') {
                Write-Error "Already has category in FIRERED file for $moveName"
                exit 4
            }
            $trim = $bl.Trim()
            if ($trim -eq "},") {
                $out.Add(("        .category = {0}," -f $cat))
                $out.Add($bl)
                $i++
                break
            }
            $out.Add($bl)
            $i++
        }
        continue
    }

    $out.Add($ln)
    $i++
}

$Utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllLines($Hr, $out.ToArray(), $Utf8NoBom)

$c = Select-String -LiteralPath $Hr -Pattern "\.category = MOVE_CATEGORY_" -AllMatches
Write-Host ("OK: .category count = " + $c.Count)
