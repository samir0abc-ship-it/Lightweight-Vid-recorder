# PyInstaller recipe: a folder with LiteReco.exe, no Python needed.
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct,
    VSVersionInfo,
)

VERSION = "2.0.0"  # same as in recorder/__init__.py
numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)

# What Windows shows under Properties > Details. 0x0409 is US English, 1200 is Unicode.
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "LiteReco"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "LiteReco"),
            StringStruct("OriginalFilename", "LiteReco.exe"),
            StringStruct("ProductName", "LiteReco"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    ["LiteReco.pyw"],
    datas=[("recorder/icon.ico", "recorder")],
    hiddenimports=collect_submodules("dxcam") + ["comtypes.stream"],
    excludes=["cv2", "PIL", "winrt", "matplotlib", "scipy", "IPython", "unittest", "pytest"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="LiteReco",
    console=False, icon="recorder/icon.ico", version=version_info, upx=False,
)
COLLECT(exe, a.binaries, a.datas, name="LiteReco", upx=False)
