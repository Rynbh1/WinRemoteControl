import os
import sys
import subprocess

def get_startup_folder():
    # Récupère le dossier de démarrage Windows
    appdata = os.environ.get('APPDATA')
    if not appdata:
        print("Erreur : Impossible de trouver le dossier APPDATA.")
        sys.exit(1)
    
    startup_path = os.path.join(appdata, 'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup')
    return startup_path

def install():
    startup_dir = get_startup_folder()
    
    # Nettoyer les anciennes configurations
    for old_file in ['win_remote_control.vbs', 'win_remote_control.lnk']:
        old_path = os.path.join(startup_dir, old_file)
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except Exception:
                pass
            
    lnk_path = os.path.join(startup_dir, 'win_remote_control.lnk')
    
    # Chemins absolus
    current_dir = os.path.dirname(os.path.abspath(__file__))
    server_py_path = os.path.join(current_dir, 'server.py')
    
    # Récupérer l'exécutable python actif (chemin absolu)
    python_exe = sys.executable
    if "python.exe" not in python_exe.lower():
        python_exe = "python.exe"
        
    # Script PowerShell pour créer le raccourci LNK.
    # On utilise obligatoirement le chemin absolu de python.exe pour éviter que Windows n'appelle l'alias WindowsApps (Microsoft Store).
    ps_command = f'''$WshShell = New-Object -ComObject WScript.Shell;
$Shortcut = $WshShell.CreateShortcut("{lnk_path}");
$Shortcut.TargetPath = "powershell.exe";
$Shortcut.Arguments = "-WindowStyle Hidden -Command ""& '{python_exe}' '{server_py_path}'""";
$Shortcut.WorkingDirectory = "{current_dir}";
$Shortcut.Save();'''
    
    try:
        result = subprocess.run(["powershell", "-Command", ps_command], capture_output=True, text=True)
        if result.returncode == 0:
            print("Installation réussie !")
            print(f"Le raccourci de démarrage (.lnk) a été créé à : {lnk_path}")
            print("L'application démarrera désormais automatiquement et silencieusement à chaque démarrage du PC.")
            print("Seule l'icône de la barre des tâches sera visible.")
        else:
            print(f"Erreur lors de la création du raccourci par PowerShell : {result.stderr}")
    except Exception as e:
        print(f"Erreur lors du lancement de PowerShell : {e}")

def uninstall():
    startup_dir = get_startup_folder()
    lnk_path = os.path.join(startup_dir, 'win_remote_control.lnk')
    vbs_path = os.path.join(startup_dir, 'win_remote_control.vbs')
    
    deleted = False
    
    for path in [lnk_path, vbs_path]:
        if os.path.exists(path):
            try:
                os.remove(path)
                deleted = True
            except Exception as e:
                print(f"Erreur lors de la suppression de {path} : {e}")
                
    if deleted:
        print("Désinstallation réussie !")
        print("Le raccourci de démarrage automatique a été supprimé.")
    else:
        print("L'application n'était pas configurée pour démarrer automatiquement (fichiers inexistants).")

if __name__ == '__main__':
    print("--- Configurer le démarrage automatique de WinRemote (PowerShell Absolu) ---")
    if len(sys.argv) > 1 and sys.argv[1].lower() == 'uninstall':
        uninstall()
    else:
        install()
