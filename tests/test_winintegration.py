from pdfreader import winintegration


def test_uri():
    assert winintegration.default_apps_uri("user").endswith("registeredAppUser=PDF-Reader")
    assert winintegration.default_apps_uri("machine").endswith("registeredAppMachine=PDF-Reader")
    assert winintegration.default_apps_uri(None) == "ms-settings:defaultapps"


def test_name_matches_installer():
    from pathlib import Path
    iss = (Path(__file__).resolve().parent.parent / "installer" / "PDFReader.iss").read_text(encoding="utf-8")
    assert f'#define RegName "{winintegration.REG_NAME}"' in iss
