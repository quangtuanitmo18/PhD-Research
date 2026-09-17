from pathlib import Path

from paper1.cli import build_parser


def test_e0_cli_accepts_the_declared_public_arguments(tmp_path: Path) -> None:
    """Catches the E0 entry point omitting a required public configuration input."""
    args = build_parser().parse_args(
        [
            "e0",
            "--base-url",
            "http://127.0.0.1:8080/v1",
            "--model",
            "test-model",
            "--backend",
            "mlx",
            "--protocol",
            "configs/protocol-v1.toml",
            "--seed",
            "11",
            "--requests",
            "20",
            "--output-root",
            str(tmp_path),
        ]
    )

    assert args.command == "e0"
    assert args.model == "test-model"
    assert args.output_root == tmp_path
