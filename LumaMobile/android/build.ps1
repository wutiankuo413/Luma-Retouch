param(
    [string]$Sdk = $env:ANDROID_HOME,
    [string]$Jdk = $env:JAVA_HOME
)
$ErrorActionPreference = 'Stop'
function Invoke-LumaAndroidTool([string]$Program) {
    & $Program @args
    if ($LASTEXITCODE -ne 0) { throw "$Program returned $LASTEXITCODE" }
}
$project=Split-Path -Parent $PSScriptRoot
$root=Split-Path -Parent $project
$dist=Join-Path $root 'dist'
$tools=Join-Path $Sdk 'build-tools\35.0.0'
$platform=Join-Path $Sdk 'platforms\android-35\android.jar'
$build=Join-Path $root 'build\handset'
$work=Join-Path $build ('apk-'+[guid]::NewGuid().ToString('N'))
$zxing=Join-Path $build 'zxing-core.jar'
$keys=Join-Path $env:LOCALAPPDATA 'LumaStudio\Signing'
$store=Join-Path $keys 'LumaAndroid.p12'
$credential=Join-Path $keys 'android.dpapi'
$apk=Join-Path $dist '拾光-Android-4.0.3.apk'
New-Item -ItemType Directory -Path $build,$work,$dist,$keys -Force | Out-Null
if(!(Test-Path -LiteralPath $zxing)){
    Invoke-WebRequest -Uri 'https://repo.maven.apache.org/maven2/com/google/zxing/core/3.5.3/core-3.5.3.jar' -OutFile $zxing
}
if(!(Test-Path -LiteralPath $credential)){
    if(Test-Path -LiteralPath $store){throw "Existing signing identity requires its original protected file."}
    $bytes=New-Object byte[] 32
    $generator=[System.Security.Cryptography.RandomNumberGenerator]::Create()
    $generator.GetBytes($bytes)
    $generator.Dispose()
    $protected=ConvertTo-SecureString ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
    ConvertFrom-SecureString -SecureString $protected | Set-Content -Encoding ASCII -LiteralPath $credential
}
$secret=Get-Content -LiteralPath $credential | ConvertTo-SecureString
$env:LUMA_APK_SIGN=[System.Net.NetworkCredential]::new('signer',$secret).Password
Push-Location -LiteralPath $work
try{
    if(!(Test-Path -LiteralPath $store)){
        Invoke-LumaAndroidTool "$Jdk\bin\keytool.exe" -genkeypair -alias luma -keystore $store -storetype PKCS12 '-storepass:env' LUMA_APK_SIGN '-keypass:env' LUMA_APK_SIGN -keyalg RSA -keysize 3072 -validity 10950 -dname 'CN=Luma Personal Android'
    }
    New-Item -ItemType Directory -Path classes | Out-Null
    Invoke-LumaAndroidTool "$tools\aapt2.exe" compile --dir "..\..\..\LumaMobile\android\res" -o resources.zip
    Invoke-LumaAndroidTool "$tools\aapt2.exe" link -I $platform --manifest "..\..\..\LumaMobile\android\AndroidManifest.xml" -o unsigned.apk resources.zip
    Invoke-LumaAndroidTool "$Jdk\bin\javac.exe" -encoding UTF-8 -source 8 -target 8 '-Xlint:-options' -bootclasspath "$tools\core-lambda-stubs.jar;$platform" -classpath "$zxing" -d classes "$PSScriptRoot\MainActivity.java" "$PSScriptRoot\ComputerLink.java"
    Invoke-LumaAndroidTool "$Jdk\bin\jar.exe" cf classes.jar -C classes .
    Invoke-LumaAndroidTool "$Jdk\bin\java.exe" -cp "$tools\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $platform --output . classes.jar $zxing
    Copy-Item -LiteralPath "$project\web" -Destination "$work\assets" -Recurse
    Copy-Item -LiteralPath "$project\PRISM_CREDITS.md" -Destination "$work\assets\credits.md"
    if(Test-Path -LiteralPath "$project\第三方说明.md"){ Copy-Item -LiteralPath "$project\第三方说明.md" -Destination "$work\assets\NOTICES.md" }
    Invoke-LumaAndroidTool "$Jdk\bin\jar.exe" uMf unsigned.apk classes.dex assets
    Invoke-LumaAndroidTool "$tools\zipalign.exe" -f 4 unsigned.apk aligned.apk
    Invoke-LumaAndroidTool "$Jdk\bin\java.exe" -jar "$tools\lib\apksigner.jar" sign --ks $store --ks-key-alias luma --ks-pass env:LUMA_APK_SIGN --key-pass env:LUMA_APK_SIGN --out signed.apk aligned.apk
    Invoke-LumaAndroidTool "$Jdk\bin\java.exe" -jar "$tools\lib\apksigner.jar" verify --verbose signed.apk
    Copy-Item -LiteralPath signed.apk -Destination $apk -Force
    Get-Item -LiteralPath $apk | Select-Object FullName,Length
} finally{
    $env:LUMA_APK_SIGN=$null
    Pop-Location
}
