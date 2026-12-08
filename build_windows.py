import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZipFile

from core import VERSION
from ui import ensure_app_icon


ROOT = Path(__file__).resolve().parent
MODEL_PACKAGE = "translate-en_zh-1_9"
MODEL_SHA256 = "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"
MODEL_FILES = (
    "README.md", "metadata.json", "sentencepiece.model", "model/config.json",
    "model/model.bin", "model/shared_vocabulary.json",
)
# ctranslate2>=4.9 使用 MSVC 17.10+ (14.40+) 编译，混入旧版 MSVCP140.dll 会在 _Mtx_lock 处 0xc0000005 闪退。
MIN_MSVC_RUNTIME = (14, 40, 33807, 0)
MSVC_RUNTIME_DLLS = ("MSVCP140.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll")


def prepare_model(package):
    with package.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError(f"英译中模型包校验失败：{package}")
        with ZipFile(stream) as archive:
            for name in MODEL_FILES:
                destination = ROOT / "models" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(f"{MODEL_PACKAGE}/{name}") as source, destination.open("wb") as sink:
                    shutil.copyfileobj(source, sink)


def prepare_notices():
    notices = ROOT / "build" / "notices"
    notices.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "THIRD_PARTY.md", notices / "THIRD_PARTY.md")
    base = Path(sys.base_prefix)
    shutil.copyfile(base / "LICENSE.txt", notices / "Python-LICENSE.txt")
    shutil.copyfile(base / "tcl" / "tk8.6" / "license.terms", notices / "Tk-license.terms")
    for package in ("numpy", "Pillow", "pysbd", "PyYAML", "pyinstaller"):
        for file in metadata.files(package):
            if file.name.lower().startswith(("license", "copying", "notice")) and ".dist-info" in file.parts[0]:
                destination = notices / package / Path(*file.parts[1:])
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file.locate(), destination)
    for name in ("CC-BY-4.0.txt", "CTranslate2-LICENSE.txt", "SentencePiece-LICENSE.txt", "Tcl-license.terms"):
        shutil.copyfile(ROOT / "licenses" / name, notices / name)
    return notices


