"""Build Forewarn's example repository at a path you name (for exploring it by hand).

    python scripts/make_fixture.py <empty-directory>
"""

import sys
from pathlib import Path

from forewarn.fixture import make_fixture

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(make_fixture(Path(sys.argv[1])))
