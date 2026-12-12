import pytest
from click.testing import CliRunner
from unittest.mock import patch
from src.cli import cli

@pytest.fixture
def runner():
    return CliRunner()

@patch('src.cli.validate_image')
@patch('src.cli.process_pipeline')
def test_cli_basic_flow(mock_pipeline, mock_validate, runner, tmp_path):
    # Setup
    input_file = tmp_path / "photo.jpg"
    input_file.touch()
    
    mock_validate.return_value = True
    
    # Execute
    result = runner.invoke(cli, ['--input', str(input_file), '--output', str(tmp_path)])
    
    # Verify
    assert result.exit_code == 0
    mock_validate.assert_called_once()
    mock_pipeline.assert_called_once()

def test_cli_missing_input(runner):
    result = runner.invoke(cli, [])
    assert result.exit_code != 0
    assert "Missing option" in result.output or "Error" in result.output

@patch('src.cli.validate_image')
def test_cli_validation_fail(mock_validate, runner, tmp_path):
    input_file = tmp_path / "bad.jpg"
    input_file.touch()
    
    mock_validate.side_effect = ValueError("Invalid image")
    
    result = runner.invoke(cli, ['--input', str(input_file)])
    
    assert result.exit_code != 0
    assert "Invalid image" in result.output
