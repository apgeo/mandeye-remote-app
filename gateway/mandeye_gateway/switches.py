"""What nobody wants on this scanner, chosen in the app and good for every phone."""
import os


class Switches:
    """
    One empty file for each thing that is switched off, so that nothing can be damaged in it. It is touched only when somebody uses the switch.
    What the settings of the scanner forbid, the app cannot switch on.
    """

    def __init__(self, folder, allowed):
        self.folder, self.allowed = folder, allowed
        self._off = {name for name in allowed if folder and os.path.exists(self._file(name))}

    def _file(self, name):
        return os.path.join(self.folder, name + "-off")

    def state(self, name):
        return "never" if not self.allowed[name] else "off" if name in self._off else "on"

    def all(self):
        return {name: self.state(name) for name in self.allowed}

    def set(self, name, on):
        """OSError: it counts, but only until this service starts again"""
        if on:
            self._off.discard(name)
        else:
            self._off.add(name)
        if not self.folder:
            return
        if not on:
            with open(self._file(name), "w"):
                pass
        elif os.path.exists(self._file(name)):
            os.unlink(self._file(name))
