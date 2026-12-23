from autocut.services.updates import RELEASES, newer_installer


def release(version):
    tag = "v" + version
    name = f"AvinCut-IA-{version}-Setup.exe"
    return {"tag_name": tag, "assets": [{"state": "uploaded", "size": 42, "name": name,
                                         "browser_download_url": f"{RELEASES}/download/{tag}/{name}"}]}


def test_newest_published_installer_wins_including_beta():
    versions = [release(v) for v in ("0.2.0-beta.2", "0.2.0-beta.10", "0.1.9")]
    assert newer_installer(versions, "0.2.0-beta.2")[0] == "0.2.0-beta.10"
    assert newer_installer(versions, "0.2.0") is None
    assert newer_installer([release("0.2.0")], "0.2.0-beta")[0] == "0.2.0"


def test_ignore_missing_untrusted_or_unpublished_assets():
    other = release("1.0.0")
    other["assets"][0]["browser_download_url"] = "https://example.com/setup.exe"
    assert newer_installer([other, release("1.0.0") | {"draft": True},
                            {"tag_name": "v9.0.0", "assets": []}], "0.1.1-beta") is None
