"""Match the installed build used to validate the offline file writer."""
import hashlib
from pathlib import Path


class CompatibilityError(ValueError):
    pass


EXPECTED_SHA256 = {
    "PDS.EXE": "0c867df27ff9f472290ae7a0441650ce2b3608988e5f05884241e89b824e561e",
    "ISIS.DLL": "9f063e377c882aa8a9e7b26436ccdd2e01c581dbaa1c12b3a76e7cbac285a319",
    "NETLIST.DLL": "2e260e0a60e49875bdb6ce76b655337e89ef94f069d8f2e9f0531a3a037fc224",
    "PRIMS.DLL": "7b37fd3b5dbe4432c4c47ca8de9e9ae43a9e5ac76c1e4337369fa5b3816f03b8",
    "VSMDEBUG.DLL": "e14cd7a67ddaff61212b09da34b0f6282bf7b9806b4003909beebdeba5d5560c"
}


def check_build(executable):
    executable = Path(executable)
    if executable.name.upper() != 'PDS.EXE':
        raise CompatibilityError('Expected PDS.EXE')
    for name, expected in EXPECTED_SHA256.items():
        path = executable if name == 'PDS.EXE' else executable.with_name(name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise CompatibilityError(f'Unsupported {name} build; expected Proteus 8.17 SP2 build 37159')
    return 'proteus-8.17-sp2-37159'
