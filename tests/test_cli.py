from pathlib import Path

from rightsizer.cli import main

SAMPLE = str(Path(__file__).resolve().parent.parent / "examples/metrics_sample.csv")


def test_cli_markdown(capsys):
    rc = main(["--instance", "pg", "--tier", "db-custom-4-15360", "--csv", SAMPLE])
    out = capsys.readouterr().out
    assert "Right-sizing" in out and rc in (0, 10)


def test_cli_change_request(capsys):
    main(["--instance", "pg", "--tier", "db-custom-4-15360", "--csv", SAMPLE, "--format", "change"])
    out = capsys.readouterr().out
    assert "Backout:" in out and "Justification:" in out


def test_cli_values_snippet(capsys):
    main(["--instance", "pg", "--tier", "db-custom-4-15360", "--csv", SAMPLE, "--format", "values"])
    assert capsys.readouterr().out.startswith("cloudsql:\n  tier: db-custom-")
