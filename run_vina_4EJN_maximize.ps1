$ErrorActionPreference = "Stop"

$python = "D:\PyRx\python.exe"
$vina = "D:\PyRx\vina.exe"
$prepareReceptor = "D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_receptor4.py"
$prepareLigand = "D:\PyRx\Lib\site-packages\AutoDockTools\Utilities24\prepare_ligand4.py"

$receptorPdb = "receptors\4EJN_receptor.pdb"
$receptorPdbqt = "receptors\4EJN_receptor.pdbqt"
$outDir = "docking_results_4EJN_maximize"

# PyRx-style "maximize" box calculated from all ATOM coordinates in 4EJN_receptor.pdb.
$centerX = "32.972"
$centerY = "45.016"
$centerZ = "15.712"
$sizeX = "47.839"
$sizeY = "58.641"
$sizeZ = "61.742"

New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$boxInfo = [PSCustomObject]@{
    center_x = $centerX
    center_y = $centerY
    center_z = $centerZ
    size_x = $sizeX
    size_y = $sizeY
    size_z = $sizeZ
    exhaustiveness = 8
}
$boxInfo | Export-Csv -LiteralPath (Join-Path $outDir "maximize_box.csv") -NoTypeInformation

Write-Host "Preparing receptor: $receptorPdb -> $receptorPdbqt"
& $python $prepareReceptor -r $receptorPdb -o $receptorPdbqt -A checkhydrogens -U nphs_lps_waters_nonstdres_deleteAltB
if ($LASTEXITCODE -ne 0) { throw "prepare_receptor4.py failed with exit code $LASTEXITCODE" }

$ligandSources = Get-ChildItem -Path "ligands" -File |
    Where-Object { $_.Extension.ToLower() -in @(".mol2", ".sdf") } |
    Sort-Object Name

$summary = @()
foreach ($lig in $ligandSources) {
    $stem = [System.IO.Path]::GetFileNameWithoutExtension($lig.Name)
    $ligandPdbqt = Join-Path $lig.DirectoryName ($stem + ".pdbqt")
    $poseOut = Join-Path $outDir ($stem + "_out.pdbqt")
    $logOut = Join-Path $outDir ($stem + ".log")

    Write-Host "Preparing ligand: $($lig.Name) -> $(Split-Path -Leaf $ligandPdbqt)"
    if ($lig.Extension.ToLower() -eq ".sdf") {
        throw "SDF ligand conversion needs an Open Babel executable; no SDF files were expected in the current ligands folder."
    }

    & $python $prepareLigand -l $lig.FullName -o $ligandPdbqt -A hydrogens
    if ($LASTEXITCODE -ne 0) { throw "prepare_ligand4.py failed for $($lig.Name) with exit code $LASTEXITCODE" }

    Write-Host "Running Vina: $stem"
    & $vina --receptor $receptorPdbqt --ligand $ligandPdbqt `
        --center_x $centerX --center_y $centerY --center_z $centerZ `
        --size_x $sizeX --size_y $sizeY --size_z $sizeZ `
        --out $poseOut --log $logOut --exhaustiveness 8 --num_modes 9
    if ($LASTEXITCODE -ne 0) { throw "vina failed for $($lig.Name) with exit code $LASTEXITCODE" }

    $best = Select-String -LiteralPath $logOut -Pattern "^\s+1\s+" | Select-Object -First 1
    if ($best) {
        $parts = ($best.Line.Trim() -split "\s+")
        $affinity = $parts[1]
    } else {
        $affinity = ""
    }

    $summary += [PSCustomObject]@{
        Ligand = $lig.Name
        BestAffinityKcalMol = $affinity
        PoseFile = [System.IO.Path]::GetFileName($poseOut)
    }
}

$summaryPath = Join-Path $outDir "summary.csv"
$summary | Export-Csv -LiteralPath $summaryPath -NoTypeInformation

Write-Host ""
Write-Host "Summary:"
$summary | Format-Table -AutoSize
Write-Host "Saved summary: $summaryPath"
