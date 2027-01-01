"""Which of two programs calculates the way and the map on the scanner, chosen in the app and good for every phone.

hdmapping   step 1 of HDMapping (odometry/ in this repository), the same that the phone uses
rko         RKO-LIO, see track.py
The service for the phone writes the choice, and the live view, another process, reads it.
"""
import os

HDMAPPING, RKO = "hdmapping", "rko"


class Methods:
    """An empty file says that it is not the default, as with the other switches."""

    def __init__(self, folder, program):
        self.program = program
        self._file = os.path.join(folder, "map-rko") if folder else None

    def there(self):
        """What can be chosen. HDMapping is missing when the scanner has another kind of processor than the packages are made for."""
        return [HDMAPPING, RKO] if os.access(self.program, os.X_OK) else [RKO]

    def can_choose(self):
        return self._file is not None

    def chosen(self):
        return RKO if HDMAPPING not in self.there() or self._file and os.path.exists(self._file) else HDMAPPING

    def set(self, method):
        """OSError: nothing has changed"""
        if method == RKO:
            with open(self._file, "w"):
                pass
        elif os.path.exists(self._file):
            os.unlink(self._file)

    def state(self):
        return {"method": self.chosen(), "methods": self.there()}
