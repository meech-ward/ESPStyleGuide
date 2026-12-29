"""Preserve an explicit list of validated evidence files without private paths."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def pack(folder, path, files, verify):
    # Verify the exact bytes that will be published, even if the producer is
    # still writing its directory. The filenames are fixed by the caller.
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for name in files:
            (stage / name).write_bytes((folder / name).read_bytes())
        result = verify(stage)
        with ZipFile(path, "x") as archive:
            for name in files:
                archive.writestr(ZipInfo(name), (stage / name).read_bytes(), compress_type=ZIP_DEFLATED)
        return result


def replay(path, files, verify):
    with TemporaryDirectory() as tmp, ZipFile(path) as archive:
        folder = Path(tmp)
        if archive.namelist() != list(files):
            raise ValueError("changed trial file list")
        for name in files:
            (folder / name).write_bytes(archive.read(name))
        return verify(folder)