def prepare_version_info():
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )

    releases = tuple(int(part) for part in VERSION.split("."))
    native_version = (*releases, *((0,) * (4 - len(releases))))
    details = [StringStruct(name, value) for name, value in (
        ("FileDescription", "CET-4 仔细阅读"), ("ProductName", "CET4 Reader"),
        ("FileVersion", VERSION), ("ProductVersion", VERSION), ("OriginalFilename", "CET4Reader.exe"),
    )]
    resource = VSVersionInfo(
        FixedFileInfo(filevers=native_version, prodvers=native_version),
        [StringFileInfo([StringTable("040904B0", details)]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
    )
    path = ROOT / "build" / "windows-version.txt"
    path.write_text(str(resource), encoding="utf-8")
    return path


def format_version(version):
    return ".".join(str(part) for part in version)


def pe_file_version(*, path=None, data=None):
    import pefile

    pe = pefile.PE(str(path), fast_load=True) if path is not None else pefile.PE(data=data, fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        fixed = getattr(pe, "VS_FIXEDFILEINFO", None)
        if not fixed:
            return None
        info = fixed[0]
        return (
            info.FileVersionMS >> 16,
            info.FileVersionMS & 0xFFFF,
            info.FileVersionLS >> 16,
            info.FileVersionLS & 0xFFFF,
        )
    finally:
        pe.close()


def msvc_runtime(system_dir=None):
    # 显式从 System32 收集新版 VC++ 运行库，避免 PyInstaller 误抓 PATH 或旧环境里的 14.29 老版 MSVCP140.dll。
    base = Path(system_dir) if system_dir is not None else Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    selected = []
    problems = []
    for name in MSVC_RUNTIME_DLLS:
        candidate = base / name
        if not candidate.is_file():
            problems.append(f"{name} 缺失（{candidate}）")
            continue
        version = pe_file_version(path=candidate)
        if version is None or version < MIN_MSVC_RUNTIME:
            found = "未知版本" if version is None else format_version(version)
            problems.append(f"{name} 版本过低：{found} < {format_version(MIN_MSVC_RUNTIME)}（{candidate}）")
            continue
        selected.append(candidate)
    if problems:
        raise RuntimeError(
            "构建环境的 Microsoft Visual C++ 运行库不满足 ctranslate2 要求，请先更新 VC++ 2015–2022 Redistributable (x64)："
            + "；".join(problems)
        )
    return selected


def sentencepiece_runtime():
    # SentencePiece's wheel registers its own DLL directory. A DLL basename
    # shared by NumPy can otherwise be discovered only under numpy.libs.
    files = metadata.files("sentencepiece") or ()
    binaries = sorted(path for path in files if path.parts[0] == "sentencepiece.libs" and path.suffix == ".dll")
    if not binaries:
        raise RuntimeError("SentencePiece 的 Windows DLL 未找到，请核对构建环境中的 wheel。")
    return binaries


def verify_runtime(executable, binaries):
    from PyInstaller.archive.readers import CArchiveReader

    reader = CArchiveReader(str(executable))
    archived = {Path(name).as_posix(): name for name in reader.toc}
    missing = [binary.as_posix() for binary in binaries if binary.as_posix() not in archived]
    if missing:
        raise RuntimeError(f"离线翻译的运行库未按 wheel 布局打包：{', '.join(missing)}")
    lower_archived = {key.lower(): raw_name for key, raw_name in archived.items()}
    vc_problems = []
    for name in MSVC_RUNTIME_DLLS:
        raw_name = lower_archived.get(name.lower())
        if raw_name is None:
            vc_problems.append(f"{name} 未打入可执行文件")
            continue
        version = pe_file_version(data=reader.extract(raw_name))
        if version is None or version < MIN_MSVC_RUNTIME:
            found = "未知版本" if version is None else format_version(version)
            vc_problems.append(f"{name} 版本过低：{found} < {format_version(MIN_MSVC_RUNTIME)}")
    if vc_problems:
        raise RuntimeError("打包产物中的 VC++ 运行库不兼容离线翻译：" + "；".join(vc_problems))


def main():
    parser = argparse.ArgumentParser(description="Build the CET4 Reader Windows x64 executable")
    parser.add_argument("model_package", nargs="?", type=Path,
                        help="Path to translate-en_zh-1_9.argosmodel (optional when models/ is already prepared)")
    parser.add_argument("--dist-dir", type=Path, default=ROOT / "dist" / f"v{VERSION}")
    args = parser.parse_args()
    if sys.platform != "win32" or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 12):
        parser.error("Use Windows with 64-bit Python 3.12.")
    dist = args.dist_dir.resolve()
    if args.model_package is not None:
        prepare_model(args.model_package)
    else:
        missing_models = [name for name in MODEL_FILES if not (ROOT / "models" / name).is_file()]
        if missing_models:
            parser.error(f"未提供 .argosmodel 且 models/ 缺少文件：{', '.join(missing_models)}")
    notices = prepare_notices()
    icon = ensure_app_icon(ROOT / "assets" / "app.ico")
    vc_dlls = msvc_runtime()
    binaries = sentencepiece_runtime()
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed", "--noupx",
        "--name", "CET4Reader", "--icon", str(icon), "--manifest", str(ROOT / "windows.manifest"),
        "--version-file", str(prepare_version_info()),
        "--distpath", str(dist), "--workpath", str(ROOT / "build" / "pyinstaller"),
        "--specpath", str(ROOT / "build"), "--add-data", f"{ROOT / 'bank.json'};.",
        "--add-data", f"{icon};assets",
        "--add-data", f"{notices};licenses",
    ]
    for dll in vc_dlls:
        command.extend(("--add-binary", f"{dll};."))
    for binary in binaries:
        command.extend(("--add-binary", f"{binary.locate()};{binary.parent.as_posix()}"))
    for name in MODEL_FILES:
        destination = Path("models") / Path(name).parent
        command.extend(("--add-data", f"{ROOT / 'models' / name};{destination.as_posix()}"))
    subprocess.run([*command, str(ROOT / "app.py")], cwd=ROOT, check=True)
    verify_runtime(dist / "CET4Reader.exe", binaries)
    shutil.copytree(notices, dist / "licenses", dirs_exist_ok=True)
    shutil.copyfile(ROOT / "models" / "README.md", dist / "licenses" / "Argos-en-zh-1.9-README.md")


if __name__ == "__main__":
    main()
