; Inno Setup script - builds BNRentalManagement-Setup.exe. GitHub Actions compiles it automatically.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{9C4E2B71-5A3D-4F0E-8B6C-2D7A1E9F3B52}
AppName=Burhan Nexus Rental Management
AppVersion={#AppVersion}
AppVerName=Burhan Nexus Rental Management {#AppVersion}
AppPublisher=Burhan Nexus
AppContact=+92 347 5093446
AppSupportPhone=+92 347 5093446
DefaultDirName={autopf}\Burhan Nexus Rental Management
DefaultGroupName=Burhan Nexus Rental Management
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=BNRentalManagement-Setup
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\BNRentalManagement.exe
UninstallDisplayName=Burhan Nexus Rental Management
InfoBeforeFile=installer_info.txt
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\BNRentalManagement\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autodesktop}\BN Rental Management"; Filename: "{app}\BNRentalManagement.exe"; Tasks: desktopicon
Name: "{autoprograms}\Burhan Nexus Rental Management\Burhan Nexus Rental Management"; Filename: "{app}\BNRentalManagement.exe"
Name: "{autoprograms}\Burhan Nexus Rental Management\Uninstall"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\BNRentalManagement.exe"; Description: "Start Burhan Nexus Rental Management now"; Flags: nowait postinstall skipifsilent

; The data folder (D:\BurhanNexusRentalData or C:\BurhanNexusRentalData) is deliberately NOT part of the
; installation, so installing a new version or uninstalling never deletes your records.
