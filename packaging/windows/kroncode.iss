; Instalador de KronCode para Windows x64 (Inno Setup 6.3 o posterior).
; Compílalo con `python packaging/build_installer.py`, que define estas variables.
#ifndef AppVersion
  #error Falta /DAppVersion. Usa packaging/build_installer.py.
#endif
#ifndef NumericVersion
  #error Falta /DNumericVersion. Usa packaging/build_installer.py.
#endif
#ifndef BundleDir
  #error Falta /DBundleDir. Usa packaging/build_installer.py.
#endif

[Setup]
AppId={{8C5B1B0E-6E0B-4C0B-9B0C-3C5D4E1F7A62}
AppName=KronCode
AppVersion={#AppVersion}
AppVerName=KronCode {#AppVersion}
AppPublisher=Blandskron
AppPublisherURL=https://github.com/Blandskron/KronCode
VersionInfoVersion={#NumericVersion}
DefaultDirName={autopf}\KronCode
DisableProgramGroupPage=yes
DisableDirPage=auto
; Por usuario y sin UAC. El asistente permite elegir la instalación para todo el equipo.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19044
; kroncode_app.py crea este mutex mientras la ventana está abierta.
AppMutex=KronCodeDesktop
SetupIconFile=kroncode.ico
UninstallDisplayIcon={app}\KronCode.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
OutputBaseFilename=KronCode-Setup-{#AppVersion}-win-x64

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Una actualización no debe mezclar módulos de dos versiones. Aquí no hay datos del usuario.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\KronCode"; Filename: "{app}\KronCode.exe"
Name: "{autodesktop}\KronCode"; Filename: "{app}\KronCode.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\KronCode.exe"; Description: "{cm:LaunchProgram,KronCode}"; Flags: nowait postinstall skipifsilent

[Code]
const
  WebView2Client = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2Page = 'https://developer.microsoft.com/microsoft-edge/webview2/';

function HasWebView2: Boolean;
var
  Version: String;
begin
  Result :=
    (RegQueryStringValue(HKLM32, 'SOFTWARE\' + WebView2Client, 'pv', Version) or
     RegQueryStringValue(HKCU, 'Software\' + WebView2Client, 'pv', Version)) and
    (Version <> '') and (Version <> '0.0.0.0');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ErrorCode: Integer;
begin
  if (CurStep <> ssPostInstall) or HasWebView2 then
    Exit;
  Log('Falta Microsoft Edge WebView2 Runtime.');
  if not WizardSilent then
    if MsgBox('KronCode necesita Microsoft Edge WebView2 Runtime para mostrar su ventana y no está instalado.'
      + #13#10#13#10 + '¿Quieres abrir la página oficial de descarga de Microsoft?', mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', WebView2Page, '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  // Los datos y modelos se conservan salvo confirmación expresa. En modo silencioso o en una
  // instalación para todo el equipo no se pregunta: la carpeta podría ser de otra cuenta.
  if (CurUninstallStep <> usPostUninstall) or UninstallSilent or IsAdminInstallMode then
    Exit;
  Data := ExpandConstant('{localappdata}\Blandskron\KronCode');
  if DirExists(Data) then
    if MsgBox('¿Eliminar también tus datos de KronCode?' + #13#10#13#10
      + 'Se borrarán las conversaciones, la configuración y los modelos descargados en:' + #13#10 + Data
      + #13#10#13#10 + 'Esta acción no se puede deshacer.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(Data, True, True, True);
end;
