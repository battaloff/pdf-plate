# Проверка готового установщика: установка, работа, обновление поверх, удаление. Всё во временной папке.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$setup = Join-Path $root 'dist\PDF-plate-setup.exe'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("plate-test-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$dir = Join-Path $tmp 'app'
New-Item -ItemType Directory $tmp | Out-Null
$env:PLATEMARKS_HOME = Join-Path $tmp 'home'
function Run($file, $arguments) {
    $p = if ($arguments) { Start-Process $file -ArgumentList $arguments -PassThru } else { Start-Process $file -PassThru }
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

# возврат на прошлую версию из раздела «Обновление» и обратно, настройки остаются
function Swap($file, $version) {
    $before = @((Mine).Id)
    Run $file "$quiet /RELAUNCH"
    for ($i = 0; $i -lt 60 -and -not (Mine | Where-Object { $_.MainWindowHandle -ne 0 -and $before -notcontains $_.Id }); $i++) { Start-Sleep -Milliseconds 500 }
    if (-not (Mine | Where-Object { $_.MainWindowHandle -ne 0 -and $before -notcontains $_.Id })) { throw "версия $version не открылась" }
    if (Mine | Where-Object { $before -contains $_.Id }) { throw 'прежняя версия осталась запущенной' }
    $v = (Get-Item $exe).VersionInfo.ProductVersion
    if ($v -ne $version) { throw "стоит $v, а нужна $version" }
}
$now = (Get-Item $exe).VersionInfo.ProductVersion
$cfg = Join-Path $env:PLATEMARKS_HOME 'settings.json'
New-Item -ItemType Directory $env:PLATEMARKS_HOME -Force | Out-Null
[IO.File]::WriteAllText($cfg, '{"theme": "dark", "keys": {"over": "Ctrl+Alt+Shift+B"}, "strip": "top"}')
Invoke-WebRequest 'https://github.com/battaloff/pdf-plate/releases/download/v1.2.0/PDF-plate-setup.exe' -OutFile "$tmp\old.exe" -UseBasicParsing
Swap "$tmp\old.exe" '1.2.0'
Swap $setup $now
if ((Get-Content $cfg -Raw -Encoding utf8 | ConvertFrom-Json).keys.over -ne 'Ctrl+Alt+Shift+B') { throw 'настройки потерялись' }
"OK возврат на 1.2.0 и снова ${now}, настройки на месте"

# «Открыть с помощью» и список программ по умолчанию
$cls = 'HKCU:\Software\Classes'
$cmd = (Get-Item "$cls\PDF-plate.pdf\shell\open\command").GetValue('')
if ($cmd -ne """$exe"" ""%1""") { throw "команда открытия: $cmd" }
if ((Get-Item "$cls\.pdf\OpenWithProgids").GetValueNames() -notcontains 'PDF-plate.pdf') { throw 'нет в «Открыть с помощью»' }
$cap = (Get-ItemProperty 'HKCU:\Software\RegisteredApplications').'PDF-plate'
if ((Get-ItemProperty "HKCU:\$cap\FileAssociations").'.pdf' -ne 'PDF-plate.pdf') { throw 'нет в программах по умолчанию' }
'OK программа есть в «Открыть с помощью» и в программах по умолчанию'

# крестик закрывает программу совсем, исходный файл не занят
(Mine | Where-Object MainWindowHandle -ne 0) | ForEach-Object { $null = $_.CloseMainWindow() }
for ($i = 0; $i -lt 30 -and (Mine); $i++) { Start-Sleep -Milliseconds 500 }
if (Mine) { throw 'крестик не закрыл программу' }
'OK крестик закрывает программу'
Start-Process $exe """$tmp\in.pdf"""
for ($i = 0; $i -lt 60 -and -not (Mine | Where-Object MainWindowTitle -like 'in.pdf*'); $i++) { Start-Sleep -Milliseconds 500 }
if (-not (Mine | Where-Object MainWindowTitle -like 'in.pdf*')) { throw 'файл не открылся' }
Move-Item "$tmp\in.pdf" "$tmp\in2.pdf"
'OK файл открыт, исходный не занят, удаляем прямо так'
Run (Join-Path $dir 'unins000.exe') '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
for ($i = 0; $i -lt 20 -and (Test-Path $exe); $i++) { Start-Sleep -Milliseconds 500 }
if (Test-Path $exe) { throw 'программа не удалилась' }
if (Mine) { throw 'программа осталась запущенной после удаления' }
if (Test-Path "$cls\PDF-plate.pdf") { throw 'в реестре остались записи' }
'OK удаление'
Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
