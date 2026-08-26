#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

#ifndef DebPackage
  #error O caminho do pacote Debian deve ser informado com /DDebPackage=...
#endif

#define AppName "Central de Agentes"
#define AppPublisher "Bruno Luiz"
#define AppUrl "https://github.com/BRL4528/central-agents"

[Setup]
AppId={{1A09F5F4-B3D4-4215-8EE7-8137DD4E185E}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
DefaultDirName={localappdata}\Programs\Central de Agentes
DefaultGroupName=Central de Agentes
DisableProgramGroupPage=yes
LicenseFile=..\..\LICENSE
MinVersion=10.0.19041
PrivilegesRequired=lowest
OutputDir=output
OutputBaseFilename=Central-de-Agentes-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Central de Agentes
VersionInfoCompany={#AppPublisher}
VersionInfoDescription=Instalador da Central de Agentes
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoTextVersion={#AppVersion}

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar um atalho na Área de Trabalho"; GroupDescription: "Atalhos adicionais:"

[Files]
Source: "{#DebPackage}"; DestDir: "{app}\payload"; DestName: "central-agents.deb"; Flags: ignoreversion
Source: "instalar-no-wsl.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "iniciar-central-agents.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Central de Agentes\Central de Agentes"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\iniciar-central-agents.ps1"""; WorkingDir: "{app}"
Name: "{autoprograms}\Central de Agentes\Concluir ou reparar instalação"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\instalar-no-wsl.ps1"" -PacoteDeb ""{app}\payload\central-agents.deb"""; WorkingDir: "{app}"
Name: "{autodesktop}\Central de Agentes"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\iniciar-central-agents.ps1"""; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\instalar-no-wsl.ps1"" -PacoteDeb ""{app}\payload\central-agents.deb"""; Description: "Configurar o Ubuntu e instalar a Central de Agentes"; Flags: postinstall waituntilterminated skipifsilent runascurrentuser

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\instalar-no-wsl.ps1"" -Remover"; Flags: runascurrentuser waituntilterminated skipifdoesntexist; RunOnceId: "RemoverPacoteCentralAgents"
