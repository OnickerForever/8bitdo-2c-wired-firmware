Put the stock firmware v1.06 here as `2c_wired_v106.dat`. `python build.py` writes the other images next to it:

| file | content |
|---|---|
| `2c_wired_v106.dat` | stock firmware, from 8BitDo, see [docs/install.md](../docs/install.md) |
| `2c_wired_v106_base.dat` | a report every millisecond, no song, rumble switched off; only a step of the build |
| `2c_wired_v106_custom.dat` | the finished firmware |

The images contain 8BitDo code and are not part of this repository.
