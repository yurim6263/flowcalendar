"""Windows 11 에서 트레이 아이콘을 '숨겨진 아이콘(^)'이 아니라 작업 표시줄에 바로 보이게 한다.

Windows 는 아이콘을 처음 등록할 때 HKCU\\Control Panel\\NotifyIconSettings\\<id> 항목을 만들고,
그 안의 IsPromoted=1 이면 작업 표시줄에 바로 보인다. 앱이 직접 켤 수 있는 방법은 이 값뿐이다.
"""

import os
import sys
import winreg

SETTINGS_KEY = r"Control Panel\NotifyIconSettings"


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def promote(exe_path: str | None = None, key_path: str = SETTINGS_KEY) -> bool:
    """exe_path 의 트레이 아이콘을 작업 표시줄에 올린다. 항목을 하나라도 찾아 처리하면 True."""
    exe_path = exe_path or sys.executable
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path)
    except OSError:
        return False  # Windows 10 등 항목이 없는 환경
    found = False
    with root:
        index = 0
        while True:
            try:
                name = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(root, name, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as sub:
                    path, _ = winreg.QueryValueEx(sub, "ExecutablePath")
                    if not isinstance(path, str) or not _same_path(path, exe_path):
                        continue
                    winreg.SetValueEx(sub, "IsPromoted", 0, winreg.REG_DWORD, 1)
                    found = True
            except OSError:
                continue
    return found
