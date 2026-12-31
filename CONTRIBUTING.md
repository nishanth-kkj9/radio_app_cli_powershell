# Contributing to PowerShell Radio Pro

Thank you for your interest in contributing!

## Development Setup

Requires Python 3.11+ and 64-bit VLC. Pinned runtime versions are in `requirements.txt`.

```powershell
# Clone the repository
git clone https://github.com/your-username/radio_app_cli_powershell.git
cd radio_app_cli_powershell

# Create and activate a virtualenv (recommended: keeps deps out of the system Python)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install in development mode
pip install -e .[dev]

# Run the app
python -m radio_ps
```

`Start-Radio.ps1` automatically uses `.venv` when it exists, so after the steps
above you can just run `.\.Start-Radio.ps1`.

## Code Style

- Use Ruff for linting (`ruff check src tests scripts`) — line length 100.
- Use type hints where possible
- Keep functions small and focused

## Testing

```powershell
# Run tests
pytest

# Headless full-feature check
python scripts/selfcheck.py
```

## Submitting Changes

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## Issues

Use the issue templates to report bugs or request features.