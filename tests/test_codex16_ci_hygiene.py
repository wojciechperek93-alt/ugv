"""Higiena CI (ustalenie 16 audytu Codex): testy UI nie piszą do repo,
opis CI aktualny, job browser w workflow do wgrania.

Czysto statyczny (bez Playwright): sprawdza źródła testów przeglądarkowych
i dokumentacji. Zrzuty wolno zapisywać wyłącznie do katalogu tymczasowego,
chyba że operator jawnie wskaże UGV_SCREENSHOT_DIR (odświeżenie docs/ui/).
"""
from pathlib import Path

ROOT = Path(__file__).parent.parent
BROWSER_TESTS = sorted((ROOT / "tests").glob("test_*browser*.py"))


def main():
    assert BROWSER_TESTS, "brak testów przeglądarkowych"
    for t in BROWSER_TESTS:
        src = t.read_text(encoding="utf-8")
        assert 'ROOT / "docs/ui"' not in src, \
            f"{t.name}: zrzuty pisane do repo (docs/ui) domyślnie"
        assert "UGV_SCREENSHOT_DIR" in src, \
            f"{t.name}: brak jawnego katalogu zrzutów (UGV_SCREENSHOT_DIR)"
        assert "tempfile" in src, \
            f"{t.name}: domyślny katalog zrzutów ma być tymczasowy"

    wf = (ROOT / "docs/ci-workflow.yml").read_text(encoding="utf-8")
    assert "NIEWYKONANO" not in wf and "przenieś do" not in wf, \
        "docs/ci-workflow.yml: nieaktualny nagłówek o braku aktywacji CI"
    assert "browser:" in wf and "playwright install" in wf, \
        "docs/ci-workflow.yml: brak joba browser (Playwright)"
    assert "git status --porcelain" in wf, \
        "docs/ci-workflow.yml: brak kontroli czystego drzewa po testach"

    q2 = (ROOT / "docs/Q2_INSTALACJA_I_NIEZAWODNOSC.md").read_text(
        encoding="utf-8")
    ci_section = q2.split("## CI", 1)[1].split("## ", 1)[0]
    assert "NIEWYKONANO" not in ci_section, \
        "Q2: opis CI twierdzi, że CI nie wykonano, choć działa"
    assert ".github/workflows/ci.yml" in ci_section
    print(f"codex16 CI hygiene: OK ({len(BROWSER_TESTS)} testów browser, "
          "job browser + czyste drzewo w workflow, opis CI aktualny)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
