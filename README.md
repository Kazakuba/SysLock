# SysLock

SysLock is a robust Windows kiosk mode solution designed to lock down a system into a secure, single-purpose environment. It replaces the default Windows Shell with a custom interface, blocks system keys (Ctrl+Alt+Del, Alt+Tab, WinKey), and also provides a secure mechanism for administrators to unlock and restore the system.

## Use Cases

SysLock is ideal for deploying public-facing or restricted-use terminals where user access must be strictly controlled:

*   **Airport Terminals**: Secure check-in kiosks or information displays that prevent passengers from accessing the underlying OS.
*   **Web Exams**: Locked-down testing environments that prevent students from switching applications or accessing unauthorized resources.
*   **Train Station Ticket Machines**: Dedicated ticketing interfaces that ensure reliability and prevent tampering.
*   **Public Access Computers**: Library or lobby computers restricted to specific applications.

## How to Use

### Installation & Setup


1.  **Build**: Ensure you have all executables `setupSyslock.exe`, `mainLock.exe` and `restoreSyslock.exe`(dist) also .gif and .wav inside assets folder.
2.  **Run**: Execute `setupSyslock.exe` as an administrator.
3.  **Configure**: You will be prompted to set a secure password. This password is required to unlock the system.
4.  **Install**: The installer will:
    *   Copy necessary files to `C:\Lockdown`.
    *   Disable system hotkeys (Task Manager, etc.) via Registry.
    *   Replace the Windows Shell (`explorer.exe`) with `mainLock.exe`.
5.  **Reboot**: Restart the computer to enter Kiosk mode.

### Unlocking & Restoring

1.  **Unlock**: On the locked screen, enter the password you configured during setup.
2.  **Restore**: Upon successful authentication, the system will:
    *   Launch `restoreSyslock.exe` with elevated privileges.
    *   Revert all registry changes (re-enable Task Manager, etc.).
    *   Restore `explorer.exe` as the default Shell.
    *   Restart Windows Explorer to return to the standard desktop environment.

## Technical Details

SysLock is built using Python and leverages low-level Windows APIs for deep system integration:

*   **Core Logic**: Python 3.
*   **GUI**: **PyQt5** for a responsive and customizable lock screen interface.
*   **System Locking**:
    *   **pyWinhook** & **pythoncom**: Implements low-level keyboard hooks to intercept and block system keys (WinKey, Alt+Tab, Ctrl+Esc).
    *   **winreg**: Modifies Windows Registry policies to disable Task Manager and replace the Shell.
*   **Security**: **scrypt** (via `hashlib`) is used for secure, delay-hardened password hashing.
*   **Audio**: **PyAudio** (with `winsound` fallback) handles audio playback for incorrect password attempts.
*   **Display**: **screeninfo** ensures the lock screen covers all active monitors.

> [!IMPORTANT]
> This software modifies critical system settings (Registry and Shell). It is recommended to test in a virtual machine before deploying to production hardware.