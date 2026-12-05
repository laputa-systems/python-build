"""Order the dependency build, honoring inter-library configure needs.

The two families build genuinely different sets, because macOS supplies
several of these libraries as part of the platform rather
than bundling them:

  linux-musl  builds all thirteen; the Alpine container has no equivalent
              system library to borrow.
  macos       builds eight. zlib, Expat, and libedit come from the platform,
              and libuuid and Berkeley DB are not inputs at all: `_uuid` and
              `dbm.ndbm` use platform facilities on Darwin, which also keeps
              Berkeley DB and its source-offer obligation out of the macOS
              payload.
"""

from __future__ import annotations

from .targets import MACOS, Target

# Ordering constraints:
#   pkg-config must exist before any pkg-config consumer configures.
#   zlib/zstd feed openssl's optional compression and sqlite's.
#   ncurses feeds libedit (curses/termcap fallback) and curses modules.
LINUX_DEPENDENCY_ORDER: tuple[str, ...] = (
    "pkgconf",  # host tool, not shipped; see host_tool()
    "zlib",
    "bzip2",
    "xz",
    "zstd",
    "expat",
    "mpdecimal",
    "libffi",
    "ncurses",
    "libedit",
    "libuuid",
    "bdb",
    "sqlite",
    "openssl",
    # Tcl/Tk and their X11 closure are deliberately outside the product scope.
)

# macOS ordering constraints are weaker: none of these consumes another's
# build artifacts, so the order is chosen for fast failure (cheap libraries
# first) with the slowest — OpenSSL — last.
#
# The macOS set builds only the libraries the product ships privately.
# System zlib, libedit, ncurses, and panel come from the SDK; Expat is built
# from source and linked statically.
MACOS_DEPENDENCY_ORDER: tuple[str, ...] = (
    "bzip2",
    "xz",
    "zstd",
    "mpdecimal",
    "libffi",
    "expat",
    "sqlite",
    "openssl",
)

ORDERS = {"linux-musl": LINUX_DEPENDENCY_ORDER, MACOS: MACOS_DEPENDENCY_ORDER}

# The shipped OpenSSL-free product replaces C Expat with the fleet's owned
# Rust Expat producer; the OpenSSL reference build keeps C Expat.
PRODUCT_SUBSTITUTIONS = {"expat": "expat-parity"}

# Retained for callers that need the Linux dependency list; prefer dependency_order().
DEPENDENCY_ORDER = LINUX_DEPENDENCY_ORDER


def dependency_order(target: Target) -> tuple[str, ...]:
    """The reference build's dependency order for one target's family."""
    try:
        return ORDERS[target.family]
    except KeyError:
        raise KeyError(f"no dependency order for family {target.family!r}") from None


def product_dependency_order(target: Target) -> tuple[str, ...]:
    """The shipped product's dependency order for one target's family."""
    return tuple(PRODUCT_SUBSTITUTIONS.get(name, name) for name in dependency_order(target))
