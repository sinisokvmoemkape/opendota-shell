[Setup]
AppName=OpenDota Shell
AppVersion=1.0
; Установка в AppData пользователя, чтобы программа свободно создавала и перезаписывала .env без прав администратора
DefaultDirName={localappdata}\Programs\OpenDota Shell
DefaultGroupName=OpenDota Shell
PrivilegesRequired=lowest
; Иконка самого файла-установщика и в списке "Установка и удаление программ"
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\opendota.exe
OutputDir=release
OutputBaseFilename=OpenDota-Shell-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Копируем всю собранную папку PyInstaller вместе с assets, gui.html и opendota.exe
Source: "dist\opendota\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Ярлык в меню "Пуск" (WorkingDir: "{app}" гарантирует работу относительных путей к .env, assets и gui.html)
Name: "{group}\OpenDota Shell"; Filename: "{app}\opendota.exe"; WorkingDir: "{app}"; IconFilename: "{app}\opendota.exe"
; Ярлык на Рабочем столе
Name: "{autodesktop}\OpenDota Shell"; Filename: "{app}\opendota.exe"; WorkingDir: "{app}"; IconFilename: "{app}\opendota.exe"; Tasks: desktopicon

[Run]
; Предложить запустить программу сразу после завершения установки
Filename: "{app}\opendota.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,OpenDota Shell}"; Flags: nowait postinstall skipifsilent
