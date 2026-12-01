import io
import zipfile

from rise.updater import install_update, plan_update


def _zip(files: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, c in files.items():
            z.writestr(n, c)
    return b.getvalue()


def test_only_known_files_are_accepted_and_traversal_refused():
    ok, refused = plan_update(_zip({"rise_terminal/app.py": "x", "rise_terminal/data/teams.csv": "id\\n",
                                    "rise_terminal/../evil.py": "x", "rise_terminal/data/notes.txt": "x",
                                    "rise_terminal/rise/sub/x.py": "x"}))
    assert ok == ["app.py", "data/teams.csv"] and len(refused) == 3


def test_install_backs_up_and_replaces(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "teams.csv").write_text("old")
    res = install_update(_zip({"data/teams.csv": "new", "/etc/passwd": "x"}), root=tmp_path)
    assert (tmp_path / "data" / "teams.csv").read_text() == "new"
    assert res["installed"] == ["data/teams.csv"] and res["refused"] == ["/etc/passwd"]
    assert list((tmp_path / "backups").rglob("teams.csv"))[0].read_text() == "old"


def test_nothing_installed_from_unrelated_zip(tmp_path):
    res = install_update(_zip({"photo.jpg": "x"}), root=tmp_path)
    assert res["installed"] == [] and not (tmp_path / "backups").exists()
