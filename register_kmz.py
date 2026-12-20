"""Register a per-user KMZ handler; Windows retains control of default apps."""
from pathlib import Path
import ctypes
import os
import sys

APP_NAME='KMZ Studio v146'
PROG_ID='KMZStudio.Map'
CAPABILITIES=r'Software\KMZStudio\Capabilities'


def registration_values(folder,python):
    folder=Path(folder).resolve();python=Path(python).resolve()
    script=folder/'edytor_kmz.py'
    launcher=Path(sys.executable) if getattr(sys,'frozen',False) else folder/'KMZ Studio v146.exe'
    if launcher.is_file():
        icon=launcher
        command=f'"{launcher}" "%1"'
    else:
        if not script.is_file():raise ValueError('Nie znaleziono edytor_kmz.py.')
        if not python.is_file():raise ValueError('Nie znaleziono interpretera Python.')
        if any('"' in str(path) for path in (python,script)):raise ValueError('Nieprawidłowa ścieżka programu.')
        icon=python
        command=f'"{python}" "{script}" "%1"'
    base='Software\\Classes\\'+PROG_ID
    return [
        (base,'','Mapa KMZ — KMZ Studio v146'),
        (base+r'\Application','ApplicationName',APP_NAME),
        (base+r'\Application','ApplicationDescription','Edytor tras i map KMZ'),
        (base+r'\DefaultIcon','',f'"{icon}",0'),
        (base+r'\shell\open','FriendlyAppName',APP_NAME),
        (base+r'\shell\open\command','',command),
        (r'Software\Classes\.kmz\OpenWithProgids',PROG_ID,None),
        (CAPABILITIES,'ApplicationName',APP_NAME),
        (CAPABILITIES,'ApplicationDescription','Edytor tras i map KMZ'),
        (CAPABILITIES+r'\FileAssociations','.kmz',PROG_ID),
        (r'Software\RegisteredApplications',APP_NAME,CAPABILITIES),
    ]


def register(folder=None,python=None,registry=None,notify=True):
    if registry is None:
        if os.name!='nt':raise OSError('Rejestracja jest dostępna tylko w Windows.')
        import winreg as registry
    folder=Path(folder or __file__).resolve()
    if folder.is_file():folder=folder.parent
    if python is None:
        console=Path(sys.executable);windowed=console.with_name('pythonw.exe')
        python=windowed if windowed.is_file() else console
    values=registration_values(folder,python)
    # Never write UserChoice, the extension's default, or other programs' keys.
    for path,name,value in values:
        with registry.CreateKeyEx(registry.HKEY_CURRENT_USER,path,0,registry.KEY_SET_VALUE) as key:
            registry.SetValueEx(key,name,0,registry.REG_NONE if value is None else registry.REG_SZ,b'' if value is None else value)
    if notify:
        ctypes.windll.shell32.SHChangeNotify(0x08000000,0,None,None)
    return values


def main():
    try:
        register()
        print(f'Zarejestrowano {APP_NAME} dla bieżącego użytkownika.\n')
        print('Kliknij plik KMZ prawym przyciskiem → Otwórz za pomocą → Wybierz inną aplikację.')
        print(f'Wybierz „{APP_NAME}”. Jeżeli chcesz używać go przy każdym dwukliku, wybierz „Zawsze”.\n')
        print('Folder programu musi pozostać w tym miejscu. Po przeniesieniu uruchom rejestrację ponownie.')
        return 0
    except Exception as error:
        print('Nie udało się zarejestrować programu:',error)
        return 1


if __name__=='__main__':raise SystemExit(main())
