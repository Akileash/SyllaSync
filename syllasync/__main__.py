"""Allow ``python -m syllasync`` with the same flags as ``python main.py``."""

from .cli import main

if __name__ == "__main__":
    main()
