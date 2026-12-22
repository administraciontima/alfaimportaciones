#Requires -Version 5.1
<#
  MESH ALFA - Extractor de Diagnostico y Preparacion (29 Columnas)
  Genera/agrega filas al CSV oficial compatible 100% con Alfa Importaciones Admin.
  Guarda los resultados en la misma carpeta del pendrive: preparaciones_alfa_YYYY-MM-DD.csv
#>
param(
    [switch]$AutoTest
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "SilentlyContinue"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$FechaHoyArchivo = Get-Date -Format "yyyy-MM-dd"
$CsvPath = Join-Path $ScriptDir "preparaciones_alfa_$FechaHoyArchivo.csv"
$ConfigTecnicoPath = Join-Path $ScriptDir "ultimo_tecnico.txt"

$Columnas = @(
    "Fecha","Tecnico","Marca","Modelo","Serial",
    "Windows","Licencia_BIOS","Procesador","GPU_Video",
    "RAM_Detectada_Placa","Disco_Detectado_Placa","Bateria_Salud_Real","MAC_Address",
    "RAM_Agregada","RAM_Almacen","Disco_Agregado","Disco_Almacen",
    "Bateria_Agregada","Bateria_Almacen","Pantalla_Agregada","Pantalla_Almacen",
    "Teclado_Agregado","Teclado_Almacen","Otros_Agregado","Otros_Almacen",
    "Repuesto_Faltante","Prioridad","Observaciones_Tecnico","Serial_Sistema"
)

function Clean-CsvField([string]$val) {
    if ($null -eq $val) { return '""' }
    $s = $val.Replace("`r", " ").Replace("`n", " ").Trim()
    $s = $s.Replace('"', '""')
    return '"' + $s + '"'
}

function Write-Banner {
    Clear-Host
    Write-Host "==================================================================" -ForegroundColor Cyan
    Write-Host "   MESH ALFA IMPORTACIONES - DIAGNOSTICO Y PREPARACION (29 COLS)  " -ForegroundColor Yellow
    Write-Host "==================================================================" -ForegroundColor Cyan
    Write-Host ""
}

function Get-HardwareInfo {
    Write-Host "[*] Leyendo hardware del equipo..." -ForegroundColor Gray

    $cs   = Get-CimInstance Win32_ComputerSystem
    $csp  = Get-CimInstance Win32_ComputerSystemProduct
    $bios = Get-CimInstance Win32_BIOS
    $os   = Get-CimInstance Win32_OperatingSystem
    $cpu  = Get-CimInstance Win32_Processor | Select-Object -First 1
    $gpus = @(Get-CimInstance Win32_VideoController)
    $rams = @(Get-CimInstance Win32_PhysicalMemory)
    $disks = @(Get-CimInstance Win32_DiskDrive)

    # Marca limpia
    $marcaRaw = ($cs.Manufacturer -replace '\s+', ' ').Trim()
    $marca = switch -Regex ($marcaRaw) {
        'Dell'     { 'DELL'; break }
        'Lenovo'   { 'LENOVO'; break }
        'HP|Hewlett' { 'HP'; break }
        'Acer'     { 'ACER'; break }
        'ASUS'     { 'ASUS'; break }
        'Apple'    { 'APPLE'; break }
        'MSI'      { 'MSI'; break }
        'Toshiba'  { 'TOSHIBA'; break }
        default    { $marcaRaw.ToUpper() }
    }

    # Modelo (para Lenovo usa Version si contiene ThinkPad/IdeaPad/Yoga)
    $modelo = ($cs.Model -replace '\s+', ' ').Trim()
    $ver = ($csp.Version -replace '\s+', ' ').Trim()
    if ($marca -eq 'LENOVO' -and $ver -and $ver -notmatch '^(None|Not Applicable|System Version|Default)$' -and $ver -ne $modelo) {
        $modelo = "$ver ($modelo)"
    }

    # Serial limpio
    $serial = (($bios.SerialNumber -replace '\s+', '').Trim()).ToUpper()

    # Windows y Licencia OEM BIOS
    $winOs = ($os.Caption -replace 'Microsoft\s+', '').Trim()
    $lic = ""
    try {
        $sls = Get-CimInstance -Query "SELECT OA3xOriginalProductKey FROM SoftwareLicensingService"
        if ($sls -and $sls.OA3xOriginalProductKey) {
            $lic = $sls.OA3xOriginalProductKey.Trim()
        }
    } catch {}

    # CPU
    $cpuName = ($cpu.Name -replace '\s+', ' ').Trim()

    # GPU (evitar Microsoft Basic si hay GPU dedicada/integrada)
    $gpuNames = @($gpus | Where-Object { $_.Name -and $_.Name -notmatch 'Microsoft Basic' } | ForEach-Object { $_.Name.Trim() } | Select-Object -Unique)
    if ($gpuNames.Count -eq 0) {
        $gpuNames = @($gpus | Where-Object { $_.Name } | ForEach-Object { $_.Name.Trim() } | Select-Object -Unique)
    }
    $gpuStr = ($gpuNames -join " | ")

    # RAM detectada en placa (tipo DDR3/DDR4/DDR5 + modulos + velocidad + total)
    $totalRamGB = 0
    $ramParts = @()
    foreach ($r in $rams) {
        $gb = [math]::Round(($r.Capacity / 1GB), 0)
        $totalRamGB += $gb
        $tipoMem = switch ([int]$r.SMBIOSMemoryType) {
            24 { "DDR3" }
            26 { "DDR4" }
            30 { "LPDDR4" }
            34 { "DDR5" }
            35 { "LPDDR5" }
            default {
                if ([int]$r.Speed -ge 4000) { "DDR5" }
                elseif ([int]$r.Speed -ge 2133) { "DDR4" }
                elseif ([int]$r.Speed -gt 0) { "DDR3" }
                else { "" }
            }
        }
        $spd = if ($r.Speed) { "$($r.Speed)MHz" } else { "" }
        $det = if ($tipoMem -and $spd) { "${gb}GB $tipoMem ($spd)" } elseif ($tipoMem) { "${gb}GB $tipoMem" } else { "${gb}GB" }
        $ramParts += $det
    }
    if ($ramParts.Count -gt 0) {
        $ramStr = "$($ramParts.Count)x Modulo(s): $($ramParts -join ' + ') ($totalRamGB GB Total)"
    } else {
        $totFallback = [math]::Round(($cs.TotalPhysicalMemory / 1GB), 0)
        $ramStr = "$totFallback GB Total"
    }

    # Discos fisicos (EXCLUYENDO pendrives USB!)
    $diskParts = @()
    foreach ($d in $disks) {
        if ($d.InterfaceType -eq 'USB' -or $d.MediaType -match 'Removable' -or $d.Model -match 'USB|Flash|Cruzer|DataTraveler|Mass Storage') {
            continue
        }
        $gbD = [math]::Round(($d.Size / 1GB), 0)
        $mD = ($d.Model -replace '\s+', ' ').Trim()
        $diskParts += "$mD (${gbD}GB)"
    }
    $diskStr = if ($diskParts.Count -gt 0) { $diskParts -join " | " } else { "Sin disco interno detectado" }

    # Salud real de bateria
    $batStr = "Sin bateria"
    $batWmi = Get-CimInstance Win32_Battery | Select-Object -First 1
    if ($batWmi) {
        $design = 0
        $full   = 0
        try {
            $bStatic = Get-CimInstance -Namespace root\WMI -ClassName BatteryStaticData | Select-Object -First 1
            $bFull   = Get-CimInstance -Namespace root\WMI -ClassName BatteryFullChargedCapacity | Select-Object -First 1
            if ($bStatic -and $bStatic.DesignedCapacity) { $design = [int]$bStatic.DesignedCapacity }
            if ($bFull -and $bFull.FullChargedCapacity)  { $full   = [int]$bFull.FullChargedCapacity }
        } catch {}

        # Fallback: powercfg /batteryreport XML en %TEMP%
        if ($design -le 0 -or $full -le 0) {
            try {
                $tmpXml = Join-Path $env:TEMP "mesh_bat_report.xml"
                powercfg /batteryreport /xml /output "$tmpXml" | Out-Null
                if (Test-Path $tmpXml) {
                    [xml]$x = Get-Content $tmpXml -Raw
                    $bNode = $x.BatteryReport.Batteries.Battery | Select-Object -First 1
                    if ($bNode) {
                        if ($bNode.DesignCapacity)     { $design = [int]$bNode.DesignCapacity }
                        if ($bNode.FullChargeCapacity) { $full   = [int]$bNode.FullChargeCapacity }
                    }
                    Remove-Item $tmpXml -Force -ErrorAction SilentlyContinue
                }
            } catch {}
        }

        if ($design -gt 0 -and $full -gt 0) {
            $pct = [math]::Min(100, [math]::Round(($full * 100.0) / $design, 0))
            $batStr = "${pct}% (Fab: ${design}mWh - Actual: ${full}mWh)"
        } else {
            $batStr = "Detectada (Carga: $($batWmi.EstimatedChargeRemaining)%)"
        }
    }

    # MAC Address (Wi-Fi o Ethernet)
    $mac = "No conectada"
    try {
        $nic = Get-CimInstance Win32_NetworkAdapterConfiguration |
            Where-Object { $_.MACAddress -and $_.IPEnabled } |
            Select-Object -First 1
        if (-not $nic) {
            $nic = Get-CimInstance Win32_NetworkAdapter |
                Where-Object { $_.MACAddress -and $_.PhysicalAdapter -eq $true } |
                Select-Object -First 1
        }
        if ($nic -and $nic.MACAddress) {
            $mac = $nic.MACAddress.Trim()
        }
    } catch {}

    return [ordered]@{
        Fecha                 = (Get-Date -Format "dd/MM/yyyy HH:mm")
        Marca                 = $marca
        Modelo                = $modelo
        Serial                = $serial
        Windows               = $winOs
        Licencia_BIOS         = $lic
        Procesador            = $cpuName
        GPU_Video             = $gpuStr
        RAM_Detectada_Placa   = $ramStr
        Disco_Detectado_Placa = $diskStr
        Bateria_Salud_Real    = $batStr
        MAC_Address           = $mac
    }
}

function Ask-Menu($titulo, $opciones) {
    Write-Host ""
    Write-Host $titulo -ForegroundColor Cyan
    foreach ($op in $opciones) {
        Write-Host ("  [{0}] {1}" -f $op.Key, $op.Label)
    }
    $sel = (Read-Host "Elige opcion (Enter = 0 / Ninguno)").Trim()
    if (-not $sel -or $sel -eq "0") { return "" }
    $match = $opciones | Where-Object { $_.Key -eq $sel } | Select-Object -First 1
    if ($match) {
        if ($match.Value -eq "__CUSTOM__") {
            return (Read-Host "  Escribe el SKU o nombre del componente").Trim()
        }
        return $match.Value
    }
    # Si escribio directamente un SKU/nombre
    return $sel
}

function Ask-Almacen($etiqueta) {
    $a = (Read-Host "  Almacen de $etiqueta (Enter = DEPOSITO, o escribe ALFA / INFOT)").Trim()
    if (-not $a) { return "DEPOSITO" }
    return $a.ToUpper()
}

# === EJECUCION PRINCIPAL ===
if (-not $AutoTest) { Write-Banner }
$hw = Get-HardwareInfo

Write-Host "------------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host ("  EQUIPO  : {0} {1}" -f $hw.Marca, $hw.Modelo) -ForegroundColor Green
Write-Host ("  SERIAL  : {0}" -f $hw.Serial) -ForegroundColor Yellow
Write-Host ("  CPU     : {0}" -f $hw.Procesador)
Write-Host ("  RAM     : {0}" -f $hw.RAM_Detectada_Placa)
Write-Host ("  DISCO   : {0}" -f $hw.Disco_Detectado_Placa)
Write-Host ("  BATERIA : {0}" -f $hw.Bateria_Salud_Real)
Write-Host ("  WINDOWS : {0} | BIOS Key: {1}" -f $hw.Windows, $(if ($hw.Licencia_BIOS) { $hw.Licencia_BIOS } else { "(sin clave OEM)" }))
Write-Host ("  MAC     : {0}" -f $hw.MAC_Address)
Write-Host "------------------------------------------------------------------" -ForegroundColor DarkGray

# Verificar duplicado en el CSV del dia
if ((Test-Path $CsvPath) -and $hw.Serial) {
    $yaExiste = Select-String -Path $CsvPath -SimpleMatch "`"$($hw.Serial)`"" -Quiet
    if ($yaExiste -and -not $AutoTest) {
        Write-Host ""
        Write-Host "ATENCION: El serial '$($hw.Serial)' YA fue registrado hoy en $(Split-Path -Leaf $CsvPath)." -ForegroundColor Red
        $cont = (Read-Host "Deseas registrarlo de nuevo igualmente? (S/N)").Trim().ToUpper()
        if ($cont -ne "S") {
            Write-Host "Cancelado. No se agrego fila duplicada." -ForegroundColor Yellow
            exit 0
        }
    }
}

if ($AutoTest) {
    $tecnico = "TEST_AUTO"
    $ramAgr = ""; $ramAlm = ""
    $discoAgr = ""; $discoAlm = ""
    $batAgr = ""; $batAlm = ""
    $pantAgr = ""; $pantAlm = ""
    $tecAgr = ""; $tecAlm = ""
    $otrAgr = ""; $otrAlm = ""
    $repFalt = ""; $prioridad = ""; $obs = ""; $serialSist = ""
} else {
    # 1. Tecnico (recuerda el ultimo)
    $ultimoTec = if (Test-Path $ConfigTecnicoPath) { (Get-Content $ConfigTecnicoPath -Raw).Trim() } else { "" }
    Write-Host ""
    if ($ultimoTec) {
        $tecIn = (Read-Host "Tecnico (Enter = $ultimoTec)").Trim()
        $tecnico = if ($tecIn) { $tecIn.ToUpper() } else { $ultimoTec.ToUpper() }
    } else {
        $tecnico = (Read-Host "Nombre del Tecnico (ej. ANDREW, JESUS)").Trim().ToUpper()
        if (-not $tecnico) { $tecnico = "TECNICO" }
    }
    Set-Content -Path $ConfigTecnicoPath -Value $tecnico -Encoding UTF8

    # 2. RAM Agregada
    $ramAgr = Ask-Menu "1) RAM AGREGADA del inventario:" @(
        @{ Key="0"; Label="Ninguna (ya traia RAM)"; Value="" },
        @{ Key="1"; Label="8GB DDR4  (RAM-DDR4-8G)"; Value="RAM-DDR4-8G" },
        @{ Key="2"; Label="4GB DDR4  (RAM-DDR4-4G)"; Value="RAM-DDR4-4G" },
        @{ Key="3"; Label="16GB DDR4 (RAM-DDR4-16G)"; Value="RAM-DDR4-16G" },
        @{ Key="4"; Label="8GB DDR3  (RAM-DDR3-8G)"; Value="RAM-DDR3-8G" },
        @{ Key="5"; Label="4GB DDR3  (RAM-DDR3-4G)"; Value="RAM-DDR3-4G" },
        @{ Key="6"; Label="Otra (escribir manualmente)"; Value="__CUSTOM__" }
    )
    $ramAlm = if ($ramAgr) { Ask-Almacen "RAM" } else { "" }

    # 3. Disco Agregado
    $discoAgr = Ask-Menu "2) DISCO AGREGADO del inventario:" @(
        @{ Key="0"; Label="Ninguno (ya traia disco)"; Value="" },
        @{ Key="1"; Label="SSD M.2 128GB       (SSD-128-ALL)"; Value="SSD-128-ALL" },
        @{ Key="2"; Label="SSD M.2 SATA 256GB  (SSD-256-M2SATA)"; Value="SSD-256-M2SATA" },
        @{ Key="3"; Label="SSD M.2 NVMe 256GB  (SSD-256-NVME)"; Value="SSD-256-NVME" },
        @{ Key="4"; Label="SSD SATA 2.5 256GB  (SSD-256-SATA)"; Value="SSD-256-SATA" },
        @{ Key="5"; Label="SSD M.2 512GB       (SSD-512-ALL)"; Value="SSD-512-ALL" },
        @{ Key="6"; Label="Otro (escribir manualmente)"; Value="__CUSTOM__" }
    )
    $discoAlm = if ($discoAgr) { Ask-Almacen "Disco" } else { "" }

    # 4. Otros repuestos instalados (opcional)
    Write-Host ""
    $otrosInst = (Read-Host "3) Se instalo Bateria, Pantalla, Teclado u otro repuesto? (S / Enter=No)").Trim().ToUpper()
    $batAgr = ""; $batAlm = ""
    $pantAgr = ""; $pantAlm = ""
    $tecAgr = ""; $tecAlm = ""
    $otrAgr = ""; $otrAlm = ""
    if ($otrosInst -eq "S") {
        $batAgr = (Read-Host "  Bateria agregada (ej. BAT-DELL-3HWPP o modelo; Enter=Ninguna)").Trim()
        if ($batAgr) { $batAlm = Ask-Almacen "Bateria" }
        $pantAgr = (Read-Host "  Pantalla agregada (Enter=Ninguna)").Trim()
        if ($pantAgr) { $pantAlm = Ask-Almacen "Pantalla" }
        $tecAgr = (Read-Host "  Teclado agregado (Enter=Ninguno)").Trim()
        if ($tecAgr) { $tecAlm = Ask-Almacen "Teclado" }
        $otrAgr = (Read-Host "  Otros agregados (ej. Flex, Adaptador; Enter=Ninguno)").Trim()
        if ($otrAgr) { $otrAlm = Ask-Almacen "Otros" }
    }

    # 5. Incidencias / Repuestos faltantes
    Write-Host ""
    $tieneInc = (Read-Host "4) Tiene INCIDENCIAS o le falta algun repuesto? (S / Enter=No, pasa a LISTO)").Trim().ToUpper()
    $repFalt = ""; $prioridad = ""; $obs = ""
    if ($tieneInc -eq "S") {
        $repFalt = (Read-Host "  Repuesto(s) faltante(s) (separados por coma, ej. Teclado, Bateria)").Trim()
        $pIn = (Read-Host "  Prioridad (ALTA / MEDIA / BAJA; Enter=MEDIA)").Trim().ToUpper()
        $prioridad = if ($pIn -in @("ALTA","MEDIA","BAJA")) { $pIn } else { "MEDIA" }
        $obs = (Read-Host "  Observaciones del tecnico").Trim()
    } else {
        $obs = (Read-Host "  Observaciones adicionales (Enter = ninguna)").Trim()
    }

    # 6. Serial_Sistema (solo si en el sistema tenia serial distinto o provisional)
    Write-Host ""
    $serialSist = (Read-Host "5) Serial en el sistema SI ES DISTINTO al de placa (ej. SIN-SERIAL-F559; Enter = dejar en blanco)").Trim().ToUpper()
}

# Construir fila exactamente con las 29 columnas oficiales
$valores = @(
    $hw.Fecha, $tecnico, $hw.Marca, $hw.Modelo, $hw.Serial,
    $hw.Windows, $hw.Licencia_BIOS, $hw.Procesador, $hw.GPU_Video,
    $hw.RAM_Detectada_Placa, $hw.Disco_Detectado_Placa, $hw.Bateria_Salud_Real, $hw.MAC_Address,
    $ramAgr, $ramAlm, $discoAgr, $discoAlm,
    $batAgr, $batAlm, $pantAgr, $pantAlm,
    $tecAgr, $tecAlm, $otrAgr, $otrAlm,
    $repFalt, $prioridad, $obs, $serialSist
)

$utf8Bom = New-Object System.Text.UTF8Encoding($true)
if (-not (Test-Path $CsvPath)) {
    $headerLine = ($Columnas -join ",") + "`r`n"
    [System.IO.File]::WriteAllText($CsvPath, $headerLine, $utf8Bom)
}

$dataLine = (($valores | ForEach-Object { Clean-CsvField $_ }) -join ",") + "`r`n"
[System.IO.File]::AppendAllText($CsvPath, $dataLine, $utf8Bom)

Write-Host ""
Write-Host "==================================================================" -ForegroundColor Green
Write-Host "  GUARDADO EXITOSAMENTE EN EL PENDRIVE!" -ForegroundColor Green
Write-Host ("  Archivo : {0}" -f (Split-Path -Leaf $CsvPath)) -ForegroundColor White
Write-Host ("  Serial  : {0} | Estado destino: {1}" -f $hw.Serial, $(if ($repFalt) { "POR_INCIDENCIA" } else { "LISTO" })) -ForegroundColor Cyan
Write-Host "==================================================================" -ForegroundColor Green
