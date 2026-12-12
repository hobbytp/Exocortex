from click.testing import CliRunner
from unittest.mock import patch

from src.cli import cli


@patch("src.cli.process_pipeline")
@patch("src.cli.validate_image")
def test_cli_accepts_6inch_sheet(mock_validate, mock_pipeline, tmp_path):
    runner = CliRunner()
    input_file = tmp_path / "photo.jpg"
    input_file.touch()

    mock_validate.return_value = True

    result = runner.invoke(cli, ["--input", str(input_file), "--sheet", "6inch", "--size", "1inch"])
    assert result.exit_code == 0
    mock_pipeline.assert_called_once()

