# Проверка готового установщика: установка, работа, обновление поверх, удаление. Всё во временной папке.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$setup = Join-Path $root 'dist\PDF-plate-setup.exe'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("plate-test-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$dir = Join-Path $tmp 'app'
New-Item -ItemType Directory $tmp | Out-Null
$env:PLATEMARKS_HOME = Join-Path $tmp 'home'
function Run($file, $arguments) {
    $p = Start-Process $file -ArgumentList $arguments -PassThru
    if (-not $p.WaitForExit(120000)) { $p.Kill(); throw "$file не завершился за 2 минуты" }
    if ($p.ExitCode) { throw "$file завершился с кодом $($p.ExitCode)" }
}
function Mine { @(Get-Process PDF-plate -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dir\*" }) }
$quiet = "/VERYSILENT /SP- /SUPPRESSMSGBOXES /NORESTART /NOICONS /TASKS="""" /DIR=""$dir"""
Run $setup $quiet
$exe = Join-Path $dir 'PDF-plate.exe'
"OK установка: $((Get-Item $exe).VersionInfo.ProductVersion)"

python -c "import pikepdf,sys; p=pikepdf.new(); p.add_blank_page(page_size=(700,500)); p.save(sys.argv[1])" "$tmp\in.pdf"
Run $exe "--process ""$tmp\in.pdf"" ""$tmp\out.pdf"""
if (-not (Test-Path "$tmp\out.pdf")) { throw 'программа не записала PDF' }
'OK установленная программа записала PDF'

# обновление поверх открытой программы, как из кнопки «Обновить»
Set-Content "$dir\_internal\old-version.txt" 'x'
Start-Process $exe
for ($i = 0; $i -lt 60 -and -not (Mine | Where-Object MainWindowHandle -ne 0); $i++) { Start-Sleep -Milliseconds 500 }
$old = (Mine).Id
if (-not $old) { throw 'программа не открылась' }
Run $setup "$quiet /RELAUNCH"
if (Test-Path "$dir\_internal\old-version.txt") { throw 'остались файлы прошлой версии' }
for ($i = 0; $i -lt 60 -and -not (Mine | Where-Object { $_.MainWindowHandle -ne 0 -and $old -notcontains $_.Id }); $i++) { Start-Sleep -Milliseconds 500 }
if (-not (Mine | Where-Object { $old -notcontains $_.Id })) { throw 'после обновления программа не открылась' }
if (Mine | Where-Object { $old -contains $_.Id }) { throw 'старая копия осталась запущенной' }
'OK обновление поверх открытой программы, она открылась снова'

Mine | Stop-Process -Force
Start-Sleep 1
Run (Join-Path $dir 'unins000.exe') '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
for ($i = 0; $i -lt 20 -and (Test-Path $exe); $i++) { Start-Sleep -Milliseconds 500 }
if (Test-Path $exe) { throw 'программа не удалилась' }
'OK удаление'
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
