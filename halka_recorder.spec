# PyInstaller recipe: a folder with HalkaRecorder.exe, no Python needed.
from PyInstaller.utils.hooks import collect_submodules

a = Analysis(
    ["halka_recorder.pyw"],
    datas=[("recorder/icon.ico", "recorder")],
    hiddenimports=collect_submodules("dxcam") + ["comtypes.stream"],
    excludes=["cv2", "PIL", "winrt", "matplotlib", "scipy", "IPython", "unittest", "pytest"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="HalkaRecorder",
    console=False, icon="recorder/icon.ico", upx=False,
)
COLLECT(exe, a.binaries, a.datas, name="HalkaRecorder", upx=False)
