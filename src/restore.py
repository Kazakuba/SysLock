import winreg, ctypes, sys, os, time, subprocess, tempfile

KEY_WOW64_64KEY = getattr(winreg, "KEY_WOW64_64KEY", 0)
KEY_RW = winreg.KEY_READ | winreg.KEY_WRITE
STARTUP_NAME = "SysLock"
MARKER = os.path.join(tempfile.gettempdir(), "syslock_restore_done")

def is_admin():
    try: return ctypes.windll.shell32.IsUserAnAdmin()
    except: return False

def elevate_and_rerun():
    params = " ".join(f'"{a}"' for a in sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.argv[0], params, None, 1)

def set_shell_explorer():
    k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon",
        0, KEY_RW | KEY_WOW64_64KEY)
    winreg.SetValueEx(k, "Shell",    0, winreg.REG_SZ, "explorer.exe")
    winreg.SetValueEx(k, "Userinit", 0, winreg.REG_SZ, r"C:\Windows\system32\userinit.exe,")
    k.Close()

def undo_policies_and_startup():
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run", 0, KEY_RW)
        try: winreg.DeleteValue(k, STARTUP_NAME)
        except FileNotFoundError: pass
        k.Close()
    except Exception: pass

    for path, vals in [
        (r"Software\Microsoft\Windows\CurrentVersion\Policies\System",
         ["DisableTaskMgr","DisableChangePassword","DisableLockWorkstation"]),
        (r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer",
         ["NoClose"]),
    ]:
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, KEY_RW)
            for v in vals:
                try: winreg.DeleteValue(k, v)
                except FileNotFoundError: pass
            k.Close()
        except Exception: pass

    for path, vals in [
        (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
         ["DisableTaskMgr","HideFastUserSwitching"]),
        (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer",
         ["NoLogoff"]),
    ]:
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, KEY_RW | KEY_WOW64_64KEY)
            for v in vals:
                try: winreg.DeleteValue(k, v)
                except FileNotFoundError: pass
            k.Close()
        except Exception: pass

def kill_explorer_all():
    try:
        subprocess.run(
            ["taskkill", "/f", "/im", "explorer.exe"],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=True
        )
    except Exception:
        pass

if __name__ == "__main__":
    if not is_admin():
        elevate_and_rerun()
        sys.exit(0)

    try:
        set_shell_explorer()
        undo_policies_and_startup()
        kill_explorer_all() 
        with open(MARKER, "w") as f:
            f.write("ok")
        print("[✓] Restore done; user process will relaunch Explorer.")
    except Exception as e:
        print(f"[!] Restore failed: {e}")
